"""Rendering helpers for the Streamlit briefing interface."""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from floodbrief.evaluation.claims import check_briefing
from floodbrief.timeutil import fmt_local, parse_utc

THRESHOLD_STYLE = {  # level -> (label, colour)
    "action_ft": ("Action", "#C9A227"),
    "minor_ft": ("Flood (minor)", "#E07B39"),
    "moderate_ft": ("Moderate", "#C8102E"),
    "major_ft": ("Major", "#7A1FA2"),
}
STATUS_STYLE = {
    "supported": ("✓", "#1B7F3B", "supported by a cited record"),
    "miscited": ("◐", "#B26A00", "true in some record, but not in the ones cited"),
    "unsupported": ("✗", "#C8102E", "not found in any source record"),
}

CSS = """
<style>
.fb-card {border:1px solid rgba(128,128,128,.35); border-radius:10px; padding:1rem 1.2rem; margin-bottom:.8rem;}
.fb-headline {font-size:1.25rem; font-weight:650; margin-bottom:.4rem;}
.fb-sent {margin:.35rem 0; line-height:1.55;}
.fb-cite {font-size:.72rem; font-weight:600; padding:1px 5px; margin-left:2px; border-radius:6px;
          background:rgba(46,108,176,.14); color:#2E6CB0; vertical-align:super; white-space:nowrap;}
.fb-cite-bad {background:rgba(200,16,46,.14); color:#C8102E;}
.fb-claim {font-size:.75rem; margin-left:.3rem;}
.fb-limit {border-left:4px solid #E07B39; padding:.5rem .8rem; margin:.3rem 0; background:rgba(224,123,57,.08);
           border-radius:4px;}
.fb-meta {font-size:.85rem; opacity:.8;}
.fb-banner {border:1px solid #C8102E; color:#C8102E; border-radius:8px; padding:.45rem .8rem; font-size:.85rem;
            margin-bottom:.6rem;}
</style>
"""


def citation_numbers(briefing: dict) -> dict[str, int]:
    nums: dict[str, int] = {}
    for part in ("sentences", "limitations"):
        for s in briefing.get(part, []):
            for c in s.get("citations", []):
                nums.setdefault(c, len(nums) + 1)
    return nums


def _sentence_html(s: dict, nums: dict[str, int], valid_ids: set[str], claims: list[dict] | None) -> str:
    chips = "".join(
        f'<span class="fb-cite{"" if c in valid_ids else " fb-cite-bad"}" title="{html.escape(c)}">{nums[c]}</span>'
        for c in s.get("citations", []))
    marks = ""
    if claims is not None:
        for cl in claims:
            sym, colour, tip = STATUS_STYLE[cl["status"]]
            marks += (f'<span class="fb-claim" style="color:{colour}" '
                      f'title="{html.escape(cl["claim"])}: {tip}">{sym}&#8239;{html.escape(cl["claim"])}</span>')
    if not s.get("citations"):
        chips = '<span class="fb-cite fb-cite-bad" title="no citation">no source</span>'
    return f'{html.escape(s["text"])} {chips}{("<br>" + marks) if marks else ""}'


def render_briefing(briefing: dict, snap: dict, records: list[dict], show_check: bool, title: str | None = None):
    """Briefing card: headline, cited sentences, limitations, optional fact-check marks."""
    if briefing.get("error"):
        st.error(f"Generation failed: {briefing['error']}")
        return None
    rmap = {r["id"]: r for r in records}
    nums = citation_numbers(briefing)
    claim_rows, summary = check_briefing(briefing, records, parse_utc(snap["as_of_utc"]).year)
    by_sent: dict[tuple, list] = {}
    for r in claim_rows:
        by_sent.setdefault((r["part"], r["sentence_idx"]), []).append(r)

    if title:
        st.markdown(f"**{title}**")
    body = [f'<div class="fb-card"><div class="fb-headline">{html.escape(briefing.get("headline") or "")}</div>']
    for i, s in enumerate(briefing.get("sentences", [])):
        cl = by_sent.get(("sentences", i), []) if show_check else None
        body.append(f'<div class="fb-sent">{_sentence_html(s, nums, set(rmap), cl)}</div>')
    if briefing.get("limitations"):
        body.append('<div style="margin-top:.7rem;font-weight:600;">Limitations</div>')
        for i, s in enumerate(briefing["limitations"]):
            cl = by_sent.get(("limitations", i), []) if show_check else None
            body.append(f'<div class="fb-limit">{_sentence_html(s, nums, set(rmap), cl)}</div>')
    gen = briefing["generator"] + (f" · {briefing.get('backend')} · {briefing.get('model')}"
                                   if briefing["generator"] == "rag" else "")
    body.append(f'<div class="fb-meta">Generator: {html.escape(gen)}</div></div>')
    st.markdown("".join(body), unsafe_allow_html=True)
    return summary, nums


