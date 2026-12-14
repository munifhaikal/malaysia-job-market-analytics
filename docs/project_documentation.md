# Malaysia Job Market Analytics
## Project Documentation

> **Author:** Muhammad Munif Haikal Mohd Nizam
> **Programme:** BSc Computer Science (Data Science), Multimedia University Cyberjaya
> **Achievement:** First Class Honours, CGPA 3.71
> **Scholarship:** MARA Young Talent Programme (YTP)
> **GitHub:** [github.com/munifhaikal/malaysia-job-market-analytics](https://github.com/munifhaikal/malaysia-job-market-analytics)
> **Last Updated:** November 2026

> [!NOTE]
> **For AI assistants and developers picking up this repository:** `docs/project_documentation.md` is the single source of truth for the platform architecture, schema, and pending code updates. Read **Section 6 (Key Design Decisions)** before making design choices, and read **Section 11 (Build Status and Code Adjustments Handoff)** before modifying Python scripts or running the pipeline. `backend/db/schema.sql` and `docker-compose.yml` are already updated to the target state; the Python scripts listed in Section 11 are queued for alignment.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Technology Stack](#2-technology-stack)
3. [System Architecture](#3-system-architecture)
4. [Data Sources and Ethics](#4-data-sources-and-ethics)
5. [Database Schema](#5-database-schema)
6. [Key Design Decisions](#6-key-design-decisions)
7. [System Development Methodology](#7-system-development-methodology)
8. [Testing and Validation](#8-testing-and-validation)
9. [Results and Evaluation](#9-results-and-evaluation)
10. [Limitations and Future Work](#10-limitations-and-future-work)
11. [Build Status](#11-build-status)
12. [Installation and Usage](#12-installation-and-usage)
13. [Appendices](#13-appendices)

---

## 1. Project Overview

### Background

The Malaysian technology job market has grown significantly in recent years, driven by national digital transformation initiatives and increasing demand for data professionals. However, there is no centralised, structured source of information for job seekers, hiring managers, researchers, or educators who want to understand the state of the market: what roles are available, what skills are required, what salaries are offered, and how these factors vary by company, city, state, and seniority level.

### Purpose

This project builds an end-to-end data engineering and analytics platform that collects, cleans, enriches, and visualises job market data for data-related roles in Malaysia. It is designed as a portfolio platform demonstrating the full lifecycle of a modern data system, from raw API data to machine learning predictions, conversational analytics, and an interactive dashboard.

### Scope

The platform focuses on six data-related job categories:

| Role | Description |
|---|---|
| Data Analyst | Analyses business data to generate reports and insights |
| Data Scientist | Builds statistical models and interprets complex datasets |
| Data Engineer | Designs and maintains data pipelines and infrastructure |
| Machine Learning Engineer | Develops and deploys ML models in production |
| Business Intelligence Analyst | Creates dashboards and BI tools from structured data |
| AI Engineer | Designs and integrates AI systems and LLM-based applications |

### What the Platform Delivers

- **Salary analysis:** Normalised monthly MYR salaries (`monthly_salary_myr`) across roles, states, cities, and seniority levels.
- **Skills intelligence:** Canonicalised technical and soft skills ranked by frequency and requirement type (`required` vs `preferred`).
- **Market trends:** Job volume, work arrangement (`Remote`, `Hybrid`, `On-site`), and posting lifespan (`first_seen_at` vs `last_seen_at`).
- **Salary prediction:** Regularised statistical regression (moving to XGBoost once sufficient labelled rows accumulate) predicting expected monthly salary from a user's profile.
- **Conversational AI assistant:** Three-mode assistant combining read-only Text-to-SQL market Q&A, career advisory, and job description explanation.
- **REST API:** FastAPI service exposing jobs, aggregated statistics, predictions, and chat endpoints.
- **Interactive dashboard:** Streamlit web application consuming the analytics layer.

---

## 2. Technology Stack

### Core Infrastructure

| Component | Tool | Version | Purpose |
|---|---|---|---|
| Language | Python | 3.14+ | All ETL, ML, API, and dashboard code |
| Environment Manager | `uv` / `venv` | Latest | Fast virtual environment creation and package resolution |
| Database | PostgreSQL | 15 | Primary relational and JSONB store across all Medallion layers |
| Container | Docker Desktop | Latest | Runs PostgreSQL locally in isolation (`jobmarket_db`) |
| Container Orchestration | Docker Compose | Latest | Defines container, localhost-only port `5434:5432`, volume, and healthcheck |
| Version Control | Git + GitHub | Latest | Source code management |

### Python Libraries

| Library | Purpose |
|---|---|
| `requests` | HTTP calls to JSearch API |
| `python-dotenv` | Loads `.env` file so API keys and database credentials are never hardcoded |
| `psycopg2-binary` | PostgreSQL driver used by all ETL and loader scripts |
| `sqlalchemy` | SQL toolkit and connection management for notebooks and analytics queries |
| `pandas` / `numpy` | Tabular manipulation, profiling, and numerical computation |
| `openai` | Official OpenAI Python SDK for Structured Outputs extraction (Phase 3) and chat (Phase 5) |
| `pydantic` | Defines JSON schemas enforced on OpenAI Structured Outputs and validates every response |
| `rapidfuzz` | Fuzzy string matching for post-LLM skill canonicalisation and duplicate checks |
| `sentence-transformers` | Semantic text embeddings for future similarity matching |
| `scikit-learn` | Preprocessing, nested cross-validation, and regularised linear models (Ridge, Lasso, ElasticNet) |
| `xgboost` | Gradient boosting for salary prediction once dataset reaches sufficient sample size |
| `shap` | Model explainability and feature contribution analysis |
| `fastapi` | REST API framework (Phase 6) |
| `uvicorn` | ASGI server to serve FastAPI (Phase 6) |
| `streamlit` | Interactive web dashboard framework (Phase 6) |
| `plotly` / `matplotlib` / `seaborn` | Charts and exploratory data visualisations |
| `nltk` | NLP utilities for text preprocessing |
| `jupyter` | Notebook environment for exploratory data profiling |

> [!NOTE]
> **Dependency cleanup queued:** `requirements.txt` currently includes `tensorflow`, which is unused across all eight phases, adds over 1 GB to `venv/`, and frequently encounters wheel build issues on Python 3.14+. Removing `tensorflow` is tracked in Section 11 (Handoff Checklist Task 7).

### External APIs

| API | Provider | Purpose | Status & Configuration |
|---|---|---|---|
| JSearch | OpenWebNinja via RapidAPI | Active primary job posting source (`engine: Google Jobs`) | Active. Free-tier credits |
| OpenAI | OpenAI (or configured gateway) | Structured LLM extraction (Phase 3) and AI assistant (Phase 5) | Active. Uses `OPENAI_API_KEY`; model configured via `OPENAI_MODEL` / `OPENAI_API_KEY_MODEL` (e.g. `gpt-6-luna` or `gpt-4o-mini`), plus optional `OPENAI_BASE_URL` |
| SerpApi | SerpApi | Secondary job posting source explored in Sep 2026 | Archived. Active ETL scripts removed from git to focus on JSearch first; historical JSON files kept on disk |

---

## 3. System Architecture

### 3.1 Overview: Why Medallion Architecture?

This project uses the **Medallion Architecture**, a data engineering pattern that organises data into three progressively refined layers inside PostgreSQL schemas:

- **Bronze (`raw`):** Raw JSON payloads exactly as returned by external APIs, completely unmodified.
- **Silver (`staging`):** Cleaned, flattened, typed, normalised, and soft-deduplicated job records with consistent columns.
- **Gold (`analytics`):** Enriched records with canonical monthly MYR salaries, derived attributes, canonicalised skills, and LLM-extracted entities ready for ML, dashboards, and conversational AI.

Using three layers instead of writing straight into a single flat table provides **reversibility, auditability, and cost control**. If a parsing rule changes, a schema column is added, or an LLM prompt is refined, you can rebuild Silver and Gold directly from `raw.jobs` or from the permanent JSON files on disk without spending a single JSearch API credit. Likewise, keeping LLM extraction downstream of Silver deduplication prevents paying OpenAI tokens on duplicate job postings.

---

### 3.2 Full System Flow Diagram

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                           EXTERNAL DATA SOURCES                              │
│                                                                              │
│   JSearch API (OpenWebNinja / RapidAPI)                                      │
│   6 Malaysia data queries x up to 15 pages | country = "my" | 7s delay       │
│   Archive + active runs: 264 jobs (Sep 2026) + 440 jobs (Oct 2026) = 704     │
└───────────────────────────────────┬──────────────────────────────────────────┘
                                    │ collector_jsearch.py
                                    │ (Paginate API -> write timestamped JSON)
                                    ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                       FILE SYSTEM: Permanent JSON Archive                    │
│                                                                              │
│   data/raw/jsearch/*.json  (Sep + Oct JSearch files unified here)            │
│   data/raw/serpapi/*.json  (Historical Sep 2026 archive, kept untouched)     │
│   Never deleted. Enables zero-cost full DB rebuild after container loss.     │
└───────────────────────────────────┬──────────────────────────────────────────┘
                                    │ uploader_jsearch.py
                                    │ 1. Read all JSON files from PROJECT_ROOT
                                    │ 2. Extract source_job_id (TEXT)
                                    │ 3. INSERT INTO raw.jobs ON CONFLICT DO NOTHING
                                    ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                          BRONZE LAYER: raw.jobs                              │
│                          PostgreSQL schema: raw                              │
│                                                                              │
│   Stores raw_json (JSONB) unaltered.                                         │
│   UNIQUE (source_job_id, data_source) prevents duplicate raw uploads.        │
│   processed_at IS NULL marks rows pending transformation.                    │
└───────────────────────────────────┬──────────────────────────────────────────┘
                                    │ transformer_jsearch.py
                                    │ 1. Query raw.jobs WHERE processed_at IS NULL
                                    │ 2. Extract API fields + job_state
                                    │ 3. Normalise employment type & state (16 canonical)
                                    │ 4. Normalise description whitespace/case -> MD5 hash
                                    │ 5. INSERT into staging.jobs
                                    │ 6. UPDATE raw.jobs SET processed_at = NOW()
                                    ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                        SILVER LAYER: staging.jobs                            │
│                        PostgreSQL schema: staging                            │
│                                                                              │
│   Standardised, typed columns directly from the API (no LLM guesses).        │
│   Lifecycle timestamps: first_seen_at, last_seen_at.                         │
│   May hold duplicate description_hash rows before deduplication runs.        │
└───────────────────────────────────┬──────────────────────────────────────────┘
                                    │ deduplicator.py (Soft-Delete)
                                    │ 1. Partition rows by description_hash
                                    │ 2. Pick winner: already in analytics.jobs FIRST,
                                    │    then date_posted DESC NULLS LAST, then id ASC
                                    │ 3. Refresh winner last_seen_at & max date_posted
                                    │ 4. Set is_duplicate = TRUE, duplicate_of = winner
                                    │    (NO hard DELETE -> prevents FK deadlocks)
                                    ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                    GOLD LAYER TRANSFORMATION: loader.py                      │
│                                                                              │
│   Query: staging.jobs WHERE is_duplicate = FALSE AND not yet in analytics    │
│   1. Copy staging columns (staging always wins when non-NULL)                │
│   2. ONE OpenAI call (Structured Outputs -> Pydantic JobExtraction)          │
│   3. Fill staging NULLs only: city, state, remote, salary (as a group)       │
│   4. Calculate mid_salary + normalise monthly_salary_min/max/myr (MONTH/YR/HR│
│   5. Derive seniority_level (regex) & work_arrangement (regex + flag)        │
│   6. Post-process skills via alias map + rapidfuzz canonicalisation          │
│   7. Single DB transaction -> analytics.jobs + 4 enrichment tables           │
└───────────────────────────────────┬──────────────────────────────────────────┘
                                    ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                         GOLD LAYER: analytics.*                              │
│                         PostgreSQL schema: analytics                         │
│                                                                              │
│   analytics.jobs (UNIQUE staging_id, monthly_salary_myr, degree_flexibility) │
│   ├── analytics.extracted_skills          (ON DELETE CASCADE, UNIQUE job+skl)│
│   ├── analytics.job_education_requirements(ON DELETE CASCADE)                │
│   ├── analytics.job_experience_requirements(ON DELETE CASCADE, UNIQUE job_id)│
│   └── analytics.job_certifications        (ON DELETE CASCADE)                │
└───────────┬───────────────────────┬──────────────────────────┬───────────────┘
            │                       │                          │
            │ (all columns)         │ (analytics_reader        │ (read API/UI)
            │                       │  SELECT-only role)       │
            ▼                       ▼                          ▼
┌──────────────────────┐ ┌───────────────────────┐ ┌───────────────────────────┐
│ Phase 4: ML Modelling│ │ Phase 5: AI Assistant │ │ Phase 6: FastAPI + UI     │
│ Target:              │ │ Mode 1: Text-to-SQL   │ │ REST endpoints (/jobs,    │
│ monthly_salary_myr   │ │   (read-only role +   │ │ /stats/*, /predict, /chat)│
│ Sample-size gating:  │ │    statement_timeout) │ │ Streamlit multi-page app  │
│ Ridge/Lasso (<150)   │ │ Mode 2: Career Advisor│ │                           │
│ XGBoost+SHAP (>=300) │ │ Mode 3: Job Explainer │ │ Phase 7: Cloud Deployment │
└──────────────────────┘ └───────────────────────┘ └───────────────────────────┘
```

---

### 3.3 Explanation of Each Layer

#### Bronze Layer: `raw.jobs`

This is the immutable landing zone for API payloads. Every job object is saved as-is inside a `JSONB` column (`raw_json`), preserving every field JSearch returned even if it is not yet used in Silver.

- **Future-proofing:** If a new attribute is needed later (for example, `job_highlights` or `employer_website`), it is already stored in `raw_json`. We only update the transformer and reprocess, without paying API credits again.
- **Idempotent ingestion:** `source_job_id` holds the API's own `job_id` (stored as `TEXT` because JSearch base64 IDs can exceed 255 characters). The composite constraint `UNIQUE (source_job_id, data_source)` combined with `ON CONFLICT (source_job_id, data_source) DO NOTHING` ensures re-uploading overlapping JSON files skips already-ingested jobs cleanly.
- **Incremental processing (`processed_at`):** New rows insert with `processed_at = NULL`. A partial index (`idx_raw_jobs_unprocessed`) lets `transformer_jsearch.py` locate pending rows quickly, transform them, and stamp `processed_at = NOW()`.

#### Silver Layer: `staging.jobs`

Silver standardises raw JSONB records into a clean, typed relational table containing only information explicitly provided by the API (plus deterministic normalisation). No LLM inference happens here.

**What `transformer_jsearch.py` does:**

1. **Field extraction:** Maps JSearch JSON keys (`job_title`, `employer_name`, `job_location`, `job_city`, `job_state`, `job_country`, `job_employment_type`, `job_is_remote`, `job_description`, `job_min_salary`, `job_max_salary`, `job_salary_period`, `job_posted_at_datetime_utc`, `job_apply_link`, `job_publisher`).
2. **Date parsing:** Parses JSearch ISO 8601 strings (`"2026-09-14T00:00:00.000Z"`) into a clean `DATE` column (`date_posted`), avoiding misleading midnight UTC timestamps.
3. **Employment type normalisation:** Maps raw API variants (`FULLTIME`, `Full time`, `CONTRACTOR`, etc.) to five canonical labels: `Full-time`, `Part-time`, `Contract`, `Internship`, or `Freelance`.
4. **State normalisation (`normalise_state()`):** Maps raw variants to 16 canonical Malaysian state/territory names (for example, `"Federal Territory of Kuala Lumpur"` -> `"Kuala Lumpur"`, `"Malacca"` -> `"Melaka"`, `"Pulau Pinang"` -> `"Penang"`). Incomplete location strings like `"Malaysia"` or `"Anywhere"` leave `job_city` and `job_state` as `NULL` for Phase 3 gap filling.
5. **VARCHAR truncation:** Truncates short text fields to schema limits before insertion so unexpectedly long titles or employer names never crash the batch.
6. **Normalised MD5 hashing (target enhancement):** Instead of hashing `job_description.strip()` verbatim (which misses duplicates separated by a stray double space, newline, or bullet formatting change), normalise whitespace and case first:
   `hashlib.md5(re.sub(r"\s+", " ", text.lower()).strip().encode("utf-8")).hexdigest()`
   The resulting 32-character fingerprint is stored in `description_hash`.
7. **Processed marking:** Commits the staging row and immediately sets `raw.jobs.processed_at = NOW()`. Failed rows stay `NULL` and retry automatically on the next run.

**Why Soft-Delete Deduplication beats hard `DELETE`:**

In earlier drafts, `deduplicator.py` executed `DELETE FROM staging.jobs WHERE id NOT IN (...)`. During architecture review, this revealed a critical **foreign-key deadlock**: once `analytics.jobs.staging_id` references `staging.jobs(id)`, re-running `collector_jsearch.py` next week and getting the same job with a newer `date_posted` would attempt to `DELETE` the old staging row referenced by `analytics.jobs`, raising a `ForeignKeyViolation` error. Even with `ON DELETE SET NULL`, the newly inserted staging row would appear "pending" to `loader.py`, wasting OpenAI tokens and duplicating the job in `analytics.jobs`.

Instead, `deduplicator.py` uses **soft-delete flags** (`is_duplicate BOOLEAN DEFAULT FALSE`, `duplicate_of INTEGER REFERENCES staging.jobs(id)`, `first_seen_at`, `last_seen_at`):

```sql
-- Target soft-delete logic for deduplicator.py:
-- 1. Choose one canonical winning row per description_hash:
--    a) Keep rows ALREADY loaded into analytics.jobs first (never orphan Gold rows)
--    b) Otherwise keep newest date_posted DESC NULLS LAST, then earliest id ASC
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
-- 2. Refresh metadata on winners (track newest posting date & latest observation)
UPDATE staging.jobs s
SET date_posted  = COALESCE(r.newest_date, s.date_posted),
    last_seen_at = GREATEST(s.last_seen_at, r.latest_seen),
    is_duplicate = FALSE,
    duplicate_of = NULL
FROM ranked r
WHERE s.id = r.id AND r.id = r.winner_id;

-- 3. Mark non-winners as soft duplicates pointing to their winner
UPDATE staging.jobs s
SET is_duplicate = TRUE,
    duplicate_of = r.winner_id
FROM ranked r
WHERE s.id = r.id AND r.id <> r.winner_id;
```

This guarantees `analytics.jobs` foreign keys never break, OpenAI is never billed twice for the same posting, and we gain posting lifespan tracking (`last_seen_at - first_seen_at`). Rows with `NULL description_hash` remain untouched with `is_duplicate = FALSE`.

#### Gold Layer: `analytics.jobs` and Enrichment Tables

Gold holds one business-ready row per unique active staging job (`staging_id UNIQUE` where `s.is_duplicate = FALSE`), enriched in four ways:

1. **Deterministic derivations:** `seniority_level` (regex priority rules on `job_title`: Intern > Manager > Lead > Senior > Junior > Mid) and `work_arrangement` (checking `"hybrid"`, explicit remote keywords, location `"Anywhere"`, and `job_is_remote`).
2. **OpenAI Structured Outputs (`loader.py`):** A single API call per job reads `job_title`, `job_location`, and `job_description` against a strict Pydantic schema (`JobExtraction`) to assign `job_function`, `degree_flexibility`, fill missing location/remote/salary fields, and extract skills, education, experience, and certifications.
3. **Canonical Monthly Salary Normalisation:** Raw salaries arrive in mixed periods (`MONTH`, `YEAR`, `HOUR`), and some postings state only one bound (e.g. `"From RM 5,000"` or `"Up to RM 8,000"`). Mixing `45` (hourly), `6000` (monthly), and `72000` (annual) in `mid_salary` ruins aggregations and ML models. Therefore, `analytics.jobs` adds:
   - `monthly_salary_min` & `monthly_salary_max`: Converted via `MONTH * 1`, `YEAR / 12`, `HOUR * 160` (standard 40-hour week x 4 weeks).
   - `monthly_salary_myr`: The canonical comparison target. Midpoint `(monthly_salary_min + monthly_salary_max) / 2` when both ends exist (`is_salary_estimated = FALSE`), or the single available bound (`is_salary_estimated = TRUE`) when only min or max is stated. Unknown or missing `job_salary_period` defaults to `MONTH` only for clearly monthly Malaysian figures, or remains `NULL` if ambiguous.
4. **Post-LLM Skill Canonicalisation:** Because OpenAI runs independently per job with zero cross-job memory, free-text skill names can fragment across runs (e.g. `"PowerBI"` vs `"Microsoft Power BI"`, `"MS SQL"` vs `"Microsoft SQL Server"`, `"sklearn"` vs `"Scikit-learn"`). `loader.py` applies a deterministic alias dictionary plus `rapidfuzz` fuzzy matching against canonical skill names *before* writing to `analytics.extracted_skills`, keeping `GROUP BY skill_name` charts clean and accurate.

#### Application Layer

Three downstream consumers read from the Gold layer:

- **ML Models (Phase 4):** Predict `monthly_salary_myr` using sample-size-appropriate algorithms (regularised linear models for small labelled sets, scaling to XGBoost + SHAP once N >= 300).
- **Conversational AI Assistant (Phase 5):** Runs Text-to-SQL queries using the dedicated read-only `analytics_reader` PostgreSQL role, alongside Career Advisor and Job Explainer modes.
- **FastAPI & Streamlit (Phase 6):** Expose REST endpoints and an interactive multi-page dashboard.

---

### 3.4 Script Interactions, Dependencies, and Path Convention

```
backend/etl/raw/collector_jsearch.py     -> writes: data/raw/jsearch/*.json

backend/etl/raw/uploader_jsearch.py      -> reads:  data/raw/jsearch/*.json
                                 -> writes: raw.jobs (ON CONFLICT DO NOTHING)
                                 -> depends on: collector JSON files on disk

backend/etl/staging/transformer_jsearch.py -> reads:  raw.jobs WHERE data_source='jsearch' AND processed_at IS NULL
                                   -> writes: staging.jobs, updates raw.jobs.processed_at
                                   -> depends on: uploader having run

backend/etl/staging/deduplicator.py      -> reads & updates: staging.jobs (soft-delete is_duplicate flags)
                                 -> depends on: transformer having run (idempotent)

backend/etl/analytics/loader.py          -> reads:  staging.jobs WHERE is_duplicate = FALSE (pending in analytics)
                                 -> writes: analytics.jobs + 4 enrichment tables (single transaction)
                                 -> depends on: deduplicator having run (idempotent)
```

**Path Convention:**
All scripts resolve paths from the project root (`PROJECT_ROOT = Path(__file__).resolve().parents[N]`, where N matches the file's depth) and import each other as packages (`from backend.etl... import ...`, `from frontend.shared... import ...`). Run every script from the project root, e.g. `python backend/etl/analytics/loader.py`. Raw JSON backups live in `data/raw/jsearch/`.

---

### 3.5 Project Folder Structure

```
malaysia-job-market-analytics/          <- Project root
│
├── backend/                            <- Everything that collects, processes or stores data
│   ├── etl/                            <- Extract-Transform-Load pipeline
│   │   ├── run_pipeline.py             <- One-command runner (upload -> transform -> dedup [-> analytics])
│   │   ├── pipeline_logger.py          <- Writes public.pipeline_logs rows
│   │   ├── raw/                        <- Phase 1: Bronze (collector_jsearch.py, uploader_jsearch.py)
│   │   ├── staging/                    <- Phase 2: Silver (transformer_jsearch.py, deduplicator.py)
│   │   └── analytics/                  <- Phase 3: Gold (loader.py, cleanup_skill_categories.py)
│   ├── llm/                            <- Shared OpenAI client (.env model aliases, Langfuse, telemetry)
│   ├── db/schema.sql                   <- All schemas, tables, views, pipeline_logs & analytics_reader role
│   ├── benchmarks/
│   │   ├── api_comparison/             <- Before-vs-After LLM extraction benchmark suite + results/
│   │   └── baseline_v1/                <- Legacy v1-verbose loader used as the benchmark baseline
│   └── tools/api_data_viewer.py        <- Ad-hoc check of one raw JSearch API response
│
├── frontend/                           <- Two Streamlit apps on one shared layer (see frontend/README.md)
│   ├── shared/                         <- Role-aware DB access, named queries, theme, page components
│   ├── explorer/                       <- Market Explorer (public, read-only analytics_reader, port 8501)
│   └── admin/                          <- Ops Console (pipeline health, data QA, LLM cost, planning, port 8502)
│
├── data/raw/                           <- Permanent local JSON archive (excluded from Git)
│   ├── jsearch/                        <- Active source (Sep, Oct, Nov 2026 runs)
│   └── serpapi/                        <- Archived Sep 2026 SerpApi files (+ global/)
│
├── notebooks/                          <- staging_profiling.ipynb, analytics_verification.ipynb
├── docs/                               <- project_documentation.md (this file)
├── logs/                               <- Runtime logs, e.g. logs/dashboard_jobs/ (excluded from Git)
│
├── .streamlit/config.toml              <- Streamlit theme used when running from the project root
├── .env                                <- API keys & DB credentials (NEVER commit)
├── .gitignore
├── requirements.txt
├── docker-compose.yml                  <- PostgreSQL 15 container (127.0.0.1:5434:5432 + healthcheck)
└── README.md
```

---

## 4. Data Sources and Ethics

### 4.1 JSearch (Active Primary Source)

- **Provider:** OpenWebNinja via RapidAPI
- **Endpoint:** `https://api.openwebninja.com/jsearch/search-v2`
- **Authentication:** `X-API-Key` header loaded from `.env` (`JSEARCH_API_KEY`)
- **Pagination:** Cursor-based (`cursor` token returned in response)
- **Key JSON Fields Used:** `job_id`, `job_title`, `employer_name`, `job_city`, `job_state`, `job_location`, `job_country`, `job_employment_type`, `job_is_remote`, `job_description`, `job_min_salary`, `job_max_salary`, `job_salary_period`, `job_posted_at_datetime_utc`, `job_apply_link`, `job_publisher`
- **Search Parameters:** `query` (6 Malaysia data queries), `num_pages=1`, `country="my"`, `PAGES_PER_QUERY = 15`, `DELAY_BETWEEN_CALLS = 7` seconds
- **Collected Inventory on Disk:**
  - **October 2026 (`data/raw/jsearch/`):** 6 files containing **440 jobs**
  - **September 2026 (currently in `data/raw/serpapi/jsearch/`):** 6 files containing **264 jobs**
  - **Combined JSearch Total (once unified into `data/raw/jsearch/`):** **704 raw records** across 12 files (prior to deduplication)

### 4.2 SerpApi (Archived Secondary Source)

- **Historical Collection (September 2026):** 110 Malaysia jobs (`data/raw/serpapi/`) and 81 Global jobs (`data/raw/serpapi/global/`) were collected and saved as JSON backups.
- **Current Status:** SerpApi ETL scripts (`collector_serpapi.py`, `uploader_serpapi.py`, `transformer_serpapi.py`, `transformer.py`) were removed from the active repository to avoid schema complexity (such as missing `job_is_remote`, relative `"3 days ago"` strings, and unparsed salary strings) while building Phases 3 to 6. Historical SerpApi JSON backups remain preserved on disk for Future Work.

### 4.3 Ethical Considerations

| Concern | Position |
|---|---|
| **API Terms of Service** | All data is accessed exclusively through authorised API keys (`JSearch`) within free-tier quotas and rate limits. No web scraping or access-control circumvention is performed. |
| **Personal Data (PDPA / Privacy)** | Job listings are public corporate advertisements. No candidate data or personally identifiable information (PII) about private individuals is collected. |
| **Data Fidelity & Transparency** | `raw.jobs` and `staging.jobs` never fabricate values. LLM-extracted attributes in `analytics.*` are explicitly isolated in the Gold layer and tagged with `extraction_source = 'llm'` and `is_salary_estimated` flags. |
| **Credential & Query Security** | Secrets stay inside `.env` (gitignored). Phase 5 Text-to-SQL runs under a dedicated read-only PostgreSQL user (`analytics_reader`) restricted strictly to `SELECT` on `analytics.*`. |
| **Copyright** | Job descriptions remain the intellectual property of respective employers and are used solely for non-commercial academic/portfolio analytics. |

---

## 5. Database Schema

### 5.1 Overview

The PostgreSQL 15 database `jobmarket` runs inside Docker container `jobmarket_db` (mapped to `127.0.0.1:5434` on the host to avoid conflicts with local PostgreSQL on `5432` and Langfuse on `5433`). It organises data across three Medallion schemas (`raw`, `staging`, `analytics`) plus operational tracking in `public.pipeline_logs`, and defines a read-only role `analytics_reader` for Phase 5 conversational SQL queries.

Schema DDL location: `c:\Users\munif\Desktop\My Projects\malaysia-job-market-analytics\db\schema.sql`.

### 5.2 Schema Relationships & Access Control Diagram

```
raw.jobs (id SERIAL PK)
    │
    │ raw_id FK
    ▼
staging.jobs (id SERIAL PK) ◄── self-FK: duplicate_of -> staging.jobs(id)
    │
    │ staging_id UNIQUE FK
    ▼
analytics.jobs (id SERIAL PK)
    │
    ├── job_id FK (ON DELETE CASCADE) ──▶ analytics.extracted_skills          [UNIQUE(job_id, skill_name)]
    ├── job_id FK (ON DELETE CASCADE) ──▶ analytics.job_education_requirements
    ├── job_id FK (ON DELETE CASCADE) ──▶ analytics.job_experience_requirements [UNIQUE(job_id)]
    ├── job_id FK (ON DELETE CASCADE) ──▶ analytics.job_certifications
    └── job_id FK (ON DELETE SET NULL) ─▶ analytics.model_scans             [staging_id -> staging.jobs(id)]

public.pipeline_logs   (standalone operational log table)

Role: analytics_reader -> USAGE + SELECT ONLY on analytics.* (no access to raw, staging, public)
```

---

### 5.3 `raw.jobs` (Bronze Layer)

**Full DDL:**
```sql
CREATE TABLE IF NOT EXISTS raw.jobs (
    id             SERIAL PRIMARY KEY,
    source_job_id  TEXT,
    raw_json       JSONB NOT NULL,
    data_source    VARCHAR(20) NOT NULL,
    search_query   VARCHAR(100),
    ingested_at    TIMESTAMP DEFAULT NOW(),
    processed_at   TIMESTAMP DEFAULT NULL,
    UNIQUE (source_job_id, data_source)
);

CREATE INDEX IF NOT EXISTS idx_raw_jobs_unprocessed
    ON raw.jobs (data_source, id)
    WHERE processed_at IS NULL;
```

**Column-by-column explanation:**

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto-increment surrogate primary key. Referenced by `staging.jobs.raw_id`. |
| `source_job_id` | TEXT | nullable | Original API `job_id`. Stored as `TEXT` because JSearch base64 IDs can exceed 255 characters. |
| `raw_json` | JSONB | NOT NULL | Complete unmodified API response object for one job posting. Binary JSON supports fast key extraction and indexing. |
| `data_source` | VARCHAR(20) | NOT NULL | Origin source identifier (`"jsearch"`). Prevents cross-source ID collisions. |
| `search_query` | VARCHAR(100) | nullable | Query that retrieved this job (e.g. `"data analyst Malaysia"`), parsed from the JSON filename. |
| `ingested_at` | TIMESTAMP | nullable | Timestamp set automatically when inserted into Bronze. |
| `processed_at` | TIMESTAMP | nullable | `NULL` when pending transformation; stamped `NOW()` by `transformer_jsearch.py` after successful Silver insertion. |

---

### 5.4 `staging.jobs` (Silver Layer)

**Full DDL:**
```sql
CREATE TABLE IF NOT EXISTS staging.jobs (
    id                  SERIAL PRIMARY KEY,
    raw_id              INTEGER REFERENCES raw.jobs(id),
    source_job_id       TEXT,
    job_title           VARCHAR(255),
    employer_name       VARCHAR(255),
    job_location        VARCHAR(255),
    job_city            VARCHAR(255),
    job_state           VARCHAR(100),
    job_country         VARCHAR(10),
    job_employment_type VARCHAR(50),
    job_is_remote       BOOLEAN,
    job_description     TEXT,
    description_hash    VARCHAR(32),
    job_min_salary      NUMERIC,
    job_max_salary      NUMERIC,
    job_salary_period   VARCHAR(20),
    date_posted         DATE,
    job_apply_link      TEXT,
    job_publisher       VARCHAR(255),
    search_query        VARCHAR(100),
    data_source         VARCHAR(20),
    is_duplicate        BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of        INTEGER REFERENCES staging.jobs(id),
    first_seen_at       TIMESTAMP NOT NULL DEFAULT NOW(),
    last_seen_at        TIMESTAMP NOT NULL DEFAULT NOW(),
    cleaned_at          TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_staging_jobs_raw_id ON staging.jobs (raw_id);
CREATE INDEX IF NOT EXISTS idx_staging_jobs_description_hash ON staging.jobs (description_hash);
CREATE INDEX IF NOT EXISTS idx_staging_jobs_active ON staging.jobs (id) WHERE is_duplicate = FALSE;
```

**Column-by-column explanation:**

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto-increment surrogate primary key. Neutral identifier decoupled from API IDs. |
| `raw_id` | INTEGER | nullable | Foreign key to `raw.jobs(id)` for full data lineage back to JSONB. |
| `source_job_id` | TEXT | nullable | Copied API job identifier for quick debugging without joining `raw.jobs`. |
| `job_title` | VARCHAR(255) | nullable | Cleaned and whitespace-stripped job title. |
| `employer_name` | VARCHAR(255) | nullable | Hiring company name. `NULL` if omitted by publisher. |
| `job_location` | VARCHAR(255) | nullable | Full raw location string (e.g. `"Petaling Jaya, Selangor"`, `"Malaysia"`, `"Anywhere"`). |
| `job_city` | VARCHAR(255) | nullable | City extracted directly from JSearch `job_city`. `NULL` when location is only `"Malaysia"` or `"Anywhere"`. |
| `job_state` | VARCHAR(100) | nullable | Malaysian state/federal territory from JSearch `job_state`, mapped by `normalise_state()` to 16 canonical names (`"Federal Territory of Kuala Lumpur"` -> `"Kuala Lumpur"`, `"Malacca"` -> `"Melaka"`). `NULL` when API location is incomplete (120 of 440 Oct records); filled by OpenAI in Gold. |
| `job_country` | VARCHAR(10) | nullable | Uppercased ISO country code (always `"MY"`). |
| `job_employment_type` | VARCHAR(50) | nullable | Normalised label: `Full-time`, `Part-time`, `Contract`, `Internship`, or `Freelance`. |
| `job_is_remote` | BOOLEAN | nullable | Remote flag provided by JSearch (`TRUE`, `FALSE`, or `NULL`). |
| `job_description` | TEXT | nullable | Full unmodified description text used downstream for hashing and LLM extraction. |
| `description_hash` | VARCHAR(32) | nullable | 32-char MD5 fingerprint of whitespace-normalised, lowercased `job_description`. `NULL` if description is empty. |
| `job_min_salary` | NUMERIC | nullable | Exact minimum salary returned by API (mostly `NULL` in Malaysia). `NUMERIC` avoids floating-point rounding drift. |
| `job_max_salary` | NUMERIC | nullable | Exact maximum salary returned by API. |
| `job_salary_period` | VARCHAR(20) | nullable | Pay period returned by API (`MONTH`, `YEAR`, `HOUR`). |
| `date_posted` | DATE | nullable | Calendar date parsed from JSearch UTC timestamp (e.g. `2026-09-14`). |
| `job_apply_link` | TEXT | nullable | Direct application URL (`TEXT` accommodates long tracking URLs). |
| `job_publisher` | VARCHAR(255) | nullable | Job board source (e.g. `"LinkedIn"`, `"JobStreet"`, `"Indeed"`). |
| `search_query` | VARCHAR(100) | nullable | Search query responsible for collecting this record. |
| `data_source` | VARCHAR(20) | nullable | API identifier (`"jsearch"`). |
| `is_duplicate` | BOOLEAN | NOT NULL | Soft-delete flag managed by `deduplicator.py`. `FALSE` for active canonical postings; `TRUE` for superseded duplicates. |
| `duplicate_of` | INTEGER | nullable | Self-referencing FK pointing to the winning `staging.jobs(id)` when `is_duplicate = TRUE`. |
| `first_seen_at` | TIMESTAMP | NOT NULL | Timestamp when this staging row was first inserted. |
| `last_seen_at` | TIMESTAMP | NOT NULL | Updated by `deduplicator.py` on winning rows when matching descriptions reappear in later runs, tracking how long a role stays open. |
| `cleaned_at` | TIMESTAMP | NOT NULL | Timestamp when transformer created the staging record. |

---

### 5.5 `analytics.jobs` (Gold Layer)

**Full DDL:**
```sql
CREATE TABLE IF NOT EXISTS analytics.jobs (
    id                  SERIAL PRIMARY KEY,
    staging_id          INTEGER NOT NULL UNIQUE REFERENCES staging.jobs(id),
    job_title           VARCHAR(255),
    employer_name       VARCHAR(255),
    job_location        VARCHAR(255),
    job_city            VARCHAR(255),
    job_state           VARCHAR(100),
    job_country         VARCHAR(10),
    job_employment_type VARCHAR(50),
    job_is_remote       BOOLEAN,
    job_description     TEXT,
    job_min_salary      NUMERIC,
    job_max_salary      NUMERIC,
    mid_salary          NUMERIC,
    job_salary_period   VARCHAR(20),
    monthly_salary_min  NUMERIC,
    monthly_salary_max  NUMERIC,
    monthly_salary_myr  NUMERIC,
    is_salary_estimated BOOLEAN,
    date_posted         DATE,
    job_apply_link      TEXT,
    job_publisher       VARCHAR(255),
    search_query        VARCHAR(100),
    data_source         VARCHAR(20),
    seniority_level     VARCHAR(50),
    work_arrangement    VARCHAR(20),
    job_function        VARCHAR(50),
    degree_flexibility  BOOLEAN,
    enriched_at         TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_function ON analytics.jobs (job_function);
CREATE INDEX IF NOT EXISTS idx_analytics_jobs_state ON analytics.jobs (job_state);
CREATE INDEX IF NOT EXISTS idx_analytics_jobs_seniority ON analytics.jobs (seniority_level);
CREATE INDEX IF NOT EXISTS idx_analytics_jobs_date_posted ON analytics.jobs (date_posted);
CREATE INDEX IF NOT EXISTS idx_analytics_jobs_monthly_salary ON analytics.jobs (monthly_salary_myr) WHERE monthly_salary_myr IS NOT NULL;
```

**Population methods:**

1. **Direct copy:** Carried verbatim from `staging.jobs` (staging always wins if non-NULL).
2. **Calculated (Python):** Computed deterministically after OpenAI gap filling (`seniority_level`, `work_arrangement`, `mid_salary`, and canonical `monthly_salary_*` columns).
3. **LLM gap fill (OpenAI):** Used *only* when staging has `NULL` for `job_city`, `job_state`, `job_is_remote`, or salary. Stays `NULL` if unmentioned in description.
4. **LLM always (OpenAI):** New semantic attributes absent from staging (`job_function`, `degree_flexibility`, and all 4 enrichment tables).

**Column-by-column explanation:**

| Column | Type | Nullable | Method | Explanation |
|---|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto | Auto-assigned primary key for Gold layer and parent FK for all 4 enrichment tables. |
| `staging_id` | INTEGER | NOT NULL | Direct copy | `UNIQUE` FK back to `staging.jobs(id)`. Enforces a strict 1-to-1 relationship with active staging jobs. |
| `job_title` | VARCHAR(255) | nullable | Direct copy | Unchanged from staging. |
| `employer_name` | VARCHAR(255) | nullable | Direct copy | Unchanged from staging. |
| `job_location` | VARCHAR(255) | nullable | Direct copy | Unchanged from staging. |
| `job_city` | VARCHAR(255) | nullable | Copy -> LLM gap fill | Staging value preserved; if `NULL`, OpenAI extracts Malaysian city from description. |
| `job_state` | VARCHAR(100) | nullable | Copy -> LLM gap fill | Staging value preserved; if `NULL`, OpenAI extracts or infers from city (e.g. Cyberjaya -> Selangor) constrained to the 16 canonical state names. |
| `job_country` | VARCHAR(10) | nullable | Direct copy | Always `"MY"`. |
| `job_employment_type` | VARCHAR(50) | nullable | Direct copy | Normalised employment type from staging. |
| `job_is_remote` | BOOLEAN | nullable | Copy -> LLM gap fill | Staging flag preserved; if `NULL`, OpenAI checks whether the role is fully remote (`TRUE`) vs hybrid/on-site (`FALSE`). |
| `job_description` | TEXT | nullable | Direct copy | Unchanged from staging. Primary source text for LLM and NLP features. |
| `job_min_salary` | NUMERIC | nullable | Copy -> LLM gap fill | Original minimum figure (raw period) from staging, or extracted from description by OpenAI if staging had no salary. |
| `job_max_salary` | NUMERIC | nullable | Copy -> LLM gap fill | Original maximum figure (raw period), filled as a group with `job_min_salary` and `job_salary_period`. |
| `mid_salary` | NUMERIC | nullable | Calculated | Raw-period midpoint `(job_min_salary + job_max_salary) / 2` retained for backward auditability against original figures. `NULL` if either bound is missing. |
| `job_salary_period` | VARCHAR(20) | nullable | Copy -> LLM gap fill | `MONTH`, `YEAR`, or `HOUR`. Never mixed across staging and OpenAI. |
| `monthly_salary_min` | NUMERIC | nullable | Calculated | `job_min_salary` converted to monthly MYR (`MONTH * 1`, `YEAR / 12`, `HOUR * 160`). `NULL` if period is unrecognised. |
| `monthly_salary_max` | NUMERIC | nullable | Calculated | `job_max_salary` converted to monthly MYR using the same factors. |
| `monthly_salary_myr` | NUMERIC | nullable | Calculated | **Primary ML target & analytics salary column.** Equal to `(monthly_salary_min + monthly_salary_max) / 2` when both exist, or the single bound when only min or max was disclosed. |
| `is_salary_estimated` | BOOLEAN | nullable | Calculated | `FALSE` when both monthly min and max were explicitly given; `TRUE` when derived from a one-sided bound (e.g. "Up to RM 8,000") or hourly/annual conversion; `NULL` when no salary exists. |
| `date_posted` | DATE | nullable | Direct copy | Posting date from staging. |
| `job_apply_link` | TEXT | nullable | Direct copy | Application URL from staging. |
| `job_publisher` | VARCHAR(255) | nullable | Direct copy | Publisher name from staging. |
| `search_query` | VARCHAR(100) | nullable | Direct copy | Collection query string. |
| `data_source` | VARCHAR(20) | nullable | Direct copy | Source identifier (`"jsearch"`). |
| `seniority_level` | VARCHAR(50) | nullable | Calculated | Whole-word regex priority match on `job_title`: `Intern` -> `Manager` -> `Lead` -> `Senior` -> `Junior` -> default `Mid`. |
| `work_arrangement` | VARCHAR(20) | nullable | Calculated | Precedence rules: `"hybrid"` in description -> `"Hybrid"`; explicit remote wording or location `"Anywhere"` or `job_is_remote = TRUE` -> `"Remote"`; default -> `"On-site"`. |
| `job_function` | VARCHAR(50) | nullable | LLM (always) | OpenAI classification based on actual job responsibilities: `Data Analyst`, `Data Scientist`, `Data Engineer`, `Machine Learning Engineer`, `Business Intelligence Analyst`, `AI Engineer`, or `Other`. |
| `degree_flexibility` | BOOLEAN | nullable | LLM (always) | `TRUE` if description accepts `"or related field"`, `"or equivalent"`, or any discipline; `FALSE` if strictly restricted to listed degrees; `NULL` if education is omitted. |
| `enriched_at` | TIMESTAMP | NOT NULL | Auto | Timestamp when Gold record was committed. |

#### How OpenAI Extraction Works (`backend/etl/analytics/loader.py`)

- **SDK & Model:** Uses the official `openai` SDK (`client.beta.chat.completions.parse`) with Pydantic Structured Outputs (`response_format=JobExtraction`), requiring **no LangChain**. Default model comes from `OPENAI_MODEL` / `OPENAI_API_KEY_MODEL` in `.env` (currently `gpt-6-luna`, or overrideable via `--model`, e.g., `--model gpt-4o-mini`). Supports optional `OPENAI_BASE_URL` if routed through an API gateway.
- **Prompt Inputs (3 fields):** `job_title`, `job_location` (often incomplete, e.g. `"Malaysia"`), and `job_description` (capped at 15,000 characters to bound token cost). Raw JSONB is never sent.
- **Controlled Vocabularies (`Literal` enums enforced by JSON schema):**
  - `job_function`: 7 allowed categories (`Data Analyst`, `Data Scientist`, `Data Engineer`, `Machine Learning Engineer`, `Business Intelligence Analyst`, `AI Engineer`, `Other`)
  - `job_state`: Exact 16 canonical Malaysian states and federal territories
  - `job_salary_period`: `MONTH`, `YEAR`, `HOUR`
  - `requirement_type`: `required`, `preferred`
  - `proficiency_level`: `beginner`, `intermediate`, `advanced`
  - `degree_level`: `SPM`, `STPM`, `Diploma`, `Bachelor's`, `Master's`, `PhD`
  - `skill_category`: 14 categories (`Programming Language`, `Database`, `Cloud Platform`, `Data Engineering Tool`, `BI & Visualisation Tool`, `ML/AI Framework`, `ML/AI Technique`, `Statistics & Analytics`, `DevOps & MLOps`, `Software & Productivity Tool`, `Methodology`, `Domain Knowledge`, `Soft Skill`, `Spoken Language`)
- **System Prompt Rules (10 sections):** Enforces golden rule ("only extract what is stated or clearly implied; never invent"), Malaysia-specific location rules (do not use HQ address from "about us" unless the role is based there), MYR-only salary extraction (ignore `"competitive salary"` or bonuses), canonical skill naming and splitting (`"Python/R"` -> two items), separate education fields without `"related field"` rows (captured instead via `degree_flexibility`), experience ranges vs `fresh_grad_accepted`, real certifications only, and multilingual postings (English / Bahasa Malaysia / Mandarin) normalised to English output.
- **Error Handling & Retries:** Up to 3 attempts per job with exponential backoff. If all attempts fail or OpenAI refuses, the PostgreSQL transaction rolls back completely. Nothing is inserted into `analytics.jobs` or enrichment tables, so failed jobs remain pending and automatically retry on the next run.

---

### 5.6 Enrichment Tables (Gold Layer)

All four enrichment tables reference `analytics.jobs(id)` with `ON DELETE CASCADE`, ensuring clean cascading deletes if an analytics row is ever reprocessed.

**`analytics.extracted_skills`**

One row per distinct canonicalised skill mentioned in the posting.

```sql
CREATE TABLE IF NOT EXISTS analytics.extracted_skills (
    id                SERIAL PRIMARY KEY,
    job_id            INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    skill_name        VARCHAR(255) NOT NULL,
    skill_category    VARCHAR(100),
    requirement_type  VARCHAR(20),
    proficiency_level VARCHAR(20),
    extraction_source VARCHAR(20),
    extracted_at      TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (job_id, skill_name)
);
```

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto-increment primary key. |
| `job_id` | INTEGER | NOT NULL | FK to `analytics.jobs(id) ON DELETE CASCADE`. |
| `skill_name` | VARCHAR(255) | NOT NULL | Canonicalised skill name (after alias map + `rapidfuzz` normalisation, e.g. `"Python"`, `"Power BI"`, `"AWS"`). `UNIQUE (job_id, skill_name)` guarantees one row per skill per job. |
| `skill_category` | VARCHAR(100) | nullable | One of the 14 controlled `SkillCategory` values. |
| `requirement_type` | VARCHAR(20) | nullable | `"required"` (mandatory) or `"preferred"` (advantage / nice-to-have). |
| `proficiency_level` | VARCHAR(20) | nullable | `"beginner"`, `"intermediate"`, `"advanced"`, or `NULL` if unstated. |
| `extraction_source` | VARCHAR(20) | nullable | Always `"llm"`. |
| `extracted_at` | TIMESTAMP | NOT NULL | Insertion timestamp. |

**`analytics.job_education_requirements`**

One row per specific degree field mentioned (e.g. `"Computer Science"`, `"Data Science"`). Flexibility toward non-listed disciplines lives in `analytics.jobs.degree_flexibility`.

```sql
CREATE TABLE IF NOT EXISTS analytics.job_education_requirements (
    id                SERIAL PRIMARY KEY,
    job_id            INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    degree_level      VARCHAR(50),
    degree_field      VARCHAR(255),
    requirement_type  VARCHAR(20),
    extraction_source VARCHAR(20),
    extracted_at      TIMESTAMP NOT NULL DEFAULT NOW()
);
```

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto-increment primary key. |
| `job_id` | INTEGER | NOT NULL | FK to `analytics.jobs(id) ON DELETE CASCADE`. |
| `degree_level` | VARCHAR(50) | nullable | `SPM`, `STPM`, `Diploma`, `Bachelor's`, `Master's`, or `PhD`. |
| `degree_field` | VARCHAR(255) | nullable | Specific discipline (e.g. `"Computer Science"`, `"Statistics"`, or `"Any field"`). |
| `requirement_type` | VARCHAR(20) | nullable | `"required"` or `"preferred"`. |
| `extraction_source` | VARCHAR(20) | nullable | Always `"llm"`. |
| `extracted_at` | TIMESTAMP | NOT NULL | Insertion timestamp. |

**`analytics.job_experience_requirements`**

At most one row per job (`job_id UNIQUE`), capturing the overall role experience range and fresh-graduate eligibility.

```sql
CREATE TABLE IF NOT EXISTS analytics.job_experience_requirements (
    id                  SERIAL PRIMARY KEY,
    job_id              INTEGER NOT NULL UNIQUE REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    min_years           INTEGER,
    max_years           INTEGER,
    fresh_grad_accepted BOOLEAN,
    extraction_source   VARCHAR(20),
    extracted_at        TIMESTAMP NOT NULL DEFAULT NOW()
);
```

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `id` | SERIAL | NOT NULL | Auto-increment primary key. |
| `job_id` | INTEGER | NOT NULL | `UNIQUE` FK to `analytics.jobs(id) ON DELETE CASCADE`. |
| `min_years` | INTEGER | nullable | Minimum years required (`NULL` if fresh grad only or unstated). |
| `max_years` | INTEGER | nullable | Maximum years (`NULL` for `"3+ years"` or open-ended ranges). |
| `fresh_grad_accepted` | BOOLEAN | nullable | `TRUE` if fresh graduates are explicitly welcomed; `FALSE` if prior experience is mandatory; `NULL` if unmentioned. |
| `extraction_source` | VARCHAR(20) | nullable | Always `"llm"`. |
| `extracted_at` | TIMESTAMP | NOT NULL | Insertion timestamp. |

**`analytics.job_certifications`**

One row per named professional certification mentioned in the posting.

```sql
CREATE TABLE IF NOT EXISTS analytics.job_certifications (
    id                  SERIAL PRIMARY KEY,
    job_id              INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    certification_name  VARCHAR(255) NOT NULL,
    requirement_type    VARCHAR(20),
    extraction_source   VARCHAR(20),
    extracted_at        TIMESTAMP NOT NULL DEFAULT NOW()
);
```

**`analytics.model_scans` (LLM FinOps & Token Credit Optimisation Audit)**

Append-only audit log recording every OpenAI extraction call and rescan. Keeping this table separate from `analytics.jobs` (where `staging_id` remains `UNIQUE`) ensures rescanning a posting across models never causes duplicate job counts in dashboards or ML models, while storing full token telemetry (including prompt cache hits and reasoning tokens), latency, model/prompt configuration, and the extracted JSON payload for cross-model benchmarking and credit optimisation.

**Related CLI flags in `backend/etl/analytics/loader.py`:**
- `--rescan-id <staging_id>`: Re-runs LLM extraction for a specific `staging.jobs.id` even if already present in `analytics.jobs`, upserting `analytics.jobs` + child enrichment rows in place and appending a new `scan_id` row to `analytics.model_scans`.
- `--scan-only`: Logs the new `scan_id` row (and `extracted_json`) to `analytics.model_scans` without modifying `analytics.jobs` or enrichment tables (benchmark-only mode).

```sql
CREATE TABLE IF NOT EXISTS analytics.model_scans (
    scan_id              SERIAL PRIMARY KEY,
    staging_id           INTEGER NOT NULL REFERENCES staging.jobs(id),
    job_id               INTEGER REFERENCES analytics.jobs(id) ON DELETE SET NULL,
    model_name           VARCHAR(50) NOT NULL,
    reasoning_effort     VARCHAR(20),
    prompt_version       VARCHAR(30) NOT NULL DEFAULT 'v2-compact',
    description_chars    INTEGER,
    input_tokens         INTEGER NOT NULL DEFAULT 0,
    cached_tokens        INTEGER NOT NULL DEFAULT 0,
    output_tokens        INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens     INTEGER NOT NULL DEFAULT 0,
    total_tokens         INTEGER NOT NULL DEFAULT 0,
    latency_ms           INTEGER,
    skills_count         INTEGER,
    education_count      INTEGER,
    certifications_count INTEGER,
    extracted_json       JSONB,
    status               VARCHAR(20) NOT NULL DEFAULT 'success',
    error_message        TEXT,
    scanned_at           TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_model_scans_staging_id ON analytics.model_scans (staging_id);
CREATE INDEX IF NOT EXISTS idx_model_scans_job_id     ON analytics.model_scans (job_id);
CREATE INDEX IF NOT EXISTS idx_model_scans_model_name ON analytics.model_scans (model_name);
```

| Column | Type | Nullable | Explanation |
|---|---|---|---|
| `scan_id` | SERIAL | NOT NULL | Auto-increment surrogate primary key (`1, 2, 3...`). Each scan or rescan gets a new `scan_id`. |
| `staging_id` | INTEGER | NOT NULL | FK to `staging.jobs(id)`. Always recorded, including on failed API calls before an `analytics.jobs` row exists. |
| `job_id` | INTEGER | nullable | FK to `analytics.jobs(id) ON DELETE SET NULL` when linked to a Gold job record. |
| `model_name` | VARCHAR(50) | NOT NULL | OpenAI model used for the call (e.g. `gpt-4.1-mini`, `gpt-6-luna`, `gpt-5.6-luna`). |
| `reasoning_effort` | VARCHAR(20) | nullable | Reasoning budget (`low`, `medium`, `high`) for reasoning models, or `none` for non-reasoning models. |
| `prompt_version` | VARCHAR(30) | NOT NULL | Prompt/schema version tag (e.g. `v2-compact`) to compare token savings across iterations. |
| `description_chars` | INTEGER | nullable | Character length of `job_description` sent for extraction, enabling correlation against token spend. |
| `input_tokens` | INTEGER | NOT NULL | Prompt tokens billed for the request. |
| `cached_tokens` | INTEGER | NOT NULL | Prompt tokens served from OpenAI prompt cache (`prompt_tokens_details.cached_tokens`). |
| `output_tokens` | INTEGER | NOT NULL | Total completion tokens billed (includes visible JSON plus any reasoning tokens). |
| `reasoning_tokens` | INTEGER | NOT NULL | Internal chain-of-thought tokens (`completion_tokens_details.reasoning_tokens`). Always `0` for `gpt-4.1-mini`. |
| `total_tokens` | INTEGER | NOT NULL | Combined `input_tokens + output_tokens` for the call. |
| `latency_ms` | INTEGER | nullable | End-to-end API call duration in milliseconds. |
| `skills_count` | INTEGER | nullable | Number of skills extracted in this scan (`NULL` if failed). |
| `education_count` | INTEGER | nullable | Number of education entries extracted in this scan (`NULL` if failed). |
| `certifications_count` | INTEGER | nullable | Number of certifications extracted in this scan (`NULL` if failed). |
| `extracted_json` | JSONB | nullable | Complete structured `JobExtraction` payload (`model_dump_json()`) for side-by-side quality comparison across models. |
| `status` | VARCHAR(20) | NOT NULL | `'success'` or `'failed'`. |
| `error_message` | TEXT | nullable | Truncated exception details when `status = 'failed'`. |
| `scanned_at` | TIMESTAMP | NOT NULL | Timestamp when the scan was recorded. |

---

### 5.7 `public.pipeline_logs` and `analytics_reader` Role

**`public.pipeline_logs`:**
```sql
CREATE TABLE IF NOT EXISTS public.pipeline_logs (
    id                 SERIAL PRIMARY KEY,
    run_at             TIMESTAMP NOT NULL DEFAULT NOW(),
    stage              VARCHAR(30),
    search_query       VARCHAR(100),
    data_source        VARCHAR(20),
    raw_inserted       INTEGER DEFAULT 0,
    staging_inserted   INTEGER DEFAULT 0,
    staging_skipped    INTEGER DEFAULT 0,
    analytics_inserted INTEGER DEFAULT 0,
    records_failed     INTEGER DEFAULT 0,
    status             VARCHAR(20),
    error_message      TEXT
);
```

**Read-only Database Role (`analytics_reader`):**
```sql
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_reader') THEN
        CREATE ROLE analytics_reader LOGIN PASSWORD 'change-me';
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public, raw, staging, analytics FROM analytics_reader;
GRANT USAGE ON SCHEMA analytics TO analytics_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO analytics_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO analytics_reader;
```
Used by Phase 5 (Text-to-SQL) so LLM-generated SQL cannot inspect `raw`/`staging` or mutate/drop any tables.

---

## 6. Key Design Decisions

This section records every major architectural decision with its rationale so future contributors and AI assistants preserve them deliberately.

1. **One `raw.jobs` table for all API sources:** Uses `data_source` instead of separate per-API tables, avoiding downstream `UNION` queries if additional sources are added later.
2. **Keep JSON files permanently on disk:** Raw API backups accumulate in `data/raw/` forever, allowing complete PostgreSQL recovery at zero API cost (already proven when Docker was reset in November 2026).
3. **Deduplication at staging uses normalised `description_hash`, not API job ID:** Hashes `MD5(re.sub(r'\s+', ' ', desc.lower()).strip())` so minor whitespace/bullet differences do not defeat exact duplicate detection. API IDs change across boards and query parameters.
4. **`staging.jobs` uses `SERIAL` primary key (`source_job_id` stored as `TEXT`):** JSearch base64 IDs can exceed `VARCHAR(255)`, causing overflow crashes. Surrogate integers isolate internal joins from API ID formats.
5. **Incremental processing with `processed_at` timestamp:** Stamping `NOW()` provides an exact processing audit trail while skipping already-processed records on future runs.
6. **`deduplicator.py` as a separate idempotent script:** Keeps `transformer_jsearch.py` single-purpose (parse + clean + insert) while `deduplicator.py` resolves cross-query and cross-run duplicates cleanly.
7. **LLM enrichment isolated to Gold (`analytics`) layer:** Keeps Silver (`staging.jobs`) purely API-sourced and avoids spending LLM tokens on duplicate postings filtered out by `deduplicator.py`.
8. **Derived fields (`mid_salary`, `monthly_salary_myr`) belong in analytics, not staging:** Derived metrics and unit conversions stay in Gold so Silver strictly mirrors source observations.
9. **Dates stored as `DATE`, not `TIMESTAMP`:** Preserves accurate day-level granularity without implying false midnight UTC precision.
10. **Soft-delete deduplication (`is_duplicate` + `duplicate_of`) instead of hard `DELETE`:** Prevents `ForeignKeyViolation` deadlocks when `analytics.jobs.staging_id` already references an earlier posting of a re-posted job, prevents duplicate LLM spend on re-posts, and enables job-lifespan tracking via `first_seen_at` and `last_seen_at`.
11. **Canonical monthly salary normalisation (`monthly_salary_myr`) and `is_salary_estimated`:** Converts `MONTH`, `YEAR`, and `HOUR` figures into comparable monthly MYR before dashboard visualisations or regression modelling, preventing mixed-unit corruption (`40` vs `6000` vs `72000`).
12. **Post-LLM skill canonicalisation (alias dictionary + `rapidfuzz`):** Normalises skill variants emitted across stateless OpenAI calls before writing to `analytics.extracted_skills`, keeping aggregations clean.
13. **Dedicated read-only role (`analytics_reader`) for Phase 5 Text-to-SQL:** Isolates LLM-generated queries strictly to `SELECT` on `analytics.*`, preventing accidental writes or schema destruction.

---

## 7. System Development Methodology

The platform follows eight sequential phases:

### Phase 0: Project Initialisation & Environment Configuration
- **Status:** Complete (schema and Docker Compose updated November 2026; `uv` virtual environment active on Python 3.14).
- **Components:** Git/GitHub, `.gitignore`, `.env`, `uv venv venv`, `docker-compose.yml` (`127.0.0.1:5434:5432` + healthcheck), `backend/db/schema.sql` (Medallion tables, indexes, and `analytics_reader` role).

### Phase 1: Data Acquisition & Ingestion (Bronze)
- **Status:** Scripts complete (pending raw file unification and path hardening in Section 11).
- **Flow:** `collector_jsearch.py` fetches 6 Malaysia data queries (`PAGES_PER_QUERY = 15`) and saves JSON files in `data/raw/jsearch/`. `uploader_jsearch.py` inserts records idempotently into `raw.jobs` via `ON CONFLICT (source_job_id, data_source) DO NOTHING`.

### Phase 2: Data Transformation & Standardisation (Silver)
- **Status:** `transformer_jsearch.py` updated for `job_state`; normalised MD5 hash and soft-delete `deduplicator.py` queued in Section 11; EDA notebook `notebooks/staging_profiling.ipynb` built.
- **Flow:** Extract structured JSearch fields, normalise employment types and 16 Malaysian states, generate normalised description hash, and execute `deduplicator.py` to flag duplicate postings without breaking Gold foreign keys.

### Phase 3: Analytics Layer Construction & LLM Feature Extraction (Gold)
- **Status:** `backend/etl/analytics/loader.py` written with OpenAI Structured Outputs (`gpt-6-luna` / configurable via `.env`); bug fix (`job_certifications` `%s` count), `is_duplicate = FALSE` filter, monthly salary normalisation, and skill canonicalisation queued in Section 11.
- **Flow:** Fetch active pending staging jobs -> single OpenAI Structured Outputs call -> fill NULL location/remote/salary gaps -> compute `monthly_salary_myr`, `seniority_level`, `work_arrangement` -> canonicalise skills -> transactional commit into `analytics.jobs` and 4 enrichment tables.

### Phase 4: Predictive Modelling & Salary Intelligence
- **Status:** Planned.
- **Target Variable:** `analytics.jobs.monthly_salary_myr` (`WHERE monthly_salary_myr IS NOT NULL`).
- **Sample-Size Gating Strategy (Avoiding Overfitting):**
  Because Malaysian postings rarely disclose salary (~10% to 20% disclosure rate), ~300 to 400 unique jobs may yield only ~40 to 80 labelled salary rows initially. Training high-variance tree ensembles (XGBoost) with dozens of skill flags on ~50 rows causes severe overfitting ($p \gg n$) and unstable SHAP explanations. Therefore:
  - **Tier 1 ($N < 150$ labelled rows):** Use regularised linear models (`Ridge`, `Lasso`, `ElasticNet`) with nested cross-validation, grouped/top-K skill counts, and market median/quartile benchmark bands.
  - **Tier 2 ($N \ge 300$ labelled rows, via recurring collections):** Graduate to **XGBoost regression + SHAP** feature attribution, outputting `models/salary_predictor.pkl`.

### Phase 5: Conversational AI Assistant Development
- **Status:** Planned.
- **Three Capabilities:**
  1. **Market Data Q&A (Text-to-SQL):** Converts natural language questions into PostgreSQL queries executed via **`analytics_reader`** (strictly `SELECT` on `analytics.*`, enforcing `SET statement_timeout = '5000ms'` and mandatory `LIMIT` clauses).
  2. **Career Advisor:** Compares a user's skill/degree profile against `analytics.extracted_skills`, `job_education_requirements`, and `monthly_salary_myr` benchmarks to suggest matching roles and skill gaps.
  3. **Job Explainer:** Summarises a selected posting's requirements, flexibility, and estimated salary positioning.

### Phase 6: REST API Development & Interactive Dashboard
- **Status:** Planned.
- **FastAPI Endpoints:** `GET /jobs`, `GET /jobs/{id}`, `GET /stats/salary`, `GET /stats/skills`, `POST /predict/salary`, `POST /chat`.
- **Streamlit Pages:** Overview, Salary Explorer (using `monthly_salary_myr`), Skills Intelligence (using canonical skills), Location Map (`job_state` & `job_city`), Salary Predictor, and AI Assistant.

### Phase 7: Deployment & Productionisation
- **Status:** Optional / Planned.
- **Consideration:** To avoid free-tier cold-start latency across separate hosted services (database + FastAPI + Streamlit), consider either bundling FastAPI routers alongside Streamlit on a single host (Railway / Render) connected to managed PostgreSQL (Neon / Supabase), or containerising via Docker Compose.

---

## 8. Testing and Validation

### 8.1 Bronze Layer Checks (`raw.jobs`)
```sql
SELECT data_source, COUNT(*) FROM raw.jobs GROUP BY data_source;
SELECT processed_at IS NULL AS unprocessed, COUNT(*) FROM raw.jobs GROUP BY unprocessed;
SELECT COUNT(*) FROM raw.jobs WHERE source_job_id IS NULL;
```

### 8.2 Silver Layer Checks (`staging.jobs`)
```sql
-- Active canonical jobs vs soft-deleted duplicates
SELECT is_duplicate, COUNT(*) FROM staging.jobs GROUP BY is_duplicate;

-- Must return 0 rows: no duplicate hashes among active staging jobs
SELECT description_hash, COUNT(*)
FROM staging.jobs
WHERE description_hash IS NOT NULL AND is_duplicate = FALSE
GROUP BY description_hash
HAVING COUNT(*) > 1;

-- State normalisation coverage
SELECT job_state, COUNT(*) FROM staging.jobs WHERE is_duplicate = FALSE GROUP BY job_state ORDER BY 2 DESC;

-- Ensure all raw records are processed
SELECT COUNT(*) FROM raw.jobs WHERE processed_at IS NULL;
```

### 8.3 Gold Layer & Security Checks (`analytics.*`)
```sql
-- Job function & seniority distribution
SELECT job_function, seniority_level, COUNT(*) FROM analytics.jobs GROUP BY 1, 2 ORDER BY 3 DESC;

-- Monthly normalised salary coverage & sanity range (flag extreme outliers outside RM 1,500 to RM 60,000)
SELECT
    COUNT(*) AS total_jobs,
    COUNT(*) FILTER (WHERE monthly_salary_myr IS NOT NULL) AS has_monthly_salary,
    ROUND(MIN(monthly_salary_myr), 0) AS min_myr,
    ROUND(AVG(monthly_salary_myr), 0) AS avg_myr,
    ROUND(MAX(monthly_salary_myr), 0) AS max_myr
FROM analytics.jobs;

-- Top 20 canonical skills
SELECT skill_name, skill_category, COUNT(*) AS job_count
FROM analytics.extracted_skills
GROUP BY skill_name, skill_category
ORDER BY job_count DESC
LIMIT 20;

-- Security check: verify analytics_reader cannot mutate data or read raw/staging
-- Run as analytics_reader: SELECT COUNT(*) FROM analytics.jobs;  -> SUCCEEDS
-- Run as analytics_reader: SELECT COUNT(*) FROM raw.jobs;        -> MUST FAIL (permission denied)
-- Run as analytics_reader: DELETE FROM analytics.jobs;           -> MUST FAIL (permission denied)
```

---

## 9. Results and Evaluation

> Snapshot prior to executing the Section 11 rebuild and OpenAI extraction pass.

| Metric | Value | Notes |
|---|---|---|
| Raw JSearch JSON (Oct 2026) | 440 jobs | Stored in `data/raw/jsearch/` (6 files) |
| Raw JSearch JSON (Sep 2026) | 264 jobs | Currently in `data/raw/serpapi/jsearch/` (6 files; to move to `data/raw/jsearch/`) |
| Combined Raw JSearch Archive | 704 jobs | Before cross-run deduplication |
| Historical SerpApi Archive | 191 jobs | 110 MY + 81 Global in `data/raw/serpapi/` (archived, not ingested) |
| Active Staging Records | TBC | Pending DB rebuild (`port 5434`) and Section 11 script fixes |
| Gold Analytics Records | TBC | Pending `backend/etl/analytics/loader.py` test and full run |
| Monthly Salary Coverage | TBC | Baseline staging API disclosure low; expected boost via OpenAI description extraction |
| ML Model Evaluation | TBC | Phase 4 planned once Gold dataset is populated |

---

## 10. Limitations and Future Work

### Current Limitations

| Limitation | Impact & Mitigation |
|---|---|
| **Limited sample size (~704 raw JSearch records)** | After deduplication and ~10% to 20% salary disclosure, labelled training rows are scarce. Mitigated in Phase 4 via sample-size gating (regularised linear models before XGBoost). |
| **Low structured salary disclosure in Malaysia** | Many employers omit salary ranges even inside descriptions (`monthly_salary_myr` stays `NULL` when absent). |
| **Single active API source (JSearch)** | May reflect Google Jobs aggregator indexing biases until additional local boards are added. |
| **LLM extraction variability** | OpenAI models can still misread edge cases (e.g. mistaking a regional HQ in Singapore/KL for the role's office). Mitigated via strict Pydantic schemas, controlled vocabularies, and post-run spot checks. |
| **Model & gateway verification (`gpt-6-luna`)** | `.env` currently configures `OPENAI_API_KEY_MODEL=gpt-6-luna` without `OPENAI_BASE_URL`. Must validate `--limit 5` on `client.beta.chat.completions.parse` before full batch execution. |
| **Snapshot collection window** | Reflects September and October 2026 snapshots rather than a continuous daily feed. |

### Future Work

- **Automated recurring ingestion:** Weekly scheduled job collection writing operational metrics to `public.pipeline_logs`.
- **Re-enable multi-source ETL:** Restore/update SerpApi and add direct Malaysian board connectors (JobStreet, LinkedIn, Jobstore).
- **Semantic skill clustering:** Use `sentence-transformers` embeddings to link closely related tools and skills in Career Advisor recommendations.
- **Expanded ML benchmark dataset:** Accumulate 300+ labelled salary records to unlock full XGBoost + SHAP salary modelling.
- **Historical trend analytics:** Leverage `first_seen_at`, `last_seen_at`, and `date_posted` to analyse hiring velocity and role duration.

---

## 11. Build Status

### Component Status Table

| Phase | Component | Status | Notes |
|---|---|---|---|
| 0 | Environment (`uv` + `venv`, Python 3.14) | ✅ Complete | Fresh `venv` active with all dependencies |
| 0 | `docker-compose.yml` | ✅ Updated | Bound to `127.0.0.1:5434:5432` with healthcheck |
| 0 | `backend/db/schema.sql` | ✅ Updated | Added `is_duplicate`, `duplicate_of`, `first_seen_at`, `last_seen_at`, `monthly_salary_*`, `is_salary_estimated`, `analytics.model_scans`, indexes, `ON DELETE CASCADE`, `UNIQUE` constraints, and `analytics_reader` role |
| 0 | `docs/project_documentation.md` | ✅ Updated | Synchronised single source of truth |
| 1 | `backend/etl/raw/collector_jsearch.py` | ✅ Updated | File paths anchored to `PROJECT_ROOT` |
| 1 | `backend/etl/raw/uploader_jsearch.py` | ✅ Updated | File paths anchored to `PROJECT_ROOT` |
| 2 | `backend/etl/staging/transformer_jsearch.py` | ✅ Updated | Normalised whitespace/case MD5 hashing, location-based state fallback, explicit `is_duplicate = FALSE` |
| 2 | `backend/etl/staging/deduplicator.py` | ✅ Updated | Rewritten to window-based soft-delete preserving Gold FKs |
| 2 | `notebooks/staging_profiling.ipynb` | ✅ Updated | Cleaned SQL query without duplicate column |
| 3 | `backend/llm/openai_client.py` | ✅ Complete | Shared `.env`-driven OpenAI wrapper with model aliases (`fast`/`reasoning`), allowlist guard, reasoning control, Langfuse tracing & FinOps telemetry |
| 3 | `backend/etl/analytics/loader.py` | ✅ Updated | Uses `backend/llm/openai_client.py` (`gpt-4.1-mini` default, `--reasoning-effort`), `analytics.model_scans` audit logging, `--rescan-id`/`--scan-only` flags, monthly salary & skill canonicalisation |
| 3 | `backend/benchmarks/baseline_v1/loader_v1.py` | ✅ Complete | Unoptimised `v1-verbose` baseline replica (`gpt-6-luna` default reasoning) for FinOps Before-vs-After benchmarking |
| 3 | `backend/benchmarks/api_comparison/` | ✅ Complete | In-process 3-way benchmark runner (`run_3way_benchmark.py`), read-only comparator (`compare_runs.py`), JSON exports (`results/`), and `comparison_analysis.ipynb` |
| 3 | `archive/legacy_dashboards/visualizer/app.py` | ✅ Complete | Interactive Streamlit table explorer covering Bronze, Silver, Gold, 360-degree view, and FinOps token audit |
| 3 | `notebooks/analytics_verification.ipynb` | ✅ Updated | Gold layer verification explorer including Section 9 (`analytics.model_scans` audit & efficiency benchmark) |
| 4 | `models/salary_predictor.py` | ⏳ Not started | Sample-size-gated regression pipeline |
| 5 | AI chat assistant | ⏳ Not started | Uses `analytics_reader` read-only role |
| 6 | FastAPI & Streamlit | ⏳ Not started | REST API + dashboard |
| 7 | Deployment | ⏳ Optional | |

---

### Code Adjustments Required (Handoff Checklist for Next Model / Developer)

Apply these 8 adjustments in order before running the full pipeline:

1. **`backend/etl/analytics/loader.py` (Critical bug fix + Gold upgrades):**
   - **Fix `analytics.job_certifications` SQL placeholder bug (lines 463 to 467):** The `INSERT` names 4 columns `(job_id, certification_name, requirement_type, extraction_source)` and passes a 4-tuple, but `VALUES (%s, %s, %s, %s, %s)` has **5** `%s` placeholders. Change to `VALUES (%s, %s, %s, %s)`.
   - **Filter soft-deleted staging rows in `fetch_pending_jobs()` (lines 387 to 395):** Change `WHERE a.id IS NULL` to `WHERE a.id IS NULL AND s.is_duplicate = FALSE`.
   - **Add canonical monthly salary normalisation:** In `build_analytics_row()`, convert `job_min_salary` and `job_max_salary` using `job_salary_period` (`MONTH`: `* 1`, `YEAR`: `/ 12`, `HOUR`: `* 160`) into `monthly_salary_min` and `monthly_salary_max`. Set `monthly_salary_myr` to the midpoint when both bounds exist (`is_salary_estimated = FALSE`), or the single non-NULL bound (`is_salary_estimated = TRUE`, or `TRUE` when converted from `YEAR`/`HOUR`). Include all 4 new columns in `insert_job_and_enrichments()`.
   - **Add deterministic skill canonicalisation + conflict guard:** Normalise `skill_name` through a canonical alias dictionary plus `rapidfuzz` similarity check before inserting, and add `ON CONFLICT (job_id, skill_name) DO NOTHING` on the `analytics.extracted_skills` insert.
   - **Test OpenAI endpoint:** Run `--limit 5` to confirm `gpt-6-luna` (or `gpt-4o-mini` via `--model`) succeeds against `client.beta.chat.completions.parse`.

2. **`backend/etl/staging/deduplicator.py` (Prevent FK Deadlocks):**
   - Replace the hard `DELETE FROM staging.jobs` block (lines 53 to 64) with the window-function soft-delete `UPDATE` shown in Section 3.3: prioritise rows already linked in `analytics.jobs` first, then `date_posted DESC NULLS LAST, id ASC`, update winner `last_seen_at` and `date_posted`, and set `is_duplicate = TRUE, duplicate_of = winner_id` on non-winners.

3. **`backend/etl/staging/transformer_jsearch.py` (Resilient Description Hashing):**
   - Update `generate_description_hash()` (lines 66 to 75) to normalise case and whitespace before hashing: `re.sub(r"\s+", " ", job_description.lower()).strip()`.

4. **`backend/etl/raw/collector_jsearch.py` & `backend/etl/raw/uploader_jsearch.py` (Root-Anchored Paths):**
   - Replace hardcoded `"data/raw/jsearch"` (line 33 of collector, line 8 of uploader) with `PROJECT_ROOT = Path(__file__).resolve().parents[2]` and `RAW_DATA_FOLDER = PROJECT_ROOT / "raw_data" / "jsearch"` so scripts run reliably from the project root or any working directory.

5. **Unify September & October JSearch Archives (`data/raw/`):**
   - Move the 6 September JSearch JSON files (`264 jobs`) from `data/raw/serpapi/jsearch/` into `data/raw/jsearch/` so `uploader_jsearch.py` ingests all 704 JSearch records cleanly.

6. **`notebooks/staging_profiling.ipynb` (Eliminate Duplicate Column):**
   - Update Cell 1 SQL (lines 48 to 55) from `SELECT s.*, r.raw_json->>'job_state' AS job_state FROM staging.jobs s JOIN raw.jobs r ...` to `SELECT s.* FROM staging.jobs s WHERE s.is_duplicate = FALSE ORDER BY s.id` so `job_state` is not loaded twice.

7. **`requirements.txt` (Clean Dependencies):**
   - Remove unused `tensorflow` (line 13) so `uv pip install -r requirements.txt` remains fast and compatible with Python 3.14+.

8. **Rebuild PostgreSQL and Verify End-to-End (Git Bash from project root):**
   ```bash
   docker-compose down
   docker-compose up -d
   tr -d '\r' < backend/db/schema.sql | docker exec -i jobmarket_db psql -U postgres -d jobmarket
   source venv/Scripts/activate
   python backend/etl/raw/uploader_jsearch.py
   python backend/etl/staging/transformer_jsearch.py
   python backend/etl/staging/deduplicator.py
   python backend/etl/analytics/loader.py --limit 5
   ```

---

## 12. Installation and Usage

### Prerequisites

- Windows OS with Git Bash (from Git for Windows)
- Docker Desktop installed and running
- Python 3.14+ installed (`uv` installed for fast environment management)
- VS Code and pgAdmin 4 (optional GUI)

### First-Time Setup

```bash
# 1. Clone and enter project root
git clone https://github.com/munifhaikal/malaysia-job-market-analytics.git
cd malaysia-job-market-analytics

# 2. Create and activate virtual environment using uv
uv venv venv
source venv/Scripts/activate

# 3. Install dependencies
uv pip install -r requirements.txt

# 4. Configure .env (see Appendix D for variables; DB_PORT=5434)

# 5. Start PostgreSQL container and wait for healthy state
docker-compose up -d

# 6. Apply schema (creates schemas, tables, indexes, and analytics_reader role)
tr -d '\r' < backend/db/schema.sql | docker exec -i jobmarket_db psql -U postgres -d jobmarket

# 7. Verify tables
docker exec -it jobmarket_db psql -U postgres -d jobmarket -c "\dt raw.* staging.* analytics.*"
```

### Running the Pipeline (From Project Root)

```bash
source venv/Scripts/activate

# Phase 1: Optional fresh collection, then upload local JSON archive
python backend/etl/raw/collector_jsearch.py
python backend/etl/raw/uploader_jsearch.py

# Phase 2: Transform unprocessed raw records and soft-deduplicate
python backend/etl/staging/transformer_jsearch.py
python backend/etl/staging/deduplicator.py

# Phase 3: Test on 5 jobs first, inspect output, then run full Gold extraction
python backend/etl/analytics/loader.py --limit 5
python backend/etl/analytics/loader.py

# Or run upload -> transform -> dedup in one go
python backend/etl/run_pipeline.py
```

### Running the Dashboards (From Project Root)

```bash
streamlit run frontend/explorer/app.py --server.port 8501   # Market Explorer
streamlit run frontend/admin/app.py --server.port 8502      # Ops Console
```

### Viewing Data in pgAdmin 4

1. Open pgAdmin 4 -> Register Server.
2. Host: `localhost` (or `127.0.0.1`), Port: **`5434`**, Maintenance database: `jobmarket`, Username: `postgres`, Password: the `DB_PASSWORD` from your `.env`.
3. Browse: `Servers -> jobmarket -> Schemas -> staging / analytics -> Tables`.

---

## 13. Appendices

### A: Script Reference

| Script | Path | Preferred Invocation (after Task 4) | Purpose |
|---|---|---|---|
| `collector_jsearch.py` | `backend/etl/raw/collector_jsearch.py` | `python backend/etl/raw/collector_jsearch.py` | Collect JSearch API results to JSON archive |
| `uploader_jsearch.py` | `backend/etl/raw/uploader_jsearch.py` | `python backend/etl/raw/uploader_jsearch.py` | Load JSON files into `raw.jobs` idempotently |
| `transformer_jsearch.py` | `backend/etl/staging/transformer_jsearch.py` | `python backend/etl/staging/transformer_jsearch.py` | Clean & normalise `raw.jobs` -> `staging.jobs` |
| `deduplicator.py` | `backend/etl/staging/deduplicator.py` | `python backend/etl/staging/deduplicator.py` | Soft-delete duplicate `description_hash` rows |
| `loader.py` | `backend/etl/analytics/loader.py` | `python backend/etl/analytics/loader.py [--limit N] [--delay S] [--model M]` | OpenAI extraction + salary normalisation -> `analytics.*` |
| `api_data_viewer.py` | `backend/tools/api_data_viewer.py` | `python backend/tools/api_data_viewer.py` | Ad-hoc inspection of a raw JSearch API page |

---

### B: API Endpoint Reference (Planned for Phase 6)

| Method | Endpoint | Status | Purpose |
|---|---|---|---|
| GET | `/jobs` | Planned | Paginated list of analytics jobs with filters |
| GET | `/jobs/{id}` | Planned | Full job details with skills, education, experience, certifications |
| GET | `/stats/salary` | Planned | Normalised `monthly_salary_myr` statistics by role, state, seniority |
| GET | `/stats/skills` | Planned | Ranked skill demand per job function |
| POST | `/predict/salary` | Planned | Predicted monthly MYR salary from Phase 4 model |
| POST | `/chat` | Planned | Conversational AI assistant endpoint (uses `analytics_reader`) |

---

### C: Startup Checklist

Every development session:
```
1. Open Docker Desktop and wait for engine startup.
2. Open VS Code integrated terminal (Git Bash) at project root.
3. Start database:        docker-compose up -d
4. Activate environment:  source venv/Scripts/activate
5. Confirm DB health:     docker exec -it jobmarket_db psql -U postgres -d jobmarket -c "\dt analytics.*"
```

End of session:
```bash
docker-compose down    # Stops container; data persists safely in postgres_data volume.
```

---

### D: Environment Variables

File location: `c:\Users\munif\Desktop\My Projects\malaysia-job-market-analytics\.env`

| Variable | Example / Configured Value | Notes |
|---|---|---|
| `DB_HOST` | `localhost` | Local Docker PostgreSQL host |
| `DB_PORT` | `5434` | Maps to container port `5432` (avoids conflicts on `5432`/`5433`) |
| `DB_NAME` | `jobmarket` | PostgreSQL database name |
| `DB_USER` | `postgres` | Administrative ETL database user |
| `DB_PASSWORD` | `<your-password>` | Container superuser password |
| `DB_READONLY_USER` | `analytics_reader` | Dedicated read-only user for Phase 5 Text-to-SQL |
| `DB_READONLY_PASSWORD` | `<your-password>` | Created in `backend/db/schema.sql`; change before public deployment |
| `JSEARCH_API_KEY` | *(secret)* | Active RapidAPI / OpenWebNinja key |
| `OPENAI_API_KEY` | *(secret `sk-proj-...`)* | Active OpenAI API key for Phase 3 & Phase 5 |
| `OPENAI_API_KEY_MODEL` | `gpt-6-luna` | Default model read by `loader.py` |
| `OPENAI_MODEL` | *(optional)* | Highest-precedence env override for OpenAI model name |
| `OPENAI_BASE_URL` | *(optional)* | Custom OpenAI-compatible gateway URL if required |
| `SERPAPI_KEY` | *(archived)* | Retained in `.env`; unused in active JSearch-only flow |

> [!CAUTION]
> Never commit `.env` to Git. Keep `DB_PASSWORD`, `DB_READONLY_PASSWORD`, and API keys strictly outside version control.

---

### E: Glossary

| Term | Definition |
|---|---|
| **Medallion Architecture** | Data engineering structure separating Bronze (`raw`), Silver (`staging`), and Gold (`analytics`) layers for auditability and safe reprocessing. |
| **JSONB** | PostgreSQL binary JSON type supporting fast key lookups (`->>`) and indexing without string re-parsing. |
| **Soft-delete deduplication** | Flagging redundant staging records (`is_duplicate = TRUE`, `duplicate_of = winner_id`) instead of hard-deleting them, preserving Gold foreign keys and tracking posting lifespan. |
| **description_hash** | 32-char MD5 digest of whitespace-normalised, lowercased job description text used to detect duplicate postings. |
| **monthly_salary_myr** | Canonical monthly MYR salary figure normalised from `MONTH`, `YEAR`, and `HOUR` periods for consistent charts and ML training. |
| **is_salary_estimated** | Boolean distinguishing dual-bound monthly salaries (`FALSE`) from one-sided or period-converted figures (`TRUE`). |
| **Structured Outputs** | OpenAI API feature enforcing a strict Pydantic JSON schema on model responses. |
| **analytics_reader** | Restricted PostgreSQL role granted `SELECT`-only access on `analytics.*` for safe Phase 5 Text-to-SQL execution. |
| **uv** | Fast Rust-based Python virtual environment and package manager used via `uv venv` and `uv pip install`. |
| **SHAP** | SHapley Additive exPlanations, measuring individual feature contributions to ML model predictions. |
