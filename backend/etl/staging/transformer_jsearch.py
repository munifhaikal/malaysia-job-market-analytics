import hashlib
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run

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


# ── Field extractor ───────────────────────────────────────────────────────────


def extract_fields(raw: dict) -> dict:
    """
    Pull standardised fields from a JSearch raw record.
    JSearch field names map almost directly to staging columns.
    """
    return {
        "source_job_id": raw.get("job_id"),
        "job_title": raw.get("job_title"),
        "employer_name": raw.get("employer_name"),
        "job_location": raw.get("job_location"),
        "job_city": raw.get("job_city"),
        "job_state": raw.get("job_state"),
        "job_country": raw.get("job_country"),
        "job_employment_type": raw.get("job_employment_type"),
        "job_is_remote": raw.get("job_is_remote"),
        "job_description": raw.get("job_description"),
        "job_min_salary": raw.get("job_min_salary"),
        "job_max_salary": raw.get("job_max_salary"),
        "job_salary_period": raw.get("job_salary_period"),
        "date_posted": parse_jsearch_date(raw.get("job_posted_at_datetime_utc")),
        "job_apply_link": raw.get("job_apply_link"),
        "job_publisher": raw.get("job_publisher"),
    }


# ── Helper parsers ────────────────────────────────────────────────────────────


def parse_jsearch_date(value: str):
    """
    Parse JSearch ISO 8601 datetime string and return a date object.
    Example: "2026-09-14T00:00:00.000Z" -> date(2026, 9, 14)
    Returns None if missing or unparseable.
    """
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.date()
    except Exception:
        return None


def generate_description_hash(job_description: str, job_title: str = None, employer_name: str = None) -> str:
    """
    Generate MD5 hash of the normalised job description text.
    Normalises case and collapses internal whitespace before hashing:
    re.sub(r"\\s+", " ", text.lower()).strip()
    This ensures identical postings with slight whitespace or formatting differences
    share the exact same hash for deduplication.
    If job_description is absent or blank, falls back to normalised title + employer.
    Returns None if neither description nor title/employer are present.
    """
    if job_description and job_description.strip():
        normalised = re.sub(r"\s+", " ", job_description.lower()).strip()
        return hashlib.md5(normalised.encode("utf-8")).hexdigest()

    fallback_parts = [
        (job_title or "").lower().strip(),
        (employer_name or "").lower().strip()
    ]
    combined = " ".join(p for p in fallback_parts if p)
    if combined:
        normalised = re.sub(r"\s+", " ", combined).strip()
        return hashlib.md5(normalised.encode("utf-8")).hexdigest()
    return None


# ── State normalisation ───────────────────────────────────────────────────────

# Canonical names for the 13 states and 3 federal territories of Malaysia.
# Keys are lowercase variants seen in API data; values are the canonical name.
# The same canonical list is used by the OpenAI loader at the analytics layer.
STATE_ALIASES = {
    "johor": "Johor",
    "johore": "Johor",
    "kedah": "Kedah",
    "kelantan": "Kelantan",
    "melaka": "Melaka",
    "malacca": "Melaka",
    "negeri sembilan": "Negeri Sembilan",
    "negri sembilan": "Negeri Sembilan",
    "pahang": "Pahang",
    "penang": "Penang",
    "pulau pinang": "Penang",
    "pinang": "Penang",
    "perak": "Perak",
    "perlis": "Perlis",
    "sabah": "Sabah",
    "sarawak": "Sarawak",
    "selangor": "Selangor",
    "terengganu": "Terengganu",
    "trengganu": "Terengganu",
    "kuala lumpur": "Kuala Lumpur",
    "federal territory of kuala lumpur": "Kuala Lumpur",
    "wilayah persekutuan kuala lumpur": "Kuala Lumpur",
    "wp kuala lumpur": "Kuala Lumpur",
    "putrajaya": "Putrajaya",
    "federal territory of putrajaya": "Putrajaya",
    "wilayah persekutuan putrajaya": "Putrajaya",
    "labuan": "Labuan",
    "federal territory of labuan": "Labuan",
    "labuan federal territory": "Labuan",
    "wilayah persekutuan labuan": "Labuan",
}


def normalise_state(value: str):
    """
    Map a raw state string to its canonical Malaysian state name.
    Example: "Federal Territory of Kuala Lumpur" -> "Kuala Lumpur"
    Unknown values are kept as-is (stripped) so no information is lost.
    Returns None if empty.
    """
    if not value or not value.strip():
        return None
    return STATE_ALIASES.get(value.strip().lower(), value.strip())


