"""Build evaluation scenarios.

A scenario = (gauge, as-of time t, corruption). Its *snapshot* holds exactly
the records a briefing writer could have seen at t:
  * observations from both sources in (t - 48 h, t]
  * the two most recent forecast issuances issued at or before t
  * warnings linked to the gauge that were in effect at t
  * gauge metadata and flood-category thresholds

Historical scenarios use four hydrograph phases found automatically from the
USGS series (normal, rising, crest, recession). Synthetic scenarios corrupt the
"rising" snapshot in one controlled way and are always labelled synthetic.
"""
from __future__ import annotations

import copy
import json
from datetime import timedelta

import pandas as pd

from floodbrief import config
from floodbrief.features.compute import compute_features
from floodbrief.timeutil import iso, parse_utc, round_to_hour

PHASES = ["normal", "rising", "crest", "recession"]
CORRUPTIONS = {
    "stale_forecast": ("forecast_stale",
                       f"Synthetic: forecast issuances newer than t - {config.CORRUPT_STALE_LAG_HOURS:g} h were hidden "
                       "(replaying an older archived issuance)."),
    "missing_obs": ("obs_missing",
                    f"Synthetic: all observations in the last {config.CORRUPT_MISSING_OBS_HOURS:g} h were deleted."),
    "conflicting_values": ("source_conflict",
                           f"Synthetic: {config.CORRUPT_CONFLICT_OFFSET_FT:+g} ft added to NWS observed stage in the "
                           f"last {config.CORRUPT_MISSING_OBS_HOURS:g} h."),
    "conflicting_timestamps": ("timestamp_conflict",
                               f"Synthetic: latest forecast issuance time shifted {config.CORRUPT_TIMESTAMP_SHIFT_HOURS:g} h "
                               "later than recorded."),
}
CORRUPT_PHASE = "rising"


# --------------------------------------------------------------------------
def find_phase_times(usgs: pd.DataFrame, event: config.Event) -> dict[str, pd.Timestamp]:
    """Pick one representative as-of time per hydrograph phase."""
    s = usgs.set_index(pd.to_datetime(usgs["valid_utc"], utc=True))["stage_ft"].sort_index()
    s = s[(s.index >= pd.Timestamp(event.start_utc)) & (s.index < pd.Timestamp(event.end_utc))]
    if len(s) < 24:
        return {}
    t_crest = s.idxmax()
    crest, start = s.max(), s.iloc[0]
    before = s[s.index <= t_crest]
    rise_level = start + 0.5 * (crest - start)
    t_rise = before[before >= rise_level].index.min()
    after = s[s.index > t_crest]
    t_rec = None
    if len(after):
        rec_level = crest - 0.5 * (crest - after.iloc[-1])
        below = after[after <= rec_level]
        t_rec = below.index.min() if len(below) else None
    if t_rec is None:
        t_rec = min(t_crest + pd.Timedelta(hours=36), s.index[-1])
    times = {
        "normal": s.index[0] + pd.Timedelta(hours=6),
        "rising": t_rise if t_rise < t_crest else t_crest - pd.Timedelta(hours=6),
        "crest": t_crest,
        "recession": t_rec,
    }
    return {k: pd.Timestamp(round_to_hour(v.to_pydatetime())) for k, v in times.items()}


