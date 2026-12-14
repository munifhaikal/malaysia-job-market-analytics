"""Page-template building blocks shared by both dashboards.

Every page follows the same shape:
    page_header(title, subtitle)
    -> filter row
    -> kpi_row([...])            (max 4)
    -> chart cards in 2 columns  (chart_card(title, n=...))
    -> detail table in an expander
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

import pandas as pd
import streamlit as st

from frontend.shared.theme import col_cfg, fmt_int, plotly_config, style_plotly


@dataclass
class Kpi:
    label: str
    value: str
    help: str | None = None
    delta: str | None = None
    delta_color: str = "normal"


def page_header(title: str, subtitle: str) -> None:
    st.title(title, anchor=False)
    st.caption(subtitle)


def kpi_row(kpis: list[Kpi]) -> None:
    """Up to four bordered metrics of equal width."""
    cols = st.columns(len(kpis))
    for col, k in zip(cols, kpis):
        col.metric(
            k.label,
            k.value,
            delta=k.delta,
            delta_color=k.delta_color,
            help=k.help,
            border=True,
        )


def n_caption(n: int | None, unit: str = "jobs", extra: str | None = None) -> str:
    parts = []
    if n is not None:
        parts.append(f"n = {fmt_int(n)} {unit}")
    if extra:
        parts.append(extra)
    return " · ".join(parts)


@contextmanager
def chart_card(
    title: str,
    n: int | None = None,
    unit: str = "jobs",
    note: str | None = None,
) -> Iterator[None]:
    """Bordered card: takeaway title, then "n = X jobs" (and an optional note)."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        cap = n_caption(n, unit, note)
        if cap:
            st.caption(cap)
        yield


def show_chart(fig, height: int = 320, legend: bool = True, key: str | None = None) -> None:
    st.plotly_chart(
        style_plotly(fig, height=height, legend=legend),
        width="stretch",
        config=plotly_config(),
        key=key,
    )


def empty_state(message: str = "No data for the current filters.", hint: str | None = None) -> None:
    """The one empty-state used everywhere."""
    st.info(message + (f"\n\n{hint}" if hint else ""), icon=":material/search_off:")


def data_table(df: pd.DataFrame, key: str | None = None, height: int | str = "auto", **kwargs) -> None:
    st.dataframe(
        df,
        width="stretch",
        hide_index=True,
        column_config=kwargs.pop("column_config", None) or col_cfg(df),
        key=key,
        height=height,
        **kwargs,
    )


def table_expander(label: str, df: pd.DataFrame, key: str | None = None, expanded: bool = False) -> None:
    with st.expander(f"{label} ({fmt_int(len(df))} rows)", expanded=expanded):
        if df.empty:
            empty_state()
        else:
            data_table(df, key=key)


def status_badge(status: str | None) -> None:
    s = (status or "unknown").lower()
    color = {"success": "green", "partial": "orange", "failed": "red", "running": "blue"}.get(s, "gray")
    st.badge(s, color=color)