# Mapping common Malaysian cities/towns to their canonical state
MALAYSIAN_CITY_TO_STATE = {
    "kuala lumpur": "Kuala Lumpur",
    "kl": "Kuala Lumpur",
    "putrajaya": "Putrajaya",
    "labuan": "Labuan",
    "cyberjaya": "Selangor",
    "petaling jaya": "Selangor",
    "pj": "Selangor",
    "shah alam": "Selangor",
    "subang jaya": "Selangor",
    "subang": "Selangor",
    "puchong": "Selangor",
    "klang": "Selangor",
    "bangi": "Selangor",
    "kajang": "Selangor",
    "seri kembangan": "Selangor",
    "damansara": "Selangor",
    "ampang": "Selangor",
    "rawang": "Selangor",
    "sepang": "Selangor",
    "george town": "Penang",
    "georgetown": "Penang",
    "bayan lepas": "Penang",
    "butterworth": "Penang",
    "bukit mertajam": "Penang",
    "seberang perai": "Penang",
    "johor bahru": "Johor",
    "jb": "Johor",
    "iskandar puteri": "Johor",
    "skudai": "Johor",
    "batu pahat": "Johor",
    "muar": "Johor",
    "kulai": "Johor",
    "pasir gudang": "Johor",
    "ipoh": "Perak",
    "taiping": "Perak",
    "teluk intan": "Perak",
    "kuching": "Sarawak",
    "miri": "Sarawak",
    "sibu": "Sarawak",
    "bintulu": "Sarawak",
    "kota kinabalu": "Sabah",
    "sandakan": "Sabah",
    "tawau": "Sabah",
    "kuantan": "Pahang",
    "bentong": "Pahang",
    "temerloh": "Pahang",
    "seremban": "Negeri Sembilan",
    "nilai": "Negeri Sembilan",
    "port dickson": "Negeri Sembilan",
    "alor setar": "Kedah",
    "kulim": "Kedah",
    "sungai petani": "Kedah",
    "langkawi": "Kedah",
    "kota bharu": "Kelantan",
    "kuala terengganu": "Terengganu",
    "kemaman": "Terengganu",
    "kangar": "Perlis",
    "melaka": "Melaka",
    "malacca": "Melaka",
    "ayer keroh": "Melaka",
}


def extract_state_from_location(location: str):
    """
    Attempt to derive a canonical Malaysian state from a free-text location or city string.
    """
    if not location or not location.strip():
        return None
    loc_clean = re.sub(r"[^\w\s]", " ", location.lower())

    # Check state aliases first (word boundary matching)
    for alias, canonical_state in STATE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", loc_clean):
            return canonical_state

    # Check known Malaysian cities/towns
    for city, canonical_state in MALAYSIAN_CITY_TO_STATE.items():
        if re.search(rf"\b{re.escape(city)}\b", loc_clean):
            return canonical_state

    return None


# ── Cleaning ──────────────────────────────────────────────────────────────────


def clean_fields(fields: dict) -> dict:
    """
    Apply standardisation rules to extracted fields.
    - Strips whitespace from all string fields
    - Truncates strings to match VARCHAR column limits in schema.sql
    - Normalises employment type to consistent labels
    - Normalises country code to uppercase
    """

    # Strip whitespace
    for key, val in fields.items():
        if isinstance(val, str):
            fields[key] = val.strip() or None

    # Truncate to VARCHAR limits (job_description is TEXT, no limit)
    varchar_limits = {
        "job_title": 255,
        "employer_name": 255,
        "job_location": 255,
        "job_city": 255,
        "job_state": 100,
        "job_country": 10,
        "job_employment_type": 50,
        "job_salary_period": 20,
        "job_publisher": 255,
        "search_query": 100,
        "data_source": 20,
    }
    for col, max_len in varchar_limits.items():
        if fields.get(col) and isinstance(fields[col], str):
            fields[col] = fields[col][:max_len]

    # Normalise employment type
    if fields.get("job_employment_type"):
        raw_type = fields["job_employment_type"].upper()
        if "FULL" in raw_type:
            fields["job_employment_type"] = "Full-time"
        elif "PART" in raw_type:
            fields["job_employment_type"] = "Part-time"
        elif "CONTRACT" in raw_type:
            fields["job_employment_type"] = "Contract"
        elif "INTERN" in raw_type:
            fields["job_employment_type"] = "Internship"
        elif "FREELANCE" in raw_type or "TEMPORARY" in raw_type:
            fields["job_employment_type"] = "Freelance"

    # Normalise country code
    if fields.get("job_country"):
        fields["job_country"] = fields["job_country"].upper()

    # Normalise state name to canonical form, or extract from location/city if missing
    state_val = normalise_state(fields.get("job_state"))
    if not state_val or state_val not in set(STATE_ALIASES.values()):
        inferred = extract_state_from_location(fields.get("job_location")) or extract_state_from_location(fields.get("job_city"))
        if inferred:
            state_val = inferred
    fields["job_state"] = state_val

    return fields


