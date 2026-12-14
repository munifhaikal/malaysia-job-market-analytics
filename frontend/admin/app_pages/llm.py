"""LLM extraction: run, scans log, cost & tokens, model comparison."""

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.admin import ops
from frontend.admin.lab import render_lab
from frontend.admin.widgets import jobs_panel, start_job
from frontend.shared import queries
from frontend.shared.components import (
    Kpi, chart_card, data_table, empty_state, kpi_row, page_header, show_chart,
)
from frontend.shared.db import query_df
from frontend.shared.theme import ACCENT, STATUS, fmt_int, fmt_pct, fmt_usd
from backend.llm.openai_client import resolve_model, resolve_reasoning_effort

page_header("LLM extraction", "Turn job descriptions into skills and requirements, and keep an eye on tokens and cost.")

pricing = queries.model_pricing()
scans_all = queries.model_scans()

t_run, t_scans, t_cost, t_cmp = st.tabs(
    ["Run", "Scans", "Cost & tokens", "Model comparison"], key="llm_tabs", on_change="rerun"
)

# ---------------------------------------------------------------------------
if t_run.open:
    with t_run:
        counts = queries.pipeline_counts()
        per_job = ops.avg_cost_per_job(scans_all, pricing)
        kpi_row([
            Kpi("Active jobs awaiting extraction", fmt_int(counts["unscanned"])),
            Kpi("LLM coverage", fmt_pct(queries.coverage_pct(counts))),
            Kpi("Successful scans", fmt_int((scans_all["status"] == "success").sum())),
            Kpi("Spend to date", fmt_usd(ops.compute_cost_columns(scans_all, pricing)["est_usd"].sum())),
        ])
        st.space("small")
        left, right = st.columns([1.1, 1])
        with left:
            with st.container(border=True):
                st.markdown("**Extract the backlog (background job)**")
                st.caption("Processes active jobs with no Gold row yet, oldest first, and writes to the Gold tables.")
                models = ops.configured_models(pricing)
                a, b = st.columns(2)
                model = a.selectbox("Model", models, key="bk_model")
                effort = b.selectbox("Reasoning effort", ["low", "medium", "high", "default", "none"], key="bk_effort")
                c, d = st.columns(2)
                limit = int(c.number_input("Max jobs (0 = all)", 0, 5000, 0, key="bk_limit"))
                delay = d.number_input("Delay between calls (s)", 0.0, 5.0, 0.5, step=0.5, key="bk_delay")
                sandbox = st.checkbox("Sandbox only (log scans, don't write Gold)", key="bk_sandbox")

                n_jobs = counts["unscanned"] if limit == 0 else min(limit, counts["unscanned"])
                _, eff_key = resolve_reasoning_effort(resolve_model(model), effort)
                hist = per_job[(per_job["model_name"] == model) & (per_job["reasoning_effort"] == eff_key)] \
                    if not per_job.empty else pd.DataFrame()
                unit = float(hist["usd_per_job"].iloc[0]) if not hist.empty else None
                if unit is None:
                    st.caption(f"No history for {model} ({eff_key}) yet, so no cost estimate.")
                else:
                    st.metric("Estimated cost", fmt_usd(unit * n_jobs),
                              help=f"{fmt_int(n_jobs)} jobs × {fmt_usd(unit, 4)} average per job "
                                   f"(from {fmt_int(hist['scans'].iloc[0])} past scans)", border=True)
                confirm = st.checkbox(f"Start extraction for {fmt_int(n_jobs)} jobs", key="bk_confirm")
                if st.button("Start backlog extraction", type="primary", disabled=not (confirm and n_jobs),
                             icon=":material/rocket_launch:"):
                    args = ["--model", model, "--effort", effort, "--delay", str(delay)]
                    if limit:
                        args += ["--limit", str(limit)]
                    if sandbox:
                        args.append("--scan-only")
                    start_job("extract", f"Extract {fmt_int(n_jobs)} jobs with {model}", args)
        with right:
            jobs_panel(("extract",), key="llm_jobs")

        with st.expander("Targeted runs: pick jobs, compare models, sandbox experiments"):
            render_lab(pricing)
        with st.expander("Pricing and FX rates (eval.model_pricing)"):
            cols = ["model_name", "input_usd_per_1m", "cached_input_usd_per_1m", "output_usd_per_1m", "usd_to_myr"]
            edited = st.data_editor(pricing[cols], num_rows="dynamic", hide_index=True, key="llm_pricing")
            if st.button("Save rates", key="llm_save_pricing"):
                ops.save_pricing_rates(edited)
                st.toast("Pricing saved", icon=":material/check:")
                st.rerun()

