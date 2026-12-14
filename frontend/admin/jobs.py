"""Background job entry point launched by the Ops Console.

Run from the project root (the console does this for you):
    python -m frontend.admin.jobs etl --upload --transform --dedup
    python -m frontend.admin.jobs collect --query "data engineer malaysia" --pages 3
    python -m frontend.admin.jobs extract --model gpt-4.1-mini --limit 50
    python -m frontend.admin.jobs cleanup --apply

Each job prints progress to stdout (captured into logs/dashboard_jobs/) and
writes its own audit row(s) to public.pipeline_logs via the ETL modules.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _etl(args: argparse.Namespace) -> None:
    from backend.etl.raw.uploader_jsearch import run_uploader
    from backend.etl.staging.deduplicator import run_deduplicator
    from backend.etl.staging.transformer_jsearch import run_jsearch_transformer

    if args.upload:
        print("== Load raw JSON into raw.jobs ==", flush=True)
        print(run_uploader(), flush=True)
    if args.transform:
        print("== Standardise raw.jobs into staging.jobs ==", flush=True)
        print(run_jsearch_transformer(), flush=True)
    if args.dedup:
        print("== Deduplicate staging.jobs ==", flush=True)
        print(run_deduplicator(), flush=True)


def _collect(args: argparse.Namespace) -> None:
    import psycopg2

    from backend.etl.analytics.loader import DB_CONFIG
    from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run
    from backend.etl.raw.collector_jsearch import collect_query

    remaining = args.max_calls
    saved = errors = 0
    for i, q in enumerate(args.query):
        if remaining <= 0:
            print("API call cap reached; stopping.", flush=True)
            break
        print(f"[{i + 1}/{len(args.query)}] {q}", flush=True)
        res = collect_query(
            q,
            pages_per_query=args.pages,
            delay_between_calls=float(args.delay),
            country=args.country,
            date_posted=args.date_posted,
            employment_types=args.employment_type or [],
            work_from_home=args.remote,
            max_calls_remaining=remaining,
        )
        remaining -= int(res.get("api_calls", 0))
        saved += int(res.get("jobs_collected", 0))
        errors += int(res.get("status") == "error")
        print(f"   -> {res}", flush=True)
        if i < len(args.query) - 1 and remaining > 0:
            time.sleep(float(args.delay))

    with psycopg2.connect(**DB_CONFIG) as conn:
        log_pipeline_run(
            conn,
            stage="raw_collect",
            search_query=f"{len(args.query)} queries (saved {saved} json)",
            records_failed=errors,
            status=compute_run_status(len(args.query) - errors, errors),
        )
    print(f"Saved {saved} postings; {errors} query error(s).", flush=True)

    if args.then_etl:
        _etl(argparse.Namespace(upload=True, transform=True, dedup=True))


def _extract(args: argparse.Namespace) -> None:
    from backend.etl.analytics.loader import run_loader

    run_loader(
        limit=args.limit,
        delay=args.delay,
        model=args.model,
        reasoning_effort=args.effort,
        scan_only=args.scan_only,
        use_db_hints=not args.no_db_hints,
    )


def _cleanup(args: argparse.Namespace) -> None:
    from backend.etl.analytics.cleanup_skill_categories import run_cleanup

    run_cleanup(apply=args.apply)


def main() -> None:
    p = argparse.ArgumentParser(description="Ops Console background jobs")
    sub = p.add_subparsers(dest="kind", required=True)

    e = sub.add_parser("etl")
    e.add_argument("--upload", action="store_true")
    e.add_argument("--transform", action="store_true")
    e.add_argument("--dedup", action="store_true")

    c = sub.add_parser("collect")
    c.add_argument("--query", action="append", required=True)
    c.add_argument("--pages", type=int, default=3)
    c.add_argument("--delay", type=float, default=7)
    c.add_argument("--max-calls", type=int, default=20)
    c.add_argument("--country", default="my")
    c.add_argument("--date-posted", default="all")
    c.add_argument("--employment-type", action="append")
    c.add_argument("--remote", action="store_true")
    c.add_argument("--then-etl", action="store_true")

    x = sub.add_parser("extract")
    x.add_argument("--model", required=True)
    x.add_argument("--effort", default="low")
    x.add_argument("--limit", type=int, default=None)
    x.add_argument("--delay", type=float, default=1.0)
    x.add_argument("--scan-only", action="store_true")
    x.add_argument("--no-db-hints", action="store_true")

    k = sub.add_parser("cleanup")
    k.add_argument("--apply", action="store_true")

    args = p.parse_args()
    {"etl": _etl, "collect": _collect, "extract": _extract, "cleanup": _cleanup}[args.kind](args)
    print("JOB FINISHED", flush=True)


if __name__ == "__main__":
    main()
