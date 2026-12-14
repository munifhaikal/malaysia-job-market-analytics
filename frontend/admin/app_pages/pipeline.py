"""Pipeline: run stages in the background, run history, maintenance."""

import contextlib
import io
import os

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.admin.widgets import jobs_panel, start_job
from frontend.shared import db, queries
from frontend.shared.components import (
    Kpi, chart_card, data_table, empty_state, kpi_row, page_header, show_chart,
)
from frontend.shared.theme import STATUS, fmt_int, fmt_pct

page_header("Pipeline", "Collect postings and run the ETL stages as background jobs, then check how runs went.")

tab_run, tab_hist, tab_maint = st.tabs(
    ["Run", "Run history", "Maintenance"], key="pl_tabs", on_change="rerun"
)


if tab_run.open:
    with tab_run:
        counts = queries.pipeline_counts()
        api_key_ok = bool(os.getenv("JSEARCH_API_KEY"))
        kpi_row([
            Kpi("JSearch API key", "Configured" if api_key_ok else "Missing"),
            Kpi("Raw postings", fmt_int(counts["raw_total"])),
            Kpi("Raw not standardised", fmt_int(counts["raw_pending"])),
            Kpi("Active jobs awaiting extraction", fmt_int(counts["unscanned"])),
        ])
        st.space("small")

        left, right = st.columns([1.15, 1])
        with left:
            with st.container(border=True):
                st.markdown("**Collect new postings (JSearch API)**")
                st.caption("Saves raw JSON backups into `data/raw/jsearch/`. 1 page = 1 API call ≈ 10 postings.")
                from backend.etl.raw.collector_jsearch import SEARCH_QUERIES

                with st.form("collect_form", border=False):
                    preset = st.multiselect("Search queries", SEARCH_QUERIES,
                                            default=SEARCH_QUERIES[:1], key="col_q")
                    custom = st.text_area("Extra queries (one per line)", height=68, key="col_custom",
                                          placeholder="analytics engineer Malaysia")
                    a, b, c = st.columns(3)
                    pages = a.number_input("Pages per query", 1, 30, 3, key="col_pages")
                    max_calls = b.number_input("API call cap", 1, 250, 20, key="col_cap")
                    delay = c.number_input("Delay between calls (s)", 1, 10, 7, key="col_delay")
                    d, e = st.columns(2)
                    date_posted = d.selectbox("Date posted", ["all", "today", "3days", "week", "month"],
                                              key="col_date")
                    emp = e.multiselect("Employment types", ["FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"],
                                        key="col_emp")
                    then_etl = st.checkbox("Then standardise and deduplicate (no LLM cost)", key="col_etl")
                    go = st.form_submit_button("Start collection", type="primary",
                                               disabled=not api_key_ok, icon=":material/cloud_download:")
                if go:
                    qs = list(dict.fromkeys(
                        list(preset) + [q.strip() for q in custom.splitlines() if q.strip()]
                    ))
                    if not qs:
                        st.warning("Pick at least one query.")
                    else:
                        args = sum((["--query", q] for q in qs), [])
                        args += ["--pages", str(pages), "--max-calls", str(max_calls),
                                 "--delay", str(delay), "--date-posted", date_posted]
                        args += sum((["--employment-type", t] for t in emp), [])
                        if then_etl:
                            args.append("--then-etl")
                        start_job("collect", f"Collect {len(qs)} quer{'y' if len(qs) == 1 else 'ies'} "
                                          f"(≤{min(len(qs) * pages, max_calls)} calls)", args)

        with right:
            with st.container(border=True):
                st.markdown("**ETL stages (no LLM cost)**")
                st.caption("Idempotent: safe to re-run. Each stage writes a row to `pipeline_logs`.")
                r1, r2 = st.columns(2)
                if r1.button("Load raw JSON", width="stretch", icon=":material/upload:"):
                    start_job("etl", "Load raw JSON", ["--upload"])
                if r2.button("Standardise", width="stretch", icon=":material/rule:"):
                    start_job("etl", "Standardise", ["--transform"])
                r3, r4 = st.columns(2)
                if r3.button("Deduplicate", width="stretch", icon=":material/filter_alt:"):
                    start_job("etl", "Deduplicate", ["--dedup"])
                if r4.button("Run all three", type="primary", width="stretch", icon=":material/play_arrow:"):
                    start_job("etl", "Load + standardise + deduplicate", ["--upload", "--transform", "--dedup"])
                st.caption("LLM extraction runs from the **LLM extraction** page.")
            jobs_panel(("collect", "etl"), key="pl_jobs")


