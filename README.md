# Source-Grounded Flood Briefings for Alabama River Gauges

**CS 451/551 Final Project (Project Question 4).** Can an AI-assisted system produce accurate and
understandable flood briefings from multiple sources?

This repository compares a **deterministic structured template** with a **retrieval-augmented LLM
generator (RAG)** that must cite the source records behind every sentence. Both run on a curated,
time-aligned dataset of observations, forecasts (with issuance *and* valid times), flood thresholds and
warnings for six Alabama river gauges. Scenarios include historical conditions and labelled synthetic
stress cases (stale, missing and conflicting inputs). A Streamlit interface shows each briefing next to
its sources, timestamps and limitations.

> Classroom evaluation system. It does **not** issue operational warnings.

---

## Repository layout

```
flood-briefing-rag/
├── app/                         Streamlit interface
│   ├── streamlit_app.py         page layout, sidebar, tabs
│   └── components.py            briefing card, citations, hydrograph, source table
├── src/floodbrief/              the Python package (one sub-package per pipeline stage)
│   ├── config.py                gauges, events, thresholds, paths (all tunable numbers live here)
│   ├── timeutil.py              UTC handling, canonical local-time format, time parsing
│   ├── ingestion/               raw downloads with a provenance manifest
│   │   ├── http.py              cached fetch + data/raw/manifest.csv (URL, time, sha256)
│   │   ├── nwps.py              NOAA NWPS: gauge metadata, flood categories
│   │   ├── usgs.py              USGS Water Data OGC API: 15-min stage and discharge
│   │   └── iem.py               IEM: archived forecasts (HML), VTEC warnings, Local Storm Reports
│   ├── curation/
│   │   ├── normalize.py         tidy tables in data/processed (UTC, ft/cfs, source + retrieval time)
│   │   └── quality.py           gaps, flat-lines, late forecasts, ID checks, USGS-vs-NWS agreement
│   ├── features/compute.py      6/24-h change, trend, category, distances, forecast age/horizon/crest,
│   │                            revisions, source disagreement, data-quality flags
│   ├── scenarios/builder.py     hydrograph phases + synthetic corruptions with known labels
│   ├── retrieval/
│   │   ├── records.py           every observation/forecast/threshold/warning/feature/flag -> record with ID
│   │   └── index.py             BM25 keyword index + the briefing sub-queries
│   ├── generation/
│   │   ├── template.py          baseline: fixed sentences from features (cites the same record IDs)
│   │   ├── prompts.py           system prompt + JSON schema for cited briefings
│   │   ├── llm.py               backends: Claude (Anthropic API), Ollama (open-weight), extractive
│   │   ├── rag.py               retrieve -> generate -> validate citations
│   │   └── runner.py            batch generation, resumable JSONL output
│   └── evaluation/
│       ├── claims.py            atomic claim checking: supported / miscited / unsupported
│       ├── flags.py             were stale/missing/conflicting inputs surfaced?
│       ├── comprehension.py     reader questions, gold answers, automated answerability proxy
│       ├── agreement.py         Cohen's kappa for the two-rater manual rubric
│       └── report.py            result tables + the pre-registered decision rule
├── scripts/                     numbered, runnable pipeline steps (01 ... 07) + run_pipeline.sh
├── tests/                       unit tests (hand-computed values) + app smoke tests
├── docs/                        data sources & dictionary, scoring rubric, AI-use log
└── data/                        raw/ processed/ scenarios/ outputs/ (generated)
```

## Setup

```bash
conda activate cs551            # or any Python >= 3.10 environment
pip install -r requirements.txt # or: pip install -e ".[dev]"
```

LLM access for the RAG generator (choose one):

