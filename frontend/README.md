# Dashboards

Two Streamlit apps on one shared layer.

| App | Audience | Port | Database role |
|---|---|---|---|
| **Market Explorer** (`explorer/`) | Job seekers, students, recruiters | 8501 | `analytics_reader` (read-only, `analytics` schema only) |
| **Ops Console** (`admin/`) | You: monitoring, QA, LLM cost, planning | 8502 | `DB_USER` from `.env` |

Run from the project root:

```powershell
streamlit run frontend/explorer/app.py --server.port 8501
streamlit run frontend/admin/app.py --server.port 8502
```

`.env` needs `DB_PASSWORD` (Ops Console) and `EXPLORER_DB_PASSWORD` (Explorer, default role
`analytics_reader` created by `backend/db/schema.sql`).

## Layout

```
frontend/
  shared/        db.py (role-aware engine + cached query_df), queries.py (named queries),
                 theme.py (accent, colours, Plotly style, number formats), components.py (page template)
  explorer/      app.py, data.py (global filters), app_pages/{snapshot,skills,roles,salary,job_search}.py
  admin/         app.py, ops.py (cost maths, background jobs), jobs.py (job CLI), lab.py, widgets.py,
                 app_pages/{health,pipeline,data_layers,llm,planning,inspector}.py
```

Rules:

- The Explorer never imports `backend/etl/` or `backend/llm/`, and reads through `analytics.v_market_jobs`
  (non-duplicate Gold jobs, `in_scope` = categorised role and Malaysian posting).
- Every page: title + one-line subtitle, filters, up to 4 KPIs, 2-column chart cards whose caption carries
  `n = X jobs`, detail table in an expander. One accent colour (`#6366f1`); colour only encodes status
  (Ops) or role (Explorer).
- Long Ops jobs (collect, ETL, backlog extraction) run as `python -m frontend.admin.jobs ...`
  subprocesses; logs go to `logs/dashboard_jobs/` and each stage still writes `public.pipeline_logs`.