# ---------------------------------------------------------------------------
# Run history
# ---------------------------------------------------------------------------
if tab_hist.open:
    with tab_hist:
        logs = queries.pipeline_logs(1000)
        if logs.empty:
            empty_state("No runs logged in `public.pipeline_logs` yet.")
        else:
            f1, f2, f3 = st.columns(3)
            sel_stage = f1.multiselect("Stage", sorted(logs["stage"].dropna().unique()), key="hist_stage")
            sel_status = f2.multiselect("Status", sorted(logs["status"].dropna().unique()), key="hist_status")
            search = f3.text_input("Search query or error", key="hist_search")
            df = logs
            if sel_stage:
                df = df[df["stage"].isin(sel_stage)]
            if sel_status:
                df = df[df["status"].isin(sel_status)]
            if search:
                m = df["search_query"].fillna("").str.contains(search, case=False, regex=False) | \
                    df["error_message"].fillna("").str.contains(search, case=False, regex=False)
                df = df[m]

            ok = int((df["status"] == "success").sum())
            kpi_row([
                Kpi("Runs", fmt_int(len(df))),
                Kpi("Success rate", fmt_pct(100 * ok / len(df) if len(df) else None)),
                Kpi("Rows staged (all runs)", fmt_int(df["staging_inserted"].fillna(0).sum()),
                    help="Per-stage counts are shown separately; they are not summed across stages."),
                Kpi("Jobs enriched (all runs)", fmt_int(df["analytics_inserted"].fillna(0).sum())),
            ])
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Runs by stage and outcome", n=len(df), unit="runs"):
                    agg = df.assign(status=df["status"].fillna("unknown")) \
                        .groupby(["stage", "status"], as_index=False).size()
                    fig = px.bar(agg, x="size", y="stage", color="status", orientation="h",
                                 color_discrete_map=STATUS, labels={"size": "Runs", "stage": ""})
                    show_chart(fig, height=280)
            with c2:
                with chart_card("Rows written per day, by stage", note="raw / staged / enriched kept apart"):
                    daily = df.assign(day=pd.to_datetime(df["run_at"]).dt.date).groupby("day", as_index=False)[
                        ["raw_inserted", "staging_inserted", "analytics_inserted"]].sum()
                    long = daily.melt("day", var_name="metric", value_name="rows")
                    long["metric"] = long["metric"].map({"raw_inserted": "Raw loaded",
                                                         "staging_inserted": "Standardised",
                                                         "analytics_inserted": "Enriched"})
                    fig = px.bar(long, x="day", y="rows", color="metric", barmode="group",
                                 color_discrete_sequence=["#94a3b8", "#0ea5e9", "#6366f1"],
                                 labels={"day": "", "rows": "Rows"})
                    show_chart(fig, height=280)
            with st.expander(f"Run log ({fmt_int(len(df))} rows)"):
                data_table(df, key="hist_table")


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------
@st.dialog("Clean skill, education and certification names", width="large")
def cleanup_dialog() -> None:
    from backend.etl.analytics.cleanup_skill_categories import run_cleanup

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        run_cleanup(apply=False)
    st.caption("Dry-run preview, nothing has changed yet:")
    st.code(buf.getvalue() or "No changes needed.", language="text", height=320)
    a, b = st.columns(2)
    if a.button("Apply changes", type="primary", width="stretch"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run_cleanup(apply=True)
        db.clear_cache()
        st.session_state["cleanup_result"] = out.getvalue()
        st.rerun()
    if b.button("Cancel", width="stretch"):
        st.rerun()


if tab_maint.open:
    with tab_maint:
        c1, c2 = st.columns(2)
        with c1:
            with st.container(border=True, height="stretch"):
                st.markdown("**Taxonomy cleanup**")
                st.caption("Merges near-duplicate skill, degree and certification names in the enriched "
                           "tables. Shows a dry run first. No LLM cost.")
                if st.button("Preview cleanup", icon=":material/cleaning_services:"):
                    cleanup_dialog()
                if "cleanup_result" in st.session_state:
                    st.success("Cleanup applied.")
                    with st.expander("Cleanup log"):
                        st.code(st.session_state.pop("cleanup_result") or "No changes.", language="text")
        with c2:
            with st.container(border=True, height="stretch"):
                from backend.etl.raw.collector_jsearch import RAW_DATA_FOLDER

                files = sorted(RAW_DATA_FOLDER.glob("*.json"), key=lambda p: p.stat().st_mtime,
                               reverse=True) if RAW_DATA_FOLDER.exists() else []
                st.markdown("**Local raw JSON backups**")
                st.caption(f"{len(files)} files in `data/raw/jsearch/`")
                if files:
                    data_table(pd.DataFrame([{
                        "filename": p.name,
                        "size_kb": round(p.stat().st_size / 1024, 1),
                        "modified": pd.Timestamp(p.stat().st_mtime, unit="s"),
                    } for p in files]), height=260)
