"""Planning: backlog cost, API quota, coverage target, collection calendar."""

import math
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.admin import ops
from frontend.shared import queries
from frontend.shared.components import Kpi, chart_card, data_table, kpi_row, page_header, show_chart
from frontend.shared.db import query_df
from frontend.shared.theme import ACCENT, NEUTRAL, fmt_int, fmt_pct, fmt_usd

POSTINGS_PER_CALL = 10  # JSearch returns ~10 postings per page / API call

page_header("Planning", "What it will cost to catch up, how much API quota is left, and when to collect next.")

with st.container(horizontal=True, vertical_alignment="bottom"):
    target = st.number_input("Coverage target (%)", 50, 100, 90, step=5, key="pl_target",
                             persist_state="session")
    quota = st.number_input("JSearch calls per month (plan)", 10, 100000, 200, step=50, key="pl_quota",
                            persist_state="session")
    cadence = st.number_input("Collect every (days)", 1, 60, 14, key="pl_cadence", persist_state="session")

counts = queries.pipeline_counts()
pricing = queries.model_pricing()
per_job = ops.avg_cost_per_job(queries.model_scans(), pricing)

active = counts["silver_active"]
needed_for_target = max(0, math.ceil(active * target / 100) - counts["gold_scanned_active"])

month_start = date.today().replace(day=1)
ingest = query_df("""
    SELECT ingested_at::date AS day, count(*) AS rows
    FROM raw.jobs GROUP BY 1 ORDER BY 1;
""")
ingest["day"] = pd.to_datetime(ingest["day"])
rows_this_month = int(ingest.loc[ingest["day"].dt.date >= month_start, "rows"].sum()) if not ingest.empty else 0
calls_est = math.ceil(rows_this_month / POSTINGS_PER_CALL)
last_collect = ingest["day"].max().date() if not ingest.empty else None
next_due = (last_collect + timedelta(days=int(cadence))) if last_collect else date.today()

default_model = per_job.iloc[0] if not per_job.empty else None
cheapest = per_job.sort_values("usd_per_job").iloc[0] if not per_job.empty else None

kpi_row([
    Kpi("Jobs to reach target", fmt_int(needed_for_target),
        help=f"{target}% of {fmt_int(active)} active jobs, minus {fmt_int(counts['gold_scanned_active'])} already enriched."),
    Kpi("Cost to clear backlog", fmt_usd(cheapest["usd_per_job"] * counts["unscanned"]) if cheapest is not None else "–",
        help=(f"{fmt_int(counts['unscanned'])} jobs on the cheapest model so far "
              f"({cheapest['model_name']}).") if cheapest is not None else None),
    Kpi("API calls this month (est.)", f"{fmt_int(calls_est)} / {fmt_int(quota)}",
        help=f"Estimated as raw rows ingested since {month_start:%d %b} ÷ {POSTINGS_PER_CALL}."),
    Kpi("Next collection due", f"{next_due:%d %b}",
        delta="overdue" if next_due < date.today() else None, delta_color="inverse"),
])
st.space("small")

c1, c2 = st.columns(2)
with c1:
    with chart_card("Cost to clear the backlog, by model", n=counts["unscanned"],
                    note="average cost per job from past scans"):
        if per_job.empty:
            st.caption("No scans yet, so no cost history.")
        else:
            est = per_job.assign(
                config=per_job["model_name"] + " · " + per_job["reasoning_effort"].fillna("none"),
                backlog_usd=per_job["usd_per_job"] * counts["unscanned"],
                target_usd=per_job["usd_per_job"] * needed_for_target,
            )
            fig = px.bar(est.sort_values("backlog_usd"), x="backlog_usd", y="config", orientation="h",
                         text="backlog_usd", color_discrete_sequence=[ACCENT],
                         labels={"backlog_usd": "US$ for whole backlog", "config": ""})
            fig.update_traces(texttemplate="US$%{text:.2f}", textposition="outside", cliponaxis=False)
            show_chart(fig, height=260, legend=False)
            data_table(est[["config", "scans", "usd_per_job", "backlog_usd", "target_usd"]].round(4))
with c2:
    with chart_card("Coverage progress", n=active, note=f"target {target}%"):
        cov = queries.coverage_pct(counts)
        st.progress(min(1.0, cov / 100), text=f"{fmt_pct(cov)} of active jobs enriched")
        st.progress(min(1.0, cov / target) if target else 0.0, text=f"{fmt_pct(100 * cov / target)} of the way to target")
        st.caption(f"{fmt_int(counts['unscanned'])} active jobs have no extraction yet.")
    with chart_card("JSearch quota this month", note="estimated from rows ingested"):
        used = min(1.0, calls_est / quota) if quota else 0.0
        st.progress(used, text=f"{fmt_int(calls_est)} of {fmt_int(quota)} calls ({fmt_pct(100 * used)})")
        st.caption(f"{fmt_int(max(0, quota - calls_est))} calls left ≈ {fmt_int(max(0, quota - calls_est) * POSTINGS_PER_CALL)} postings.")

with chart_card("Collection calendar", n=int(ingest["rows"].sum()) if not ingest.empty else 0, unit="raw rows",
                note=f"collect every {cadence} days · next run due {next_due:%a %d %b %Y}"):
    if ingest.empty:
        st.caption("Nothing collected yet.")
    else:
        fig = px.bar(ingest, x="day", y="rows", color_discrete_sequence=[NEUTRAL],
                     labels={"day": "", "rows": "Raw rows ingested"})
        fig.update_traces(width=86_400_000 * 0.8)  # one-day-wide bars
        fig.add_vline(x=pd.Timestamp(next_due).timestamp() * 1000, line_dash="dash", line_color=ACCENT,
                      annotation_text="next due", annotation_position="top")
        fig.update_xaxes(range=[ingest["day"].min() - pd.Timedelta(days=3),
                                max(ingest["day"].max(), pd.Timestamp(next_due)) + pd.Timedelta(days=3)])
        show_chart(fig, height=260, legend=False)
