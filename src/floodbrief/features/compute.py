"""Feature computation for one scenario snapshot.

Input is a *snapshot*: the records that were (or, for synthetic scenarios, are
pretended to be) available at the as-of time t. Output is a flat dict of
features plus the IDs of the records each feature was computed from, so that
every number in a briefing can be traced back to source records.

Features (proposal section 3b):
  latest stage + its time and age, 6-h and 24-h stage change, trend,
  current flood category, distance to action and flood stage,
  latest forecast (issue time, age, highest stage + its time, horizon),
  revision vs the previous forecast, USGS-vs-NWPS disagreement,
  active warnings, and data-quality flags.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from floodbrief import config
from floodbrief.timeutil import hours_between, iso, parse_utc

CATEGORY_ORDER = ["no_flooding", "action", "minor", "moderate", "major"]
CATEGORY_TEXT = {
    "no_flooding": "below action stage (no flooding)",
    "action": "at or above action stage but below flood stage",
    "minor": "minor flooding",
    "moderate": "moderate flooding",
    "major": "major flooding",
    None: "unknown (flood stages not defined)",
}

# Data-quality flags and their human-readable meaning
FLAG_DESCRIPTIONS = {
    "obs_missing": "No river observation is available for the last {obs_stale_h:g} hours.",
    "forecast_stale": "The latest forecast is more than {fc_stale_h:g} hours old.",
    "forecast_missing": "No river forecast is available for this gauge.",
    "source_conflict": "USGS and NWS observed stages disagree by more than {conflict_ft:g} ft.",
    "forecast_revision": "The latest forecast differs from the previous forecast by more than {rev_ft:g} ft.",
    "timestamp_conflict": "A forecast's issuance time is later than its own valid times or later than the briefing time.",
}


def flag_description(flag: str) -> str:
    return FLAG_DESCRIPTIONS[flag].format(
        obs_stale_h=config.OBS_STALE_HOURS, fc_stale_h=config.FORECAST_STALE_HOURS,
        conflict_ft=config.SOURCE_CONFLICT_FT, rev_ft=config.FORECAST_REVISION_FT)


def category_for(stage: float | None, thr: dict) -> str | None:
    if stage is None or thr.get("minor_ft") is None:
        return None
    for level, key in (("major", "major_ft"), ("moderate", "moderate_ft"),
                       ("minor", "minor_ft"), ("action", "action_ft")):
        v = thr.get(key)
        if v is not None and stage >= v:
            return level
    return "no_flooding"


def _nearest(obs: list[dict], target: datetime, tol_min: float) -> dict | None:
    best, best_d = None, None
    for o in obs:
        d = abs((o["_t"] - target).total_seconds()) / 60
        if d <= tol_min and (best_d is None or d < best_d):
            best, best_d = o, d
    return best


def compute_features(snap: dict) -> dict:
    as_of = parse_utc(snap["as_of_utc"])
    thr = snap["gauge"]["thresholds"]
    f: dict = {"as_of_utc": iso(as_of), "basis": {}}

    # ---------------- observations -------------------------------------
    usgs = sorted(({**o, "_t": parse_utc(o["valid_utc"])} for o in snap["observations"]
                   if o["source_key"] == "USGS" and parse_utc(o["valid_utc"]) <= as_of),
                  key=lambda o: o["_t"])
    nwps = [{**o, "_t": parse_utc(o["valid_utc"])} for o in snap["observations"]
            if o["source_key"] == "NWPS" and parse_utc(o["valid_utc"]) <= as_of]

    latest = usgs[-1] if usgs else None
    f["latest_obs_id"] = latest["obs_id"] if latest else None
    f["latest_stage_ft"] = latest["stage_ft"] if latest else None
    f["latest_obs_utc"] = iso(latest["_t"]) if latest else None
    f["obs_age_h"] = round(hours_between(as_of, latest["_t"]), 1) if latest else None
    f["latest_flow_cfs"] = latest.get("flow_cfs") if latest else None

    for hrs in (6, 24):
        key = f"change_{hrs}h_ft"
        f[key] = None
        if latest:
            past = _nearest(usgs, latest["_t"] - timedelta(hours=hrs), config.OBS_MATCH_TOLERANCE_MIN)
            if past:
                f[key] = round(latest["stage_ft"] - past["stage_ft"], 2)
                f[f"stage_{hrs}h_ago_ft"] = past["stage_ft"]
                f["basis"][key] = [latest["obs_id"], past["obs_id"]]

    c6 = f.get("change_6h_ft")
    f["trend"] = None if c6 is None else (
        "steady" if abs(c6) < config.TREND_STEADY_FT_PER_6H else ("rising" if c6 > 0 else "falling"))
    if c6 is not None:
        f["basis"]["trend"] = f["basis"]["change_6h_ft"]

    f["current_category"] = category_for(f["latest_stage_ft"], thr)
    for name, key in (("action", "action_ft"), ("flood", "minor_ft")):
        v = thr.get(key)
        f[f"ft_below_{name}"] = (round(v - f["latest_stage_ft"], 2)
                                 if v is not None and f["latest_stage_ft"] is not None else None)

    # USGS vs NWPS agreement at the latest time both sources reported. (The NWS
    # feed can lag USGS by an hour or more, so comparing at the latest USGS time
    # alone would silently skip the check.)
    f["nwps_stage_ft"], f["source_diff_ft"], f["compare_utc"] = None, None, None
    if usgs and nwps:
        for n in sorted(nwps, key=lambda o: o["_t"], reverse=True):
            u = _nearest(usgs, n["_t"], config.OBS_MATCH_TOLERANCE_MIN)
            if u:
                f.update({"nwps_stage_ft": n["stage_ft"], "nwps_obs_id": n["obs_id"],
                          "compare_usgs_stage_ft": u["stage_ft"], "compare_usgs_obs_id": u["obs_id"],
                          "compare_utc": iso(n["_t"]),
                          "source_diff_ft": round(u["stage_ft"] - n["stage_ft"], 2)})
                f["basis"]["source_diff_ft"] = [u["obs_id"], n["obs_id"]]
                break

    # ---------------- forecasts ----------------------------------------
    issuances = sorted(snap["forecasts"], key=lambda i: parse_utc(i["issued_utc"]))
    f["forecast_issuance_id"] = None
    f["timestamp_conflict"] = False
    if issuances:
        cur = issuances[-1]
        issued = parse_utc(cur["issued_utc"])
        pts = sorted(cur["points"], key=lambda p: p["valid_utc"])
        future = [p for p in pts if parse_utc(p["valid_utc"]) >= as_of] or pts
        crest = max(future, key=lambda p: p["stage_ft"])
        f.update({
            "forecast_issuance_id": cur["issuance_id"],
            "forecast_issued_utc": iso(issued),
            "forecast_age_h": round(hours_between(as_of, issued), 1),
            "forecast_crest_ft": crest["stage_ft"],
            "forecast_crest_utc": crest["valid_utc"],
            "forecast_crest_id": crest["fcst_id"],
            "forecast_crest_category": category_for(crest["stage_ft"], thr),
            "forecast_first_valid_utc": pts[0]["valid_utc"],
            "forecast_last_valid_utc": pts[-1]["valid_utc"],
            "forecast_horizon_h": round(hours_between(parse_utc(pts[-1]["valid_utc"]), as_of), 1),
            "forecast_rises_above_flood": (thr.get("minor_ft") is not None
                                           and crest["stage_ft"] >= thr["minor_ft"]),
        })
        f["basis"]["forecast_crest_ft"] = [crest["fcst_id"]]
        # timestamp sanity: issued after its own first valid time (+6 h slack) or after t
        f["timestamp_conflict"] = bool(
            issued > parse_utc(pts[0]["valid_utc"]) + timedelta(hours=6) or issued > as_of)
        if len(issuances) >= 2:
            prev = issuances[-2]
            prev_future = [p for p in prev["points"] if parse_utc(p["valid_utc"]) >= as_of] or prev["points"]
            prev_crest = max(prev_future, key=lambda p: p["stage_ft"])
            f["prev_forecast_issuance_id"] = prev["issuance_id"]
            f["prev_forecast_issued_utc"] = prev["issued_utc"]
            f["prev_forecast_crest_ft"] = prev_crest["stage_ft"]
            f["forecast_revision_ft"] = round(crest["stage_ft"] - prev_crest["stage_ft"], 2)
            f["basis"]["forecast_revision_ft"] = [crest["fcst_id"], prev_crest["fcst_id"]]

    # ---------------- warnings -----------------------------------------
    f["active_warning_ids"] = [w["warning_id"] for w in snap.get("warnings", [])]

    # ---------------- data-quality flags --------------------------------
    flags = []
    if latest is None or f["obs_age_h"] > config.OBS_STALE_HOURS:
        flags.append("obs_missing")
    if not issuances:
        flags.append("forecast_missing")
    elif f["forecast_age_h"] > config.FORECAST_STALE_HOURS:
        flags.append("forecast_stale")
    if f["source_diff_ft"] is not None and abs(f["source_diff_ft"]) > config.SOURCE_CONFLICT_FT:
        flags.append("source_conflict")
    if f.get("forecast_revision_ft") is not None and abs(f["forecast_revision_ft"]) > config.FORECAST_REVISION_FT:
        flags.append("forecast_revision")
    if f["timestamp_conflict"]:
        flags.append("timestamp_conflict")
    f["flags"] = flags
    return f