# ── Insert ────────────────────────────────────────────────────────────────────


def insert_staging_job(conn, fields: dict, raw_id: int, search_query: str):
    """
    Insert one cleaned job into staging.jobs.
    Sets is_duplicate explicitly to FALSE; deduplicator.py handles duplicates afterwards.
    """
    description_hash = generate_description_hash(
        fields.get("job_description"),
        fields.get("job_title"),
        fields.get("employer_name")
    )

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO staging.jobs (
                raw_id, source_job_id,
                job_title, employer_name, job_location,
                job_city, job_state, job_country, job_employment_type,
                job_is_remote, job_description, description_hash,
                job_min_salary, job_max_salary, job_salary_period,
                date_posted, job_apply_link,
                job_publisher, search_query, data_source,
                is_duplicate
            ) VALUES (
                %(raw_id)s, %(source_job_id)s,
                %(job_title)s, %(employer_name)s, %(job_location)s,
                %(job_city)s, %(job_state)s, %(job_country)s, %(job_employment_type)s,
                %(job_is_remote)s, %(job_description)s, %(description_hash)s,
                %(job_min_salary)s, %(job_max_salary)s, %(job_salary_period)s,
                %(date_posted)s, %(job_apply_link)s,
                %(job_publisher)s, %(search_query)s, %(data_source)s,
                FALSE
            )
        """,
            {
                **fields,
                "raw_id": raw_id,
                "description_hash": description_hash,
                "search_query": search_query,
                "data_source": "jsearch",
            },
        )
    conn.commit()


def mark_raw_processed(conn, raw_id: int):
    """Mark a raw.jobs row as processed so it is not picked up again."""
    with conn.cursor() as cur:
        cur.execute("UPDATE raw.jobs SET processed_at = NOW() WHERE id = %s", (raw_id,))
    conn.commit()


# ── Main ──────────────────────────────────────────────────────────────────────


def run_jsearch_transformer(conn=None):
    """
    Incrementally transform unprocessed JSearch records from raw.jobs into staging.jobs.
    Only processes rows where processed_at IS NULL.
    Marks each row as processed after successful insertion.

    Parameters:
        conn: optional existing connection. If None, creates and closes its own.

    Returns:
        (inserted, skipped, errors) as integers.
    """
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    # Only fetch unprocessed JSearch raw records
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, raw_json, search_query
            FROM raw.jobs
            WHERE data_source = 'jsearch'
              AND processed_at IS NULL
            ORDER BY id
        """)
        rows = cur.fetchall()

    print(f"  [JSearch] Found {len(rows)} unprocessed raw records.")

    inserted = 0
    skipped = 0
    errors = 0

    for row in rows:
        raw_id, raw_json, search_query = row

        try:
            fields = extract_fields(raw_json)

            if not fields.get("source_job_id"):
                skipped += 1
                mark_raw_processed(conn, raw_id)
                continue

            fields = clean_fields(fields)
            insert_staging_job(conn, fields, raw_id, search_query)
            mark_raw_processed(conn, raw_id)
            inserted += 1

        except Exception as e:
            print(f"  [JSearch] Error on raw id {raw_id}: {e}")
            errors += 1
            conn.rollback()

    log_pipeline_run(
        conn,
        stage="staging_transform",
        data_source="jsearch",
        search_query=f"{len(rows)} pending raw rows",
        staging_inserted=inserted,
        staging_skipped=skipped,
        records_failed=errors,
        status=compute_run_status(inserted + skipped, errors),
    )

    if close_conn:
        conn.close()

    print(f"  [JSearch] Inserted: {inserted} | Skipped: {skipped} | Errors: {errors}")
    return inserted, skipped, errors


# ── Run standalone ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 60)
    print("JSearch Transformer  (raw -> staging)")
    print("=" * 60)
    run_jsearch_transformer()
    print("=" * 60)
    print("Done.")
    print("=" * 60)
