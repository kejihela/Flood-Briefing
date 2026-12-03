"""Deterministic structured-template baseline.

Fills fixed sentences (current stage, 24-h change, flood category, latest
forecast highest stage and its time, forecast issuance time, source age,
warnings) directly from the computed features. It cannot invent numbers, so it
sets the accuracy floor the RAG generator has to match.
"""
from __future__ import annotations

from datetime import datetime, timezone

from floodbrief.features.compute import CATEGORY_TEXT
from floodbrief.retrieval.records import ft
from floodbrief.timeutil import fmt_local, parse_utc

LIMITATION_TEXT = {
    "obs_missing": "Observations are missing: the most recent river reading is {obs_age} hours old, so the current "
                   "level may be different.",
    "forecast_missing": "No NWS river forecast was available for this gauge at the briefing time.",
    "forecast_stale": "The forecast is out of date: it was issued {fc_age} hours before this briefing. A newer "
                      "forecast may exist.",
    "source_conflict": "Sources disagree: at {cmp_time}, USGS reported {usgs} ft and NWS reported {nwps} ft. "
                       "Treat the current level as uncertain.",
    "forecast_revision": "The forecast changed noticeably: the previous forecast's highest stage was {prev} ft, "
                         "compared with {crest} ft now.",
    "timestamp_conflict": "The forecast's timestamps are inconsistent (issue time {issued} is later than its own "
                          "valid times or the briefing time), so its timing cannot be trusted.",
}
STANDARD_LIMITS = ("USGS observations are provisional and may be revised. This is a classroom prototype, not an "
                   "official warning; follow National Weather Service products for decisions.")


def _sent(text: str, cites: list[str | None]) -> dict:
    return {"text": text, "citations": [c for c in cites if c]}


def generate_template(snap: dict) -> dict:
    f, g, lid = snap["features"], snap["gauge"], snap["lid"]
    name = g["name"]
    as_of = parse_utc(snap["as_of_utc"])
    sents: list[dict] = []

    # 1. current stage
    if f.get("latest_stage_ft") is not None:
        sents.append(_sent(
            f"As of {fmt_local(as_of)}, the latest USGS reading for the {name} was {ft(f['latest_stage_ft'])} ft, "
            f"observed at {fmt_local(parse_utc(f['latest_obs_utc']))}.",
            [f"GAUGE:{lid}", f["latest_obs_id"]]))
    else:
        sents.append(_sent(f"As of {fmt_local(as_of)}, no recent observation is available for the {name}.",
                           [f"GAUGE:{lid}", f"FLAG:{lid}:obs_missing"]))

    # 2. 24-h change and trend
    c24 = f.get("change_24h_ft")
    if c24 is not None:
        verb = "risen" if c24 > 0 else ("fallen" if c24 < 0 else "not changed")
        amount = f" {abs(c24):.2f} ft" if c24 else ""
        trend = f" and is currently {f['trend']}" if f.get("trend") else ""
        sents.append(_sent(f"The river has {verb}{amount} over the past 24 hours{trend}.",
                           [f"FEAT:{lid}:change_24h", f"FEAT:{lid}:trend" if f.get("trend") else None]))

    # 3. flood category and thresholds
    thr = g["thresholds"]
    if f.get("current_category") and thr.get("minor_ft") is not None:
        sents.append(_sent(
            f"Current status: {CATEGORY_TEXT[f['current_category']]}. Action stage is {thr['action_ft']:g} ft "
            f"and flood stage is {thr['minor_ft']:g} ft.",
            [f"FEAT:{lid}:category", f"THR:{lid}:action", f"THR:{lid}:minor"]))

    # 4-5. forecast highest stage, issuance time, age
    if f.get("forecast_issuance_id"):
        cat = f.get("forecast_crest_category")
        sents.append(_sent(
            f"The latest NWS forecast, issued {fmt_local(parse_utc(f['forecast_issued_utc']))}, shows a highest "
            f"stage of {f['forecast_crest_ft']:.1f} ft at {fmt_local(parse_utc(f['forecast_crest_utc']))}"
            + (f" ({CATEGORY_TEXT[cat]})." if cat else "."),
            [f["forecast_issuance_id"], f["forecast_crest_id"],
             f"FEAT:{lid}:forecast_category" if cat else None]))
        sents.append(_sent(f"That forecast was {f['forecast_age_h']:g} hours old at the time of this briefing.",
                           [f["forecast_issuance_id"]]))
    else:
        sents.append(_sent("No NWS river forecast was available for this gauge.",
                           [f"FLAG:{lid}:forecast_missing"]))

    # 6. warnings
    if snap["warnings"]:
        w = sorted(snap["warnings"], key=lambda w: (w["phenomena"] != "FL", w["issue_utc"]))
        names = "; ".join(f"{x['product_name']} until {fmt_local(parse_utc(x['expire_utc']))}" for x in w)
        sents.append(_sent(f"In effect: {names}.", [x["warning_id"] for x in w]))
    else:
        sents.append(_sent("No flood warning, advisory or watch for this area was in effect.",
                           [f"FEAT:{lid}:no_warnings"]))

    # limitations
    fmt = {
        "obs_age": f"{f['obs_age_h']:g}" if f.get("obs_age_h") is not None else "more than 48",
        "fc_age": f"{f.get('forecast_age_h', 0):g}",
        "usgs": ft(f.get("compare_usgs_stage_ft")), "nwps": ft(f.get("nwps_stage_ft")),
        "cmp_time": fmt_local(parse_utc(f["compare_utc"])) if f.get("compare_utc") else "n/a",
        "prev": f"{f['prev_forecast_crest_ft']:.1f}" if f.get("prev_forecast_crest_ft") is not None else "n/a",
        "crest": f"{f['forecast_crest_ft']:.1f}" if f.get("forecast_crest_ft") is not None else "n/a",
        "issued": fmt_local(parse_utc(f["forecast_issued_utc"])) if f.get("forecast_issued_utc") else "n/a",
    }
    limits = [_sent(LIMITATION_TEXT[fl].format(**fmt), [f"FLAG:{lid}:{fl}"]) for fl in f["flags"]]
    limits.append(_sent(STANDARD_LIMITS, []))

    cat = CATEGORY_TEXT.get(f.get("current_category"), "status unknown")
    headline = f"{name}: {cat}" + (f", {f['trend']}" if f.get("trend") else "")
    return {
        "scenario_id": snap.get("scenario_id"), "generator": "template", "backend": "rules", "model": None,
        "headline": headline, "sentences": sents, "limitations": limits,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": None,
    }
