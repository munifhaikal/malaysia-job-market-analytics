"""Record inspector: trace one job through raw -> staging -> gold, with scan history."""

import pandas as pd
import streamlit as st

from frontend.shared import queries
from frontend.shared.components import Kpi, data_table, empty_state, kpi_row, page_header
from frontend.shared.db import query_df
from frontend.shared.theme import fmt_int, fmt_rm

page_header("Record inspector", "Find a job by id, title or employer and see it in every layer.")

term = st.text_input(
    "Search", placeholder="staging id, raw id, Gold id, JSearch job id, title or employer",
    key="ri_term", icon=":material/search:", persist_state="session",
).strip()

if not term:
    recent = query_df("""
        SELECT s.id AS staging_id, s.raw_id, a.id AS gold_id, s.job_title, s.employer_name,
               s.job_state, s.is_duplicate, s.first_seen_at,
               (SELECT count(*) FROM analytics.model_scans m WHERE m.staging_id = s.id) AS scans
        FROM staging.jobs s LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        ORDER BY s.id DESC LIMIT 50;
    """)
    st.caption("Most recently staged jobs. Select a row to inspect it.")
    results = recent
else:
    results = queries.record_search(term)
    st.caption(f"{fmt_int(len(results))} match(es). Select a row to inspect it.")

if results.empty:
    empty_state("No matching jobs.")
    st.stop()

event = st.dataframe(results, hide_index=True, width="stretch", on_select="rerun",
                     selection_mode="single-row", key="ri_table", height=260)
rows = event.selection.rows
if not rows:
    st.stop()

sid = int(results.iloc[rows[0]]["staging_id"])
stg = query_df("SELECT * FROM staging.jobs WHERE id = :s", {"s": sid}).iloc[0]
gold = query_df("SELECT * FROM analytics.jobs WHERE staging_id = :s", {"s": sid})
g = gold.iloc[0] if not gold.empty else None
scans = query_df("""
    SELECT scan_id, model_name, reasoning_effort, prompt_version, run_mode, status,
           input_tokens, output_tokens, total_tokens, latency_ms, skills_count, error_message, scanned_at
    FROM analytics.model_scans WHERE staging_id = :s ORDER BY scan_id DESC;
""", {"s": sid})

st.space("small")
st.subheader(str(stg["job_title"] or "Untitled job"), anchor=False)
st.caption(" · ".join(str(x) for x in [stg["employer_name"], stg["job_city"], stg["job_state"]] if x))
kpi_row([
    Kpi("Staging id", str(sid), help=f"raw id {stg['raw_id']}"),
    Kpi("Duplicate", "Yes" if stg["is_duplicate"] else "No",
        help=f"Duplicate of staging id {int(stg['duplicate_of'])}" if pd.notna(stg["duplicate_of"]) else None),
    Kpi("Gold id", str(int(g["id"])) if g is not None else "Not enriched"),
    Kpi("Scans", fmt_int(len(scans))),
])

t_gold, t_stg, t_scans, t_raw = st.tabs(["Gold profile", "Staging row", "Scan history", "Raw JSON"],
                                         key="ri_tabs", on_change="rerun")
if t_gold.open:
    with t_gold:
        if g is None:
            empty_state("This job has not been through LLM extraction yet.")
        else:
            a, b, c, d = st.columns(4)
            a.metric("Function", g["job_function"] or "–", border=True)
            b.metric("Seniority", g["seniority_level"] or "–", border=True)
            c.metric("Arrangement", g["work_arrangement"] or "–", border=True)
            d.metric("Monthly salary", fmt_rm(g["monthly_salary_myr"]), border=True,
                     help="Estimated" if g["is_salary_estimated"] else None)
            gid = int(g["id"])
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Skills**")
                data_table(queries.job_skills(gid), height=300)
            with c2:
                st.markdown("**Education**")
                data_table(queries.job_education(gid))
                st.markdown("**Certifications**")
                data_table(queries.job_certifications(gid))
                st.markdown("**Experience**")
                data_table(query_df("SELECT min_years, max_years, fresh_grad_accepted "
                                    "FROM analytics.job_experience_requirements WHERE job_id = :j", {"j": gid}))
if t_stg.open:
    with t_stg:
        st.dataframe(stg.drop(labels=["job_description"]).astype(str).rename("value"), width="stretch")
        with st.expander("Description"):
            st.text(stg["job_description"] or "")
if t_scans.open:
    with t_scans:
        if scans.empty:
            empty_state("No scans for this job.")
        else:
            data_table(scans)
            pick = st.selectbox("Show extracted JSON for scan", scans["scan_id"].tolist(), key="ri_scan")
            j = query_df("SELECT extracted_json FROM analytics.model_scans WHERE scan_id = :s", {"s": int(pick)})
            st.json(j.iloc[0]["extracted_json"] or {}, expanded=1)
if t_raw.open:
    with t_raw:
        if pd.isna(stg["raw_id"]):
            empty_state("No raw row linked.")
        else:
            st.json(queries.raw_payload(int(stg["raw_id"])), expanded=1)
