"""Role-aware database access shared by both dashboards.

Each app calls ``configure(role)`` once in its entry point:

* ``"admin"``  (Ops Console) connects as ``DB_USER`` / ``DB_PASSWORD``.
* ``"reader"`` (Market Explorer) connects as the read-only ``analytics_reader``
  role (``EXPLORER_DB_USER`` / ``EXPLORER_DB_PASSWORD``), which can only
  SELECT from the ``analytics`` schema.

This module deliberately imports nothing from ``backend/etl/`` or ``backend/llm/``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)

_ROLE = "admin"


def configure(role: str) -> None:
    """Select which database role this app process uses ("admin" or "reader")."""
    global _ROLE
    if role not in {"admin", "reader"}:
        raise ValueError(f"Unknown role: {role}")
    _ROLE = role


def current_role() -> str:
    return _ROLE


def _credentials(role: str) -> tuple[str, str]:
    if role == "reader":
        user = os.getenv("EXPLORER_DB_USER", "analytics_reader")
        password = os.getenv("EXPLORER_DB_PASSWORD")
        if not password:
            raise RuntimeError("EXPLORER_DB_PASSWORD is missing from .env")
        return user, password
    password = os.getenv("DB_PASSWORD")
    if not password:
        raise RuntimeError("DB_PASSWORD is missing from .env")
    return os.getenv("DB_USER", "postgres"), password


def db_label() -> str:
    """Host:port/db string for status captions (never includes credentials)."""
    return (
        f"{os.getenv('DB_HOST', 'localhost')}:{os.getenv('DB_PORT', '5434')}"
        f"/{os.getenv('DB_NAME', 'jobmarket')}"
    )


@st.cache_resource
def get_engine(role: str | None = None) -> Engine:
    role = role or _ROLE
    user, password = _credentials(role)
    url = (
        f"postgresql+psycopg2://{user}:{password}@{os.getenv('DB_HOST', 'localhost')}:"
        f"{os.getenv('DB_PORT', '5434')}/{os.getenv('DB_NAME', 'jobmarket')}"
    )
    return create_engine(url, pool_pre_ping=True)


@st.cache_data(ttl=60, show_spinner=False)
def _cached_query(sql: str, params: tuple[tuple[str, Any], ...], role: str) -> pd.DataFrame:
    with get_engine(role).connect() as conn:
        return pd.read_sql_query(text(sql), conn, params=dict(params))


def query_df(sql: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    """Run a parameterised SELECT with the app's role and cache the result for 60 s."""
    frozen = tuple(sorted((params or {}).items()))
    return _cached_query(sql, frozen, _ROLE)


def check_connection() -> tuple[bool, str | None]:
    try:
        query_df("SELECT 1 AS ok")
        return True, None
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI
        return False, str(exc)


def clear_cache() -> None:
    _cached_query.clear()
