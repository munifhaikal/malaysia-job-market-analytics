import os
import sys
import json
import time
from pathlib import Path
from typing import Callable, Optional
import psycopg2
import requests
from datetime import datetime
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run

load_dotenv(PROJECT_ROOT / ".env", override=True)

RAW_DATA_FOLDER = PROJECT_ROOT / "data" / "raw" / "jsearch"

# ── API config ───────────────────────────────────────────────
JSEARCH_API_KEY = os.getenv("JSEARCH_API_KEY")
API_URL = "https://api.openwebninja.com/jsearch/search-v2"

# ── Search queries ───────────────────────────────────────────
SEARCH_QUERIES = [
    "data analyst Malaysia",
    "data scientist Malaysia",
    "data engineer Malaysia",
    "machine learning engineer Malaysia",
    "business intelligence Malaysia",
    "AI engineer Malaysia"
]

PAGES_PER_QUERY = 15
DELAY_BETWEEN_CALLS = 7
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_BACKOFF_SECS = (5, 15, 30)


def save_json_backup(data: list, query: str):
    """Save raw JSON response to data/raw/jsearch/ as backup."""
    RAW_DATA_FOLDER.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_query = query.replace(" ", "_")
    filename = RAW_DATA_FOLDER / f"{safe_query}_{timestamp}.json"

    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(f"  Saved: {filename}")
    return str(filename)


def fetch_page(params):
    """Fetch one page from JSearch API with bounded backoff retry on transient errors."""
    api_key = os.getenv("JSEARCH_API_KEY") or JSEARCH_API_KEY
    if not api_key:
        raise RuntimeError("JSEARCH_API_KEY is missing from .env")
    headers = {"X-API-Key": api_key}
    last_response = None
    total_attempts = len(RETRY_BACKOFF_SECS) + 1

    for attempt in range(total_attempts):
        try:
            response = requests.get(
                API_URL,
                headers=headers,
                params=params,
                timeout=60,
            )
        except requests.exceptions.Timeout:
            response = None
        except Exception as e:
            print(f"  Unexpected error: {e}")
            return last_response

        if response is not None and response.status_code not in RETRY_STATUS:
            return response

        last_response = response
        if attempt < len(RETRY_BACKOFF_SECS):
            wait = RETRY_BACKOFF_SECS[attempt]
            code = response.status_code if response is not None else "timeout"
            print(
                f"  Transient error ({code}), retrying in {wait}s "
                f"(attempt {attempt + 1}/{total_attempts})..."
            )
            time.sleep(wait)

    return last_response


def collect_query(
    query: str,
    pages_per_query: int = PAGES_PER_QUERY,
    delay_between_calls: float = DELAY_BETWEEN_CALLS,
    country: str = "my",
    date_posted: Optional[str] = None,
    employment_types: Optional[list[str]] = None,
    work_from_home: bool = False,
    max_calls_remaining: Optional[int] = None,
    on_progress: Optional[Callable[[int, int, str], None]] = None,
) -> dict:
    """
    Collect up to `pages_per_query` pages for one search query from JSearch v2.
    Returns structured summary dict with `jobs_collected`, `api_calls`, `backup_file`, and `status`.
    """
    print(f"\nCollecting: {query}")
    all_jobs = []
    cursor = None
    page = 1
    api_calls = 0
    error_msg = None
    stopped_early = False

    while page <= pages_per_query:
        if max_calls_remaining is not None and api_calls >= max_calls_remaining:
            stopped_early = True
            break

        print(f"  Page {page}...")
        if on_progress:
            on_progress(page, pages_per_query, query)

        params = {
            "query": query,
            "num_pages": 1,
            "country": (country or "my").strip().lower(),
        }
        if date_posted and str(date_posted).strip().lower() != "all":
            params["date_posted"] = str(date_posted).strip().lower()
        if employment_types:
            cleaned_emp = [str(e).strip().upper() for e in employment_types if str(e).strip()]
            if cleaned_emp:
                params["employment_types"] = ",".join(cleaned_emp)
        if work_from_home:
            params["work_from_home"] = "true"
        if cursor:
            params["cursor"] = cursor

        api_calls += 1
        response = fetch_page(params)

        if response is None:
            error_msg = f"Failed request on page {page}"
            print(f"  Skipping page {page} due to failed request.")
            break

        if response.status_code != 200:
            error_msg = f"API {response.status_code}: {response.text[:200]}"
            print(f"  API error: {response.status_code} {response.text}")
            break

        data = response.json()
        jobs = data.get("data", {}).get("jobs", [])
        next_cursor = data.get("data", {}).get("cursor")

        if not jobs:
            print(f"  No jobs returned on page {page}, stopping.")
            break

        print(f"  Got {len(jobs)} jobs")
        all_jobs.extend(jobs)
        cursor = next_cursor

        if not cursor:
            print("  No more pages available.")
            break

        page += 1
        time.sleep(delay_between_calls)

    backup_file = save_json_backup(all_jobs, query) if all_jobs else None
    print(f"  Total jobs saved for this query: {len(all_jobs)}")
    status = "error" if (error_msg and not all_jobs) else ("capped" if stopped_early else "success")
    return {
        "query": query,
        "pages_fetched": len(all_jobs) and page or api_calls,
        "api_calls": api_calls,
        "jobs_collected": len(all_jobs),
        "backup_file": backup_file,
        "status": status,
        "error": error_msg,
    }


def run_collector():
    print("=" * 60)
    print("JSearch Collector Starting")
    print("=" * 60)

    total = 0
    errors = 0
    for query in SEARCH_QUERIES:
        res = collect_query(query)
        total += res["jobs_collected"]
        if res["status"] == "error":
            errors += 1
        time.sleep(DELAY_BETWEEN_CALLS)

    try:
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST"),
            port=os.getenv("DB_PORT"),
            dbname=os.getenv("DB_NAME"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
        )
        log_pipeline_run(
            conn,
            stage="raw_collect",
            data_source="jsearch",
            search_query=f"{len(SEARCH_QUERIES)} queries (saved {total} json records)",
            raw_inserted=0,
            records_failed=errors,
            status=compute_run_status(len(SEARCH_QUERIES) - errors, errors),
        )
        conn.close()
    except Exception as log_exc:
        print(f"  Warning: could not log raw_collect ({log_exc})")

    print("\n" + "=" * 60)
    print(f"Collection complete. Total jobs saved to JSON: {total}")
    print("Files saved to: data/raw/jsearch/")
    print("Run uploader_jsearch.py to load into database.")
    print("=" * 60)


if __name__ == "__main__":
    run_collector()