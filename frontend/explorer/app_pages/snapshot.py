"""Market snapshot: headline numbers and what stands out."""

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.explorer.data import current_view, filter_summary, skill_share
from frontend.shared import queries
from frontend.shared.components import Kpi, chart_card, empty_state, kpi_row, page_header, show_chart
from frontend.shared.theme import ACCENT, ROLE_COLOURS, fmt_int, fmt_pct, share

v = current_view()
fresh = queries.data_freshness()
as_of = f"{pd.Timestamp(fresh['as_of']):%d %b %Y}" if fresh else "–"
page_header(
    "Malaysia's data and AI job market",
    f"Data as of {as_of} · {fmt_int(v.n)} jobs analysed" + (f" · {filter_summary()}" if filter_summary() else ""),
)

if v.n == 0:
    empty_state("No jobs match the current filters.", "Try clearing a filter in the sidebar.")
    st.stop()

jobs = v.jobs
roles = jobs["job_function"].value_counts()
skills = skill_share(v.skills, v.n)
flexible = jobs["work_arrangement"].isin(["Hybrid", "Remote"]).sum()

kpi_row([
    Kpi("Jobs analysed", fmt_int(v.n)),
    Kpi("Most common role", roles.index[0], help=f"{fmt_int(roles.iloc[0])} jobs ({fmt_pct(share(roles.iloc[0], v.n))})"),
    Kpi("Most requested skill", skills.iloc[0]["skill_name"] if not skills.empty else "–",
        help=f"Mentioned in {fmt_pct(skills.iloc[0]['share'])} of jobs" if not skills.empty else None),
    Kpi("Hybrid or remote", fmt_pct(share(flexible, v.n)),
        help=f"{fmt_int(flexible)} of {fmt_int(v.n)} jobs"),
])

# --- Headline cards -------------------------------------------------------------
st.space("small")
headlines: list[tuple[str, str, str]] = []
if not skills.empty:
    top = skills.iloc[0]
    headlines.append((":material/code:", f"{top['skill_name']} appears in {fmt_pct(top['share'])} of postings",
                      f"{fmt_int(top['jobs'])} of {fmt_int(v.n)} jobs ask for it, more than any other skill."))
fg = jobs["fresh_grad_accepted"].dropna()
if len(fg):
    headlines.append((":material/school:", f"{fmt_pct(share((fg == True).sum(), len(fg)))} accept fresh graduates",  # noqa: E712
                      f"Of {fmt_int(len(fg))} jobs that say either way."))
states = jobs["job_state"].dropna().value_counts()
if len(states) >= 2:
    top2 = states.iloc[:2]
    headlines.append((":material/location_on:",
                      f"{top2.index[0]} and {top2.index[1]} hold {fmt_pct(share(top2.sum(), states.sum()))} of jobs",
                      f"Among {fmt_int(states.sum())} jobs with a known state."))
for col, (icon, title, body) in zip(st.columns(len(headlines) or 1), headlines):
    with col.container(border=True, height="stretch"):
        st.markdown(f"{icon} **{title}**")
        st.caption(body)

# --- Charts -------------------------------------------------------------------
st.space("small")
c1, c2 = st.columns(2)
with c1:
    with chart_card("Which roles are hiring?", n=v.n):
        rd = roles.rename_axis("Role").reset_index(name="Jobs")
        rd["Share"] = 100 * rd["Jobs"] / v.n
        fig = px.bar(rd.sort_values("Jobs"), x="Jobs", y="Role", orientation="h", color="Role",
                     color_discrete_map=ROLE_COLOURS, text="Share", labels={"Role": ""})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        show_chart(fig, height=300, legend=False)
with c2:
    known = jobs["job_state"].notna().sum()
    with chart_card("Where are the jobs?", n=int(known),
                    note=f"{fmt_int(v.n - known)} jobs without a stated location left out" if v.n - known else None):
        sd = states.head(10).rename_axis("State").reset_index(name="Jobs")
        fig = px.bar(sd.sort_values("Jobs"), x="Jobs", y="State", orientation="h",
                     color_discrete_sequence=[ACCENT], text="Jobs", labels={"State": ""})
        fig.update_traces(textposition="outside", cliponaxis=False)
        show_chart(fig, height=300, legend=False)

c3, c4 = st.columns(2)
with c3:
    with chart_card("How do these jobs work?", n=int(jobs["work_arrangement"].notna().sum())):
        wa = jobs["work_arrangement"].value_counts().rename_axis("Arrangement").reset_index(name="Jobs")
        wa["Share"] = 100 * wa["Jobs"] / wa["Jobs"].sum()
        fig = px.bar(wa, x="Arrangement", y="Share", text="Share", color_discrete_sequence=[ACCENT],
                     labels={"Arrangement": "", "Share": "% of jobs"})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        show_chart(fig, height=260, legend=False)
with c4:
    dated = jobs.dropna(subset=["date_posted"])
    with chart_card("When were they posted?", n=len(dated), note="postings per week"):
        wk = dated.assign(Week=pd.to_datetime(dated["date_posted"]).dt.to_period("W").dt.start_time) \
            .groupby("Week", as_index=False).size().rename(columns={"size": "Jobs"})
        fig = px.bar(wk, x="Week", y="Jobs", color_discrete_sequence=[ACCENT], labels={"Week": ""})
        show_chart(fig, height=260, legend=False)
