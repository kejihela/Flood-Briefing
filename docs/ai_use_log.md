# AI-use log

The proposal (section 7) commits to logging the tool, the task, what was checked and what was corrected.
Add a row for every further AI-assisted step, and fill in the "team verification" column yourselves:
the entries below record what the AI tool checked, which does not replace your own review.

| date | tool | task | what was checked (and how) | what was corrected | team verification |
|---|---|---|---|---|---|
| 2026-12-02 | Claude Code (Claude Opus 5.5) | Read the proposal PDF and case documents; surveyed all 102 Alabama NWPS forecast points for the June 2026 event | Gauge choice based on downloaded peak stages and archived-forecast counts, not on recall. Each chosen gauge's USGS series and forecast archive were fetched and inspected | HML observations at lock-and-dam sites mix pool elevations into "stage"; USGS was made the primary observation source and HML used only for agreement checks | |
| 2026-12-02 | Claude Code | Located a development event | April 2025 peaks taken from USGS 15-minute data (IEM HML 2025 observations were sparse/noisy) | Dev window set to 3–20 Apr 2025 | |
| 2026-12-02 | Claude Code | Scaffolded ingestion, curation, features, scenarios, retrieval, generators, evaluation, Streamlit app | 29 unit/smoke tests, including hand-computed feature values (24-h change 2.40 ft, 6-h change 0.60 ft, category, distances) and checker tests that must *fail* fabricated numbers, wrong times, wrong categories and miscitations | — | |
| 2026-12-02 | Claude Code | Validated the claim checker on the template | Template scored on all 92 scenarios: must be 100% precision, 100% flag recall, 0 false alarms | (1) "no flooding" triggered the `forecast_missing` rule; (2) "difference 0.07 ft", "Forecast revision", "after the briefing time" triggered conflict/revision/timestamp rules. Rules tightened; neutral record text reworded | |
| 2026-12-02 | Claude Code | Source-conflict feature | Inspected MGYA1 records where an injected conflict went undetected | NWS feed lags USGS by ~1 h, so comparing at the latest USGS time silently skipped the check. Now compares at the latest time both sources reported; this also exposed real USGS-vs-NWS disagreements at MGYA1 | |
| 2026-12-02 | Claude Code | Scenario labels | Checked that each synthetic corruption actually changed the data its label describes | "Stale forecast" variants with no older issuance to replay were really *missing* forecasts; such variants are now dropped | |
| 2026-12-03 | Claude Code | "Ask a question" tab | User typed "how are you" and got a full briefing back: the no-LLM backend ignored the question | Off-topic questions (no topic word matches any record) are now answered "no record matches" without calling the LLM; answers use the records that best match the question; Claude QA prompt told to decline off-topic questions. 2 regression tests added | |
| 2026-12-03 | Claude Code | Connected Ollama (llama3.1:8b, local GPU) | Ran all 45 dev scenarios and the app against the live model; fact-checked sample outputs | On the "normal" scenario the model repeated sentences until it had produced ~72k tokens and the request hung. Ollama now gets a copy of the schema with `maxItems` caps (10 sentences, 6 limitations), output is capped at 2000 tokens, and truncation is reported as an error. After the fix 45/45 dev briefings completed | |

## Still to verify by the team

* Spot-check 3–4 gauges' thresholds against water.noaa.gov pages.
* Hand-compute features for a few real scenarios (the proposal's verification plan) and compare with
  `features` in the scenario JSON.
* Read a sample of RAG briefings against their cited records before trusting automated scores.
* Confirm every reference in the report against the original publication.
