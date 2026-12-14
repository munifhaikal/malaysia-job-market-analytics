"""Salary: monthly pay from postings that publish it, gated on a minimum sample."""

import plotly.express as px
import streamlit as st

from frontend.explorer.data import current_view, filter_summary
from frontend.shared.components import (
    Kpi, chart_card, data_table, empty_state, kpi_row, page_header, show_chart,
)
from frontend.shared.theme import ACCENT, ROLE_COLOURS, SENIORITY_ORDER, fmt_int, fmt_pct, fmt_rm, share

MIN_N = 5  # a group needs at least this many salaried jobs to be shown

v = current_view()
page_header("What does it pay?",
            "Monthly salary in ringgit, from postings that publish one"
            + (f" · {filter_summary()}" if filter_summary() else ""))

include_est = st.toggle(
    "Include estimated salaries", value=False, key="sal_est", persist_state="session",
    help="Some salaries are derived from an hourly, daily or yearly figure, or from a range with only one end.",
)
st.info(
    "Most Malaysian job postings do not publish a salary, so these figures come from a small share of jobs "
    f"and can move a lot as data is added. Groups with fewer than {MIN_N} salaried jobs are hidden.",
    icon=":material/info:",
)

sal = v.jobs.dropna(subset=["monthly_salary_myr"])
if not include_est:
    sal = sal[~sal["is_salary_estimated"]]

kpi_row([
    Kpi("Jobs with a salary", fmt_int(len(sal)), help=f"Of {fmt_int(v.n)} jobs in view."),
    Kpi("Share disclosing pay", fmt_pct(share(len(sal), v.n))),
    Kpi("Median monthly salary", fmt_rm(sal["monthly_salary_myr"].median()) if len(sal) >= MIN_N else "–",
        help=None if len(sal) >= MIN_N else f"Needs at least {MIN_N} salaried jobs."),
    Kpi("Middle half earns", f"RM {sal['monthly_salary_myr'].quantile(.25) / 1000:.1f}k–"
        f"{sal['monthly_salary_myr'].quantile(.75) / 1000:.1f}k" if len(sal) >= MIN_N else "–",
        help="25th to 75th percentile of monthly salary."),
])

if len(sal) < MIN_N:
    st.space("small")
    empty_state(f"Only {fmt_int(len(sal))} jobs in this selection publish a salary, which is too few to summarise.",
                "Turn on estimated salaries or widen the filters in the sidebar.")
    st.stop()

st.space("small")
c1, c2 = st.columns(2)
with c1:
    g = sal.groupby("job_function")["monthly_salary_myr"].agg(["median", "count"]).reset_index()
    shown = g[g["count"] >= MIN_N]
    with chart_card("Median pay by role", n=int(shown["count"].sum()),
                    note=f"{len(g) - len(shown)} role(s) hidden, under {MIN_N} salaried jobs" if len(g) > len(shown) else None):
        if shown.empty:
            empty_state(f"No role has {MIN_N} or more salaried jobs yet.")
        else:
            shown["label"] = shown.apply(lambda r: f"{fmt_rm(r['median'])} (n={int(r['count'])})", axis=1)
            fig = px.bar(shown.sort_values("median"), x="median", y="job_function", orientation="h", text="label",
                         color="job_function", color_discrete_map=ROLE_COLOURS,
                         labels={"median": "Median monthly salary (RM)", "job_function": ""})
            fig.update_traces(textposition="outside", cliponaxis=False)
            show_chart(fig, height=300, legend=False)
with c2:
    g = sal.groupby("seniority_level")["monthly_salary_myr"].count()
    keep = [s for s in SENIORITY_ORDER if g.get(s, 0) >= MIN_N]
    box = sal[sal["seniority_level"].isin(keep)]
    with chart_card("Pay range by level", n=len(box), note="box = middle half, line = median"):
        if box.empty:
            empty_state(f"No level has {MIN_N} or more salaried jobs yet.")
        else:
            labels = {s: f"{s}<br><sub>n = {int(g[s])}</sub>" for s in keep}
            fig = px.box(box.assign(Level=box["seniority_level"].map(labels)), x="Level", y="monthly_salary_myr",
                         category_orders={"Level": [labels[s] for s in keep]}, points="all",
                         color_discrete_sequence=[ACCENT], labels={"Level": "", "monthly_salary_myr": "RM per month"})
            show_chart(fig, height=300, legend=False)

with chart_card("How salaries are spread", n=len(sal), note="each dot is one job" if len(sal) < 30 else None):
    if len(sal) < 30:
        fig = px.strip(sal, x="monthly_salary_myr", hover_name="job_title", color_discrete_sequence=[ACCENT],
                       labels={"monthly_salary_myr": "Monthly salary (RM)"})
        fig.update_traces(marker=dict(size=12, opacity=0.75))
        fig.update_yaxes(visible=False)
        show_chart(fig, height=160, legend=False)
    else:
        fig = px.histogram(sal, x="monthly_salary_myr", nbins=15, color_discrete_sequence=[ACCENT],
                           labels={"monthly_salary_myr": "Monthly salary (RM)"})
        fig.update_yaxes(title="Jobs")
        show_chart(fig, height=240, legend=False)

with st.expander(f"Salaried postings ({fmt_int(len(sal))})"):
    data_table(sal[["job_title", "employer_name", "job_function", "seniority_level", "job_state",
                    "monthly_salary_myr", "is_salary_estimated", "date_posted"]]
               .sort_values("monthly_salary_myr", ascending=False)
               .rename(columns={"job_title": "Job", "employer_name": "Employer", "job_function": "Role",
                                "seniority_level": "Level", "job_state": "State"}))