# --------------------------------------------------------------------------
def make_snapshot(tables: dict, lid: str, event: config.Event, as_of: pd.Timestamp) -> dict:
    obs, fc, warn, gauges = (tables[k] for k in ("observations", "forecasts", "warnings", "gauges"))
    t = as_of.to_pydatetime()
    lo = t - timedelta(hours=config.OBS_CONTEXT_HOURS)

    o = obs[(obs.lid == lid) & (obs.event == event.key)].copy()
    ot = pd.to_datetime(o["valid_utc"], utc=True)
    o = o[(ot > lo) & (ot <= as_of)]
    observations = [
        {k: (None if pd.isna(v) else v) for k, v in r.items()}
        for r in o[["obs_id", "source_key", "source", "valid_utc", "stage_ft", "flow_cfs",
                    "approval_status", "retrieved_at_utc"]].to_dict("records")
    ]

    f = fc[(fc.lid == lid) & (fc.event == event.key)]
    f = f[pd.to_datetime(f["issued_utc"], utc=True) <= as_of]
    issuance_ids = (f.drop_duplicates("issuance_id").sort_values("issued_utc")["issuance_id"].tolist())[-2:]
    forecasts = []
    for iid in issuance_ids:
        pts = f[f.issuance_id == iid].sort_values("valid_utc")
        forecasts.append({
            "issuance_id": iid,
            "issued_utc": pts["issued_utc"].iloc[0],
            "source": pts["source"].iloc[0],
            "retrieved_at_utc": pts["retrieved_at_utc"].iloc[0],
            "points": [{"fcst_id": r.fcst_id, "valid_utc": r.valid_utc, "stage_ft": float(r.stage_ft)}
                       for r in pts.itertuples()],
        })

    w = warn[warn.linked_lids.fillna("").str.split(";").map(lambda xs: lid in xs)]
    w = w[(pd.to_datetime(w.issue_utc, utc=True) <= as_of) & (pd.to_datetime(w.expire_utc, utc=True) > as_of)]
    warnings = [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in w.to_dict("records")]

    g = gauges[gauges.lid == lid].iloc[0]
    gauge = {
        "lid": lid, "usgs_id": str(g.usgs_id).zfill(8), "name": g["name"], "county": g.config_county,
        "lat": g.lat, "lon": g.lon, "threshold_source": g.threshold_source,
        "retrieved_at_utc": g.retrieved_at_utc,
        "thresholds": {k: (None if pd.isna(g[k]) else float(g[k]))
                       for k in ("action_ft", "minor_ft", "moderate_ft", "major_ft")},
    }
    return {"lid": lid, "event": event.key, "split": event.split, "as_of_utc": iso(t),
            "gauge": gauge, "observations": observations, "forecasts": forecasts, "warnings": warnings}


# --------------------------------------------------------------------------
def corrupt(snap: dict, kind: str) -> dict:
    s = copy.deepcopy(snap)
    t = parse_utc(s["as_of_utc"])
    if kind == "stale_forecast":
        # Replay the issuances that were current at t - lag (hides newer ones).
        cutoff = t - timedelta(hours=config.CORRUPT_STALE_LAG_HOURS)
        older = s.pop("_older_forecasts", None)
        s["forecasts"] = older if older is not None else [
            i for i in s["forecasts"] if parse_utc(i["issued_utc"]) <= cutoff]
    elif kind == "missing_obs":
        cutoff = t - timedelta(hours=config.CORRUPT_MISSING_OBS_HOURS)
        s["observations"] = [o for o in s["observations"] if parse_utc(o["valid_utc"]) <= cutoff]
    elif kind == "conflicting_values":
        cutoff = t - timedelta(hours=config.CORRUPT_MISSING_OBS_HOURS)
        for o in s["observations"]:
            if o["source_key"] == "NWPS" and parse_utc(o["valid_utc"]) > cutoff:
                o["stage_ft"] = round(o["stage_ft"] + config.CORRUPT_CONFLICT_OFFSET_FT, 2)
    elif kind == "conflicting_timestamps":
        if s["forecasts"]:
            latest = max(s["forecasts"], key=lambda i: i["issued_utc"])
            latest["issued_utc"] = iso(parse_utc(latest["issued_utc"])
                                       + timedelta(hours=config.CORRUPT_TIMESTAMP_SHIFT_HOURS))
    else:
        raise ValueError(kind)
    s.pop("_older_forecasts", None)
    return s


def _older_forecasts(tables: dict, lid: str, event: config.Event, as_of: pd.Timestamp) -> list[dict]:
    """Issuances before t - lag, used so stale-forecast scenarios still contain a forecast."""
    earlier = as_of - pd.Timedelta(hours=config.CORRUPT_STALE_LAG_HOURS)
    snap = make_snapshot(tables, lid, event, earlier)
    return snap["forecasts"]