def render_sources(nums: dict[str, int], records: list[dict]):
    """Numbered table of the cited records with source, timestamps and retrieval time."""
    rmap = {r["id"]: r for r in records}
    rows = []
    for rid, n in sorted(nums.items(), key=lambda kv: kv[1]):
        r = rmap.get(rid)
        if r is None:
            rows.append({"#": n, "Record ID": rid, "Type": "⚠ not in source data", "Content": "",
                         "Time (local)": "", "Time (UTC)": "", "Source": "", "Retrieved (UTC)": ""})
            continue
        t = parse_utc(r.get("time_utc"))
        rows.append({"#": n, "Record ID": rid, "Type": r["kind"].replace("_", " "), "Content": r["text"],
                     "Time (local)": fmt_local(t) if t else "", "Time (UTC)": r.get("time_utc") or "",
                     "Source": r.get("source") or "", "Retrieved (UTC)": r.get("retrieved_at_utc") or ""})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Content": st.column_config.TextColumn(width="large")})


def key_times(snap: dict):
    f = snap["features"]
    t = parse_utc(snap["as_of_utc"])
    items = [("Briefing (as-of) time", snap["as_of_utc"]),
             ("Latest observation", f.get("latest_obs_utc")),
             ("Forecast issued", f.get("forecast_issued_utc")),
             ("Forecast highest stage expected", f.get("forecast_crest_utc"))]
    rows = []
    for label, iso in items:
        dt = parse_utc(iso) if iso else None
        age = f"{(t - dt).total_seconds() / 3600:+.1f} h" if dt else ""
        rows.append({"What": label, "Local time": fmt_local(dt) if dt else "not available",
                     "UTC": iso or "", "Hours before briefing": age.replace("+", "") if dt else ""})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def hydrograph(snap: dict, full_obs: pd.DataFrame | None = None) -> go.Figure:
    """Observations (both sources), forecast issuances, thresholds and the as-of line."""
    fig = go.Figure()
    as_of = pd.Timestamp(snap["as_of_utc"]).tz_convert("America/Chicago")
    obs = pd.DataFrame(snap["observations"])
    if full_obs is not None and not full_obs.empty:  # faint context: the rest of the event
        fo = full_obs.copy()
        fo["t"] = pd.to_datetime(fo["valid_utc"], utc=True).dt.tz_convert("America/Chicago")
        fig.add_trace(go.Scatter(x=fo.t, y=fo.stage_ft, mode="lines", name="USGS (rest of event, not seen)",
                                 line=dict(color="rgba(120,120,120,.35)", width=1)))
    if not obs.empty:
        obs["t"] = pd.to_datetime(obs["valid_utc"], utc=True).dt.tz_convert("America/Chicago")
        u, n = obs[obs.source_key == "USGS"], obs[obs.source_key == "NWPS"]
        fig.add_trace(go.Scatter(x=u.t, y=u.stage_ft, mode="lines", name="USGS observed",
                                 line=dict(color="#2E6CB0", width=2.5)))
        if not n.empty:
            fig.add_trace(go.Scatter(x=n.t, y=n.stage_ft, mode="markers", name="NWS observed",
                                     marker=dict(color="#6B8E23", size=4)))
    for i, iss in enumerate(sorted(snap["forecasts"], key=lambda x: x["issued_utc"])):
        p = pd.DataFrame(iss["points"])
        p["t"] = pd.to_datetime(p["valid_utc"], utc=True).dt.tz_convert("America/Chicago")
        latest = i == len(snap["forecasts"]) - 1
        fig.add_trace(go.Scatter(
            x=p.t, y=p.stage_ft, mode="lines+markers",
            name=f"{'Latest' if latest else 'Previous'} forecast (issued {fmt_local(parse_utc(iss['issued_utc']))})",
            line=dict(color="#7A1FA2" if latest else "#B39DDB", width=2, dash="solid" if latest else "dash"),
            marker=dict(size=5)))
    for key, (label, colour) in THRESHOLD_STYLE.items():
        v = snap["gauge"]["thresholds"].get(key)
        if v is not None:
            fig.add_hline(y=v, line=dict(color=colour, width=1, dash="dot"),
                          annotation_text=f"{label} {v:g} ft", annotation_position="top left",
                          annotation_font_color=colour)
    fig.add_vline(x=as_of, line=dict(color="#444", width=1.5, dash="dash"))
    fig.add_annotation(x=as_of, y=1.02, yref="paper", text="briefing time", showarrow=False,
                       font=dict(size=11))
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10), yaxis_title="Stage (ft)",
                      xaxis_title="Local time (America/Chicago)", legend=dict(orientation="h", y=-0.25),
                      hovermode="x unified")
    return fig


def score_badges(summary: dict, flag_score: dict, ans: dict):
    c = st.columns(4)
    p = summary.get("claim_precision")
    c[0].metric("Claims supported", "–" if p is None else f"{p:.0%}", help="share of numbers/times/categories "
                "supported by the records each sentence cites")
    c[1].metric("Unsupported numeric", summary.get("n_unsupported_numeric", 0))
    fr = flag_score.get("flag_recall")
    c[2].metric("Data problems surfaced", "none expected" if fr is None else f"{fr:.0%}",
                help=f"expected: {flag_score['expected_flags'] or 'none'}; detected: "
                     f"{flag_score['detected_flags'] or 'none'}")
    a = ans.get("answerable_share")
    c[3].metric("Questions answerable", "–" if a is None else f"{a:.0%}",
                help="automated proxy for the six reader comprehension questions")
