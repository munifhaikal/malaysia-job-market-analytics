"""Data layers: Bronze / Silver / Gold browsers and a data quality tab."""

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.shared import queries
from frontend.shared.components import (
    Kpi, chart_card, data_table, empty_state, kpi_row, page_header, show_chart,
)
from frontend.shared.theme import ACCENT, NEUTRAL, fmt_int, fmt_pct, share

page_header("Data layers", "Browse each medallion layer with the same filters, and check data quality.")

t_bronze, t_silver, t_gold, t_dq = st.tabs(
    ["Bronze · raw", "Silver · staging", "Gold · analytics", "Data quality"],
    key="dl_tabs", on_change="rerun",
)


def _search(df: pd.DataFrame, term: str, cols: list[str]) -> pd.DataFrame:
    if not term:
        return df
    mask = pd.Series(False, index=df.index)
    for c in cols:
        mask |= df[c].fillna("").astype(str).str.contains(term, case=False, regex=False)
    return df[mask]


def _pick(col, label: str, series: pd.Series, key: str) -> list:
    return col.multiselect(label, sorted(series.dropna().unique().tolist()), key=key)


# ---------------------------------------------------------------------------
if t_bronze.open:
    with t_bronze:
        df = queries.raw_jobs()
        if df.empty:
            empty_state("No rows in raw.jobs.")
        else:
            f1, f2, f3 = st.columns([2, 1, 1.5])
            term = f1.text_input("Search source id or query", key="br_q")
            proc = f2.segmented_control("Status", ["All", "Processed", "Pending"], default="All", key="br_proc")
            queries_sel = _pick(f3, "Search query", df["search_query"], "br_sq")
            v = _search(df, term, ["source_job_id", "search_query"])
            if queries_sel:
                v = v[v["search_query"].isin(queries_sel)]
            if proc == "Processed":
                v = v[v["processed_at"].notna()]
            elif proc == "Pending":
                v = v[v["processed_at"].isna()]

            kpi_row([
                Kpi("Raw rows", fmt_int(len(v))),
                Kpi("Processed", fmt_int(v["processed_at"].notna().sum())),
                Kpi("Pending", fmt_int(v["processed_at"].isna().sum())),
                Kpi("Search queries", fmt_int(v["search_query"].nunique())),
            ])
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Rows per search query", n=len(v), unit="rows"):
                    agg = v.assign(Status=v["processed_at"].notna().map({True: "Processed", False: "Pending"}),
                                   Query=v["search_query"].fillna("Unknown")) \
                        .groupby(["Query", "Status"], as_index=False).size()
                    fig = px.bar(agg, x="size", y="Query", color="Status", orientation="h",
                                 color_discrete_map={"Processed": ACCENT, "Pending": "#f59e0b"},
                                 labels={"size": "Rows", "Query": ""})
                    show_chart(fig, height=340)
            with c2:
                with chart_card("Rows ingested per day", n=len(v), unit="rows"):
                    daily = v.assign(day=pd.to_datetime(v["ingested_at"]).dt.date) \
                        .groupby("day", as_index=False).size()
                    fig = px.bar(daily, x="day", y="size", color_discrete_sequence=[ACCENT],
                                 labels={"day": "", "size": "Rows"})
                    show_chart(fig, height=340, legend=False)
            with st.expander(f"Raw rows ({fmt_int(len(v))})"):
                data_table(v.head(2000), key="br_table")
                if not v.empty:
                    rid = st.selectbox("Inspect raw JSON payload for id", v["id"].head(2000).tolist(), key="br_rid")
                    if st.toggle("Show payload", key="br_show"):
                        st.json(queries.raw_payload(int(rid)), expanded=1)

# ---------------------------------------------------------------------------
if t_silver.open:
    with t_silver:
        df = queries.staging_jobs()
        if df.empty:
            empty_state("No rows in staging.jobs.")
        else:
            f1, f2, f3 = st.columns([2, 1, 1.5])
            term = f1.text_input("Search title, employer or location", key="sv_q")
            dup = f2.segmented_control("Rows", ["Active", "Duplicates", "All"], default="Active", key="sv_dup")
            states = _pick(f3, "State", df["job_state"], "sv_state")
            v = _search(df, term, ["job_title", "employer_name", "job_location"])
            if states:
                v = v[v["job_state"].isin(states)]
            scope = v if dup == "All" else v[v["is_duplicate"] == (dup == "Duplicates")]

            dup_n = int(v["is_duplicate"].sum())
            kpi_row([
                Kpi("Staging rows", fmt_int(len(v))),
                Kpi("Active (canonical)", fmt_int(len(v) - dup_n)),
                Kpi("Duplicates", fmt_int(dup_n)),
                Kpi("Duplicate rate", fmt_pct(share(dup_n, len(v)), 1)),
            ])
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Top states", n=len(scope), unit="rows"):
                    agg = scope["job_state"].fillna("Unknown").value_counts().head(12).reset_index()
                    fig = px.bar(agg.sort_values("count"), x="count", y="job_state", orientation="h",
                                 color_discrete_sequence=[ACCENT], labels={"count": "Rows", "job_state": ""})
                    show_chart(fig, height=340, legend=False)
            with c2:
                with chart_card("Employment type", n=len(scope), unit="rows"):
                    agg = scope["job_employment_type"].fillna("Unknown").value_counts().reset_index()
                    fig = px.bar(agg.sort_values("count"), x="count", y="job_employment_type", orientation="h",
                                 color_discrete_sequence=[ACCENT], labels={"count": "Rows", "job_employment_type": ""})
                    show_chart(fig, height=340, legend=False)
            with st.expander(f"Staging rows ({fmt_int(len(scope))})"):
                data_table(scope.head(2000), key="sv_table")

