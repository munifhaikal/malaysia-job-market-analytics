import os
import sys
import json
from pathlib import Path
import psycopg2
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run

load_dotenv(PROJECT_ROOT / ".env", override=True)

RAW_DATA_FOLDER = PROJECT_ROOT / "data" / "raw" / "jsearch"

DB_CONFIG = {
    "host":     os.getenv("DB_HOST"),
    "port":     os.getenv("DB_PORT"),
    "dbname":   os.getenv("DB_NAME"),
    "user":     os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD")
}


def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)


def insert_raw_job(conn, job: dict, search_query: str) -> bool:
    # Insert one raw job into raw.jobs.
    # source_job_id is extracted from the job JSON (the API's own job_id field).
    # ON CONFLICT DO NOTHING means re-running the uploader is always safe:
    # duplicate jobs from re-collected JSON files are silently skipped.
    # Returns True if inserted, False if skipped (duplicate).
    source_job_id = job.get("job_id")

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO raw.jobs (source_job_id, raw_json, data_source, search_query) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (source_job_id, data_source) DO NOTHING",
            (source_job_id, json.dumps(job), "jsearch", search_query)
        )
        inserted = cur.rowcount  # 1 if inserted, 0 if skipped (duplicate)
    conn.commit()
    return inserted == 1


def extract_query_from_filename(filename: str) -> str:
    # Extract human-readable search query from filename.
    # Example: "data_analyst_Malaysia_20260917_142155.json" -> "data analyst Malaysia"
    # Removes the last two underscore-separated parts (date and time).
    name = filename.replace(".json", "")
    parts = name.split("_")
    query_parts = parts[:-2]  # drop date and time suffix
    return " ".join(query_parts)


def run_uploader():
    print("=" * 60)
    print("JSearch Uploader")
    print("=" * 60)

    files = [f for f in os.listdir(RAW_DATA_FOLDER) if f.endswith(".json")]

    if not files:
        print(f"No JSON files found in {RAW_DATA_FOLDER}")
        return {"files": 0, "inserted": 0, "skipped": 0, "errors": 0}

    print(f"Found {len(files)} JSON files to process.")

    conn = get_db_connection()
    total_inserted = 0
    total_skipped  = 0
    total_errors   = 0

    for filename in sorted(files):
        filepath = os.path.join(RAW_DATA_FOLDER, filename)
        search_query = extract_query_from_filename(filename)

        print(f"\nProcessing: {filename}")
        print(f"  Search query: {search_query}")

        with open(filepath, "r", encoding="utf-8") as f:
            jobs = json.load(f)

        if not jobs:
            print("  File is empty, skipping.")
            continue

        inserted = 0
        skipped  = 0
        errors   = 0

        for job in jobs:
            try:
                was_inserted = insert_raw_job(conn, job, search_query)
                if was_inserted:
                    inserted += 1
                else:
                    skipped += 1
            except Exception as e:
                print(f"  Error: {e}")
                errors += 1
                conn.rollback()

        print(f"  Inserted: {inserted} | Skipped (duplicate): {skipped} | Errors: {errors}")
        total_inserted += inserted
        total_skipped  += skipped
        total_errors   += errors

    log_pipeline_run(
        conn,
        stage="raw_upload",
        data_source="jsearch",
        search_query=f"{len(files)} json files",
        raw_inserted=total_inserted,
        staging_skipped=total_skipped,
        records_failed=total_errors,
        status=compute_run_status(total_inserted + total_skipped, total_errors),
    )
    conn.close()

    print("\n" + "=" * 60)
    print("Upload complete.")
    print(f"  Total inserted:        {total_inserted}")
    print(f"  Total skipped (dupes): {total_skipped}")
    print(f"  Total errors:          {total_errors}")
    print("=" * 60)
    return {
        "files": len(files),
        "inserted": total_inserted,
        "skipped": total_skipped,
        "errors": total_errors,
    }


if __name__ == "__main__":
    run_uploader()
