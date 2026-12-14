"""Targeted LLM extraction runner (the former "AI Extraction Lab" scanner).

For small, hand-picked or multi-model experiments that you want to watch
interactively. Bulk backlog extraction runs as a background job instead.
"""

from __future__ import annotations

import time
from typing import Any

import pandas as pd
import psycopg2
import streamlit as st

from frontend.admin.ops import compute_cost_columns, configured_models
from frontend.shared import db
from frontend.shared.components import Kpi, data_table, kpi_row
from frontend.shared.db import query_df
from frontend.shared.theme import fmt_int


def render_lab(df_pricing: pd.DataFrame) -> None:
    from backend.etl.analytics.loader import (
        DB_CONFIG, MAX_DESCRIPTION_LEN, PROMPT_VERSION, build_analytics_row,
        build_db_reference_hint, extract_with_openai, fetch_job_by_staging_id,
        get_existing_analytics_job_id, insert_job_and_enrichments, insert_model_scan,
        load_live_certification_registry, load_live_education_registry, load_live_skill_registry,
    )
    from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run
    from backend.llm.openai_client import (
        flush_langfuse, get_openai_client, is_reasoning_model, resolve_model, resolve_reasoning_effort,
    )

    staging = query_df("""
        SELECT s.id AS staging_id, s.job_title, COALESCE(s.employer_name, 'Unknown') AS employer_name,
               COALESCE(length(s.job_description), 0) AS desc_chars, (a.id IS NOT NULL) AS in_gold
        FROM staging.jobs s LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        WHERE NOT s.is_duplicate ORDER BY s.id;
    """)
    if staging.empty:
        st.info("No active staging jobs.")
        return
    existing = query_df("""
        SELECT staging_id, model_name, reasoning_effort, prompt_version, status, output_tokens
        FROM analytics.model_scans;
    """)
    ok = existing[existing["status"] == "success"]
    hist_out = ok.groupby(["model_name", "reasoning_effort"])["output_tokens"].mean().to_dict()
    done_keys = set(zip(ok["staging_id"].astype(int), ok["model_name"], ok["reasoning_effort"], ok["prompt_version"]))

    models = configured_models(df_pricing)
    c1, c2 = st.columns(2)
    mode = c1.segmented_control("Write results to", ["Sandbox only", "Gold tables"], default="Sandbox only",
                                key="lab_mode") or "Sandbox only"
    target = c2.segmented_control("Jobs", ["Pick jobs", "Next pending"], default="Pick jobs",
                                  key="lab_target") or "Pick jobs"
    m1, m2, m3 = st.columns([2, 1, 1])
    sel_models = m1.multiselect("Models", models, default=models[:1], key="lab_models")
    effort = m2.selectbox("Reasoning effort", ["low", "medium", "high", "default", "none"], key="lab_effort")
    max_jobs = int(m3.number_input("Max jobs", 1, 100, 3, key="lab_max"))
    g1, g2, g3 = st.columns(3)
    budget = int(g1.number_input("Token stop-loss", 5000, 2_000_000, 25000, step=5000, key="lab_budget"))
    delay = g2.number_input("Delay between calls (s)", 0.0, 5.0, 1.0, step=0.5, key="lab_delay")
    desc_cap = int(g3.number_input("Max description chars", 3000, 15000, MAX_DESCRIPTION_LEN, step=1000,
                                   key="lab_desc"))
    skip_dups = st.checkbox("Skip job + model + effort combinations already scanned", value=True, key="lab_skip")
    use_hints = st.checkbox("Give the model existing skill/degree/cert names as hints", value=True, key="lab_hints")

    if target == "Pick jobs":
        labels = {int(r.staging_id): f"[{int(r.staging_id)}] {r.job_title} · {r.employer_name}"
                  f"{' (enriched)' if r.in_gold else ''}" for r in staging.itertuples()}
        ids = st.multiselect("Staging jobs", list(labels), format_func=labels.get, key="lab_ids")[:max_jobs]
    else:
        ids = [int(x) for x in staging.loc[~staging["in_gold"], "staging_id"].head(max_jobs)]
        st.caption(f"Next pending staging ids: {ids or 'none'}")

    lookup = staging.set_index("staging_id")
    queue: list[dict[str, Any]] = []
    skipped = 0
    for sid in ids:
        est_in = int(min(int(lookup.at[sid, "desc_chars"]), desc_cap) / 4) + 650 + (150 if use_hints else 0)
        for mdl in sel_models:
            rm = resolve_model(mdl)
            _, eff = resolve_reasoning_effort(rm, effort)
            if skip_dups and (sid, rm, eff, PROMPT_VERSION) in done_keys:
                skipped += 1
                continue
            est_out = int(hist_out.get((rm, eff), 1800.0 if is_reasoning_model(rm) else 500.0))
            queue.append({"staging_id": sid, "job_title": lookup.at[sid, "job_title"], "model_name": rm,
                          "logged_effort": eff, "input_tokens": est_in, "cached_tokens": 0,
                          "output_tokens": est_out, "est_total_tokens": est_in + est_out})
    est = compute_cost_columns(pd.DataFrame(queue), df_pricing) if queue else pd.DataFrame()
    kpi_row([
        Kpi("Planned API calls", fmt_int(len(queue))),
        Kpi("Skipped (already scanned)", fmt_int(skipped)),
        Kpi("Est. tokens", fmt_int(est["est_total_tokens"].sum()) if queue else "0"),
        Kpi("Est. cost", f"US${est['est_usd'].sum():.4f}" if queue else "US$0"),
    ])

    confirm = True
    if mode == "Gold tables":
        confirm = st.checkbox("I understand this replaces the enrichment rows for these jobs", key="lab_confirm")
    if not st.button(f"Run {len(queue)} call(s)", type="primary", disabled=not (queue and confirm),
                     icon=":material/play_arrow:", key="lab_run"):
        return

    run_mode = "pipeline" if mode == "Gold tables" else "sandbox"
    client = get_openai_client()
    conn = psycopg2.connect(**DB_CONFIG)
    regs = (load_live_skill_registry(conn), load_live_education_registry(conn),
            load_live_certification_registry(conn))
    prog = st.progress(0.0, text="Starting…")
    rows: list[dict[str, Any]] = []
    cum = 0
    stopped = False
    try:
        for i, item in enumerate(queue):
            if i and cum >= budget:
                stopped = True
                break
            sid, mdl = item["staging_id"], item["model_name"]
            prog.progress(i / len(queue), text=f"[{i + 1}/{len(queue)}] job {sid} · {mdl}")
            jobs = fetch_job_by_staging_id(conn, sid)
            if not jobs:
                continue
            job = jobs[0]
            desc_len = len(job["job_description"] or "")
            try:
                hints = build_db_reference_hint(job, live_registry=regs[0], live_edu_registry=regs[1],
                                                live_cert_registry=regs[2]) if use_hints else None
                ext, usage = extract_with_openai(client, mdl, job, reasoning_effort=effort,
                                                 max_description_len=desc_cap, db_hints=hints)
                cum += int(usage.get("total", 0))
                if run_mode == "sandbox":
                    gid = get_existing_analytics_job_id(conn, sid)
                else:
                    gid = insert_job_and_enrichments(conn, build_analytics_row(job, ext), ext, commit=False,
                                                     live_registry=regs[0], live_edu_registry=regs[1],
                                                     live_cert_registry=regs[2])
                scan_id = insert_model_scan(conn, sid, gid, usage["model"], usage["reasoning_effort"], desc_len,
                                            usage, ext=ext, status="success", run_mode=run_mode)
                rows.append({"scan_id": scan_id, "staging_id": sid, "job_title": item["job_title"],
                             "model_name": usage["model"], "skills": len(ext.skills),
                             "input_tokens": usage.get("input", 0), "cached_tokens": usage.get("cached", 0),
                             "output_tokens": usage.get("output", 0), "latency_ms": usage.get("latency_ms"),
                             "status": "success"})
            except Exception as err:  # noqa: BLE001 - logged per call
                conn.rollback()
                insert_model_scan(conn, sid, None, mdl, item["logged_effort"], desc_len, {}, ext=None,
                                  status="failed", error_message=str(err), run_mode=run_mode)
                rows.append({"staging_id": sid, "job_title": item["job_title"], "model_name": mdl,
                             "status": f"failed: {err}"})
            if i < len(queue) - 1:
                time.sleep(delay)
        prog.progress(1.0, text="Done")
        n_ok = sum(r["status"] == "success" for r in rows)
        log_pipeline_run(conn, stage="dashboard_scanner", search_query=f"mode={run_mode} models={','.join(sel_models)}",
                         analytics_inserted=n_ok if run_mode == "pipeline" else 0,
                         records_failed=len(rows) - n_ok, status=compute_run_status(n_ok, len(rows) - n_ok),
                         error_message="Stopped by token budget" if stopped else None)
    finally:
        conn.close()
        flush_langfuse(verbose=False)
        db.clear_cache()
    (st.warning if stopped else st.success)(
        f"{'Stopped at the token stop-loss after' if stopped else 'Completed'} {len(rows)} call(s), {cum:,} tokens."
    )
    if rows:
        data_table(compute_cost_columns(pd.DataFrame(rows), df_pricing))
