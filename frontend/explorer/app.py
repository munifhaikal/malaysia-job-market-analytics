"""Market Explorer: what Malaysia's data and AI job market asks for.

Audience: job seekers, students and recruiters. Read-only, connects as the
``analytics_reader`` database role, imports nothing from backend/.

Run from the project root:
    streamlit run frontend/explorer/app.py --server.port 8501
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from frontend.explorer import data  # noqa: E402
from frontend.shared import db, queries  # noqa: E402
from frontend.shared.theme import fmt_int, set_mode  # noqa: E402

set_mode("light")
db.configure("reader")

st.set_page_config(
    page_title="Malaysia Data & AI Jobs Explorer",
    page_icon=":material/travel_explore:",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGES = Path(__file__).parent / "app_pages"
nav = st.navigation(
    [
        st.Page(PAGES / "snapshot.py", title="Market snapshot", icon=":material/insights:", default=True,
                help="Headline numbers: how many jobs, which roles, where they are and what stands out."),
        st.Page(PAGES / "skills.py", title="Skills", icon=":material/psychology:",
                help="Which skills employers ask for, by role, and which skills are asked for together."),
        st.Page(PAGES / "roles.py", title="Roles & requirements", icon=":material/badge:",
                help="Seniority, years of experience, fresh-graduate friendliness, degrees and certifications."),
        st.Page(PAGES / "salary.py", title="Salary", icon=":material/payments:",
                help="Monthly pay from postings that publish a salary, shown only where there is enough data."),
        st.Page(PAGES / "job_search.py", title="Job search", icon=":material/work:",
                help="Filter individual postings and see each job's skills, requirements and apply link."),
    ],
    position="top",
)

ok, _err = db.check_connection()
if not ok:
    st.error("The job market data is unavailable right now. Please try again later.",
             title="Data unavailable", icon=":material/cloud_off:")
    st.stop()

# --- Global filters (sidebar, persist across pages) ---------------------------
with st.sidebar:
    st.markdown("**Filters**")
    st.caption("Apply to every page.")
    include_all = bool(st.session_state.get("f_include_all", False))
    scope = data.base_jobs(include_all)
    st.multiselect("Role", data.role_options(scope), key="f_roles", placeholder="All roles")
    st.multiselect("State", data.state_options(scope), key="f_states", placeholder="All states")
    st.multiselect("Seniority", data.seniority_options(scope), key="f_seniority", placeholder="All levels")
    st.toggle(
        "Include uncategorised roles and non-Malaysian postings",
        key="f_include_all",
        help="Off by default: jobs whose role could not be categorised, and postings outside Malaysia, "
             "are left out of every chart.",
    )
    if any(st.session_state.get(k) for k in data.FILTER_KEYS):
        if st.button("Clear filters", icon=":material/filter_alt_off:", width="stretch"):
            for k in data.FILTER_KEYS:
                st.session_state.pop(k, None)
            st.rerun()

    fresh = queries.data_freshness()
    st.divider()
    if fresh:
        as_of = pd.Timestamp(fresh["as_of"])
        st.caption(
            f"Data as of **{as_of:%d %b %Y}**, from postings "
            f"published {pd.Timestamp(fresh['first_posted']):%b %Y} to {pd.Timestamp(fresh['last_posted']):%b %Y}."
        )
    with st.expander("Methodology"):
        st.markdown(
            "- **Source:** public job postings for data and AI roles in Malaysia, collected through the "
            "JSearch job-listing API, which gathers listings from job boards such as LinkedIn, Hiredly, Foundit and Jooble.\n"
            "- **Cleaning:** reposts of the same job are merged, locations are mapped to Malaysian states, "
            "and salaries are converted to monthly ringgit.\n"
            "- **Skills and requirements** are read from each job description by a language model, then "
            "matched to a shared list of skill names so that, for example, *Power BI* and *PowerBI* count once.\n"
            "- **Roles** are grouped into six families. Postings that fit none are shown only when you include "
            "uncategorised roles.\n"
            "- **Limits:** this is a sample of postings, not the whole market, and most Malaysian postings do "
            "not publish a salary."
        )

nav.run()
