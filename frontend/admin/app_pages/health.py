"""Health: stage status, funnel, backlog, freshness and alerts."""

from datetime import datetime

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.shared import queries
from frontend.shared.components import (
    Kpi, chart_card, data_table, kpi_row, page_header, show_chart, status_badge,
)
from frontend.shared.theme import ACCENT, fmt_age, fmt_int, fmt_pct

COVERAGE_TARGET = 90.0  # % of active jobs that should have LLM extraction
STALE_INGEST_DAYS = 10

page_header("Health", "Is the pipeline running, is the data fresh, and what needs attention?")

counts = queries.pipeline_counts()
pct = queries.coverage_pct(counts)
stages = queries.stage_status()
failed = queries.failed_runs(7)


def _age_secs(ts) -> float | None:
    if ts is None or pd.isna(ts):
        return None
    return (datetime.now() - pd.Timestamp(ts).to_pydatetime()).total_seconds()


ingest_age = _age_secs(counts["last_ingest"])

kpi_row([
    Kpi("Raw rows not yet standardised", fmt_int(counts["raw_pending"]),
        help="raw.jobs rows with processed_at IS NULL."),
    Kpi("Active jobs awaiting extraction", fmt_int(counts["unscanned"]),
        help="Non-duplicate staging jobs with no Gold row yet."),
    Kpi("LLM coverage", fmt_pct(pct), help=f"Target {COVERAGE_TARGET:.0f}% of active jobs."),
    Kpi("Last ingest", f"{fmt_age(ingest_age)} ago" if ingest_age is not None else "never"),
])

# --- Alerts -----------------------------------------------------------------
alerts: list[tuple[str, str]] = []
if counts["raw_pending"]:
    alerts.append(("warning", f"{fmt_int(counts['raw_pending'])} raw rows are not standardised yet. "
                              "Run *Standardise + deduplicate* on the Pipeline page."))
if counts["unscanned"]:
    alerts.append(("warning", f"{fmt_int(counts['unscanned'])} active jobs have no LLM extraction "
                              f"(coverage {pct:.0f}%, target {COVERAGE_TARGET:.0f}%)."))
if not failed.empty:
    alerts.append(("error", f"{len(failed)} failed or partial run(s) in the last 7 days."))
if ingest_age is not None and ingest_age > STALE_INGEST_DAYS * 86400:
    alerts.append(("warning", f"No new postings ingested for {fmt_age(ingest_age)}. "
                              "A collection run is due (see Planning)."))

with st.container(border=True):
    st.markdown("**Alerts**")
    if not alerts:
        st.success("All checks passed.", icon=":material/check_circle:")
    for level, msg in alerts:
        (st.error if level == "error" else st.warning)(msg, icon=":material/warning:")

# --- Stage status -------------------------------------------------------------
st.space("small")
st.markdown("**Stage status**")
cols = st.columns(len(queries.STAGES))
by_stage = {r["stage"]: r for _, r in stages.iterrows()} if not stages.empty else {}
for col, (key, label) in zip(cols, queries.STAGES):
    with col.container(border=True, height="stretch"):
        st.markdown(f"**{label}**")
        row = by_stage.get(key)
        if row is None:
            status_badge("never run")
            st.caption("No runs logged")
        else:
            status_badge(row["status"])
            st.caption(f"{fmt_age(row['age_secs'])} ago · {pd.Timestamp(row['run_at']):%d %b %H:%M}")

# --- Funnel + freshness -------------------------------------------------------
st.space("small")
left, right = st.columns([1.6, 1])
with left:
    with chart_card("Where records are in the pipeline", note="current row counts per stage"):
        funnel = pd.DataFrame({
            "Stage": ["Raw postings", "Standardised", "Active (deduplicated)", "LLM-enriched"],
            "Records": [counts["raw_total"], counts["silver_total"],
                        counts["silver_active"], counts["gold_scanned_active"]],
        })
        fig = px.bar(funnel, x="Records", y="Stage", orientation="h", text="Records",
                     color_discrete_sequence=[ACCENT])
        fig.update_yaxes(autorange="reversed", title=None)
        fig.update_traces(texttemplate="%{text:,}", textposition="outside", cliponaxis=False)
        show_chart(fig, height=260, legend=False)
with right:
    with chart_card("Data freshness"):
        def _ts(v):
            return "–" if v is None or pd.isna(v) else f"{pd.Timestamp(v):%d %b %Y %H:%M}"
        st.table(pd.DataFrame({
            "Signal": ["Last raw ingest", "Newest posting date", "Last LLM enrichment",
                       "Duplicates flagged", "Rows ingested (7 days)"],
            "Value": [_ts(counts["last_ingest"]),
                      "–" if counts["newest_posting"] is None else f"{pd.Timestamp(counts['newest_posting']):%d %b %Y}",
                      _ts(counts["last_enriched"]),
                      fmt_int(counts["silver_duplicates"]),
                      fmt_int(counts["raw_7d"])],
        }).set_index("Signal"))

if not failed.empty:
    with st.expander(f"Failed or partial runs, last 7 days ({len(failed)})"):
        data_table(failed)