# ---------------------------------------------------------------------------
if t_scans.open:
    with t_scans:
        if scans_all.empty:
            empty_state("No scans logged yet.")
        else:
            f1, f2, f3, f4 = st.columns([1.6, 1, 1, 1])
            term = f1.text_input("Search job title or error", key="sc_q")
            mdl = f2.multiselect("Model", sorted(scans_all["model_name"].unique()), key="sc_model")
            mode = f3.multiselect("Run mode", sorted(scans_all["run_mode"].unique()), key="sc_mode")
            stt = f4.multiselect("Status", sorted(scans_all["status"].unique()), key="sc_status")
            v = scans_all
            if term:
                v = v[v["job_title"].fillna("").str.contains(term, case=False, regex=False)
                      | v["error_message"].fillna("").str.contains(term, case=False, regex=False)]
            for col, sel in (("model_name", mdl), ("run_mode", mode), ("status", stt)):
                if sel:
                    v = v[v[col].isin(sel)]
            v = ops.compute_cost_columns(v, pricing)
            kpi_row([
                Kpi("Scans", fmt_int(len(v))),
                Kpi("Distinct jobs", fmt_int(v["staging_id"].nunique())),
                Kpi("Failed", fmt_int((v["status"] != "success").sum())),
                Kpi("Avg skills per scan", f"{v.loc[v['status'] == 'success', 'skills_count'].mean():.1f}"),
            ])
            st.space("small")
            with chart_card("Scans per day by model", n=len(v), unit="scans"):
                daily = v.assign(day=pd.to_datetime(v["scanned_at"]).dt.date) \
                    .groupby(["day", "model_name"], as_index=False).size()
                fig = px.bar(daily, x="day", y="size", color="model_name", labels={"day": "", "size": "Scans"})
                show_chart(fig, height=260)
            with st.expander(f"Scan log ({fmt_int(len(v))})", expanded=True):
                data_table(v, key="sc_table", height=360)
            if not v.empty:
                with st.expander("Inspect a scan's extracted JSON"):
                    sid = st.selectbox("Scan id", v["scan_id"].tolist(), key="sc_pick")
                    j = query_df("SELECT extracted_json FROM analytics.model_scans WHERE scan_id = :s", {"s": int(sid)})
                    st.json(j.iloc[0]["extracted_json"] if not j.empty else {}, expanded=1)

# ---------------------------------------------------------------------------
if t_cost.open:
    with t_cost:
        if scans_all.empty:
            empty_state("No scans logged yet.")
        else:
            v = ops.compute_cost_columns(scans_all, pricing)
            inp = float(v["input_tokens"].sum())
            kpi_row([
                Kpi("Total tokens", fmt_int(v["total_tokens"].sum())),
                Kpi("Estimated spend", f"{fmt_usd(v['est_usd'].sum())} / RM {v['est_myr'].sum():,.2f}"),
                Kpi("Cache hit rate", fmt_pct(100 * v["cached_tokens"].sum() / inp if inp else None, 1)),
                Kpi("Avg latency", f"{v.loc[v['status'] == 'success', 'latency_ms'].mean():,.0f} ms"),
            ])
            st.space("small")
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Spend per day", n=len(v), unit="scans", note="US$"):
                    daily = v.assign(day=pd.to_datetime(v["scanned_at"]).dt.date) \
                        .groupby(["day", "model_name"], as_index=False)["est_usd"].sum()
                    fig = px.bar(daily, x="day", y="est_usd", color="model_name",
                                 labels={"day": "", "est_usd": "US$"})
                    show_chart(fig, height=300)
            with c2:
                with chart_card("Where the tokens go", n=len(v), unit="scans"):
                    parts = pd.DataFrame({
                        "Part": ["Input (uncached)", "Input (cached)", "Output (visible)", "Output (reasoning)"],
                        "Tokens": [
                            float(v["input_tokens"].sum() - v["cached_tokens"].sum()),
                            float(v["cached_tokens"].sum()),
                            float(v["output_tokens"].sum() - v["reasoning_tokens"].sum()),
                            float(v["reasoning_tokens"].sum()),
                        ],
                    })
                    fig = px.bar(parts, x="Tokens", y="Part", orientation="h", color_discrete_sequence=[ACCENT],
                                 labels={"Part": ""})
                    show_chart(fig, height=300, legend=False)
            with st.expander("Status of every scan"):
                st_cnt = v.groupby(["model_name", "status"], as_index=False).size()
                fig = px.bar(st_cnt, x="model_name", y="size", color="status", color_discrete_map=STATUS,
                             labels={"model_name": "", "size": "Scans"})
                show_chart(fig, height=240)

