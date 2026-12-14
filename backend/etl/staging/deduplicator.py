import os
import sys
from pathlib import Path
import psycopg2
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.pipeline_logger import log_pipeline_run

load_dotenv(PROJECT_ROOT / ".env", override=True)

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "dbname": os.getenv("DB_NAME"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}


def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)


def run_deduplicator():
    """
    Mark duplicate job postings in staging.jobs using soft-delete logic.
    A duplicate is defined as two or more rows with the same description_hash.

    Winner priority:
    1. Rows already referenced in analytics.jobs (preserves foreign keys)
    2. Most recent date_posted DESC NULLS LAST
    3. Lowest id ASC (earliest inserted)

    Winners have:
    - is_duplicate = FALSE
    - duplicate_of = NULL
    - date_posted = newest date seen across duplicates
    - last_seen_at = greatest timestamp seen across duplicates

    Non-winners have:
    - is_duplicate = TRUE
    - duplicate_of = winner_id

    Rows with NULL description_hash remain untouched with is_duplicate = FALSE.
    """
    print("=" * 60)
    print("Deduplicator Starting (staging.jobs - Soft Delete)")
    print("=" * 60)

    conn = get_db_connection()

    # Count before
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM staging.jobs")
        total_rows = cur.fetchone()[0]

    print(f"  Total staging rows: {total_rows}")

    with conn.cursor() as cur:
        # Step 1: Refresh metadata on canonical winner rows
        cur.execute("""
            WITH ranked AS (
                SELECT
                    s.id,
                    s.description_hash,
                    s.date_posted,
                    s.last_seen_at,
                    FIRST_VALUE(s.id) OVER (
                        PARTITION BY s.description_hash
                        ORDER BY
                            (a.id IS NOT NULL) DESC,
                            s.date_posted DESC NULLS LAST,
                            s.id ASC
                    ) AS winner_id,
                    MAX(s.date_posted) OVER (PARTITION BY s.description_hash) AS newest_date,
                    MAX(s.last_seen_at) OVER (PARTITION BY s.description_hash) AS latest_seen
                FROM staging.jobs s
                LEFT JOIN analytics.jobs a ON a.staging_id = s.id
                WHERE s.description_hash IS NOT NULL
            )
            UPDATE staging.jobs s
            SET date_posted  = COALESCE(r.newest_date, s.date_posted),
                last_seen_at = GREATEST(s.last_seen_at, r.latest_seen),
                is_duplicate = FALSE,
                duplicate_of = NULL
            FROM ranked r
            WHERE s.id = r.id AND r.id = r.winner_id;
        """)
        winners_updated = cur.rowcount

        # Step 2: Mark non-winners as soft duplicates pointing to their winner
        cur.execute("""
            WITH ranked AS (
                SELECT
                    s.id,
                    s.description_hash,
                    FIRST_VALUE(s.id) OVER (
                        PARTITION BY s.description_hash
                        ORDER BY
                            (a.id IS NOT NULL) DESC,
                            s.date_posted DESC NULLS LAST,
                            s.id ASC
                    ) AS winner_id
                FROM staging.jobs s
                LEFT JOIN analytics.jobs a ON a.staging_id = s.id
                WHERE s.description_hash IS NOT NULL
            )
            UPDATE staging.jobs s
            SET is_duplicate = TRUE,
                duplicate_of = r.winner_id
            FROM ranked r
            WHERE s.id = r.id AND r.id <> r.winner_id;
        """)
        duplicates_flagged = cur.rowcount

    conn.commit()

    # Verification counts
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM staging.jobs WHERE is_duplicate = FALSE")
        active_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM staging.jobs WHERE is_duplicate = TRUE")
        dup_count = cur.fetchone()[0]

    log_pipeline_run(
        conn,
        stage="staging_dedup",
        data_source="jsearch",
        search_query=f"active={active_count}, duplicates={dup_count}",
        staging_skipped=dup_count,
        status="success",
    )
    conn.close()

    print(f"  Canonical active postings (is_duplicate = FALSE): {active_count}")
    print(f"  Flagged duplicate postings (is_duplicate = TRUE):  {dup_count}")
    print("=" * 60)
    print("Deduplication complete.")
    print("=" * 60)
    return {
        "total": total_rows,
        "active": active_count,
        "duplicates": dup_count,
    }


if __name__ == "__main__":
    run_deduplicator()
