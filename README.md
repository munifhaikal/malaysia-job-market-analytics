# Malaysia Job Market Analytics

Collects Malaysian data/AI job postings (JSearch), cleans them through a Bronze → Silver → Gold
PostgreSQL pipeline, extracts skills and requirements with an LLM, and shows the results in two
Streamlit dashboards.

## Project layout

```
malaysia-job-market-analytics/
├── backend/                 Data side: pipeline, LLM client, database, benchmarks
│   ├── etl/                 raw/ (collect + upload), staging/ (transform + dedup), analytics/ (LLM extraction)
│   ├── llm/                 Shared OpenAI client (model aliases, Langfuse, cost telemetry)
│   ├── db/schema.sql        Schemas, tables, views and the read-only analytics_reader role
│   ├── benchmarks/          LLM extraction benchmarks (api_comparison/, baseline_v1/)
│   └── tools/               Small helper scripts
├── frontend/                Streamlit apps (see frontend/README.md)
│   ├── explorer/            Market Explorer (public, read-only), port 8501
│   ├── admin/               Ops Console (pipeline, data quality, LLM cost), port 8502
│   └── shared/              DB access, queries, theme and page components used by both
├── data/raw/                Raw JSON backups from the APIs (not in Git)
├── notebooks/               Profiling and verification notebooks
├── docs/                    Full project documentation
├── logs/                    Runtime logs (not in Git)
├── docker-compose.yml       Local PostgreSQL 15 on 127.0.0.1:5434
└── requirements.txt
```

## Quick start (Windows, Git Bash, from the project root)

```bash
uv venv venv && source venv/Scripts/activate
uv pip install -r requirements.txt
docker-compose up -d
tr -d '\r' < backend/db/schema.sql | docker exec -i jobmarket_db psql -U postgres -d jobmarket
```

`.env` (project root) needs the DB settings (`DB_HOST`, `DB_PORT=5434`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`),
`EXPLORER_DB_PASSWORD` for the Market Explorer, `JSEARCH_API_KEY` and `OPENAI_API_KEY`.

## Running

Always run from the project root.

```bash
# Pipeline
python backend/etl/raw/collector_jsearch.py          # fetch new postings into data/raw/jsearch/
python backend/etl/run_pipeline.py                   # upload -> transform -> dedup
python backend/etl/analytics/loader.py --limit 5     # LLM extraction into the Gold layer

# Dashboards
streamlit run frontend/explorer/app.py --server.port 8501
streamlit run frontend/admin/app.py --server.port 8502
```

More detail: [docs/project_documentation.md](docs/project_documentation.md) and [frontend/README.md](frontend/README.md).
