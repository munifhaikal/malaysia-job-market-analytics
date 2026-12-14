"""Job search: filter postings and open one to see its skills and requirements."""

import pandas as pd
import streamlit as st

from frontend.explorer.data import current_view, filter_summary
from frontend.shared import queries
from frontend.shared.components import empty_state, page_header
from frontend.shared.theme import fmt_int, fmt_rm

v = current_view()
page_header("Find a job", "Search the postings behind these numbers"
            + (f" · {filter_summary()}" if filter_summary() else ""))

skills_by_job = v.skills.groupby("job_id")["skill_name"].apply(lambda s: ", ".join(sorted(set(s))))

with st.container(horizontal=True, vertical_alignment="bottom"):
    term = st.text_input("Keyword", placeholder="Title, employer or skill, e.g. Python",
                         key="js_q", icon=":material/search:", persist_state="session")
    arrangement = st.pills("Work arrangement", ["On-site", "Hybrid", "Remote"], selection_mode="multi",
                           key="js_arr", persist_state="session")
    fresh = st.toggle("Open to fresh graduates", key="js_fresh", persist_state="session")

jobs = v.jobs.assign(skills=v.jobs["job_id"].map(skills_by_job).fillna(""))
if term:
    m = pd.Series(False, index=jobs.index)
    for col in ("job_title", "employer_name", "skills"):
        m |= jobs[col].fillna("").str.contains(term, case=False, regex=False)
    jobs = jobs[m]
if arrangement:
    jobs = jobs[jobs["work_arrangement"].isin(arrangement)]
if fresh:
    jobs = jobs[jobs["fresh_grad_accepted"] == True]  # noqa: E712
jobs = jobs.sort_values("date_posted", ascending=False, na_position="last").reset_index(drop=True)

st.caption(f"{fmt_int(len(jobs))} jobs · select a row to see the details")
if jobs.empty:
    empty_state("No jobs match.", "Try a shorter keyword or clear a filter.")
    st.stop()

table = jobs[["job_title", "employer_name", "job_function", "seniority_level", "job_state",
              "work_arrangement", "date_posted"]].fillna({"job_state": "Not stated", "seniority_level": "–"})
event = st.dataframe(
    table, hide_index=True, width="stretch", height=380, on_select="rerun", selection_mode="single-row",
    key="js_table",
    column_config={
        "job_title": st.column_config.TextColumn("Job", width="large"),
        "employer_name": "Employer", "job_function": "Role", "seniority_level": "Level",
        "job_state": "State", "work_arrangement": "Arrangement",
        "date_posted": st.column_config.DateColumn("Posted", format="D MMM YYYY"),
    },
)
if not event.selection.rows:
    st.stop()

job = queries.job_detail(int(jobs.iloc[event.selection.rows[0]]["job_id"]))
if job is None:
    st.stop()

st.space("small")
with st.container(border=True):
    head, act = st.columns([4, 1], vertical_alignment="center")
    with head:
        st.subheader(job["job_title"] or "Untitled job", anchor=False)
        st.caption(" · ".join(str(x) for x in [job["employer_name"],
                                                ", ".join(p for p in [job["job_city"], job["job_state"]] if p),
                                                job["work_arrangement"], job["seniority_level"]] if x))
    if job["job_apply_link"]:
        act.link_button("Apply", job["job_apply_link"], icon=":material/open_in_new:", type="primary",
                        width="stretch")

    mn, mx = job["min_years"], job["max_years"]
    exp = (f"{int(mn)}–{int(mx)} years" if pd.notna(mn) and pd.notna(mx) and mx != mn
           else f"{int(mn)}+ years" if pd.notna(mn) else "Not stated")
    fg = job["fresh_grad_accepted"]
    a, b, c, d = st.columns(4)
    a.metric("Experience", exp, border=True)
    b.metric("Fresh graduates", "Welcome" if fg is True else "Not accepted" if fg is False else "Not stated", border=True)
    c.metric("Monthly salary", fmt_rm(job["monthly_salary_myr"]) if pd.notna(job["monthly_salary_myr"]) else "Not published",
             border=True, help="Estimated from the posting" if job["is_salary_estimated"] else None)
    d.metric("Posted", f"{pd.Timestamp(job['date_posted']):%d %b %Y}" if pd.notna(job["date_posted"]) else "–",
             border=True)

    sk = queries.job_skills(int(job["job_id"]))
    left, right = st.columns([1.4, 1])
    with left:
        def badges(names: list[str], colour: str) -> str:
            return " ".join(f":{colour}-badge[{n.replace('[', '(').replace(']', ')')}]" for n in names)
        req = sk.loc[sk["requirement_type"] == "required", "skill_name"].tolist()
        pref = sk.loc[sk["requirement_type"] != "required", "skill_name"].tolist()
        st.markdown("**Required skills**")
        st.markdown(badges(req, "violet") if req else "None listed")
        if pref:
            st.markdown("**Nice to have**")
            st.markdown(badges(pref, "gray"))
    with right:
        edu = queries.job_education(int(job["job_id"]))
        certs = queries.job_certifications(int(job["job_id"]))
        st.markdown("**Education**")
        if edu.empty:
            st.caption("No degree stated")
        else:
            for r in edu.itertuples():
                st.markdown(f"- {r.degree_level or 'Degree'}{' in ' + r.degree_field if r.degree_field else ''}"
                            f"{' (preferred)' if r.requirement_type == 'preferred' else ''}")
            if job["degree_flexibility"] is True:
                st.caption("Equivalent experience accepted")
        if not certs.empty:
            st.markdown("**Certifications**")
            for r in certs.itertuples():
                st.markdown(f"- {r.certification_name}")

    with st.expander("Full job description"):
        st.text(job["job_description"] or "No description available.")
