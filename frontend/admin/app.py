"""Ops Console: pipeline monitoring, data QA, LLM cost and planning (admin only).

Run from the project root:
    streamlit run frontend/admin/app.py --server.port 8502
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st  # noqa: E402

from frontend.admin import ops  # noqa: E402
from frontend.shared import db, queries  # noqa: E402
from frontend.shared.theme import fmt_int, set_mode  # noqa: E402

set_mode("dark")
db.configure("admin")

st.set_page_config(
    page_title="Ops Console · Malaysia Job Market",
    page_icon=":material/monitor_heart:",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGES = Path(__file__).parent / "app_pages"


def _page(file: str, title: str, icon: str, help_text: str, default: bool = False) -> st.Page:
    return st.Page(PAGES / file, title=title, icon=icon, help=help_text, default=default)


nav = st.navigation(
    {
        "Monitor": [
            _page("health.py", "Health", ":material/monitor_heart:",
                  "Stage status, record funnel, backlog and alerts at a glance.", default=True),
            _page("pipeline.py", "Pipeline", ":material/play_circle:",
                  "Run collection and ETL stages in the background, review run history, maintenance."),
        ],
        "Data": [
            _page("data_layers.py", "Data layers", ":material/stacks:",
                  "Browse raw, standardised and enriched tables, plus data quality checks."),
            _page("inspector.py", "Record inspector", ":material/manage_search:",
                  "Trace one job across every layer, with scan history and the raw payload."),
        ],
        "LLM": [
            _page("llm.py", "LLM extraction", ":material/neurology:",
                  "Run extractions, browse scans, track tokens and cost, compare models."),
            _page("planning.py", "Planning", ":material/event_upcoming:",
                  "Cost to clear the backlog, API quota, coverage target and next collection."),
        ],
    },
    position="sidebar",
)

ok, err = db.check_connection()
if not ok:
    st.error(
        f"Could not connect to PostgreSQL at `{db.db_label()}`. "
        "Check that the `jobmarket_db` Docker container is running.",
        title="Database unavailable",
    )
    st.caption(err)
    st.stop()

with st.sidebar:
    counts = queries.pipeline_counts()
    pct = queries.coverage_pct(counts)
    st.progress(min(1.0, pct / 100), text=f"LLM coverage {pct:.0f}%")
    st.caption(f"{fmt_int(counts['unscanned'])} active jobs waiting for extraction")
    active = ops.running_jobs()
    if active:
        st.caption(f":blue[:material/sync:] {len(active)} background job(s) running")
    if st.button("Refresh data", icon=":material/refresh:", width="stretch"):
        db.clear_cache()
        st.rerun()
    st.caption(f"DB `{db.db_label()}`")

nav.run()
