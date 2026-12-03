"""Systematic data-quality checks on the curated tables.

Checks (from the proposal, section 4):
  * gaps in the 15-minute USGS series
  * flat-lined readings (identical values for many hours: possible sensor fault)
  * forecasts whose issuance time is after their own first valid time
  * inconsistent identifiers (NWPS usgsId vs our mapping)
  * agreement between USGS and NWPS observed stage at the same gauge and time
"""
from __future__ import annotations

import pandas as pd

from floodbrief import config

GAP_MINUTES = 60  # a gap is any step > 1 h in a nominally 15-min series
FLATLINE_HOURS = 12  # identical readings for this long are flagged


def _gaps(times: pd.Series) -> list[dict]:
    t = pd.to_datetime(times, utc=True).sort_values()
    d = t.diff()
    out = []
    for i in d[d > pd.Timedelta(minutes=GAP_MINUTES)].index:
        end = t.loc[i]
        out.append({"gap_start_utc": (end - d.loc[i]).isoformat(), "gap_end_utc": end.isoformat(),
                    "gap_hours": round(d.loc[i].total_seconds() / 3600, 2)})
    return out


def _flatlines(df: pd.DataFrame) -> list[dict]:
    df = df.sort_values("valid_utc")
    run_id = (df["stage_ft"] != df["stage_ft"].shift()).cumsum()
    out = []
    for _, run in df.groupby(run_id):
        t0, t1 = pd.Timestamp(run["valid_utc"].iloc[0]), pd.Timestamp(run["valid_utc"].iloc[-1])
        hours = (t1 - t0).total_seconds() / 3600
        if hours >= FLATLINE_HOURS:
            out.append({"start_utc": t0.isoformat(), "end_utc": t1.isoformat(),
                        "hours": round(hours, 1), "stage_ft": float(run["stage_ft"].iloc[0])})
    return out


def run_checks(tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, dict]:
    """Return (summary table one row per gauge x event, detail dict for JSON)."""
    obs, fc, gauges = tables["observations"], tables["forecasts"], tables["gauges"]
    rows, detail = [], {}
    for event in config.EVENTS.values():
        for g in config.GAUGES.values():
            key = f"{g.lid}:{event.key}"
            o = obs[(obs.lid == g.lid) & (obs.event == event.key)]
            u = o[o.source_key == "USGS"]
            n = o[o.source_key == "NWPS"]
            f = fc[(fc.lid == g.lid) & (fc.event == event.key)]

            gaps = _gaps(u["valid_utc"]) if len(u) else []
            flats = _flatlines(u) if len(u) else []

            # USGS vs NWPS agreement on exactly matching timestamps
            m = u.merge(n, on="valid_utc", suffixes=("_usgs", "_nwps"))
            diff = (m["stage_ft_usgs"] - m["stage_ft_nwps"]).abs()

            # forecasts issued after their own first valid time
            late = 0
            if len(f):
                first_valid = f.groupby("issuance_id").agg(issued=("issued_utc", "first"),
                                                           first_valid=("valid_utc", "min"))
                late = int((pd.to_datetime(first_valid.issued, utc=True) >
                            pd.to_datetime(first_valid.first_valid, utc=True)).sum())

            grow = gauges[gauges.lid == g.lid].iloc[0]
            id_ok = str(grow["usgs_id_nwps"]).lstrip("0") == g.usgs_id.lstrip("0")

            rows.append({
                "lid": g.lid, "event": event.key,
                "usgs_obs": len(u), "nwps_obs": len(n),
                "usgs_first_utc": u.valid_utc.min() if len(u) else None,
                "usgs_last_utc": u.valid_utc.max() if len(u) else None,
                "usgs_gaps_gt_1h": len(gaps),
                "usgs_max_gap_h": max((x["gap_hours"] for x in gaps), default=0.0),
                "flatline_runs_ge_12h": len(flats),
                "forecast_issuances": f.issuance_id.nunique(),
                "forecast_points": len(f),
                "issued_after_first_valid": late,
                "usgs_nwps_matched_times": len(m),
                "usgs_nwps_median_abs_diff_ft": round(float(diff.median()), 3) if len(m) else None,
                "usgs_nwps_pct_diff_gt_0_5ft": round(float((diff > 0.5).mean() * 100), 1) if len(m) else None,
                "usgs_id_consistent": bool(id_ok),
                "has_thresholds": pd.notna(grow["minor_ft"]),
            })
            detail[key] = {"gaps": gaps, "flatlines": flats}
    return pd.DataFrame(rows), detail