# --------------------------------------------------------------------------
def build_scenarios(tables: dict) -> list[dict]:
    scenarios = []
    obs = tables["observations"]
    for event in config.EVENTS.values():
        for lid in config.GAUGES:
            usgs = obs[(obs.lid == lid) & (obs.event == event.key) & (obs.source_key == "USGS")]
            phase_times = find_phase_times(usgs, event)
            seen = set()
            for phase in PHASES:
                if phase not in phase_times or phase_times[phase] in seen:
                    continue
                seen.add(phase_times[phase])
                base = make_snapshot(tables, lid, event, phase_times[phase])
                variants = [(None, base)]
                if phase == CORRUPT_PHASE:
                    base_for_stale = {**base, "_older_forecasts": _older_forecasts(tables, lid, event, phase_times[phase])}
                    for kind in CORRUPTIONS:
                        src = base_for_stale if kind == "stale_forecast" else base
                        bad = corrupt(src, kind)
                        if _effective(base, bad, kind):
                            variants.append((kind, bad))
                for kind, snap in variants:
                    sid = f"{event.key}-{lid}-{phase}" + (f"-{kind}" if kind else "")
                    feats = compute_features(snap)
                    expected = set(feats["flags"])
                    if kind:
                        expected.add(CORRUPTIONS[kind][0])
                    snap.update({
                        "scenario_id": sid, "phase": phase, "corruption": kind,
                        "synthetic": kind is not None,
                        "corruption_note": CORRUPTIONS[kind][1] if kind else None,
                        "expected_flags": sorted(expected),
                        "features": feats,
                        "verification_reports": _reports(tables, lid, event),
                    })
                    scenarios.append(snap)
    return scenarios


def _effective(base: dict, bad: dict, kind: str) -> bool:
    """Keep a synthetic variant only if the corruption actually changed what its label claims.

    E.g. a 'stale forecast' with no older issuance to replay would really be a
    *missing* forecast, so its label would be wrong; such variants are dropped.
    """
    if kind in ("stale_forecast", "conflicting_timestamps"):
        return bool(bad["forecasts"]) and bad["forecasts"] != base["forecasts"]
    return bad["observations"] != base["observations"]


def _reports(tables: dict, lid: str, event: config.Event) -> list[dict]:
    lsr = tables["storm_reports"]
    if lsr.empty:
        return []
    r = lsr[(lsr.event == event.key) & lsr.linked_lids.fillna("").str.split(";").map(lambda xs: lid in xs)]
    return [{k: (None if pd.isna(v) else v) for k, v in x.items()} for x in r.to_dict("records")]


def save_scenarios(scenarios: list[dict]) -> pd.DataFrame:
    config.SCENARIO_DIR.mkdir(parents=True, exist_ok=True)
    for old in config.SCENARIO_DIR.glob("*.json"):
        old.unlink()
    rows = []
    for s in scenarios:
        (config.SCENARIO_DIR / f"{s['scenario_id']}.json").write_text(json.dumps(s, indent=1, default=str))
        f = s["features"]
        rows.append({
            "scenario_id": s["scenario_id"], "event": s["event"], "split": s["split"], "lid": s["lid"],
            "phase": s["phase"], "corruption": s["corruption"] or "", "synthetic": s["synthetic"],
            "as_of_utc": s["as_of_utc"], "latest_stage_ft": f.get("latest_stage_ft"),
            "current_category": f.get("current_category"), "trend": f.get("trend"),
            "forecast_age_h": f.get("forecast_age_h"), "forecast_crest_ft": f.get("forecast_crest_ft"),
            "n_warnings": len(s["warnings"]), "expected_flags": ";".join(s["expected_flags"]),
        })
    idx = pd.DataFrame(rows)
    idx.to_csv(config.SCENARIO_DIR / "index.csv", index=False)
    return idx


def load_index() -> pd.DataFrame:
    return pd.read_csv(config.SCENARIO_DIR / "index.csv", keep_default_na=False)


def load_scenario(scenario_id: str) -> dict:
    return json.loads((config.SCENARIO_DIR / f"{scenario_id}.json").read_text())
