"""
Unified Medallion Pipeline Orchestrator (Bronze -> Silver -> Dedup -> Optional Gold)

Runs Stages 1 to 3 by default (100% free, idempotent, zero OpenAI API calls):
  1. Bronze Upload      (etl.raw.uploader_jsearch)
  2. Silver Transform   (etl.staging.transformer_jsearch)
  3. Silver Dedup       (etl.staging.deduplicator)

Pass `--with-analytics` explicitly when you also want to run Stage 4
(Gold OpenAI Extraction via `etl.analytics.loader`).

Usage (from project root):
    python backend/etl/run_pipeline.py
    python backend/etl/run_pipeline.py --with-analytics --limit 5 --model fast
    python backend/etl/run_pipeline.py --skip-upload
"""

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.analytics.loader import run_loader
from backend.etl.raw.uploader_jsearch import run_uploader
from backend.etl.staging.deduplicator import run_deduplicator
from backend.etl.staging.transformer_jsearch import run_jsearch_transformer
from backend.llm.openai_client import DEFAULT_MODEL, DEFAULT_REASONING_EFFORT


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the Malaysia Job Market Analytics Medallion ETL pipeline."
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Skip Stage 1 (Bronze JSON -> raw.jobs upload).",
    )
    parser.add_argument(
        "--skip-transform",
        action="store_true",
        help="Skip Stage 2 (raw.jobs -> staging.jobs transform).",
    )
    parser.add_argument(
        "--skip-dedup",
        action="store_true",
        help="Skip Stage 3 (staging.jobs soft-delete deduplication).",
    )
    parser.add_argument(
        "--with-analytics",
        action="store_true",
        help="Also run Stage 4 (Gold OpenAI extraction). Disabled by default to guard tokens.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max pending jobs to extract in Stage 4.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"OpenAI model or alias for Stage 4 (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        default=DEFAULT_REASONING_EFFORT,
        choices=["low", "medium", "high", "default", "none"],
        help=f"Reasoning effort for Stage 4 (default: {DEFAULT_REASONING_EFFORT}).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds between OpenAI API calls in Stage 4 (default: 1.0).",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Run Stage 4 in sandbox mode (analytics.model_scans only, no Gold writes).",
    )
    parser.add_argument(
        "--no-db-hints",
        action="store_true",
        help="Disable per-job Option 2 live DB reference hints during Stage 4.",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("MEDALLION PIPELINE RUNNER")
    print("=" * 60)

    if not args.skip_upload:
        print("\n[Stage 1/3] Bronze Upload (raw.jobs)")
        run_uploader()
    else:
        print("\n[Stage 1/3] Skipped Bronze Upload (--skip-upload)")

    if not args.skip_transform:
        print("\n[Stage 2/3] Silver Transform (staging.jobs)")
        run_jsearch_transformer()
    else:
        print("\n[Stage 2/3] Skipped Silver Transform (--skip-transform)")

    if not args.skip_dedup:
        print("\n[Stage 3/3] Silver Soft-Delete Deduplication")
        run_deduplicator()
    else:
        print("\n[Stage 3/3] Skipped Silver Deduplication (--skip-dedup)")

    if args.with_analytics:
        print("\n[Stage 4/4] Gold OpenAI Extraction (analytics)")
        run_loader(
            limit=args.limit,
            delay=args.delay,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            scan_only=args.scan_only,
            use_db_hints=not args.no_db_hints,
        )
    else:
        print("\n[Stage 4] Gold OpenAI Extraction skipped (pass --with-analytics to enable).")

    print("\nPipeline execution finished.")


if __name__ == "__main__":
    main()
