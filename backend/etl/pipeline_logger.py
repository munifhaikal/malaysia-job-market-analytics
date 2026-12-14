"""
Shared Operational Pipeline Logger (public.pipeline_logs)

Writes structured execution audit rows into PostgreSQL `public.pipeline_logs`
from Bronze uploaders, Silver transformers, Soft-Delete deduplication,
Gold extraction loaders, and the Dashboard AI Extraction Lab.
"""

from typing import Optional


def compute_run_status(succeeded: int, failed: int) -> str:
    """Return 'success', 'partial', or 'failed' based on processed vs failed counts."""
    if failed <= 0:
        return "success"
    if succeeded > 0:
        return "partial"
    return "failed"


def log_pipeline_run(
    conn,
    *,
    stage: str,
    data_source: str = "jsearch",
    search_query: Optional[str] = None,
    raw_inserted: int = 0,
    staging_inserted: int = 0,
    staging_skipped: int = 0,
    analytics_inserted: int = 0,
    records_failed: int = 0,
    status: str = "success",
    error_message: Optional[str] = None,
) -> Optional[int]:
    """
    Insert one run audit row into `public.pipeline_logs` and commit safely.
    Never raises on logging failure so parent ETL scripts finish cleanly.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.pipeline_logs (
                    stage, search_query, data_source,
                    raw_inserted, staging_inserted, staging_skipped,
                    analytics_inserted, records_failed,
                    status, error_message
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    stage[:30] if stage else None,
                    search_query[:100] if search_query else None,
                    data_source[:20] if data_source else None,
                    int(raw_inserted),
                    int(staging_inserted),
                    int(staging_skipped),
                    int(analytics_inserted),
                    int(records_failed),
                    status[:20] if status else "success",
                    error_message[:1000] if error_message else None,
                ),
            )
            log_id = cur.fetchone()[0]
        conn.commit()
        return log_id
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        print(f"  Warning: could not log run to public.pipeline_logs ({exc})")
        return None
