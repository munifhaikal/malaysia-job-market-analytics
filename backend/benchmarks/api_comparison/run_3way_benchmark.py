"""
One-Command 3-Way LLM Extraction Benchmark Runner (In-Process)

Benchmarks any chosen `staging.jobs` id(s) across all 3 configurations using the
shared `backend/llm/openai_client.py` layer (single OpenAI client + single DB connection):
  1. fast      (`gpt-4.1-mini`, reasoning `none`, `v2-compact`)  -> upserts `analytics.jobs` (unless `--scan-only`) + logs `analytics.model_scans`
  2. reasoning (`gpt-6-luna`,   reasoning `low`,  `v2-compact`)  -> scan-only -> logs `analytics.model_scans`
  3. reasoning (`gpt-6-luna`,   reasoning `default`, `v1-verbose`) -> scan-only -> logs `analytics.model_scans`

After running the scans, exports:
  - Per-job JSON:   backend/benchmarks/api_comparison/results/comparison_staging_<id>.json
  - Combined JSON:  backend/benchmarks/api_comparison/results/comparison_all_jobs.json

Safety check:
  Inspects `staging.jobs` before making any API call. Skips missing IDs and
  refuses soft-deleted duplicates (`is_duplicate = TRUE`) unless `--allow-duplicate`
  is passed (which automatically forces `--scan-only` so `analytics.jobs` never
  receives a duplicate posting).

Usage (from project root):
    python backend/benchmarks/api_comparison/run_3way_benchmark.py --staging-id 6
    python backend/benchmarks/api_comparison/run_3way_benchmark.py --staging-id 6 34 35
    python backend/benchmarks/api_comparison/run_3way_benchmark.py --staging-id 32 --allow-duplicate
"""

import argparse
import os
import sys
import time
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

API_COMP_DIR = Path(__file__).resolve().parent
if str(API_COMP_DIR) not in sys.path:
    sys.path.insert(0, str(API_COMP_DIR))

from compare_runs import find_project_root, run_comparison

PROJECT_ROOT = find_project_root(Path(__file__))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env", override=True)

import backend.etl.analytics.loader as v2_loader
import backend.benchmarks.baseline_v1.loader_v1 as v1_loader
from backend.llm.openai_client import call_openai, flush_langfuse, get_openai_client

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "dbname": os.getenv("DB_NAME"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}


def inspect_staging_ids(conn, staging_ids: list[int]) -> dict[int, dict]:
    """Fetch duplicate/length metadata from staging.jobs for requested IDs."""
    sql = """
        SELECT
            id,
            job_title,
            employer_name,
            is_duplicate,
            duplicate_of,
            length(COALESCE(job_description, '')) AS desc_chars
        FROM staging.jobs
        WHERE id = ANY(%s)
        ORDER BY id;
    """
    with conn.cursor() as cur:
        cur.execute(sql, (staging_ids,))
        cols = [d[0] for d in cur.description]
        return {row[0]: dict(zip(cols, row)) for row in cur.fetchall()}


def _run_benchmark_step(
    conn,
    client,
    job: dict,
    step_label: str,
    model: str,
    reasoning_effort: str,
    system_prompt: str,
    user_prompt: str,
    response_format,
    trace_name: str,
    is_v1: bool,
    write_gold: bool,
) -> None:
    """Execute one extraction configuration via `call_openai()` and log to `analytics.model_scans`."""
    sid = job["id"]
    desc_chars = len(job["job_description"] or "")
    print(f"\n>>> {step_label}")

    ext, usage_info = call_openai(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=model,
        reasoning_effort=reasoning_effort,
        response_format=response_format,
        client=client,
        trace_name=trace_name,
    )

    if is_v1:
        job_id = v2_loader.get_existing_analytics_job_id(conn, sid)
        scan_id = v1_loader.insert_v1_scan(
            conn,
            sid,
            job_id,
            usage_info["model"],
            desc_chars,
            usage_info,
            ext=ext,
            status="success",
        )
    else:
        if write_gold:
            row = v2_loader.build_analytics_row(job, ext)
            job_id = v2_loader.insert_job_and_enrichments(conn, row, ext, commit=False)
        else:
            job_id = v2_loader.get_existing_analytics_job_id(conn, sid)

        scan_id = v2_loader.insert_model_scan(
            conn,
            sid,
            job_id,
            usage_info["model"],
            usage_info["reasoning_effort"],
            desc_chars,
            usage_info,
            ext=ext,
            status="success",
        )

    print(
        f"    scan_id={scan_id} | model={usage_info['model']} | effort={usage_info['reasoning_effort']} | "
        f"skills={len(ext.skills)} edu={len(ext.education)} certs={len(ext.certifications)} | "
        f"tokens(in={usage_info['input']}, cached={usage_info['cached']}, "
        f"out={usage_info['output']}, reasoning={usage_info['reasoning']}) | {usage_info['latency_ms']}ms"
    )


