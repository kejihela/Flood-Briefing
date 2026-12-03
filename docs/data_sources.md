# Data sources, preparation and data dictionary

All sources are public. Every downloaded file is stored under `data/raw/` and logged in
`data/raw/manifest.csv` (file, full URL, retrieval time in UTC, sha256, size).

## Sources

| Source | Endpoint | Used for |
|---|---|---|
| USGS Water Data OGC API | `https://api.waterdata.usgs.gov/ogcapi/v0/collections/continuous/items` | 15-minute stage (00065, ft) and discharge (00060, cfs): the **primary observation** |
| NOAA NWPS API v1 | `https://api.water.noaa.gov/nwps/v1/gauges/{LID}` | gauge metadata, NWPS LID ↔ USGS ID mapping, flood-category thresholds |
| IEM HML archive | `https://mesonet.agron.iastate.edu/cgi-bin/request/hml.py` (`kind=forecasts`) | **every past NWS forecast issuance** (issue time + valid times). NWPS only serves the latest forecast |
| IEM HML archive | same, `kind=obs` | NWS observed stage: the **second observation source** for conflict checks |
| IEM VTEC | `https://mesonet.agron.iastate.edu/json/vtec_events_bystate.py` | Flood (FL), Flash Flood (FF) and Areal Flood (FA) warnings, advisories and watches with issue/expire times |
| IEM Local Storm Reports | `https://mesonet.agron.iastate.edu/geojson/lsr.php` | flood-related reports: independent ground truth (shown in the UI, not given to the generators) |

NCEI Storm Events (named in the proposal) lags by 2–4 months and is not yet complete for June 2026; it can
be added later as a second ground-truth source.

## Preparation

1. **IDs:** NWPS LIDs are mapped to USGS site numbers in `config.GAUGES`; the QC step checks that the
   mapping matches the `usgsId` NWPS reports (`usgs_id_consistent`).
2. **Units:** stage in ft; flow in cfs (HML flow in kcfs is multiplied by 1000).
3. **Time:** every timestamp is stored as UTC ISO-8601. Local time (America/Chicago, CDT/CST) is used for
   display only, through one canonical format (`Jun 19, 1:00 PM CDT`).
4. **Separation:** observations and forecasts live in separate tables; forecasts keep both `issued_utc`
   and `valid_utc`.
5. **Provenance:** every row carries its `source` and `retrieved_at_utc`.
6. **Warnings linkage:** FL warnings are linked to a gauge by their H-VTEC NWSLI (= the gauge LID).
   FF/FA products are linked by the gauge's county.
7. **Lock-and-dam sites:** HML observations that are not "Stage" (e.g. pool elevation) are excluded
   because they are not comparable with USGS gage height.

## Tables (`data/processed/`)

### gauges.csv
| column | meaning |
|---|---|
| lid, usgs_id, usgs_id_nwps | NWPS location ID; our USGS mapping; the USGS ID NWPS reports |
| name, county, config_county, state, wfo, rfc, lat, lon | metadata |
| action_ft, minor_ft, moderate_ft, major_ft | NWS flood-category stages (minor = "flood stage") |
| threshold_source, retrieved_at_utc | provenance |

### observations.csv
| column | meaning |
|---|---|
| obs_id | `OBS:<USGS\|NWPS>:<LID>:<YYYYmmddTHHMMZ>` |
| lid, event, source_key, source | gauge, event window, `USGS` or `NWPS`, long source name |
| valid_utc, stage_ft, flow_cfs, approval_status | the observation (USGS data are provisional) |
| retrieved_at_utc | when the raw file was downloaded |

### forecasts.csv
| column | meaning |
|---|---|
| issuance_id | `FCST:<LID>:<issued stamp>` (one per forecast product) |
| fcst_id | `<issuance_id>:<valid stamp>` (one per forecast point) |
| issued_utc, valid_utc | **issuance time** and **valid time**, kept separate |
| stage_ft, flow_cfs, units, source, retrieved_at_utc | value and provenance |

### warnings.csv
`warning_id` (`WARN:<WFO>:<phen>.<sig>:<year>:<eventid>`), product name, `issue_utc`, `expire_utc`,
`product_issue_utc`, `hvtec_nwsli`, `locations`, `linked_lids`, `link_method` (hvtec_nwsli | county), `url`.

### storm_reports.csv
`lsr_id`, `event`, `valid_utc`, `type`, `county`, `city`, `remark`, `lat`, `lon`, `linked_lids`.

### qc_summary.csv / qc_detail.json
Per gauge and event: observation counts, gaps > 1 h, flat-line runs ≥ 12 h, forecast issuances,
forecasts issued after their own first valid time, USGS-vs-NWS matched times, median |difference| and
share of differences > 0.5 ft, ID consistency. Gap and flat-line lists are in `qc_detail.json`.

## Scenarios (`data/scenarios/`)

`index.csv` lists all scenarios; each `<scenario_id>.json` is the snapshot both generators receive:

* `as_of_utc`: the briefing time t
* `observations`: both sources in (t − 48 h, t]
* `forecasts`: the two most recent issuances issued at or before t (with all points)
* `warnings`: products linked to the gauge and in effect at t
* `features`: computed by `features/compute.py`, including `flags` and the `basis` record IDs of each feature
* `expected_flags`: ground-truth labels (rule flags ∪ the injected corruption)
* `synthetic`, `corruption`, `corruption_note`: every synthetic scenario is labelled as such
* `verification_reports`: storm reports for the county (UI only)

**Phases** are found automatically from the USGS series of each event: *normal* (window start + 6 h),
*rising* (stage first reaches halfway from start to crest), *crest* (maximum), *recession* (stage falls
halfway back from the crest).

**Synthetic corruptions** (applied to the rising phase; parameters in `config.py`):

| corruption | what is changed | expected flag |
|---|---|---|
| stale_forecast | forecast replaced by the issuances that were current 30 h earlier | forecast_stale |
| missing_obs | all observations in the last 6 h removed | obs_missing |
| conflicting_values | +2.0 ft added to NWS observed stage in the last 6 h | source_conflict |
| conflicting_timestamps | latest forecast's issue time shifted 12 h later | timestamp_conflict |

A variant is dropped if the corruption would not change what its label claims (e.g. no older forecast
exists to make "stale"), so labels stay truthful.

## Flag definitions (`config.py`)

| flag | rule |
|---|---|
| obs_missing | latest USGS observation older than 2 h (or none in 48 h) |
| forecast_missing | no issuance at or before t |
| forecast_stale | latest issuance older than 18 h |
| source_conflict | USGS vs NWS differ by > 0.5 ft at the latest time both reported |
| forecast_revision | highest forecast stage changed by > 1.5 ft between the last two issuances |
| timestamp_conflict | issue time > first valid time + 6 h, or issue time later than t |
