# Malaysia Data & AI Job Market Analytics

**What do employers in Malaysia actually ask for in data and AI jobs?**

Job ads are long, inconsistent and written in free text, so it is hard for a student or job seeker to
see the pattern across hundreds of them. This project collects real Malaysian job postings, cleans and
deduplicates them in a PostgreSQL pipeline, uses an LLM to turn each job description into structured
data (skills, experience, degree, certifications, fresh-graduate friendliness), and presents the results
in an interactive dashboard.

## Purpose

Most advice about "what to learn for a data job" is generic or based on other countries. A fresh graduate
in Malaysia who wants to know what local employers expect has to read job ads one by one. This project
does that reading at scale and turns it into evidence.

**Who it is for**

- **Fresh graduates and students** deciding which skills to learn and which roles are realistic to apply for
- **Career switchers** checking how far their current skills are from a data or AI role
- **Lecturers, bootcamps and course designers** checking whether their syllabus matches what employers ask for

**Questions it answers**

- Which data and AI roles are being hired for, and where in Malaysia?
- Which skills does each role ask for, and which are required versus nice to have?
- Which skills tend to be asked for together (for example, what else do Python jobs want)?
- How much experience, which degree and which certifications are expected?
- How many jobs are open to fresh graduates?

**What a visitor can decide from it:** which two or three skills to prioritise for a target role, which roles
are friendlier to fresh graduates, and where the jobs are, based on real postings rather than guesswork.

## Why I built this

I am entering the data field in Malaysia myself, and I wanted an evidence-based answer to "what should I learn
next?" Building it was also a way to practise the full data lifecycle on real, messy data: collecting from an
API, designing a warehouse, using an LLM for information extraction, and presenting results honestly.

![Market Explorer: market snapshot](docs/images/explorer-market-snapshot.jpg)

## What the data shows

From **261 data and AI postings in Malaysia** (posted Aug to Oct 2026, data as of 30 Nov 2026):

| Finding | Number |
|---|---|
| Postings that ask for **Python** | 61% |
| Postings that ask for **SQL** | 41% |
| Most common role | **AI Engineer** (31% of postings) |
| Jobs in **Kuala Lumpur or Selangor** (of 200 with a known state) | 83% |
| Postings open to **fresh graduates** (of 170 that say either way) | 12% |
| Postings that explicitly mention **hybrid or remote** work | 15% |

Skill needs differ sharply by role. For example, Reporting appears in 85% of Business Intelligence Analyst
postings but only 5% of AI Engineer postings, while AI Agents appear in 41% of AI Engineer postings.

> These numbers describe a sample of postings returned by one job-listing API, not the whole Malaysian
> market. Every chart in the dashboard shows how many jobs it is based on.

![Skills by role](docs/images/explorer-skills.jpg)

## How it works

```
JSearch API ──► Bronze: raw.jobs ──► Silver: staging.jobs ──► Gold: analytics.*  ──► Streamlit apps
 (6 queries)    raw JSON as-is        cleaned, standardised,     LLM-extracted skills,     Market Explorer (public)
                                      deduplicated               requirements, education   Ops Console (internal)
```

1. **Collect.** `backend/etl/raw/collector_jsearch.py` runs six searches (data analyst, data scientist,
   data engineer, ML engineer, business intelligence, AI engineer) with retries and backoff, and keeps a
   JSON backup of every run.
2. **Bronze (`raw`).** Raw API responses are stored untouched in PostgreSQL as JSONB.
3. **Silver (`staging`).** Fields are standardised (locations mapped to Malaysian states, salary periods
   converted to monthly ringgit) and duplicates are removed. JSearch job IDs are not stable between runs,
   so deduplication uses a hash of the job description: 1,223 collected postings became 974 unique jobs.
4. **Gold (`analytics`).** An OpenAI model reads each description and returns structured JSON validated by
   Pydantic. Skill names are normalised with an alias map and fuzzy matching (rapidfuzz), so
   *Power BI* and *PowerBI* count as one skill, and each skill gets one category.
5. **Apps.** Two Streamlit apps read from the Gold layer (see below).

Every pipeline stage writes to a `pipeline_logs` table, and LLM token usage and cost are recorded per scan
(with optional Langfuse tracing), so cost and coverage can be monitored.

## Two dashboards

| | Market Explorer | Ops Console |
|---|---|---|
| For | Job seekers, students, recruiters | The developer |
| Shows | Market snapshot, skills by role, skills asked for together, experience and degree requirements, salary (only where enough data exists), job search | Pipeline health, row counts per layer, record inspector, LLM extraction cost and coverage, collection planning |
| Database access | Read-only `analytics_reader` role, `analytics` schema only | Full access |
| Port | 8501 | 8502 |

