"""Roles & requirements: seniority, experience, fresh grads, degrees, certifications."""

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.explorer.data import current_view, filter_summary
from frontend.shared.components import Kpi, chart_card, empty_state, kpi_row, page_header, show_chart
from frontend.shared.theme import (
    ACCENT, DEGREE_ORDER, ROLE_COLOURS, SENIORITY_ORDER, fmt_int, fmt_pct, share,
)

v = current_view()
page_header("What does it take to get hired?",
            f"Seniority, experience and qualifications asked for · n = {fmt_int(v.n)} jobs"
            + (f" · {filter_summary()}" if filter_summary() else ""))

if v.n == 0:
    empty_state("No jobs match the current filters.", "Try clearing a filter in the sidebar.")
    st.stop()

jobs = v.jobs
fg = jobs["fresh_grad_accepted"].dropna()
yrs = jobs["min_years"].dropna()
edu_jobs = v.education["job_id"].nunique()
deg_known = jobs["degree_flexibility"].dropna()

kpi_row([
    Kpi("Typical experience asked", f"{yrs.median():.0f} years" if len(yrs) else "–",
        help=f"Median minimum years across {fmt_int(len(yrs))} jobs that state it."),
    Kpi("Open to fresh graduates", fmt_pct(share((fg == True).sum(), len(fg))),  # noqa: E712
        help=f"Of {fmt_int(len(fg))} jobs that say either way."),
    Kpi("Ask for a degree", fmt_pct(share(edu_jobs, v.n)), help=f"{fmt_int(edu_jobs)} of {fmt_int(v.n)} jobs."),
    Kpi("Accept equivalent experience", fmt_pct(share((deg_known == True).sum(), len(deg_known))),  # noqa: E712
        help=f"Jobs that say a degree or equivalent experience is fine, of {fmt_int(len(deg_known))} that say."),
])
st.space("small")

c1, c2 = st.columns(2)
with c1:
    sen = jobs["seniority_level"].dropna()
    with chart_card("What level are these jobs?", n=len(sen)):
        sd = sen.value_counts().reindex([s for s in SENIORITY_ORDER if s in set(sen)]).rename_axis("Level") \
            .reset_index(name="Jobs")
        sd["Share"] = 100 * sd["Jobs"] / sd["Jobs"].sum()
        fig = px.bar(sd, x="Level", y="Share", text="Share", color_discrete_sequence=[ACCENT],
                     labels={"Level": "", "Share": "% of jobs"})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        show_chart(fig, height=280, legend=False)
with c2:
    with chart_card("How many years of experience?", n=len(yrs), note="minimum years stated in the posting"):
        bins = pd.cut(yrs, [-0.1, 0, 2, 4, 6, 9, 100], labels=["None", "1–2", "3–4", "5–6", "7–9", "10+"])
        bd = bins.value_counts().reindex(bins.cat.categories).rename_axis("Years").reset_index(name="Jobs")
        bd["Share"] = 100 * bd["Jobs"] / max(1, bd["Jobs"].sum())
        fig = px.bar(bd, x="Years", y="Share", text="Share", color_discrete_sequence=[ACCENT],
                     labels={"Years": "Minimum years", "Share": "% of jobs"})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        show_chart(fig, height=280, legend=False)

c3, c4 = st.columns(2)
with c3:
    by_role = jobs.dropna(subset=["fresh_grad_accepted"]).groupby("job_function")["fresh_grad_accepted"] \
        .agg(["mean", "count"]).reset_index()
    by_role = by_role[by_role["count"] >= 5]
    with chart_card("Which roles welcome fresh graduates?", n=int(by_role["count"].sum()),
                    note="roles with at least 5 jobs that say either way"):
        if by_role.empty:
            empty_state("Not enough jobs state whether fresh graduates are accepted.")
        else:
            by_role["Share"] = 100 * by_role["mean"]
            by_role["label"] = by_role.apply(lambda r: f"{r['Share']:.0f}% (n={int(r['count'])})", axis=1)
            fig = px.bar(by_role.sort_values("Share"), x="Share", y="job_function", orientation="h",
                         color="job_function", color_discrete_map=ROLE_COLOURS, text="label",
                         labels={"Share": "% open to fresh graduates", "job_function": ""})
            fig.update_traces(textposition="outside", cliponaxis=False)
            show_chart(fig, height=280, legend=False)
with c4:
    with chart_card("Which degree is asked for?", n=edu_jobs, note="highest level per job"):
        if v.education.empty:
            empty_state("No degree requirements in the current selection.")
        else:
            rank = {d: i for i, d in enumerate(DEGREE_ORDER)}
            ed = v.education.dropna(subset=["degree_level"]).copy()
            ed["r"] = ed["degree_level"].map(rank).fillna(-1)
            highest = ed.sort_values("r").groupby("job_id").tail(1)
            dd = highest["degree_level"].value_counts().reindex([d for d in DEGREE_ORDER if d in set(highest["degree_level"])]) \
                .rename_axis("Degree").reset_index(name="Jobs")
            dd["Share"] = 100 * dd["Jobs"] / dd["Jobs"].sum()
            fig = px.bar(dd, x="Degree", y="Share", text="Share", color_discrete_sequence=[ACCENT],
                         labels={"Degree": "", "Share": "% of jobs asking for a degree"})
            fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
            show_chart(fig, height=280, legend=False)

c5, c6 = st.columns(2)
with c5:
    fields = v.education.dropna(subset=["degree_field"])
    with chart_card("Most requested fields of study", n=int(fields["job_id"].nunique())):
        if fields.empty:
            empty_state("No fields of study stated.")
        else:
            fd = fields.groupby("degree_field")["job_id"].nunique().nlargest(10).rename("Jobs").reset_index()
            fig = px.bar(fd.sort_values("Jobs"), x="Jobs", y="degree_field", orientation="h", text="Jobs",
                         color_discrete_sequence=[ACCENT], labels={"degree_field": ""})
            fig.update_traces(textposition="outside", cliponaxis=False)
            show_chart(fig, height=320, legend=False)
with c6:
    certs = v.certifications
    with chart_card("Certifications that come up", n=v.n,
                    note=f"{fmt_int(certs['job_id'].nunique())} jobs ({fmt_pct(share(certs['job_id'].nunique(), v.n))}) name one"):
        if certs.empty:
            empty_state("No certifications named in the current selection.")
        else:
            cd = certs.groupby("certification_name")["job_id"].nunique().nlargest(10).rename("Jobs").reset_index()
            fig = px.bar(cd.sort_values("Jobs"), x="Jobs", y="certification_name", orientation="h", text="Jobs",
                         color_discrete_sequence=[ACCENT], labels={"certification_name": ""})
            fig.update_traces(textposition="outside", cliponaxis=False)
            show_chart(fig, height=320, legend=False)
