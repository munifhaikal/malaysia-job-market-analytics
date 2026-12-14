"""Market Explorer data access: global filters applied to cached market frames.

Reads only the analytics schema through the read-only role. No backend/etl/ or backend/llm/
imports.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import streamlit as st

from frontend.shared import queries
from frontend.shared.theme import SENIORITY_ORDER

FILTER_KEYS = ("f_roles", "f_states", "f_seniority", "f_include_all")


@dataclass
class MarketView:
    jobs: pd.DataFrame
    skills: pd.DataFrame
    education: pd.DataFrame
    certifications: pd.DataFrame
    scope: pd.DataFrame  # all jobs in scope before role/state/seniority filters

    @property
    def n(self) -> int:
        return len(self.jobs)


def base_jobs(include_all: bool) -> pd.DataFrame:
    jobs = queries.market_jobs()
    return jobs if include_all else jobs[jobs["in_scope"]]


def role_options(jobs: pd.DataFrame) -> list[str]:
    return jobs["job_function"].value_counts().index.tolist()


def state_options(jobs: pd.DataFrame) -> list[str]:
    return jobs["job_state"].dropna().value_counts().index.tolist()


def seniority_options(jobs: pd.DataFrame) -> list[str]:
    present = set(jobs["seniority_level"].dropna())
    return [s for s in SENIORITY_ORDER if s in present] + sorted(present - set(SENIORITY_ORDER))


def current_view(ignore_roles: bool = False) -> MarketView:
    ss = st.session_state
    scope = base_jobs(bool(ss.get("f_include_all", False)))
    jobs = scope
    if ss.get("f_roles") and not ignore_roles:
        jobs = jobs[jobs["job_function"].isin(ss["f_roles"])]
    if ss.get("f_states"):
        jobs = jobs[jobs["job_state"].isin(ss["f_states"])]
    if ss.get("f_seniority"):
        jobs = jobs[jobs["seniority_level"].isin(ss["f_seniority"])]
    ids = set(jobs["job_id"])
    return MarketView(
        jobs=jobs.reset_index(drop=True),
        skills=_by_ids(queries.market_skills(), ids),
        education=_by_ids(queries.market_education(), ids),
        certifications=_by_ids(queries.market_certifications(), ids),
        scope=scope,
    )


def _by_ids(df: pd.DataFrame, ids: set[int]) -> pd.DataFrame:
    return df[df["job_id"].isin(ids)].reset_index(drop=True)


def filter_summary() -> str | None:
    ss = st.session_state
    parts = []
    for key, label in (("f_roles", "role"), ("f_states", "state"), ("f_seniority", "seniority")):
        if ss.get(key):
            vals = ss[key]
            parts.append(vals[0] if len(vals) == 1 else f"{len(vals)} {label}s")
    return " · ".join(parts) if parts else None


def skill_share(skills: pd.DataFrame, n_jobs: int, by: str = "skill_name") -> pd.DataFrame:
    """Jobs mentioning each skill and the share of jobs in view."""
    if skills.empty or not n_jobs:
        return pd.DataFrame(columns=[by, "jobs", "share"])
    out = skills.groupby(by, as_index=False)["job_id"].nunique().rename(columns={"job_id": "jobs"})
    out["share"] = 100.0 * out["jobs"] / n_jobs
    return out.sort_values("jobs", ascending=False)
