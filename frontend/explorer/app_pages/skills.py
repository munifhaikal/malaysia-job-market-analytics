"""Skills: what employers ask for, by role, and what goes together."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from frontend.explorer.data import current_view, filter_summary, skill_share
from frontend.shared.components import chart_card, data_table, empty_state, page_header, show_chart
from frontend.shared.theme import ACCENT, ACCENT_SOFT, fmt_int, fmt_pct

NON_TECHNICAL = {"Soft Skill", "Spoken Language"}
MIN_ROLE_N = 5  # roles with fewer jobs are left out of the heatmap

v = current_view()
roles_sel = st.session_state.get("f_roles") or []
who = roles_sel[0] if len(roles_sel) == 1 else ("these roles" if roles_sel else "data and AI roles")
page_header(f"Which skills do {who} need?",
            f"Share of job postings that mention each skill · n = {fmt_int(v.n)} jobs"
            + (f" · {filter_summary()}" if filter_summary() else ""))

if v.n == 0 or v.skills.empty:
    empty_state("No jobs match the current filters.", "Try clearing a filter in the sidebar.")
    st.stop()

kind = st.segmented_control("Show", ["Technical skills", "All skills"], default="Technical skills",
                            key="sk_kind", persist_state="session") or "Technical skills"
skills = v.skills if kind == "All skills" else v.skills[~v.skills["skill_category"].isin(NON_TECHNICAL)]

# --- Top skills with required / preferred split --------------------------------
c1, c2 = st.columns([1.25, 1])
with c1:
    with chart_card("Top 15 skills", n=v.n, note="bar = % of jobs; darker = listed as required"):
        top = skill_share(skills, v.n).head(15)
        req = skills[skills["requirement_type"] == "required"].groupby("skill_name")["job_id"].nunique()
        top["Required"] = 100 * top["skill_name"].map(req).fillna(0) / v.n
        top["Nice to have"] = top["share"] - top["Required"]
        top = top.sort_values("share")
        fig = go.Figure([
            go.Bar(y=top["skill_name"], x=top["Required"], orientation="h", name="Required",
                   marker_color=ACCENT, customdata=top["jobs"],
                   hovertemplate="%{y}: required in %{x:.0f}% of jobs<extra></extra>"),
            go.Bar(y=top["skill_name"], x=top["Nice to have"], orientation="h", name="Nice to have",
                   marker_color=ACCENT_SOFT, text=[f"{s:.0f}%" for s in top["share"]],
                   textposition="outside", cliponaxis=False,
                   hovertemplate="%{y}: nice to have in %{x:.0f}% of jobs<extra></extra>"),
        ])
        fig.update_layout(barmode="stack", xaxis_title="% of jobs")
        show_chart(fig, height=480)
with c2:
    with chart_card("Skill areas employers ask about", n=v.n, note="% of jobs mentioning at least one skill in the area"):
        cats = skill_share(skills.dropna(subset=["skill_category"]), v.n, by="skill_category").head(12)
        fig = px.bar(cats.sort_values("share"), x="share", y="skill_category", orientation="h",
                     color_discrete_sequence=[ACCENT], text="share",
                     labels={"share": "% of jobs", "skill_category": ""})
        fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
        show_chart(fig, height=480, legend=False)

# --- Skills x roles heatmap ------------------------------------------------------
st.space("small")
vr = current_view(ignore_roles=True)
skills_r = vr.skills if kind == "All skills" else vr.skills[~vr.skills["skill_category"].isin(NON_TECHNICAL)]
role_n = vr.jobs["job_function"].value_counts()
role_n = role_n[role_n >= MIN_ROLE_N]
with chart_card("How skill demand differs by role", n=int(role_n.sum()),
                note=f"% of each role's jobs · roles with at least {MIN_ROLE_N} jobs"):
    if role_n.empty or skills_r.empty:
        empty_state("Not enough jobs per role for this comparison.")
    else:
        merged = skills_r.merge(vr.jobs[["job_id", "job_function"]], on="job_id")
        merged = merged[merged["job_function"].isin(role_n.index)]
        top20 = merged.groupby("skill_name")["job_id"].nunique().nlargest(20).index
        grid = (merged[merged["skill_name"].isin(top20)]
                .groupby(["skill_name", "job_function"])["job_id"].nunique()
                .unstack(fill_value=0)
                .reindex(index=top20, columns=role_n.index, fill_value=0))
        pct = grid.div(role_n, axis=1) * 100
        col_labels = [f"{'<br>'.join(r.rsplit(' ', 1)) if len(r) > 14 else r}<br><sub>n = {role_n[r]}</sub>"
                      for r in pct.columns]
        fig = go.Figure(go.Heatmap(
            z=pct.values, x=col_labels, y=pct.index, colorscale=[[0, "#f5f5ff"], [1, ACCENT]],
            zmin=0, zmax=max(60, float(pct.values.max())), text=pct.round(0).astype(int).values,
            texttemplate="%{text}%", textfont=dict(size=11), customdata=grid.values,
            hovertemplate="%{y} · %{x}<br>%{z:.0f}% of jobs (%{customdata} jobs)<extra></extra>",
            colorbar=dict(title="% jobs", thickness=10),
        ))
        fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(side="top", tickangle=0)
        show_chart(fig, height=620, legend=False)

# --- Co-occurrence -------------------------------------------------------------
st.space("small")
ranked = skill_share(skills, v.n)
c3, c4 = st.columns([1, 1.2])
with c3:
    with st.container(border=True, height="stretch"):
        st.markdown("**Often asked for together**")
        anchor = st.selectbox("If a job asks for", ranked["skill_name"].head(60).tolist(), key="sk_anchor")
        with_anchor = set(skills.loc[skills["skill_name"] == anchor, "job_id"])
        st.caption(f"n = {fmt_int(len(with_anchor))} jobs mention {anchor}")
with c4:
    with chart_card(f"…it also tends to ask for", n=len(with_anchor)):
        if len(with_anchor) < 3:
            empty_state("Too few jobs mention this skill to show companions.")
        else:
            co = skills[skills["job_id"].isin(with_anchor) & (skills["skill_name"] != anchor)]
            co = co.groupby("skill_name")["job_id"].nunique().nlargest(10).rename("jobs").reset_index()
            co["share"] = 100 * co["jobs"] / len(with_anchor)
            fig = px.bar(co.sort_values("share"), x="share", y="skill_name", orientation="h", text="share",
                         color_discrete_sequence=[ACCENT], labels={"share": f"% of {anchor} jobs", "skill_name": ""})
            fig.update_traces(texttemplate="%{text:.0f}%", textposition="outside", cliponaxis=False)
            show_chart(fig, height=320, legend=False)

with st.expander(f"All skills ({fmt_int(len(ranked))})"):
    tbl = ranked.merge(skills.drop_duplicates("skill_name")[["skill_name", "skill_category"]], on="skill_name")
    data_table(tbl.rename(columns={"skill_name": "Skill", "skill_category": "Area", "jobs": "Jobs",
                                   "share": "% of jobs"}).round(1))