![Ops Console: pipeline health](docs/images/ops-health.jpg)

## Tech stack

- **Data and storage:** Python, pandas, PostgreSQL 15 (Docker), SQLAlchemy, psycopg2
- **LLM extraction:** OpenAI API with Pydantic structured outputs, rapidfuzz, Langfuse for tracing
- **Dashboards:** Streamlit, Plotly
- **Source:** JSearch job-listing API (RapidAPI), which aggregates listings from boards such as LinkedIn and Hiredly

## Run it locally

Requirements: Python 3.11+, Docker, a JSearch (RapidAPI) key and an OpenAI API key.

```bash
# 1. Install
python -m venv venv
source venv/Scripts/activate        # Windows Git Bash; on macOS/Linux: source venv/bin/activate
pip install -r requirements.txt

# 2. Configure: copy the template and fill in your own keys and passwords
cp .env.example .env                # set DB_PASSWORD, EXPLORER_DB_PASSWORD, JSEARCH_API_KEY, OPENAI_API_KEY

# 3. Start PostgreSQL (uses DB_PASSWORD from .env) and create the schemas
docker-compose up -d
tr -d '\r' < backend/db/schema.sql | docker exec -i jobmarket_db psql -U postgres -d jobmarket
# The read-only role is created with a placeholder password; set it to your EXPLORER_DB_PASSWORD:
docker exec -it jobmarket_db psql -U postgres -d jobmarket -c "ALTER ROLE analytics_reader PASSWORD '<your-password>';"

# 4. Run the pipeline (always from the project root)
python backend/etl/raw/collector_jsearch.py        # collect postings
python backend/etl/run_pipeline.py                 # load -> standardise -> deduplicate
python backend/etl/analytics/loader.py --limit 5   # LLM extraction (try a few jobs first; this costs API credits)

# 5. Open the dashboards
streamlit run frontend/explorer/app.py --server.port 8501
streamlit run frontend/admin/app.py --server.port 8502
```

## Project structure

```
backend/
  etl/raw/          collect from JSearch, load raw JSON
  etl/staging/      standardise and deduplicate
  etl/analytics/    LLM extraction into the Gold layer
  llm/              shared OpenAI client (model aliases, cost tracking, Langfuse)
  db/schema.sql     schemas, tables, views and the read-only role
  benchmarks/       LLM extraction comparisons
frontend/
  explorer/         Market Explorer (public, read-only)
  admin/            Ops Console
  shared/           database access, queries, theme and page components
notebooks/          data profiling and verification
docs/               full project documentation
```

More detail: [docs/project_documentation.md](docs/project_documentation.md) and [frontend/README.md](frontend/README.md).

## What I learned / skills demonstrated

- **Data engineering:** a Bronze/Silver/Gold (medallion) pipeline in PostgreSQL, idempotent loads, run logging,
  and deduplication when the source's own IDs turned out to be unreliable
- **Applied LLMs:** structured extraction with Pydantic schemas, normalising messy skill names with alias maps
  and fuzzy matching, and tracking token cost per model to choose a cheaper model for bulk runs
- **Data quality and honesty:** showing sample sizes on every chart, hiding groups with too little data, and
  documenting limits (for example, that salary data is too thin to model)
- **Security basics:** secrets kept in `.env`, a read-only database role for the public dashboard
- **Product thinking:** splitting one cluttered dashboard into a public explorer and an internal ops console
  for two different audiences

## Limitations

- **Small sample from one source.** Results come from a few hundred postings returned by JSearch, collected
  in three runs (Sep, Oct and Nov 2026), not a continuous feed or the full market.
- **Salary data is thin.** JSearch returns no structured salary for Malaysian postings, and only about 3.5% of
  descriptions mention a ringgit figure, so the salary page shows little and a salary model was not built.
- **Not every job is enriched yet.** LLM extraction has run on part of the collected jobs; the rest are
  waiting for the next extraction run.
- **LLM extraction can be wrong.** It is constrained by schemas and controlled vocabularies and spot-checked,
  but there is no large hand-labelled accuracy test yet.
- **Work arrangement defaults to on-site** when a posting doesn't mention hybrid or remote work.
- **Runs locally.** The dashboards need the local PostgreSQL database; there is no public deployment yet.

## Next steps

- Publish the Market Explorer online using a read-only data snapshot
- A "check my skills" feature: compare your skills with what a target role asks for
- Add more Malaysian job sources and schedule regular collection
- Build a labelled test set to measure extraction accuracy