# ---------------------------------------------------------------------------
if t_cmp.open:
    with t_cmp:
        per = ops.avg_cost_per_job(scans_all, pricing)
        if per.empty:
            empty_state("No successful scans to compare yet.")
        else:
            per = per.assign(config=per["model_name"] + " · " + per["reasoning_effort"].fillna("none"))
            c1, c2 = st.columns(2)
            with c1:
                with chart_card("Cost per job", n=int(per["scans"].sum()), unit="scans", note="US$ per scan"):
                    fig = px.bar(per.sort_values("usd_per_job"), x="usd_per_job", y="config", orientation="h",
                                 text="scans", color_discrete_sequence=[ACCENT],
                                 labels={"usd_per_job": "US$ per job", "config": ""})
                    fig.update_traces(texttemplate="n=%{text}", textposition="outside", cliponaxis=False)
                    show_chart(fig, height=280, legend=False)
            with c2:
                with chart_card("Skills found per job vs latency", n=int(per["scans"].sum()), unit="scans"):
                    fig = px.scatter(per, x="avg_latency_ms", y="avg_skills", size="scans", text="config",
                                     color_discrete_sequence=[ACCENT],
                                     labels={"avg_latency_ms": "Avg latency (ms)", "avg_skills": "Avg skills per job"})
                    fig.update_traces(textposition="top center")
                    show_chart(fig, height=280, legend=False)
            data_table(per.drop(columns=["config"]).round(4))

            st.space("small")
            st.markdown("**Same job, different models**")
            multi = query_df("""
                SELECT m.staging_id, s.job_title, count(DISTINCT m.model_name || m.reasoning_effort) AS configs
                FROM analytics.model_scans m JOIN staging.jobs s ON s.id = m.staging_id
                WHERE m.status = 'success' GROUP BY 1, 2 HAVING count(*) > 1 ORDER BY 3 DESC, 1;
            """)
            if multi.empty:
                st.caption("No job has been scanned by more than one configuration yet.")
            else:
                labels = {int(r.staging_id): f"[{int(r.staging_id)}] {r.job_title} ({int(r.configs)} configs)"
                          for r in multi.itertuples()}
                sid = st.selectbox("Job", list(labels), format_func=labels.get, key="cmp_job")
                sk = query_df("""
                    SELECT scan_id, model_name || ' · ' || coalesce(reasoning_effort, 'none') AS config, skill_name
                    FROM eval.v_scan_skills WHERE staging_id = :s AND status = 'success';
                """, {"s": int(sid)})
                if sk.empty:
                    empty_state("No skills recorded for these scans.")
                else:
                    latest = sk.groupby("config")["scan_id"].max()
                    sk = sk[sk["scan_id"].isin(latest)]
                    sets = {c: set(g["skill_name"].str.lower()) for c, g in sk.groupby("config")}
                    shared = set.intersection(*sets.values())
                    st.caption(f"{len(shared)} skills found by every configuration")
                    cols = st.columns(len(sets))
                    for col, (cfg, s) in zip(cols, sets.items()):
                        others = set().union(*(o for k, o in sets.items() if k != cfg))
                        with col.container(border=True, height="stretch"):
                            st.markdown(f"**{cfg}**")
                            st.caption(f"{len(s)} skills · {len(s - others)} unique")
                            st.write(", ".join(sorted(s - others)) or "No unique skills")
