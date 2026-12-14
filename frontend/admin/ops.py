"""Ops-Console-only helpers: cost maths, pricing writes and background jobs.

Long-running work (JSearch collection, ETL stages, LLM backlog extraction,
taxonomy cleanup) is launched as a detached subprocess running
``python -m frontend.admin.jobs ...``. The UI polls the subprocess and
``public.pipeline_logs`` instead of blocking the request.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg2
import streamlit as st

from frontend.shared.db import PROJECT_ROOT, clear_cache

LOG_DIR = PROJECT_ROOT / "logs" / "dashboard_jobs"


# ---------------------------------------------------------------------------
# Cost maths
# ---------------------------------------------------------------------------
def _pricing_map(df_pricing: pd.DataFrame) -> tuple[dict[str, dict[str, float]], float]:
    rates: dict[str, dict[str, float]] = {}
    fx = 4.45
    for _, p in df_pricing.iterrows():
        fx = float(p["usd_to_myr"])
        rates[str(p["model_name"]).strip().lower()] = {
            "in": float(p["input_usd_per_1m"]),
            "cached": float(p["cached_input_usd_per_1m"]),
            "out": float(p["output_usd_per_1m"]),
            "fx": fx,
        }
    return rates, fx


def compute_cost_columns(df: pd.DataFrame, df_pricing: pd.DataFrame) -> pd.DataFrame:
    """Attach ``est_usd`` / ``est_myr`` using eval.model_pricing rates."""
    out = df.copy()
    if out.empty:
        out["est_usd"] = pd.Series(dtype=float)
        out["est_myr"] = pd.Series(dtype=float)
        return out
    rates, fx = _pricing_map(df_pricing)
    default = {"in": 0.40, "cached": 0.10, "out": 1.60, "fx": fx}
    usd, myr = [], []
    for _, r in out.iterrows():
        rt = rates.get(str(r.get("model_name", "")).strip().lower(), default)
        inp = float(r.get("input_tokens") or 0)
        cached = float(r.get("cached_tokens") or 0)
        o = float(r.get("output_tokens") or 0)
        cost = (max(0.0, inp - cached) * rt["in"] + cached * rt["cached"] + o * rt["out"]) / 1e6
        usd.append(round(cost, 6))
        myr.append(round(cost * rt["fx"], 4))
    out["est_usd"] = usd
    out["est_myr"] = myr
    return out


def save_pricing_rates(df_edited: pd.DataFrame) -> None:
    from backend.etl.analytics.loader import DB_CONFIG  # admin-only dependency

    clean = df_edited.dropna(subset=["model_name"]).copy()
    clean["model_name"] = clean["model_name"].astype(str).str.strip()
    clean = clean[clean["model_name"] != ""]
    with psycopg2.connect(**DB_CONFIG) as conn, conn.cursor() as cur:
        for _, row in clean.iterrows():
            cur.execute(
                """
                INSERT INTO eval.model_pricing (model_name, input_usd_per_1m,
                    cached_input_usd_per_1m, output_usd_per_1m, usd_to_myr, updated_at)
                VALUES (%s, %s, %s, %s, %s, NOW())
                ON CONFLICT (model_name) DO UPDATE SET
                    input_usd_per_1m = EXCLUDED.input_usd_per_1m,
                    cached_input_usd_per_1m = EXCLUDED.cached_input_usd_per_1m,
                    output_usd_per_1m = EXCLUDED.output_usd_per_1m,
                    usd_to_myr = EXCLUDED.usd_to_myr,
                    updated_at = NOW();
                """,
                (row["model_name"], float(row["input_usd_per_1m"]),
                 float(row["cached_input_usd_per_1m"]), float(row["output_usd_per_1m"]),
                 float(row["usd_to_myr"])),
            )
        conn.commit()
    clear_cache()


def configured_models(df_pricing: pd.DataFrame) -> list[str]:
    from backend.llm.openai_client import get_allowed_models, get_model_aliases

    allowed = get_allowed_models()
    candidates: list[str] = []
    for m in list(get_model_aliases().values()) + df_pricing["model_name"].dropna().tolist():
        ms = str(m).strip()
        if ms and ms not in candidates:
            candidates.append(ms)
    if allowed:
        filtered = [m for m in candidates if m.lower() in allowed]
        return filtered or sorted(allowed)
    return candidates


def avg_cost_per_job(scans: pd.DataFrame, df_pricing: pd.DataFrame) -> pd.DataFrame:
    """Average tokens, latency and cost per successful scan, by model + effort."""
    ok = scans[scans["status"] == "success"]
    if ok.empty:
        return pd.DataFrame()
    ok = compute_cost_columns(ok, df_pricing)
    return (
        ok.groupby(["model_name", "reasoning_effort"], as_index=False)
        .agg(
            scans=("scan_id", "count"),
            avg_input=("input_tokens", "mean"),
            avg_output=("output_tokens", "mean"),
            avg_latency_ms=("latency_ms", "mean"),
            avg_skills=("skills_count", "mean"),
            usd_per_job=("est_usd", "mean"),
            total_usd=("est_usd", "sum"),
        )
        .sort_values("scans", ascending=False)
    )


# ---------------------------------------------------------------------------
# Background jobs
# ---------------------------------------------------------------------------
@dataclass
class Job:
    job_id: str
    kind: str
    label: str
    args: list[str]
    log_path: Path
    started: datetime
    proc: subprocess.Popen | None = field(default=None, repr=False)

    @property
    def returncode(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def state(self) -> str:
        if self.running:
            return "running"
        return "success" if self.returncode == 0 else "failed"

    def tail(self, lines: int = 40) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ""
        return "\n".join(text.splitlines()[-lines:])


@st.cache_resource
def _registry() -> dict[str, Job]:
    """Process-wide job registry (survives reruns and page switches)."""
    return {}


def launch_job(kind: str, label: str, args: list[str]) -> Job:
    """Start ``python -m frontend.admin.jobs <kind> <args>`` detached from the request."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    job_id = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}"
    log_path = LOG_DIR / f"{job_id}.log"
    cmd = [sys.executable, "-u", "-m", "frontend.admin.jobs", kind, *args]
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    log_fh = open(log_path, "w", encoding="utf-8")  # noqa: SIM115 - handed to the child
    proc = subprocess.Popen(
        cmd, cwd=str(PROJECT_ROOT), stdout=log_fh, stderr=subprocess.STDOUT,
        creationflags=flags, env=env,
    )
    job = Job(job_id, kind, label, args, log_path, datetime.now(), proc)
    _registry()[job_id] = job
    return job


def jobs() -> list[Job]:
    return sorted(_registry().values(), key=lambda j: j.started, reverse=True)


def running_jobs(kind: str | None = None) -> list[Job]:
    return [j for j in jobs() if j.running and (kind is None or j.kind == kind)]


def stop_job(job_id: str) -> None:
    job = _registry().get(job_id)
    if job and job.running and job.proc is not None:
        job.proc.terminate()
        time.sleep(0.2)


def forget_finished() -> None:
    reg = _registry()
    for k in [k for k, j in reg.items() if not j.running]:
        reg.pop(k, None)