def run_3way_benchmark(
    staging_ids: list[int],
    scan_only: bool = False,
    allow_duplicate: bool = False,
    delay: float = 1.0,
) -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    benchmarked_ids: list[int] = []

    try:
        found = inspect_staging_ids(conn, staging_ids)

        valid_jobs: list[dict] = []
        for sid in staging_ids:
            info = found.get(sid)
            if not info:
                print(f"[SKIP] staging_id={sid} does not exist in staging.jobs.")
                continue
            if info["is_duplicate"] and not allow_duplicate:
                dup_of = info["duplicate_of"]
                print(
                    f"[SKIP] staging_id={sid} ({info['job_title']}) is a soft-deleted duplicate "
                    f"of staging_id={dup_of}. Re-run with --staging-id {dup_of} or pass --allow-duplicate."
                )
                continue
            valid_jobs.append(info)

        if not valid_jobs:
            sys.exit("No eligible staging IDs left to benchmark. Exiting without calling OpenAI.")

        client = get_openai_client()
        print("=" * 80)
        print(f"Starting In-Process 3-Way Benchmark for staging_id(s): {[j['id'] for j in valid_jobs]}")
        print("=" * 80)

        for idx, info in enumerate(valid_jobs, 1):
            sid = info["id"]
            job_rows = v2_loader.fetch_job_by_staging_id(conn, sid)
            if not job_rows:
                continue
            job = job_rows[0]

            force_scan_only = scan_only or bool(info["is_duplicate"])
            print(
                f"\n[{idx}/{len(valid_jobs)}] Benchmark target: staging_id={sid} | "
                f"{info['job_title']} ({info['employer_name'] or 'Unknown'}) | "
                f"{info['desc_chars']} chars | is_duplicate={info['is_duplicate']} | "
                f"write_gold_run1={not force_scan_only}"
            )

            v2_user_prompt = v2_loader.build_user_prompt(job)
            v1_user_prompt = v1_loader.build_user_prompt(job)

            steps = [
                {
                    "label": f"Run 1/3 (staging_id={sid}): fast (gpt-4.1-mini) | v2-compact",
                    "model": "fast",
                    "reasoning_effort": "low",
                    "system_prompt": v2_loader.SYSTEM_PROMPT,
                    "user_prompt": v2_user_prompt,
                    "response_format": v2_loader.JobExtraction,
                    "trace_name": "benchmark-run1-fast",
                    "is_v1": False,
                    "write_gold": not force_scan_only,
                },
                {
                    "label": f"Run 2/3 (staging_id={sid}): reasoning (gpt-6-luna, low) | v2-compact",
                    "model": "reasoning",
                    "reasoning_effort": "low",
                    "system_prompt": v2_loader.SYSTEM_PROMPT,
                    "user_prompt": v2_user_prompt,
                    "response_format": v2_loader.JobExtraction,
                    "trace_name": "benchmark-run2-reasoning-low",
                    "is_v1": False,
                    "write_gold": False,
                },
                {
                    "label": f"Run 3/3 (staging_id={sid}): reasoning (gpt-6-luna, default) | v1-verbose",
                    "model": "reasoning",
                    "reasoning_effort": "default",
                    "system_prompt": v1_loader.SYSTEM_PROMPT,
                    "user_prompt": v1_user_prompt,
                    "response_format": v1_loader.JobExtraction,
                    "trace_name": "benchmark-run3-v1-baseline",
                    "is_v1": True,
                    "write_gold": False,
                },
            ]

            for s_idx, cfg in enumerate(steps):
                _run_benchmark_step(
                    conn=conn,
                    client=client,
                    job=job,
                    step_label=cfg["label"],
                    model=cfg["model"],
                    reasoning_effort=cfg["reasoning_effort"],
                    system_prompt=cfg["system_prompt"],
                    user_prompt=cfg["user_prompt"],
                    response_format=cfg["response_format"],
                    trace_name=cfg["trace_name"],
                    is_v1=cfg["is_v1"],
                    write_gold=cfg["write_gold"],
                )
                if delay > 0 and s_idx < len(steps) - 1:
                    time.sleep(delay)

            benchmarked_ids.append(sid)
    finally:
        conn.close()
        flush_langfuse()

    print("\n" + "=" * 80)
    print("Exporting comparison JSON reports to backend/benchmarks/api_comparison/results/ ...")
    print("=" * 80)
    for sid in benchmarked_ids:
        run_comparison(staging_ids=[sid])

    run_comparison()
    print("\nAll benchmark runs and JSON exports complete.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run a 3-way LLM extraction benchmark on selected staging_id(s) via backend/llm/openai_client.py."
    )
    parser.add_argument(
        "--staging-id",
        type=int,
        nargs="+",
        required=True,
        help="One or more staging.jobs id(s) to benchmark across all 3 configurations.",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Pass --scan-only to Run 1 (fast / gpt-4.1-mini) so analytics.jobs is untouched.",
    )
    parser.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="Allow benchmarking soft-deleted duplicates (forces --scan-only automatically).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds to pause between API steps (default: 1.0).",
    )
    args = parser.parse_args()
    run_3way_benchmark(
        staging_ids=args.staging_id,
        scan_only=args.scan_only,
        allow_duplicate=args.allow_duplicate,
        delay=args.delay,
    )