| Backend | How to enable | Notes |
|---|---|---|
| `anthropic` (default) | `export ANTHROPIC_API_KEY=....` | model `claude-opus-5-5` (override with `--model` or `FLOODBRIEF_MODEL`); JSON-schema output; server-side refusal fallback enabled |
| `ollama` | run [Ollama](https://ollama.com) locally, `ollama pull llama3.1:8b` | the proposal's cost-free open-weight alternative. The app selects it automatically when the server is running and lists the installed models. On the lab machine it is installed without sudo in `~/.local/ollama`: start it with `~/.local/ollama/bin/ollama serve &` |
| `extractive` | nothing | **no LLM**: copies retrieved record texts. For offline demos of the UI only, not the system under test |

## Running the pipeline

```bash
python scripts/01_ingest.py            # download raw data (cached; --refresh to re-download)
python scripts/02_curate.py            # tidy tables + QC report in data/processed
python scripts/03_build_scenarios.py   # 92 scenarios in data/scenarios (index.csv + one JSON each)
python scripts/04_generate.py --generator template --split all
python scripts/04_generate.py --generator rag --backend anthropic --split dev      # tune on dev
python scripts/04_generate.py --generator rag --backend anthropic --split test --final  # held-out, once
python scripts/05_evaluate.py          # results tables + decision rule in data/outputs/eval
python scripts/06_export_forms.py --rag-tag rag-anthropic-claude-opus-5-5-k6   # rubric + reader forms
python scripts/07_agreement.py         # after two raters fill rubric_sheet.csv
pytest                                 # 31 tests
```

or `bash scripts/run_pipeline.sh` for steps 01–05 (RAG on the test split is left to you, on purpose).

**Ablations (CS 551):** `--k 3` / `--k 12` (retrieval depth), `--no-flags` (the model never sees the
pipeline's data-quality notices), `--effort low|high`, `--backend ollama` (a second LLM). Each run writes
its own `data/outputs/briefings/<run_tag>.jsonl`, and `05_evaluate.py` scores every run it finds.

## The interface

```bash
streamlit run app/streamlit_app.py
```

* **Briefing:** the RAG or template briefing with numbered citation chips and optional fact-check marks
  (✓ supported by a cited record, ◐ true but cited wrongly, ✗ in no record). Beside it: a hydrograph
  (USGS and NWS observations, latest and previous forecast issuances, flood thresholds, the briefing
  time), a *key times* table (observation vs forecast-issuance vs forecast-valid times), and the table
  of cited sources with timestamps and retrieval times.
* **Template vs RAG:** both side by side with their scores.
* **Ask a question:** RAG question answering restricted to the scenario's records.
* **Sources & data:** every record, the computed features, gold answers, QC results, and storm reports
  (ground truth), plus what retrieval returned for each sub-query.
* **Evaluation results:** tables and charts from `05_evaluate.py`, including the decision rule.

Without an API key the app still works: use the extractive backend or a saved run.

## Data and scenarios

| | |
|---|---|
| Gauges | MGMA1 Alabama R. at Montgomery · MGYA1 Tallapoosa R. at Montgomery Water Plant · BWTA1 Conecuh R. at Brewton · FLMA1 Big Escambia Cr. at Flomaton · STXA1 Styx R. near Elsanor · GNVA1 Choctawhatchee R. at Geneva |
| Selection | surveyed all 102 Alabama NWPS forecast points; kept those that rose toward/above action stage on 18–20 Jun 2026 and have archived forecasts |
| Events | **dev:** 3–20 Apr 2025 · **test (held out):** 16–26 Jun 2026, plus 72 h look-back |
| Tables | 30,252 observations · 4,400 forecast points (≈320 issuances) · 185 linked warnings · 78 flood storm reports |
| Scenarios | 92 = 48 historical (normal / rising / crest / recession) + 44 synthetic (stale forecast, missing observations, conflicting values, conflicting timestamps); dev 45, test 47 |

Details: [docs/data_sources.md](docs/data_sources.md).

**QC findings so far.** USGS and NWS observed stages agree closely (median |diff| 0–0.08 ft). No archived
forecast was issued after its own valid time. GNVA1 has real gaps (up to 11 h in Apr 2025) and no archived
forecasts for the April event. At MGYA1 there are **real** USGS-vs-NWS disagreements (e.g. 3.7 ft on
19 Jun 2026 11:00 UTC), and the NWS feed there lags USGS by about an hour. That lag is why the agreement
feature compares the latest time *both* sources reported, not the latest USGS time.

## Evaluation design

* **Claim-level accuracy:** each sentence is split into atomic numeric, time and flood-category claims;
  a claim is *supported* only if a record the sentence cites contains it (at the printed precision).
* **Decision rule (pre-registered):** RAG is "as accurate" as the template if its claim precision is
  within 2 percentage points on held-out scenarios **and** it makes zero unsupported numeric claims.
  Otherwise the template is preferable. Written to `data/outputs/eval/decision.md`.
* **Stress cases:** recall of the expected flags and false alarms, per flag type and corruption.
* **Comprehension:** six reader questions with gold answers. An automated answerability proxy is in the
  results; `06_export_forms.py` produces the blinded reader form for volunteers.
* **Manual rubric:** two raters on a stratified shared subset; Cohen's kappa via `07_agreement.py`
  ([docs/rubric.md](docs/rubric.md)).
* **Diagnostics:** retrieval recall (did RAG retrieve the records the template relies on?), citation
  validity, miscitation vs fabrication, tokens and latency.

**Checker validation.** The template cannot invent numbers, so it must score 100% claim precision, 100%
flag recall and zero false alarms. It does on all 92 scenarios. The unit tests also show the checker
*catches* fabricated numbers, wrong times, wrong categories and miscitations.

**Cost.** About 1.6k input tokens per RAG briefing, roughly $2–5 for all 92 scenarios with Claude Opus 5.5.

## Limitations

Six gauges and two events; synthetic corruptions are simplified stand-ins for real failures; the
automated comprehension score is a proxy until the reader study is run; keyword rules for flag detection
can miss unusual wording (check flagged disagreements by hand); results depend on the LLM used.

## AI assistance

The code scaffolding was produced with Claude Code and checked as described in
[docs/ai_use_log.md](docs/ai_use_log.md). An LLM is also part of the system under test.