# ---------------------------------------------------------------------------
if t_gold.open:
    with t_gold:
        entity = st.segmented_control(
            "Table", ["Jobs", "Skills", "Education", "Experience", "Certifications"],
            default="Jobs", key="gd_entity",
        ) or "Jobs"
        f1, f2 = st.columns([2, 1.5])
        term = f1.text_input("Search job title (and skill / degree / certification)", key="gd_q")
        if entity == "Jobs":
            df = queries.gold_jobs()
            funcs = _pick(f2, "Job function", df["job_function"], "gd_fn")
            v = _search(df, term, ["job_title", "employer_name"])
            if funcs:
                v = v[v["job_function"].isin(funcs)]
            kpi_row([
                Kpi("Gold jobs", fmt_int(len(v))),
                Kpi("With salary", fmt_int(v["monthly_salary_myr"].notna().sum())),
                Kpi("States", fmt_int(v["job_state"].nunique())),
                Kpi("Functions", fmt_int(v["job_function"].nunique())),
            ])
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Jobs by function", n=len(v)):
                    agg = v["job_function"].fillna("Unset").value_counts().reset_index()
                    fig = px.bar(agg.sort_values("count"), x="count", y="job_function", orientation="h",
                                 color_discrete_sequence=[ACCENT], labels={"count": "Jobs", "job_function": ""})
                    show_chart(fig, height=300, legend=False)
            with c2:
                with chart_card("Jobs enriched per day", n=len(v)):
                    daily = v.assign(day=pd.to_datetime(v["enriched_at"]).dt.date).groupby("day", as_index=False).size()
                    fig = px.bar(daily, x="day", y="size", color_discrete_sequence=[ACCENT],
                                 labels={"day": "", "size": "Jobs"})
                    show_chart(fig, height=300, legend=False)
        else:
            df = queries.gold_table(entity.lower())
            funcs = _pick(f2, "Job function", df["job_function"], "gd_fn2")
            name_col = {"Skills": "skill_name", "Education": "degree_field",
                        "Experience": "job_title", "Certifications": "certification_name"}[entity]
            v = _search(df, term, list(dict.fromkeys(["job_title", name_col])))
            if funcs:
                v = v[v["job_function"].isin(funcs)]
            kpi_row([
                Kpi("Rows", fmt_int(len(v))),
                Kpi("Distinct jobs", fmt_int(v["job_id"].nunique())),
                Kpi("Distinct values", fmt_int(v[name_col].nunique()) if entity != "Experience" else "–"),
                Kpi("Rows per job", f"{len(v) / max(1, v['job_id'].nunique()):.1f}"),
            ])
            if entity != "Experience":
                st.space("small")
                with chart_card(f"Most frequent {entity.lower()}", n=v["job_id"].nunique()):
                    top = v.groupby(name_col)["job_id"].nunique().nlargest(20).reset_index()
                    fig = px.bar(top.sort_values("job_id"), x="job_id", y=name_col, orientation="h",
                                 color_discrete_sequence=[ACCENT], labels={"job_id": "Jobs", name_col: ""})
                    show_chart(fig, height=440, legend=False)
        with st.expander(f"{entity} rows ({fmt_int(len(v))})"):
            data_table(v.head(3000), key="gd_table")

# ---------------------------------------------------------------------------
if t_dq.open:
    with t_dq:
        s = queries.data_quality_summary()
        g = s.get("gold_jobs", 0)
        kpi_row([
            Kpi("'Other' role share", fmt_pct(share(s.get("gold_other", 0), g)),
                help=f"{fmt_int(s.get('gold_other'))} of {fmt_int(g)} Gold jobs have job_function 'Other' or empty."),
            Kpi("Unknown state", fmt_pct(share(s.get("gold_unknown_state", 0), g)),
                help=f"{fmt_int(s.get('gold_unknown_state'))} Gold jobs have no state."),
            Kpi("Non-Malaysia rows", fmt_int(s.get("gold_non_my"))),
            Kpi("Missing date posted", fmt_int(s.get("gold_no_date")),
                help=f"Jobs with no extracted skills: {fmt_int(s.get('gold_no_skills'))}"),
        ])
        st.space("small")
        c1, c2 = st.columns(2)
        with c1:
            with chart_card("Missing values in key columns", note="% of rows (Silver = active rows only)"):
                nulls = queries.data_quality_columns()
                nulls["label"] = nulls["layer"] + " · " + nulls["column_name"]
                nulls["null_pct"] = nulls["null_pct"].astype(float)
                fig = px.bar(nulls.sort_values("null_pct"), x="null_pct", y="label", orientation="h",
                             color="layer", color_discrete_map={"Silver": NEUTRAL, "Gold": ACCENT},
                             labels={"null_pct": "% missing", "label": ""}, range_x=[0, 100])
                show_chart(fig, height=380)
        with c2:
            with chart_card("Duplicate rate per collection day", note="share of staged rows flagged duplicate"):
                d = queries.duplicate_rate_by_run()
                d["duplicate_pct"] = d["duplicate_pct"].astype(float)
                fig = px.bar(d, x="collected_on", y="duplicate_pct", text="rows",
                             color_discrete_sequence=[ACCENT],
                             labels={"collected_on": "", "duplicate_pct": "% duplicates"})
                fig.update_traces(texttemplate="n=%{text}", textposition="outside", cliponaxis=False)
                show_chart(fig, height=380, legend=False)
        with st.expander("Null share table"):
            data_table(nulls[["layer", "column_name", "null_pct"]])
