"""Flood Briefing Lab: Streamlit interface for the template-vs-RAG flood briefing study.

Run from the repository root:
    streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT / "app"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

import components as ui  # noqa: E402
from floodbrief import config  # noqa: E402
from floodbrief.evaluation.comprehension import QUESTIONS, answerability, gold_answers  # noqa: E402
from floodbrief.evaluation.flags import score_flags  # noqa: E402
from floodbrief.features.compute import CATEGORY_TEXT  # noqa: E402
from floodbrief.generation.llm import anthropic_available, make_backend, ollama_models  # noqa: E402
from floodbrief.generation.rag import generate_rag  # noqa: E402
from floodbrief.generation.runner import BRIEFING_DIR, load_briefings  # noqa: E402
from floodbrief.generation.template import generate_template  # noqa: E402
from floodbrief.retrieval.records import build_records  # noqa: E402
from floodbrief.timeutil import fmt_local, parse_utc  # noqa: E402

st.set_page_config(page_title="Flood Briefing Lab", page_icon="🌊", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- data loading
@st.cache_data
def load_index() -> pd.DataFrame:
    return pd.read_csv(config.SCENARIO_DIR / "index.csv", keep_default_na=False)


@st.cache_data
def load_scenario(sid: str) -> dict:
    return json.loads((config.SCENARIO_DIR / f"{sid}.json").read_text())


@st.cache_data
def records_for(sid: str) -> list[dict]:
    return build_records(load_scenario(sid))


@st.cache_data
def event_obs(lid: str, event: str) -> pd.DataFrame:
    path = config.PROCESSED_DIR / "observations.csv"
    if not path.exists():
        return pd.DataFrame()
    o = pd.read_csv(path, usecols=["lid", "event", "source_key", "valid_utc", "stage_ft"])
    return o[(o.lid == lid) & (o.event == event) & (o.source_key == "USGS")]


@st.cache_data
def qc_summary() -> pd.DataFrame:
    p = config.PROCESSED_DIR / "qc_summary.csv"
    return pd.read_csv(p) if p.exists() else pd.DataFrame()


@st.cache_data
def saved_runs() -> dict[str, dict[str, dict]]:
    runs = {}
    for path in sorted(BRIEFING_DIR.glob("rag-*.jsonl")):
        runs[path.stem] = {b["scenario_id"]: b for b in load_briefings(path) if not b.get("error")}
    return runs


if not (config.SCENARIO_DIR / "index.csv").exists():
    st.title("Flood Briefing Lab")
    st.error("No scenarios found. Build the dataset first:")
    st.code("python scripts/01_ingest.py\npython scripts/02_curate.py\npython scripts/03_build_scenarios.py",
            language="bash")
    st.stop()

idx = load_index()

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Scenario")
    ev_key = st.selectbox("Event", list(config.EVENTS),
                          format_func=lambda k: f"{config.EVENTS[k].label} ({config.EVENTS[k].split})")
    gauges = [g for g in config.GAUGES if g in set(idx[idx.event == ev_key].lid)]
    lid = st.selectbox("Gauge", gauges, format_func=lambda g: f"{g} · {config.GAUGES[g].name}")
    sub = idx[(idx.event == ev_key) & (idx.lid == lid)]

    def label(sid: str) -> str:
        r = sub[sub.scenario_id == sid].iloc[0]
        t = fmt_local(parse_utc(r.as_of_utc))
        return f"{r.phase} · {t}" + (f" · ⚠ synthetic: {r.corruption.replace('_', ' ')}" if r.corruption else "")

    sid = st.selectbox("Scenario", sub.scenario_id.tolist(), format_func=label)

    st.header("RAG generator")
    runs = saved_runs()
    sources = ["Live generation"] + [f"Saved run: {k}" for k in runs]
    rag_source = st.selectbox("Briefing source", sources, index=0,
                              help="Saved runs are the exact outputs that were scored in the evaluation.")
    has_key = anthropic_available()
    local_models = ollama_models()
    backend_name = st.selectbox(
        "LLM backend", ["anthropic", "ollama", "extractive"], index=0 if has_key else 1 if local_models else 2,
        format_func={"anthropic": "Claude (Anthropic API)", "ollama": "Open-weight model (Ollama)",
                     "extractive": "Extractive: no LLM (offline demo)"}.get,
        disabled=rag_source != "Live generation")
    if backend_name == "anthropic" and not has_key:
        st.caption("⚠ No Anthropic credentials found. Set ANTHROPIC_API_KEY to use Claude.")
    if backend_name == "ollama" and not local_models:
        st.caption("⚠ No Ollama server found at " + config.OLLAMA_URL + ". Start it with `ollama serve`.")
    if backend_name == "ollama" and local_models:
        model = st.selectbox("Model", local_models,
                             index=local_models.index(config.DEFAULT_OLLAMA_MODEL)
                             if config.DEFAULT_OLLAMA_MODEL in local_models else 0,
                             disabled=rag_source != "Live generation")
    else:
        model = st.text_input("Model", config.DEFAULT_MODEL if backend_name == "anthropic" else "",
                              disabled=backend_name == "extractive" or rag_source != "Live generation")
    effort = st.select_slider("Effort (Claude)", ["low", "medium", "high"], value="medium",
                              disabled=backend_name != "anthropic" or rag_source != "Live generation")
    k = st.slider("Records retrieved per sub-query (k)", 2, 15, config.RETRIEVAL_TOP_K,
                  disabled=rag_source != "Live generation")
    include_flags = st.toggle("Data-quality notices retrievable", value=True,
                              disabled=rag_source != "Live generation",
                              help="Turning this off reproduces the ablation in which the model never sees the "
                                   "pipeline's quality flags.")
    show_check = st.toggle("Show fact-check marks", value=True)

snap = load_scenario(sid)
records = records_for(sid)
f = snap["features"]


def get_rag(question: str | None = None) -> dict | None:
    if rag_source != "Live generation" and question is None:
        run = runs[rag_source.removeprefix("Saved run: ")]
        return run.get(sid) or {"error": "This saved run has no briefing for this scenario.", "generator": "rag"}
    key = ("rag", sid, backend_name, model, effort, k, include_flags, question)
    cache = st.session_state.setdefault("rag_cache", {})
    if key not in cache:
        kw = {"effort": effort} if backend_name == "anthropic" else {}
        try:
            backend = make_backend(backend_name, model or None, **kw)
        except Exception as e:  # e.g. anthropic package missing
            return {"error": str(e), "generator": "rag"}
        with st.spinner("Retrieving source records and generating briefing..."):
            cache[key] = generate_rag(snap, backend, k=k, include_flags=include_flags, question=question)
    return cache[key]


# ---------------------------------------------------------------- header
st.markdown('<div class="fb-banner">Classroom evaluation prototype, <b>not an official warning</b>. '
            'For decisions, follow National Weather Service products at weather.gov.</div>',
            unsafe_allow_html=True)
st.title(f"{config.GAUGES[lid].name}")
cat = CATEGORY_TEXT.get(f.get("current_category"))
st.caption(f"{lid} · USGS {snap['gauge']['usgs_id']} · {snap['gauge']['county']} County, AL · "
           f"briefing time {fmt_local(parse_utc(snap['as_of_utc']))} ({snap['as_of_utc']}) · "
           f"phase: {snap['phase']} · split: {snap['split']}")
if snap["synthetic"]:
    st.warning(f"**Synthetic scenario.** {snap['corruption_note']}")

tab_brief, tab_cmp, tab_ask, tab_src, tab_eval, tab_about = st.tabs(
    ["Briefing", "Template vs RAG", "Ask a question", "Sources & data", "Evaluation results", "About"])

# ---------------------------------------------------------------- briefing tab
with tab_brief:
    gen_choice = st.radio("Generator", ["RAG (cited LLM)", "Template (baseline)"], horizontal=True)
    left, right = st.columns([1.05, 1])
    with left:
        b = get_rag() if gen_choice.startswith("RAG") else generate_template(snap)
        res = ui.render_briefing(b, snap, records, show_check)
        if res:
            summary, nums = res
            ui.score_badges(summary, score_flags(b, lid, snap["expected_flags"]), answerability(b, snap))
    with right:
        st.plotly_chart(ui.hydrograph(snap, event_obs(lid, snap["event"])), width="stretch")
        st.markdown("**Key times**")
        ui.key_times(snap)
    if res:
        st.markdown("**Sources cited in this briefing**")
        ui.render_sources(nums, records)

# ---------------------------------------------------------------- compare tab
with tab_cmp:
    st.caption("Both generators receive the same feature records; only the generation method differs.")
    c1, c2 = st.columns(2)
    for col, (name, brief) in zip((c1, c2), (("Template (baseline)", generate_template(snap)),
                                             ("RAG (cited LLM)", get_rag()))):
        with col:
            r = ui.render_briefing(brief, snap, records, show_check, title=name)
            if r:
                ui.score_badges(r[0], score_flags(brief, lid, snap["expected_flags"]), answerability(brief, snap))
    st.markdown("**Expected data-quality flags for this scenario:** "
                + (", ".join(f"`{x}`" for x in snap["expected_flags"]) or "none"))

# ---------------------------------------------------------------- ask tab
with tab_ask:
    st.caption("Questions are answered by the RAG generator from this scenario's source records only.")
    examples = ["When was this forecast issued?", "Is the river above flood stage?",
                "How fast is the river rising?", "Is any of this information out of date?"]
    q = st.text_input("Your question", placeholder=examples[0])
    st.caption("Try: " + " · ".join(examples))
    if q:
        if rag_source != "Live generation":
            st.info("Answering live with the backend selected in the sidebar.")
        a = get_rag(question=q)
        if a.get("not_answerable"):
            st.warning(a["message"])
        else:
            res_q = ui.render_briefing(a, snap, records, show_check)
            if res_q:
                ui.render_sources(res_q[1], records)

# ---------------------------------------------------------------- sources tab
with tab_src:
    kinds = sorted({r["kind"] for r in records})
    pick = st.multiselect("Record types", kinds, default=[x for x in kinds if x != "forecast_point"])
    rows = [{"Record ID": r["id"], "Type": r["kind"], "Content": r["text"], "Source": r["source"],
             "Time (UTC)": r.get("time_utc"), "Retrieved (UTC)": r.get("retrieved_at_utc"),
             "Link": r.get("url")} for r in records if r["kind"] in pick]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Content": st.column_config.TextColumn(width="large"),
                                "Link": st.column_config.LinkColumn()})
    st.caption(f"{len(records)} records in this scenario's record store.")
    a, b2 = st.columns(2)
    with a:
        st.markdown("**Computed features**")
        st.json({k: v for k, v in f.items() if k != "basis"}, expanded=False)
        st.markdown("**Comprehension questions and gold answers**")
        g = gold_answers(snap)
        st.dataframe(pd.DataFrame([{"Question": QUESTIONS[x], "Gold answer": str(g[x])} for x in QUESTIONS]),
                     hide_index=True, width="stretch")
    with b2:
        qc = qc_summary()
        if not qc.empty:
            st.markdown("**Data-quality checks for this gauge and event**")
            st.dataframe(qc[(qc.lid == lid) & (qc.event == snap["event"])].T.astype(str).rename(columns=lambda _: "value"),
                         width="stretch")
        if snap.get("verification_reports"):
            st.markdown("**Ground truth: flood-related NWS Local Storm Reports in this county (whole event)**")
            st.dataframe(pd.DataFrame(snap["verification_reports"])[["valid_utc", "type", "city", "remark"]],
                         hide_index=True, width="stretch")
    if gen_choice.startswith("RAG"):
        rb = get_rag()
        if rb and rb.get("retrieval_hits"):
            st.markdown("**What retrieval returned for each briefing sub-query (RAG)**")
            st.dataframe(pd.DataFrame([{"sub-query": q_, "records": ", ".join(ids)}
                                       for q_, ids in rb["retrieval_hits"].items()]),
                         hide_index=True, width="stretch")

# ---------------------------------------------------------------- evaluation tab
with tab_eval:
    eval_dir = config.OUTPUT_DIR / "eval"
    if not (eval_dir / "summary_by_run.csv").exists():
        st.info("No evaluation results yet. Run `python scripts/04_generate.py ...` then "
                "`python scripts/05_evaluate.py`.")
    else:
        by_run = pd.read_csv(eval_dir / "summary_by_run.csv")
        st.markdown("**Summary by run and split**")
        st.dataframe(by_run.round(3), hide_index=True, width="stretch")
        if (eval_dir / "decision.md").exists():
            st.markdown((eval_dir / "decision.md").read_text())
        by_c = pd.read_csv(eval_dir / "summary_by_corruption.csv")
        split = st.radio("Split", sorted(by_c.split.unique()), horizontal=True)
        metric = st.selectbox("Metric", ["claim_precision", "flag_recall", "answerable_share",
                                         "false_alarms_per_briefing", "unsupported_numeric_total"])
        piv = by_c[by_c.split == split].pivot(index="corruption", columns="run_tag", values=metric)
        st.bar_chart(piv, horizontal=True, stack=False)
        st.dataframe(piv.round(3), width="stretch")
        fl = eval_dir / "flag_recall_by_type.csv"
        if fl.exists():
            st.markdown("**Stress-flag recall by flag type**")
            st.dataframe(pd.read_csv(fl).round(3), hide_index=True, width="stretch")

# ---------------------------------------------------------------- about tab
with tab_about:
    st.markdown(f"""
**Question.** For a fixed set of Alabama river gauges and documented flood scenarios, does a
retrieval-augmented LLM briefing generator produce briefings that are as factually accurate as a
deterministic template, and easier to understand, including when inputs are stale, missing or in conflict?

**Data.** USGS Water Data OGC API (15-minute stage and discharge), NOAA NWPS (gauge metadata and flood
categories), Iowa Environmental Mesonet archives (every past NWS forecast issuance, NWS observations,
VTEC warnings, Local Storm Reports). All times are stored in UTC and shown in local time.

**Generators.** The *template* fills fixed sentences from computed features. The *RAG* generator retrieves
source records with a BM25 index (6 sub-queries, top-k each) and asks an LLM for a structured briefing in
which every sentence cites record IDs.

**Fact-check marks.** ✓ the value is in a record the sentence cites · ◐ the value is true in some record,
but not in the ones cited · ✗ the value is in no source record.

**Splits.** Prompts and retrieval are tuned on the {config.EVENTS['apr2025'].label} (dev). The
{config.EVENTS['jun2026'].label} is held out (test).

**Limitations.** Few gauges and events; synthetic corruptions are simplified; the automated comprehension
measure is a proxy for the reader study; results depend on one LLM. Not an operational warning system.
""")
