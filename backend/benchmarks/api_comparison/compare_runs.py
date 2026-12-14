"""
Multi-Run LLM Extraction Comparison Script (Read-Only)

Queries `analytics.model_scans` in PostgreSQL to compare token spend, prompt
cache hits, latency, and extracted structured outputs across multiple model
runs (e.g. legacy `v1-verbose` vs `v2-compact` with `gpt-6-luna` / `gpt-4.1-mini`).

Writes structured JSON reports inside `backend/benchmarks/api_comparison/results/` without calling
any external LLM APIs or mutating any database tables.

Usage (from project root):
    python backend/benchmarks/api_comparison/compare_runs.py
    python backend/benchmarks/api_comparison/compare_runs.py --staging-id 33
    python backend/benchmarks/api_comparison/compare_runs.py --staging-id 6 33
    python backend/benchmarks/api_comparison/compare_runs.py --scan-ids 1 2 3
    python backend/benchmarks/api_comparison/compare_runs.py --output backend/benchmarks/api_comparison/results/custom.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import psycopg2
from dotenv import load_dotenv


def find_project_root(start: Path) -> Path:
    """Walk up from `start` to locate the project root containing `.env`."""
    resolved = start.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".env").exists():
            return candidate
    return resolved.parents[3]


PROJECT_ROOT = find_project_root(Path(__file__))
RESULTS_DIR = Path(__file__).resolve().parent / "results"
load_dotenv(PROJECT_ROOT / ".env", override=True)

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "dbname": os.getenv("DB_NAME"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}


def pct_delta(value: Optional[float], baseline: Optional[float]) -> Optional[float]:
    """Compute signed percentage change relative to baseline; None if unavailable."""
    if value is None or baseline is None or baseline == 0:
        return None
    return round(((value - baseline) / baseline) * 100.0, 1)


def parse_extracted_payload(raw_payload: Any, fallback_counts: dict[str, int]) -> dict[str, Any]:
    """Normalise an `extracted_json` JSONB payload into a clean comparison summary."""
    data: dict[str, Any] = {}
    if isinstance(raw_payload, str):
        data = json.loads(raw_payload)
    elif isinstance(raw_payload, dict):
        data = raw_payload

    skills_raw = data.get("skills") or []
    edu_raw = data.get("education") or []
    certs_raw = data.get("certifications") or []

    skills_list = sorted(
        {s.get("skill_name", "").strip() for s in skills_raw if s.get("skill_name", "").strip()},
        key=str.lower,
    )
    edu_list = sorted(
        {
            f"{e.get('degree_level') or 'Any'} - {e.get('degree_field') or 'Unspecified'}"
            f" ({e.get('requirement_type') or 'required'})"
            for e in edu_raw
        },
        key=str.lower,
    )
    certs_list = sorted(
        {
            c.get("certification_name", "").strip()
            for c in certs_raw
            if c.get("certification_name", "").strip()
        },
        key=str.lower,
    )

    return {
        "job_function": data.get("job_function"),
        "job_city": data.get("job_city"),
        "job_state": data.get("job_state"),
        "job_is_remote": data.get("job_is_remote"),
        "salary": {
            "min": data.get("job_min_salary"),
            "max": data.get("job_max_salary"),
            "period": data.get("job_salary_period"),
        },
        "degree_flexibility": data.get("degree_flexibility"),
        "experience": data.get("experience"),
        "counts": {
            "skills": fallback_counts["skills"] if fallback_counts["skills"] is not None else len(skills_raw),
            "education": fallback_counts["education"] if fallback_counts["education"] is not None else len(edu_raw),
            "certifications": (
                fallback_counts["certifications"]
                if fallback_counts["certifications"] is not None
                else len(certs_raw)
            ),
        },
        "skills_list": skills_list,
        "education_list": edu_list,
        "certifications_list": certs_list,
    }


def fetch_scan_rows(
    conn,
    staging_ids: Optional[list[int]] = None,
    scan_ids: Optional[list[int]] = None,
) -> list[dict[str, Any]]:
    """Fetch matching successful scans from `analytics.model_scans` joined with `staging.jobs`."""
    base_select = """
        SELECT
            m.scan_id,
            m.staging_id,
            m.job_id,
            s.job_title,
            s.employer_name,
            s.job_location,
            m.model_name,
            m.reasoning_effort,
            m.prompt_version,
            m.description_chars,
            m.input_tokens,
            m.cached_tokens,
            m.output_tokens,
            m.reasoning_tokens,
            m.total_tokens,
            m.latency_ms,
            m.skills_count,
            m.education_count,
            m.certifications_count,
            m.extracted_json,
            m.scanned_at
        FROM analytics.model_scans m
        JOIN staging.jobs s ON s.id = m.staging_id
        WHERE m.status = 'success'
    """

    if scan_ids:
        sql = base_select + " AND m.scan_id = ANY(%s) ORDER BY m.staging_id, m.scan_id"
        params = (scan_ids,)
    elif staging_ids:
        sql = base_select + " AND m.staging_id = ANY(%s) ORDER BY m.staging_id, m.scan_id"
        params = (staging_ids,)
    else:
        sql = (
            base_select
            + """
              AND m.staging_id IN (
                  SELECT staging_id
                  FROM analytics.model_scans
                  WHERE status = 'success'
                  GROUP BY staging_id
                  HAVING COUNT(*) >= 2
              )
            ORDER BY m.staging_id, m.scan_id
            """
        )
        params = None

    with conn.cursor() as cur:
        if params is not None:
            cur.execute(sql, params)
        else:
            cur.execute(sql)
        col_names = [desc[0] for desc in cur.description]
        return [dict(zip(col_names, row)) for row in cur.fetchall()]


def choose_baseline_run(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Select `v1-verbose` as baseline when present, otherwise highest `total_tokens`."""
    v1_runs = [r for r in rows if r["prompt_version"] == "v1-verbose"]
    if v1_runs:
        return max(v1_runs, key=lambda r: (r["total_tokens"], -r["scan_id"]))
    return max(rows, key=lambda r: (r["total_tokens"], -r["scan_id"]))


