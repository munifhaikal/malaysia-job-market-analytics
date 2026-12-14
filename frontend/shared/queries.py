"""Named queries. Pages call these instead of writing SQL inline.

Two groups:
* Market queries read only ``analytics.*`` (safe for the read-only
  ``analytics_reader`` role used by the Market Explorer).
* Ops queries read ``raw``, ``staging``, ``public`` and ``eval`` and are
  only used by the Ops Console (admin role).

Results are cached for 60 s by ``db.query_df``; filtering is done in pandas
on these cached frames.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from frontend.shared.db import query_df

# ===========================================================================
# Market queries (analytics schema only)
# ===========================================================================
_MARKET_COLS = """
    job_id, job_title, employer_name, job_city, job_state, job_country,
    job_function, seniority_level, work_arrangement, job_employment_type,
    monthly_salary_myr, is_salary_estimated, degree_flexibility, date_posted,
    job_apply_link, enriched_at, min_years, max_years, fresh_grad_accepted, in_scope
"""


def market_jobs() -> pd.DataFrame:
    """Every canonical Gold job (one row per job) with an ``in_scope`` flag."""
    return query_df(f"SELECT {_MARKET_COLS} FROM analytics.v_market_jobs ORDER BY job_id;")


def market_skills() -> pd.DataFrame:
    return query_df("""
        SELECT s.job_id, s.skill_name, s.skill_category, s.requirement_type, s.proficiency_level
        FROM analytics.extracted_skills s
        JOIN analytics.v_market_jobs m ON m.job_id = s.job_id;
    """)


def market_education() -> pd.DataFrame:
    return query_df("""
        SELECT e.job_id, e.degree_level, e.degree_field, e.requirement_type
        FROM analytics.job_education_requirements e
        JOIN analytics.v_market_jobs m ON m.job_id = e.job_id;
    """)


def market_certifications() -> pd.DataFrame:
    return query_df("""
        SELECT c.job_id, c.certification_name, c.requirement_type
        FROM analytics.job_certifications c
        JOIN analytics.v_market_jobs m ON m.job_id = c.job_id;
    """)


def data_freshness() -> dict[str, Any]:
    df = query_df("""
        SELECT max(enriched_at) AS as_of, min(date_posted) AS first_posted,
               max(date_posted) AS last_posted, count(*) AS jobs
        FROM analytics.v_market_jobs;
    """)
    return df.iloc[0].to_dict() if not df.empty else {}


def job_detail(job_id: int) -> dict[str, Any] | None:
    df = query_df(
        """
        SELECT job_id, job_title, employer_name, job_city, job_state, job_function,
               seniority_level, work_arrangement, job_employment_type, monthly_salary_myr,
               is_salary_estimated, degree_flexibility, date_posted, job_apply_link,
               job_publisher, job_description, min_years, max_years, fresh_grad_accepted
        FROM analytics.v_market_jobs WHERE job_id = :jid;
        """,
        {"jid": int(job_id)},
    )
    return None if df.empty else df.iloc[0].to_dict()


def job_skills(job_id: int) -> pd.DataFrame:
    return query_df(
        """
        SELECT skill_name, skill_category, requirement_type, proficiency_level
        FROM analytics.extracted_skills WHERE job_id = :jid
        ORDER BY requirement_type DESC, skill_category, skill_name;
        """,
        {"jid": int(job_id)},
    )


def job_education(job_id: int) -> pd.DataFrame:
    return query_df(
        """
        SELECT degree_level, degree_field, requirement_type
        FROM analytics.job_education_requirements WHERE job_id = :jid
        ORDER BY degree_level, degree_field;
        """,
        {"jid": int(job_id)},
    )


def job_certifications(job_id: int) -> pd.DataFrame:
    return query_df(
        """
        SELECT certification_name, requirement_type
        FROM analytics.job_certifications WHERE job_id = :jid
        ORDER BY certification_name;
        """,
        {"jid": int(job_id)},
    )


# ===========================================================================
# Ops queries (admin role only)
# ===========================================================================
_COUNT_KEYS = [
    "raw_total", "raw_pending", "raw_7d",
    "silver_total", "silver_active", "silver_duplicates", "silver_7d",
    "gold_jobs", "gold_7d", "gold_scanned_active", "unscanned",
    "model_scans", "scanned_any_mode",
    "last_ingest", "newest_posting", "last_enriched",
]


def pipeline_counts() -> dict[str, Any]:
    """Single source of truth for per-stage record counts and coverage."""
    df = query_df("""
        SELECT
            (SELECT count(*) FROM raw.jobs) AS raw_total,
            (SELECT count(*) FROM raw.jobs WHERE processed_at IS NULL) AS raw_pending,
            (SELECT count(*) FROM raw.jobs WHERE ingested_at >= now() - interval '7 days') AS raw_7d,
            (SELECT count(*) FROM staging.jobs) AS silver_total,
            (SELECT count(*) FROM staging.jobs WHERE NOT is_duplicate) AS silver_active,
            (SELECT count(*) FROM staging.jobs WHERE is_duplicate) AS silver_duplicates,
            (SELECT count(*) FROM staging.jobs WHERE NOT is_duplicate
                AND first_seen_at >= now() - interval '7 days') AS silver_7d,
            (SELECT count(*) FROM analytics.jobs) AS gold_jobs,
            (SELECT count(*) FROM analytics.jobs WHERE enriched_at >= now() - interval '7 days') AS gold_7d,
            (SELECT count(*) FROM staging.jobs s WHERE NOT s.is_duplicate
                AND EXISTS (SELECT 1 FROM analytics.jobs a WHERE a.staging_id = s.id)) AS gold_scanned_active,
            (SELECT count(*) FROM staging.jobs s WHERE NOT s.is_duplicate
                AND NOT EXISTS (SELECT 1 FROM analytics.jobs a WHERE a.staging_id = s.id)) AS unscanned,
            (SELECT count(*) FROM analytics.model_scans) AS model_scans,
            (SELECT count(DISTINCT staging_id) FROM analytics.model_scans WHERE status = 'success') AS scanned_any_mode,
            (SELECT max(ingested_at) FROM raw.jobs) AS last_ingest,
            (SELECT max(date_posted) FROM staging.jobs) AS newest_posting,
            (SELECT max(enriched_at) FROM analytics.jobs) AS last_enriched;
    """)
    if df.empty:
        return {k: 0 for k in _COUNT_KEYS}
    row = df.iloc[0].to_dict()
    out: dict[str, Any] = {}
    for k in _COUNT_KEYS:
        v = row.get(k)
        out[k] = v if k in {"last_ingest", "newest_posting", "last_enriched"} else int(v or 0)
    return out


def coverage_pct(counts: dict[str, Any]) -> float:
    active = counts.get("silver_active", 0)
    return 0.0 if active <= 0 else 100.0 * counts.get("gold_scanned_active", 0) / active


STAGES = [
    ("raw_collect", "Collect (JSearch API)"),
    ("raw_upload", "Load raw JSON"),
    ("staging_transform", "Standardise"),
    ("staging_dedup", "Deduplicate"),
    ("analytics_load", "LLM extraction"),
]


def stage_status() -> pd.DataFrame:
    """Latest run per pipeline stage with age in seconds."""
    return query_df("""
        SELECT DISTINCT ON (stage)
            stage, status, run_at, error_message,
            EXTRACT(EPOCH FROM (now() - run_at))::bigint AS age_secs
        FROM public.pipeline_logs
        ORDER BY stage, id DESC;
    """)


def pipeline_logs(limit: int = 500) -> pd.DataFrame:
    return query_df(
        """
        SELECT id, run_at, stage, status, data_source, search_query,
               raw_inserted, staging_inserted, staging_skipped,
               analytics_inserted, records_failed, error_message
        FROM public.pipeline_logs ORDER BY id DESC LIMIT :lim;
        """,
        {"lim": int(limit)},
    )


def failed_runs(days: int = 7) -> pd.DataFrame:
    return query_df(
        """
        SELECT id, run_at, stage, status, error_message
        FROM public.pipeline_logs
        WHERE status IN ('failed', 'partial') AND run_at >= now() - make_interval(days => :d)
        ORDER BY id DESC;
        """,
        {"d": int(days)},
    )


def raw_jobs() -> pd.DataFrame:
    return query_df("""
        SELECT id, source_job_id, data_source, search_query, ingested_at, processed_at
        FROM raw.jobs ORDER BY id;
    """)


def raw_payload(raw_id: int) -> Any:
    df = query_df("SELECT raw_json FROM raw.jobs WHERE id = :rid", {"rid": int(raw_id)})
    return None if df.empty else df.iloc[0]["raw_json"]


def staging_jobs() -> pd.DataFrame:
    return query_df("""
        SELECT id, raw_id, job_title, employer_name, job_location, job_city,
               job_state, job_country, job_employment_type, job_is_remote,
               job_min_salary, job_max_salary, job_salary_period, date_posted,
               search_query, is_duplicate, duplicate_of, first_seen_at, last_seen_at
        FROM staging.jobs ORDER BY id;
    """)


def gold_jobs() -> pd.DataFrame:
    return query_df("""
        SELECT id, staging_id, job_title, employer_name, job_function, seniority_level,
               work_arrangement, job_city, job_state, job_country, job_employment_type,
               monthly_salary_myr, is_salary_estimated, degree_flexibility, date_posted,
               search_query, enriched_at
        FROM analytics.jobs ORDER BY id;
    """)


def gold_table(name: str) -> pd.DataFrame:
    """Gold enrichment tables for QA, joined to the job title and function."""
    tables = {
        "skills": ("analytics.extracted_skills",
                   "t.skill_name, t.skill_category, t.requirement_type, t.proficiency_level"),
        "education": ("analytics.job_education_requirements",
                      "t.degree_level, t.degree_field, t.requirement_type"),
        "experience": ("analytics.job_experience_requirements",
                       "t.min_years, t.max_years, t.fresh_grad_accepted"),
        "certifications": ("analytics.job_certifications",
                           "t.certification_name, t.requirement_type"),
    }
    table, cols = tables[name]
    return query_df(f"""
        SELECT t.job_id, j.job_title, j.job_function, {cols}, t.extracted_at
        FROM {table} t JOIN analytics.jobs j ON j.id = t.job_id
        ORDER BY t.job_id;
    """)


def data_quality_columns() -> pd.DataFrame:
    """Null share of key columns per layer."""
    return query_df("""
        SELECT 'Silver' AS layer, 'job_state' AS column_name,
               100.0 * avg((job_state IS NULL OR job_state = '')::int) AS null_pct
          FROM staging.jobs WHERE NOT is_duplicate
        UNION ALL SELECT 'Silver', 'job_city', 100.0 * avg((job_city IS NULL OR job_city = '')::int)
          FROM staging.jobs WHERE NOT is_duplicate
        UNION ALL SELECT 'Silver', 'date_posted', 100.0 * avg((date_posted IS NULL)::int)
          FROM staging.jobs WHERE NOT is_duplicate
        UNION ALL SELECT 'Silver', 'job_description', 100.0 * avg((coalesce(length(job_description), 0) < 200)::int)
          FROM staging.jobs WHERE NOT is_duplicate
        UNION ALL SELECT 'Silver', 'salary (min or max)', 100.0 * avg((job_min_salary IS NULL AND job_max_salary IS NULL)::int)
          FROM staging.jobs WHERE NOT is_duplicate
        UNION ALL SELECT 'Gold', 'job_function', 100.0 * avg((job_function IS NULL)::int) FROM analytics.jobs
        UNION ALL SELECT 'Gold', 'seniority_level', 100.0 * avg((seniority_level IS NULL)::int) FROM analytics.jobs
        UNION ALL SELECT 'Gold', 'job_state', 100.0 * avg((job_state IS NULL OR job_state = '')::int) FROM analytics.jobs
        UNION ALL SELECT 'Gold', 'monthly_salary_myr', 100.0 * avg((monthly_salary_myr IS NULL)::int) FROM analytics.jobs
        UNION ALL SELECT 'Gold', 'degree_flexibility', 100.0 * avg((degree_flexibility IS NULL)::int) FROM analytics.jobs
        UNION ALL SELECT 'Gold', 'experience row', 100.0 * avg((x.id IS NULL)::int)
          FROM analytics.jobs j LEFT JOIN analytics.job_experience_requirements x ON x.job_id = j.id;
    """)


def data_quality_summary() -> dict[str, Any]:
    df = query_df("""
        SELECT
            (SELECT count(*) FROM analytics.jobs) AS gold_jobs,
            (SELECT count(*) FROM analytics.jobs WHERE coalesce(job_function, 'Other') = 'Other') AS gold_other,
            (SELECT count(*) FROM analytics.jobs WHERE job_country IS NOT NULL AND job_country <> 'MY') AS gold_non_my,
            (SELECT count(*) FROM analytics.jobs WHERE job_state IS NULL OR job_state = '') AS gold_unknown_state,
            (SELECT count(*) FROM analytics.jobs WHERE date_posted IS NULL) AS gold_no_date,
            (SELECT count(*) FROM analytics.jobs j WHERE NOT EXISTS
                (SELECT 1 FROM analytics.extracted_skills s WHERE s.job_id = j.id)) AS gold_no_skills;
    """)
    return {} if df.empty else {k: int(v or 0) for k, v in df.iloc[0].to_dict().items()}


def duplicate_rate_by_run() -> pd.DataFrame:
    """Duplicate share per collection day (first_seen date)."""
    return query_df("""
        SELECT date_trunc('day', first_seen_at)::date AS collected_on,
               count(*) AS rows,
               count(*) FILTER (WHERE is_duplicate) AS duplicates,
               round(100.0 * count(*) FILTER (WHERE is_duplicate) / count(*), 1) AS duplicate_pct
        FROM staging.jobs GROUP BY 1 ORDER BY 1;
    """)


def model_scans() -> pd.DataFrame:
    return query_df("""
        SELECT m.scan_id, m.staging_id, m.job_id, s.job_title, m.model_name,
               m.reasoning_effort, m.prompt_version, m.run_mode, m.description_chars,
               m.input_tokens, m.cached_tokens, m.output_tokens, m.reasoning_tokens,
               m.total_tokens, m.latency_ms, m.skills_count, m.education_count,
               m.certifications_count, m.status, m.error_message, m.scanned_at
        FROM analytics.model_scans m JOIN staging.jobs s ON m.staging_id = s.id
        ORDER BY m.scan_id DESC;
    """)


_FALLBACK_PRICING = pd.DataFrame([
    {"model_name": "gpt-4.1-mini", "input_usd_per_1m": 0.40, "cached_input_usd_per_1m": 0.10,
     "output_usd_per_1m": 1.60, "usd_to_myr": 4.45},
])


def model_pricing() -> pd.DataFrame:
    try:
        return query_df("""
            SELECT model_name, input_usd_per_1m, cached_input_usd_per_1m,
                   output_usd_per_1m, usd_to_myr, updated_at
            FROM eval.model_pricing ORDER BY model_name;
        """)
    except Exception:  # noqa: BLE001 - table may not exist on a fresh DB
        return _FALLBACK_PRICING.copy()


def record_search(term: str, limit: int = 50) -> pd.DataFrame:
    """Find jobs across layers by id, source id, title or employer (Record Inspector)."""
    like = f"%{term}%"
    id_val = int(term) if term.isdigit() else -1
    return query_df(
        """
        SELECT s.id AS staging_id, s.raw_id, a.id AS gold_id, s.job_title, s.employer_name,
               s.job_state, s.is_duplicate, s.first_seen_at,
               (SELECT count(*) FROM analytics.model_scans m WHERE m.staging_id = s.id) AS scans
        FROM staging.jobs s
        LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        WHERE s.id = :idv OR s.raw_id = :idv OR a.id = :idv
           OR s.source_job_id = :term
           OR s.job_title ILIKE :like OR s.employer_name ILIKE :like
        ORDER BY s.id DESC
        LIMIT :lim;
        """,
        {"idv": id_val, "term": term, "like": like, "lim": int(limit)},
    )
