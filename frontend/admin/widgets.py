"""Ops-Console widgets shared by several admin pages."""

from __future__ import annotations

import streamlit as st

from frontend.admin import ops
from frontend.shared import db
from frontend.shared.components import status_badge


def start_job(kind: str, label: str, args: list[str]) -> None:
    """Launch a background job unless one of the same kind is already running."""
    if ops.running_jobs(kind):
        st.toast(f"A {kind} job is already running.", icon=":material/hourglass_top:")
        return
    ops.launch_job(kind, label, args)
    st.toast(f"Started: {label}", icon=":material/rocket_launch:")
    st.rerun()


def jobs_panel(kinds: tuple[str, ...] | None = None, key: str = "jobs") -> None:
    """Live list of background jobs; polls every 3 s only while one is running."""
    poll = 3 if ops.running_jobs() else None

    @st.fragment(run_every=poll)
    def _panel() -> None:
        all_jobs = [j for j in ops.jobs() if kinds is None or j.kind in kinds]
        with st.container(border=True):
            head, btn = st.columns([3, 1], vertical_alignment="center")
            head.markdown("**Background jobs**")
            if any(not j.running for j in all_jobs) and btn.button(
                "Clear finished", key=f"{key}_clear", width="stretch"
            ):
                ops.forget_finished()
                st.rerun()
            if not all_jobs:
                st.caption("No jobs started from this console since it was launched.")
                return
            for job in all_jobs[:6]:
                with st.expander(f"{job.label} · started {job.started:%H:%M:%S}", expanded=job.running):
                    c1, c2 = st.columns([3, 1], vertical_alignment="center")
                    with c1:
                        status_badge(job.state)
                    if job.running and c2.button("Stop", key=f"{key}_stop_{job.job_id}", width="stretch"):
                        ops.stop_job(job.job_id)
                        st.rerun()
                    st.code(job.tail() or "(waiting for output…)", language="text", height=220)
            if poll and not ops.running_jobs():
                db.clear_cache()
                st.rerun()  # stop polling and refresh page numbers

    _panel()