def build_run_entry(row: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """Construct the metrics and delta dictionary for one scan row."""
    inp = row["input_tokens"] or 0
    cached = row["cached_tokens"] or 0
    out = row["output_tokens"] or 0
    reas = row["reasoning_tokens"] or 0
    tot = row["total_tokens"] or (inp + out)
    lat = row["latency_ms"]

    base_inp = baseline["input_tokens"] or 0
    base_out = baseline["output_tokens"] or 0
    base_reas = baseline["reasoning_tokens"] or 0
    base_tot = baseline["total_tokens"] or (base_inp + base_out)
    base_lat = baseline["latency_ms"]

    eff = row["reasoning_effort"] or "none"
    label = f"{row['model_name']} | {eff} | {row['prompt_version']}"
    speedup = round(base_lat / lat, 2) if (base_lat and lat and lat > 0) else None

    extraction_summary = parse_extracted_payload(
        row["extracted_json"],
        {
            "skills": row["skills_count"],
            "education": row["education_count"],
            "certifications": row["certifications_count"],
        },
    )

    scanned_at = row["scanned_at"]
    scanned_iso = scanned_at.isoformat() if hasattr(scanned_at, "isoformat") else str(scanned_at)

    return {
        "scan_id": row["scan_id"],
        "label": label,
        "is_baseline": row["scan_id"] == baseline["scan_id"],
        "model_name": row["model_name"],
        "reasoning_effort": eff,
        "prompt_version": row["prompt_version"],
        "scanned_at": scanned_iso,
        "tokens": {
            "input": inp,
            "cached": cached,
            "cache_hit_pct": round((cached / inp) * 100.0, 1) if inp > 0 else 0.0,
            "output": out,
            "reasoning": reas,
            "visible_output": max(0, out - reas),
            "total": tot,
        },
        "latency_ms": lat,
        "savings_vs_baseline": {
            "input_tokens_diff": inp - base_inp,
            "input_tokens_pct": pct_delta(inp, base_inp),
            "output_tokens_diff": out - base_out,
            "output_tokens_pct": pct_delta(out, base_out),
            "reasoning_tokens_diff": reas - base_reas,
            "reasoning_tokens_pct": pct_delta(reas, base_reas),
            "total_tokens_diff": tot - base_tot,
            "total_tokens_pct": pct_delta(tot, base_tot),
            "latency_ms_diff": (lat - base_lat) if (lat is not None and base_lat is not None) else None,
            "latency_ms_pct": pct_delta(lat, base_lat),
            "speedup_x": speedup,
        },
        "extraction_summary": extraction_summary,
    }


def compute_extraction_agreement(run_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare classification, location, and skill overlap across runs for one job."""
    functions = {r["extraction_summary"]["job_function"] for r in run_entries}
    locations = {
        (r["extraction_summary"]["job_city"], r["extraction_summary"]["job_state"])
        for r in run_entries
    }

    skill_maps: list[dict[str, str]] = []
    for entry in run_entries:
        smap = {}
        for skill in entry["extraction_summary"]["skills_list"]:
            smap.setdefault(skill.lower(), skill)
        skill_maps.append(smap)

    if skill_maps:
        common_keys = set.intersection(*(set(m.keys()) for m in skill_maps))
    else:
        common_keys = set()

    # Prefer display casing from non-baseline (canonicalised v2) runs when available
    display_lookup: dict[str, str] = {}
    for entry, smap in zip(run_entries, skill_maps):
        for k, v in smap.items():
            if k not in display_lookup or not entry["is_baseline"]:
                display_lookup[k] = v

    common_skills = sorted((display_lookup[k] for k in common_keys), key=str.lower)

    unique_by_run: dict[str, list[str]] = {}
    for entry, smap in zip(run_entries, skill_maps):
        run_key = f"scan_{entry['scan_id']} ({entry['label']})"
        extras = sorted((v for k, v in smap.items() if k not in common_keys), key=str.lower)
        unique_by_run[run_key] = extras

    return {
        "job_function_match": len(functions) == 1,
        "location_match": len(locations) == 1,
        "common_skills_count": len(common_skills),
        "common_skills_across_all_runs": common_skills,
        "unique_skills_by_run": unique_by_run,
    }


def build_overall_summary(all_run_entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate average tokens, cache efficiency, latency, and counts per config."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for entry in all_run_entries:
        key = (entry["model_name"], entry["reasoning_effort"], entry["prompt_version"])
        groups.setdefault(key, []).append(entry)

    summary = []
    for (model_name, eff, pv), items in groups.items():
        n = len(items)
        tot_inp = sum(x["tokens"]["input"] for x in items)
        tot_cached = sum(x["tokens"]["cached"] for x in items)
        lat_vals = [x["latency_ms"] for x in items if x["latency_ms"] is not None]
        summary.append({
            "model_name": model_name,
            "reasoning_effort": eff,
            "prompt_version": pv,
            "runs_count": n,
            "avg_input_tokens": round(tot_inp / n, 1),
            "avg_cached_tokens": round(tot_cached / n, 1),
            "cache_hit_pct": round((tot_cached / tot_inp) * 100.0, 1) if tot_inp > 0 else 0.0,
            "avg_output_tokens": round(sum(x["tokens"]["output"] for x in items) / n, 1),
            "avg_reasoning_tokens": round(sum(x["tokens"]["reasoning"] for x in items) / n, 1),
            "avg_total_tokens": round(sum(x["tokens"]["total"] for x in items) / n, 1),
            "avg_latency_ms": round(sum(lat_vals) / len(lat_vals), 0) if lat_vals else None,
            "avg_skills": round(sum(x["extraction_summary"]["counts"]["skills"] for x in items) / n, 1),
            "avg_education": round(sum(x["extraction_summary"]["counts"]["education"] for x in items) / n, 1),
            "avg_certifications": round(
                sum(x["extraction_summary"]["counts"]["certifications"] for x in items) / n, 1
            ),
        })

    return sorted(summary, key=lambda x: x["avg_total_tokens"])


def resolve_output_path(
    output_arg: Optional[str],
    staging_ids: Optional[list[int]],
) -> Path:
    if output_arg:
        p = Path(output_arg)
        return p if p.is_absolute() else (PROJECT_ROOT / p)
    if staging_ids and len(staging_ids) == 1:
        return RESULTS_DIR / f"comparison_staging_{staging_ids[0]}.json"
    return RESULTS_DIR / "comparison_all_jobs.json"


def print_terminal_summary(report: dict[str, Any], out_path: Path) -> None:
    print("=" * 95)
    print("LLM Extraction Run Comparison Report")
    print("=" * 95)
    for job in report["jobs_compared"]:
        print(
            f"\nstaging_id={job['staging_id']} | {job['job_title']} "
            f"({job['employer_name'] or 'Unknown'}) | baseline=scan_id {job['baseline_scan_id']}"
        )
        print("-" * 95)
        header = (
            f"{'Scan':<6} {'Label':<40} {'In(Cache)':<13} {'Out(Reas)':<13} "
            f"{'Total':<14} {'Latency':<12} {'Skills/Edu'}"
        )
        print(header)
        print("-" * 95)
        for r in job["runs"]:
            t = r["tokens"]
            sav = r["savings_vs_baseline"]
            tag = (
                " [BASE]"
                if r["is_baseline"]
                else (f" ({sav['total_tokens_pct']:+.1f}%)" if sav["total_tokens_pct"] is not None else "")
            )
            lat_str = f"{r['latency_ms']}ms" if r["latency_ms"] is not None else "N/A"
            if not r["is_baseline"] and sav["speedup_x"] is not None:
                lat_str += f" ({sav['speedup_x']}x)"
            cnt = r["extraction_summary"]["counts"]
            print(
                f"{r['scan_id']:<6} {r['label'][:39]:<40} "
                f"{t['input']}({t['cached']})".ljust(13) + " "
                + f"{t['output']}({t['reasoning']})".ljust(13) + " "
                + f"{t['total']}{tag}".ljust(14) + " "
                + f"{lat_str:<12} {cnt['skills']}/{cnt['education']}"
            )
        ag = job["extraction_agreement"]
        print(
            f"  Agreement: function_match={ag['job_function_match']} | "
            f"location_match={ag['location_match']} | "
            f"common_skills={ag['common_skills_count']}"
        )
    print("\n" + "=" * 95)
    print(f"Saved JSON comparison report to: {out_path}")
    print("=" * 95)


def run_comparison(
    staging_ids: Optional[list[int]] = None,
    scan_ids: Optional[list[int]] = None,
    output_arg: Optional[str] = None,
) -> Path:
    """Query `analytics.model_scans`, compute deltas, and write comparison JSON."""
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        rows = fetch_scan_rows(conn, staging_ids=staging_ids, scan_ids=scan_ids)
    finally:
        conn.close()

    if not rows:
        sys.exit(
            "No matching multi-run comparisons found in analytics.model_scans. "
            "Pass --staging-id or --scan-ids explicitly if comparing a single scan."
        )

    by_staging: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_staging.setdefault(row["staging_id"], []).append(row)

    jobs_compared = []
    all_run_entries = []

    for sid, group_rows in by_staging.items():
        baseline = choose_baseline_run(group_rows)
        run_entries = [build_run_entry(r, baseline) for r in group_rows]
        all_run_entries.extend(run_entries)
        agreement = compute_extraction_agreement(run_entries)

        first = group_rows[0]
        jobs_compared.append({
            "staging_id": sid,
            "job_id": first["job_id"],
            "job_title": first["job_title"],
            "employer_name": first["employer_name"],
            "job_location": first["job_location"],
            "description_chars": first["description_chars"],
            "baseline_scan_id": baseline["scan_id"],
            "runs": run_entries,
            "extraction_agreement": agreement,
        })

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "selection_mode": (
            "explicit_scan_ids"
            if scan_ids
            else ("explicit_staging_ids" if staging_ids else "auto_multi_scan_jobs")
        ),
        "total_jobs_compared": len(jobs_compared),
        "total_scans_compared": len(all_run_entries),
        "overall_summary_by_config": build_overall_summary(all_run_entries),
        "jobs_compared": jobs_compared,
    }

    out_path = resolve_output_path(output_arg, staging_ids)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print_terminal_summary(report, out_path)
    return out_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare logged extraction runs from analytics.model_scans and export JSON results."
    )
    parser.add_argument(
        "--staging-id",
        type=int,
        nargs="+",
        default=None,
        help="One or more staging.jobs id(s) to compare across their logged scans.",
    )
    parser.add_argument(
        "--scan-ids",
        type=int,
        nargs="+",
        default=None,
        help="Explicit analytics.model_scans scan_id(s) to compare (e.g. --scan-ids 1 2 3).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional custom output JSON path (defaults to backend/benchmarks/api_comparison/results/comparison_all_jobs.json).",
    )
    args = parser.parse_args()
    run_comparison(
        staging_ids=args.staging_id,
        scan_ids=args.scan_ids,
        output_arg=args.output,
    )
