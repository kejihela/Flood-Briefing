"""Convert a scenario snapshot into retrievable *source records*.

Each record has a stable ID that a briefing must cite, a short text the
retriever indexes and the LLM reads, and machine-readable ``fields`` that the
claim checker uses to verify numbers and times.

ID scheme
  GAUGE:<lid>                       gauge metadata and briefing (as-of) time
  THR:<lid>:<level>                 flood-category threshold (NWS)
  OBS:<USGS|NWPS>:<lid>:<stamp>     one observation
  FCST:<lid>:<issued stamp>         forecast issuance summary
  FCST:<lid>:<issued>:<valid>       one forecast point
  WARN:<wfo>:<phen.sig>:<yr>:<n>    VTEC warning / advisory / watch
  FEAT:<lid>:<name>                 feature derived from other records (basis listed)
  FLAG:<lid>:<flag>                 data-quality notice
"""
from __future__ import annotations

from datetime import timedelta

from floodbrief import config
from floodbrief.features.compute import CATEGORY_TEXT, flag_description
from floodbrief.timeutil import fmt_both, fmt_local, hours_between, parse_utc

LEVEL_NAMES = {"action_ft": "Action", "minor_ft": "Flood (minor)", "moderate_ft": "Moderate flood",
               "major_ft": "Major flood"}


def ft(v: float | None, nd: int = 2) -> str:
    return "n/a" if v is None else f"{v:.{nd}f}"


def _rec(rid, kind, text, fields, source, time_utc=None, url=None, retrieved=None, basis=None):
    return {"id": rid, "kind": kind, "text": text, "fields": fields, "source": source,
            "time_utc": time_utc, "url": url, "retrieved_at_utc": retrieved, "basis": basis or []}


