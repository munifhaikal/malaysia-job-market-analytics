"""Visual system shared by both dashboards: colours, Plotly styling, number formats.

Rules:
* One accent colour (``ACCENT``) for every single-series chart.
* Colour only when it encodes something: ``STATUS`` (Ops only) and
  ``ROLE_COLOURS`` (fixed per role in the Explorer).
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
import streamlit as st

ACCENT = "#6366f1"
ACCENT_SOFT = "#a5b4fc"
NEUTRAL = "#94a3b8"

STATUS = {
    "success": "#10b981",
    "ok": "#10b981",
    "partial": "#f59e0b",
    "warning": "#f59e0b",
    "failed": "#ef4444",
    "error": "#ef4444",
}

# Fixed role colours so a role looks the same on every Explorer chart.
ROLE_COLOURS = {
    "AI Engineer": "#6366f1",
    "Data Engineer": "#0ea5e9",
    "Data Analyst": "#10b981",
    "Data Scientist": "#f59e0b",
    "Machine Learning Engineer": "#ec4899",
    "Business Intelligence Analyst": "#8b5cf6",
    "Other": "#94a3b8",
}

SENIORITY_ORDER = ["Intern", "Junior", "Mid", "Senior", "Lead", "Manager"]
DEGREE_ORDER = ["Diploma", "Bachelor's", "Master's", "PhD"]


_MODE = "dark"


def set_mode(mode: str) -> None:
    """Each app declares its (locked) theme so charts match it from the first run."""
    global _MODE
    _MODE = mode


def _is_dark() -> bool:
    return _MODE == "dark"


def style_plotly(fig, height: int = 320, legend: bool = True):
    """Transparent, theme-aware Plotly layout used by every chart in both apps."""
    dark = _is_dark()
    text_c = "#a1a1aa" if dark else "#475569"
    grid_c = "#27272a" if dark else "#e2e8f0"
    fig.update_layout(
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=text_c, size=12),
        margin=dict(l=8, r=40, t=8, b=8),
        showlegend=legend,
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            orientation="h",
            yanchor="bottom",
            y=1.02,
            x=0,
            title_text="",
        ),
        hoverlabel=dict(font_size=12),
        bargap=0.25,
    )
    # automargin: grow the margin to fit long category labels (e.g. "Machine Learning")
    # instead of clipping their first letters against the card edge.
    fig.update_xaxes(gridcolor=grid_c, zerolinecolor=grid_c, title_font=dict(size=12), automargin=True)
    fig.update_yaxes(gridcolor=grid_c, zerolinecolor=grid_c, title_font=dict(size=12), automargin=True)
    _pad_for_outside_labels(fig)
    return fig


def _pad_for_outside_labels(fig, pad: float = 0.15) -> None:
    """Leave room past the longest bar so "outside" value labels (e.g. "31%") are not cut off.

    Only touches bar charts that show labels outside the bars and have no explicit axis range.
    Stacked bars are measured by their stacked total.
    """
    bars = [t for t in fig.data if t.type == "bar"]
    if not bars or not any(t.textposition == "outside" for t in bars):
        return
    horizontal = all(t.orientation == "h" for t in bars)
    axis = fig.layout.xaxis if horizontal else fig.layout.yaxis
    if axis.range is not None:
        return
    totals: dict = {}
    peak = 0.0
    for t in bars:
        vals = t.x if horizontal else t.y
        cats = t.y if horizontal else t.x
        if vals is None:
            continue
        if cats is None:
            cats = range(len(vals))
        for c, v in zip(cats, vals):
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            if fig.layout.barmode == "stack":
                totals[c] = totals.get(c, 0.0) + v
            else:
                peak = max(peak, v)
    peak = max([peak, *totals.values()])
    if peak > 0:
        rng = [0, peak * (1 + pad)]
        if horizontal:
            fig.update_xaxes(range=rng)
        else:
            fig.update_yaxes(range=rng)


def plotly_config() -> dict[str, Any]:
    return {"displayModeBar": False}


# ---------------------------------------------------------------------------
# Number formats: RM 5,200 / 42% / 1,234
# ---------------------------------------------------------------------------
def _missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def fmt_int(value: Any) -> str:
    return "–" if _missing(value) else f"{int(round(float(value))):,}"


def fmt_pct(value: Any, decimals: int = 0) -> str:
    return "–" if _missing(value) else f"{float(value):.{decimals}f}%"


def fmt_rm(value: Any) -> str:
    return "–" if _missing(value) else f"RM {float(value):,.0f}"


def fmt_usd(value: Any, decimals: int = 2) -> str:
    return "–" if _missing(value) else f"US${float(value):,.{decimals}f}"


def fmt_age(secs: int | float | None) -> str:
    """Compact elapsed time: 45 s, 12 min, 3 h, 6 d."""
    if secs is None or (isinstance(secs, float) and math.isnan(secs)):
        return "never"
    s = max(0, int(secs))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def share(part: float, whole: float) -> float | None:
    return None if not whole else 100.0 * part / whole


# ---------------------------------------------------------------------------
# Table column formats
# ---------------------------------------------------------------------------
_DT = "YYYY-MM-DD HH:mm"


def _column_config() -> dict[str, Any]:
    cc = st.column_config
    return {
        "monthly_salary_myr": cc.NumberColumn("Monthly salary", format="RM %d"),
        "job_min_salary": cc.NumberColumn(format="localized"),
        "job_max_salary": cc.NumberColumn(format="localized"),
        "job_apply_link": cc.LinkColumn("Apply", display_text="Open"),
        "date_posted": cc.DateColumn("Posted", format="YYYY-MM-DD"),
        "run_at": cc.DatetimeColumn("Run at", format=_DT),
        "scanned_at": cc.DatetimeColumn("Scanned", format=_DT),
        "ingested_at": cc.DatetimeColumn("Ingested", format=_DT),
        "processed_at": cc.DatetimeColumn("Processed", format=_DT),
        "first_seen_at": cc.DatetimeColumn("First seen", format=_DT),
        "last_seen_at": cc.DatetimeColumn("Last seen", format=_DT),
        "cleaned_at": cc.DatetimeColumn(format=_DT),
        "enriched_at": cc.DatetimeColumn("Enriched", format=_DT),
        "updated_at": cc.DatetimeColumn(format=_DT),
        "fresh_grad_accepted": cc.CheckboxColumn("Fresh grad"),
        "is_salary_estimated": cc.CheckboxColumn("Estimated"),
        "est_usd": cc.NumberColumn("Est. USD", format="$%.4f"),
        "est_myr": cc.NumberColumn("Est. MYR", format="RM %.3f"),
        "latency_ms": cc.NumberColumn("Latency", format="%d ms"),
        "size_kb": cc.NumberColumn("Size", format="%.1f KB"),
        "error_message": cc.TextColumn("Error", width="large"),
        "null_pct": cc.ProgressColumn("Null %", format="%.0f%%", min_value=0, max_value=100),
    }


def col_cfg(df: pd.DataFrame | None) -> dict[str, Any]:
    """Column config for the columns present in ``df``."""
    if df is None or len(df.columns) == 0:
        return {}
    cfg = _column_config()
    return {k: v for k, v in cfg.items() if k in df.columns}