def build_records(snap: dict) -> list[dict]:
    g, f, lid = snap["gauge"], snap["features"], snap["lid"]
    name = g["name"]
    as_of = parse_utc(snap["as_of_utc"])
    recs: list[dict] = []

    recs.append(_rec(
        f"GAUGE:{lid}", "gauge",
        f"Gauge {lid}: {name}, {g['county']} County, Alabama (USGS site {g['usgs_id']}). "
        f"This briefing describes conditions as of {fmt_both(as_of)}.",
        {"as_of_utc": snap["as_of_utc"]}, "NOAA NWPS gauge metadata", snap["as_of_utc"],
        g.get("threshold_source"), g.get("retrieved_at_utc")))

    for key, label in LEVEL_NAMES.items():
        v = g["thresholds"].get(key)
        if v is None:
            continue
        recs.append(_rec(
            f"THR:{lid}:{key[:-3]}", "threshold",
            f"Flood threshold at {name}: {label} stage is {v:g} ft (NWS flood categories).",
            {"stage_ft": v, "level": key[:-3]}, "NOAA NWPS flood categories", None,
            g.get("threshold_source"), g.get("retrieved_at_utc")))

    # ---- observations: hourly USGS series + anchors, recent NWPS values ------
    keep = {f.get("latest_obs_id"), f.get("nwps_obs_id"), f.get("compare_usgs_obs_id")}
    for b in f.get("basis", {}).values():
        keep.update(b)
    recent_cut = as_of - timedelta(hours=6)
    for o in snap["observations"]:
        t = parse_utc(o["valid_utc"])
        hourly = t.minute == 0 and (o["source_key"] == "USGS" or t > recent_cut)
        if not (hourly or o["obs_id"] in keep):
            continue
        src = "USGS" if o["source_key"] == "USGS" else "NWS"
        flow = f" Flow {o['flow_cfs']:,.0f} cfs." if o.get("flow_cfs") not in (None, "") else ""
        recs.append(_rec(
            o["obs_id"], "observation",
            f"{src} observed stage at {name}: {ft(o['stage_ft'])} ft at {fmt_both(t)}.{flow}"
            + (" Provisional data." if o["source_key"] == "USGS" else ""),
            {"stage_ft": o["stage_ft"], "flow_cfs": o.get("flow_cfs"), "valid_utc": o["valid_utc"]},
            o["source"], o["valid_utc"], None, o.get("retrieved_at_utc")))

    # ---- forecasts ----------------------------------------------------------
    for iss in snap["forecasts"]:
        issued = parse_utc(iss["issued_utc"])
        pts = iss["points"]
        future = [p for p in pts if parse_utc(p["valid_utc"]) >= as_of] or pts
        crest = max(future, key=lambda p: p["stage_ft"])
        age = round(hours_between(as_of, issued), 1)
        is_latest = iss["issuance_id"] == f.get("forecast_issuance_id")
        recs.append(_rec(
            iss["issuance_id"], "forecast_issuance",
            f"{'Latest' if is_latest else 'Previous'} NWS river forecast for {name}, issued {fmt_both(issued)}. "
            f"It covers {fmt_local(parse_utc(pts[0]['valid_utc']))} to {fmt_local(parse_utc(pts[-1]['valid_utc']))}. "
            f"Highest forecast stage after the briefing time: {crest['stage_ft']:.1f} ft at "
            f"{fmt_both(parse_utc(crest['valid_utc']))}. The forecast was {age:g} hours old at briefing time.",
            {"issued_utc": iss["issued_utc"], "crest_ft": crest["stage_ft"], "crest_utc": crest["valid_utc"],
             "age_h": age, "first_valid_utc": pts[0]["valid_utc"], "last_valid_utc": pts[-1]["valid_utc"]},
            iss["source"], iss["issued_utc"], None, iss.get("retrieved_at_utc")))
        for p in pts:
            recs.append(_rec(
                p["fcst_id"], "forecast_point",
                f"Forecast stage at {name}: {p['stage_ft']:.1f} ft valid {fmt_both(parse_utc(p['valid_utc']))} "
                f"(from forecast issued {fmt_local(issued)}).",
                {"stage_ft": p["stage_ft"], "valid_utc": p["valid_utc"], "issued_utc": iss["issued_utc"]},
                iss["source"], p["valid_utc"], None, iss.get("retrieved_at_utc")))

    # ---- warnings -----------------------------------------------------------
    for w in snap["warnings"]:
        areas = (w.get("locations") or "")
        areas = areas if len(areas) < 160 else areas[:157] + "..."
        recs.append(_rec(
            w["warning_id"], "warning",
            f"{w['product_name']} issued by NWS {w['wfo']} at {fmt_both(parse_utc(w['issue_utc']))}, "
            f"in effect until {fmt_both(parse_utc(w['expire_utc']))}. "
            + ("Issued for this river gauge." if w.get("link_method") == "hvtec_nwsli"
               else f"Covers {g['county']} County. Areas: {areas}"),
            {"issue_utc": w["issue_utc"], "expire_utc": w["expire_utc"], "product": w["product_name"]},
            w["source"], w["issue_utc"], w.get("url"), w.get("retrieved_at_utc")))

    # ---- derived features ---------------------------------------------------
    b = f.get("basis", {})
    for hrs in (24, 6):
        c = f.get(f"change_{hrs}h_ft")
        if c is None:
            continue
        verb = "rose" if c > 0 else ("fell" if c < 0 else "was unchanged")
        recs.append(_rec(
            f"FEAT:{lid}:change_{hrs}h", "feature",
            f"Over the {hrs} hours before the latest observation, the stage at {name} {verb} by "
            f"{abs(c):.2f} ft (from {ft(f.get(f'stage_{hrs}h_ago_ft'))} ft to {ft(f['latest_stage_ft'])} ft, USGS).",
            {"change_ft": c, "abs_change_ft": abs(c), "stage_ft": f["latest_stage_ft"],
             "past_stage_ft": f.get(f"stage_{hrs}h_ago_ft"), "hours": hrs},
            "Derived from USGS observations", f.get("latest_obs_utc"), basis=b.get(f"change_{hrs}h_ft")))
    if f.get("trend"):
        recs.append(_rec(
            f"FEAT:{lid}:trend", "feature",
            f"Trend at {name}: the river is {f['trend']} (6-hour change {f['change_6h_ft']:+.2f} ft).",
            {"change_ft": f["change_6h_ft"], "abs_change_ft": abs(f["change_6h_ft"]), "trend": f["trend"]},
            "Derived from USGS observations", f.get("latest_obs_utc"), basis=b.get("trend")))
    if f.get("latest_stage_ft") is not None:
        thr_ids = [r["id"] for r in recs if r["kind"] == "threshold"]
        parts = [f"Current flood category at {name}: {CATEGORY_TEXT[f['current_category']]}, based on the "
                 f"latest observed stage of {ft(f['latest_stage_ft'])} ft at {fmt_local(parse_utc(f['latest_obs_utc']))}."]
        if f.get("ft_below_flood") is not None:
            d = f["ft_below_flood"]
            parts.append(f"That is {abs(d):.2f} ft {'below' if d > 0 else 'above'} flood stage "
                         f"({g['thresholds']['minor_ft']:g} ft).")
        if f.get("ft_below_action") is not None:
            d = f["ft_below_action"]
            parts.append(f"It is {abs(d):.2f} ft {'below' if d > 0 else 'above'} action stage "
                         f"({g['thresholds']['action_ft']:g} ft).")
        recs.append(_rec(
            f"FEAT:{lid}:category", "feature", " ".join(parts),
            {"stage_ft": f["latest_stage_ft"], "category": f["current_category"],
             "dist_flood_ft": None if f.get("ft_below_flood") is None else abs(f["ft_below_flood"]),
             "dist_action_ft": None if f.get("ft_below_action") is None else abs(f["ft_below_action"]),
             "valid_utc": f["latest_obs_utc"], **{k: v for k, v in g["thresholds"].items() if v is not None}},
            "Derived from USGS observation and NWS thresholds", f.get("latest_obs_utc"),
            basis=[f["latest_obs_id"], *thr_ids]))
    if f.get("forecast_crest_category"):
        recs.append(_rec(
            f"FEAT:{lid}:forecast_category", "feature",
            f"The highest forecast stage ({f['forecast_crest_ft']:.1f} ft) corresponds to: "
            f"{CATEGORY_TEXT[f['forecast_crest_category']]}.",
            {"stage_ft": f["forecast_crest_ft"], "category": f["forecast_crest_category"]},
            "Derived from NWS forecast and thresholds", f.get("forecast_crest_utc"),
            basis=[f["forecast_crest_id"]]))
    if f.get("source_diff_ft") is not None:
        recs.append(_rec(
            f"FEAT:{lid}:source_agreement", "feature",
            f"USGS and NWS observed stages at {name} at {fmt_local(parse_utc(f['compare_utc']))} (latest time both "
            f"sources reported): USGS {ft(f['compare_usgs_stage_ft'])} ft, NWS {ft(f['nwps_stage_ft'])} ft "
            f"(difference {abs(f['source_diff_ft']):.2f} ft).",
            {"stage_ft": f["compare_usgs_stage_ft"], "nwps_stage_ft": f["nwps_stage_ft"],
             "diff_ft": abs(f["source_diff_ft"]), "valid_utc": f["compare_utc"]},
            "Derived from USGS and NWS observations", f.get("compare_utc"), basis=b.get("source_diff_ft")))
    if f.get("forecast_revision_ft") is not None:
        r = f["forecast_revision_ft"]
        recs.append(_rec(
            f"FEAT:{lid}:forecast_revision", "feature",
            f"Comparison with the previous forecast at {name}: the latest forecast's highest stage is {f['forecast_crest_ft']:.1f} ft; "
            f"the previous forecast (issued {fmt_local(parse_utc(f['prev_forecast_issued_utc']))}) had "
            f"{f['prev_forecast_crest_ft']:.1f} ft, a change of {abs(r):.1f} ft {'higher' if r > 0 else 'lower'}.",
            {"crest_ft": f["forecast_crest_ft"], "prev_crest_ft": f["prev_forecast_crest_ft"],
             "revision_ft": abs(r), "issued_utc": f["prev_forecast_issued_utc"]},
            "Derived from two NWS forecast issuances", f.get("forecast_issued_utc"),
            basis=b.get("forecast_revision_ft")))
    if not snap["warnings"]:
        recs.append(_rec(
            f"FEAT:{lid}:no_warnings", "feature",
            f"No flood warning, advisory or watch linked to {name} ({g['county']} County) was in effect at "
            f"{fmt_local(as_of)}.", {"as_of_utc": snap["as_of_utc"]}, "Derived from NWS VTEC archive",
            snap["as_of_utc"]))

    # ---- data-quality flags ---------------------------------------------------
    for flag in f["flags"]:
        detail, fields = "", {}
        if flag == "obs_missing":
            if f.get("latest_obs_utc"):
                detail = (f" The most recent observation is from {fmt_local(parse_utc(f['latest_obs_utc']))}, "
                          f"{f['obs_age_h']:g} hours before the briefing time.")
                fields = {"valid_utc": f["latest_obs_utc"], "age_h": f["obs_age_h"]}
            else:
                detail = " No observation at all was found in the last 48 hours."
        elif flag == "forecast_stale":
            detail = (f" The latest forecast was issued {fmt_local(parse_utc(f['forecast_issued_utc']))}, "
                      f"{f['forecast_age_h']:g} hours before the briefing time.")
            fields = {"issued_utc": f["forecast_issued_utc"], "age_h": f["forecast_age_h"]}
        elif flag == "source_conflict":
            detail = (f" At {fmt_local(parse_utc(f['compare_utc']))}, USGS reported {ft(f['compare_usgs_stage_ft'])} ft "
                      f"but NWS reported {ft(f['nwps_stage_ft'])} ft (difference {abs(f['source_diff_ft']):.2f} ft).")
            fields = {"stage_ft": f["compare_usgs_stage_ft"], "nwps_stage_ft": f["nwps_stage_ft"],
                      "diff_ft": abs(f["source_diff_ft"]), "valid_utc": f["compare_utc"]}
        elif flag == "forecast_revision":
            detail = (f" Latest highest forecast stage {f['forecast_crest_ft']:.1f} ft vs previous "
                      f"{f['prev_forecast_crest_ft']:.1f} ft.")
            fields = {"crest_ft": f["forecast_crest_ft"], "prev_crest_ft": f["prev_forecast_crest_ft"],
                      "revision_ft": abs(f["forecast_revision_ft"])}
        elif flag == "timestamp_conflict":
            detail = (f" The forecast is labelled as issued {fmt_local(parse_utc(f['forecast_issued_utc']))}, but its "
                      f"first valid time is {fmt_local(parse_utc(f['forecast_first_valid_utc']))} and the briefing "
                      f"time is {fmt_local(as_of)}; its timing cannot be trusted.")
            fields = {"issued_utc": f["forecast_issued_utc"], "first_valid_utc": f["forecast_first_valid_utc"]}
        recs.append(_rec(
            f"FLAG:{lid}:{flag}", "flag", f"Data-quality notice ({flag.replace('_', ' ')}): "
            f"{flag_description(flag)}{detail}", {**fields, "flag": flag}, "Pipeline quality check",
            snap["as_of_utc"]))
    return recs


def record_map(records: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in records}
