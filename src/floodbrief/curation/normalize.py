"""Turn raw downloads into tidy, provenance-carrying tables.

Output tables (data/processed/*.csv), all times UTC ISO-8601:

gauges.csv        one row per gauge: IDs, location, flood-category thresholds
observations.csv  stage/flow observations from USGS (primary) and NWPS/HML (secondary)
forecasts.csv     every archived forecast point: issuance time AND valid time
warnings.csv      VTEC flood products linked to gauges (by NWSLI or county)
storm_reports.csv flood-related Local Storm Reports (ground truth)

Observations and forecasts are kept in separate tables, as the data contact
stressed: forecast issuance time must never be confused with observation time.
"""
from __future__ import annotations

import pandas as pd

from floodbrief import config
from floodbrief.ingestion import iem, nwps, usgs
from floodbrief.ingestion.http import retrieved_at
from floodbrief.timeutil import iso, parse_utc, stamp

USGS_SOURCE = "USGS Water Data OGC API (provisional)"
HML_OBS_SOURCE = "NWS HML observed (via IEM archive)"
HML_FCST_SOURCE = "NWS river forecast HML (via IEM archive)"
FLOOD_PHENOMENA = {"FL", "FF", "FA"}  # river flood, flash flood, areal flood


def _window(event: config.Event) -> tuple[str, str]:
    start = pd.Timestamp(event.start_utc) - pd.Timedelta(hours=config.LOOKBACK_HOURS)
    return start.strftime("%Y-%m-%dT%H:%M:%SZ"), event.end_utc


def _thr(cats: dict, level: str) -> float | None:
    v = (cats.get(level) or {}).get("stage")
    return None if v is None or v <= -999 else float(v)


# --------------------------------------------------------------------------
def build_gauges(refresh: bool = False) -> pd.DataFrame:
    rows = []
    for g in config.GAUGES.values():
        meta = nwps.gauge_metadata(g.lid, refresh=refresh)
        cats = meta.get("flood", {}).get("categories", {})
        rows.append({
            "lid": g.lid,
            "usgs_id": g.usgs_id,
            "usgs_id_nwps": meta.get("usgsId"),
            "name": meta.get("name", g.name),
            "county": (meta.get("county") or g.county),
            "config_county": g.county,
            "state": (meta.get("state") or {}).get("abbreviation", "AL"),
            "wfo": (meta.get("wfo") or {}).get("abbreviation"),
            "rfc": (meta.get("rfc") or {}).get("abbreviation"),
            "lat": meta.get("latitude"),
            "lon": meta.get("longitude"),
            "action_ft": _thr(cats, "action"),
            "minor_ft": _thr(cats, "minor"),
            "moderate_ft": _thr(cats, "moderate"),
            "major_ft": _thr(cats, "major"),
            "threshold_source": f"{config.NWPS_API}/gauges/{g.lid}",
            "retrieved_at_utc": retrieved_at(config.RAW_DIR / "nwps" / f"gauge_{g.lid}.json"),
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
def _usgs_obs(g: config.Gauge, event: config.Event, refresh: bool) -> pd.DataFrame:
    start, end = _window(event)
    stage = pd.DataFrame(usgs.continuous(g.usgs_id, usgs.PARAM_STAGE, start, end, event.key, refresh))
    flow = pd.DataFrame(usgs.continuous(g.usgs_id, usgs.PARAM_FLOW, start, end, event.key, refresh))
    if stage.empty:
        return pd.DataFrame()
    stage = stage.rename(columns={"value": "stage_ft"})[["time", "stage_ft", "approval_status"]]
    if not flow.empty:
        flow = flow.rename(columns={"value": "flow_cfs"})[["time", "flow_cfs"]]
        stage = stage.merge(flow, on="time", how="left")
    else:
        stage["flow_cfs"] = None
    stage["valid_utc"] = stage["time"].map(lambda t: iso(parse_utc(t)))
    stage["stage_ft"] = pd.to_numeric(stage["stage_ft"], errors="coerce")
    stage["flow_cfs"] = pd.to_numeric(stage["flow_cfs"], errors="coerce")
    stage["source"] = USGS_SOURCE
    stage["source_key"] = "USGS"
    stage["retrieved_at_utc"] = retrieved_at(
        config.RAW_DIR / "usgs" / f"{g.usgs_id}_{usgs.PARAM_STAGE}_{event.key}_p0.json")
    return stage.drop(columns=["time"])


def _hml_obs(g: config.Gauge, event: config.Event, refresh: bool) -> pd.DataFrame:
    start, end = _window(event)
    df = iem.hml(g.lid, "obs", start, end, event.key, refresh)
    if df.empty:
        return df
    stage_col = next((c for c in df.columns if c.lower().startswith("stage")), None)
    if stage_col is None:  # some sites report pool elevation etc.; not comparable
        return pd.DataFrame()
    out = pd.DataFrame({
        "valid_utc": df["valid[UTC]"].map(lambda t: iso(parse_utc(t))),
        "stage_ft": pd.to_numeric(df[stage_col], errors="coerce"),
    })
    flow_col = next((c for c in df.columns if c.lower().startswith("flow")), None)
    out["flow_cfs"] = pd.to_numeric(df[flow_col], errors="coerce") * 1000 if flow_col else None
    out["approval_status"] = None
    out["source"] = HML_OBS_SOURCE
    out["source_key"] = "NWPS"
    out["retrieved_at_utc"] = retrieved_at(config.RAW_DIR / "iem_hml" / f"{g.lid}_obs_{event.key}.csv")
    return out


def build_observations(refresh: bool = False) -> pd.DataFrame:
    frames = []
    for event in config.EVENTS.values():
        for g in config.GAUGES.values():
            for df in (_usgs_obs(g, event, refresh), _hml_obs(g, event, refresh)):
                if df is None or df.empty:
                    continue
                df = df.dropna(subset=["valid_utc", "stage_ft"]).dropna(axis=1, how="all").copy()
                df["lid"] = g.lid
                df["event"] = event.key
                frames.append(df)
    obs = pd.concat(frames, ignore_index=True)
    obs = obs.drop_duplicates(subset=["lid", "source_key", "valid_utc"]).sort_values(
        ["lid", "source_key", "valid_utc"])
    obs["obs_id"] = [f"OBS:{s}:{l}:{stamp(parse_utc(t))}"
                     for s, l, t in zip(obs["source_key"], obs["lid"], obs["valid_utc"])]
    cols = ["obs_id", "lid", "event", "source_key", "source", "valid_utc", "stage_ft",
            "flow_cfs", "approval_status", "retrieved_at_utc"]
    return obs[cols].reset_index(drop=True)


# --------------------------------------------------------------------------
def build_forecasts(refresh: bool = False) -> pd.DataFrame:
    frames = []
    for event in config.EVENTS.values():
        start, end = _window(event)
        for g in config.GAUGES.values():
            df = iem.hml(g.lid, "forecasts", start, end, event.key, refresh)
            if df.empty:
                continue
            df = df[df["primaryname"].astype(str).str.lower() == "stage"].copy()
            if df.empty:
                continue
            out = pd.DataFrame({
                "lid": g.lid,
                "event": event.key,
                "issued_utc": df["issued[UTC]"].map(lambda t: iso(parse_utc(t))),
                "valid_utc": df["forecast_valid[UTC]"].map(lambda t: iso(parse_utc(t))),
                "stage_ft": pd.to_numeric(df["primary_value"], errors="coerce"),
                "flow_cfs": pd.to_numeric(df.get("secondary_value"), errors="coerce") * 1000,
                "units": df["primaryunits"],
            })
            out["source"] = HML_FCST_SOURCE
            out["retrieved_at_utc"] = retrieved_at(
                config.RAW_DIR / "iem_hml" / f"{g.lid}_forecasts_{event.key}.csv")
            frames.append(out)
    fc = pd.concat(frames, ignore_index=True).dropna(subset=["stage_ft", "issued_utc", "valid_utc"])
    fc = fc.drop_duplicates(subset=["lid", "issued_utc", "valid_utc"])
    fc["issuance_id"] = [f"FCST:{l}:{stamp(parse_utc(i))}" for l, i in zip(fc["lid"], fc["issued_utc"])]
    fc["fcst_id"] = [f"{iid}:{stamp(parse_utc(v))}" for iid, v in zip(fc["issuance_id"], fc["valid_utc"])]
    cols = ["fcst_id", "issuance_id", "lid", "event", "issued_utc", "valid_utc", "stage_ft",
            "flow_cfs", "units", "source", "retrieved_at_utc"]
    return fc[cols].sort_values(["lid", "issued_utc", "valid_utc"]).reset_index(drop=True)


# --------------------------------------------------------------------------
def _county_match(locations: str, county: str) -> bool:
    return f"{county} [AL]".lower() in (locations or "").lower() or \
        f"{county} county".lower() in (locations or "").lower()


def build_warnings(refresh: bool = False) -> pd.DataFrame:
    years = sorted({int(e.start_utc[:4]) for e in config.EVENTS.values()})
    rows = []
    for year in years:
        for ev in iem.vtec_events("AL", year, refresh=refresh):
            if ev.get("phenomena") not in FLOOD_PHENOMENA or ev.get("significance") not in ("W", "Y", "A"):
                continue
            linked = []
            for g in config.GAUGES.values():
                if ev.get("phenomena") == "FL":
                    if (ev.get("hvtec_nwsli") or "").upper() == g.lid:
                        linked.append(g.lid)
                elif _county_match(ev.get("locations", ""), g.county):
                    linked.append(g.lid)
            if not linked:
                continue
            wid = f"WARN:{ev['wfo']}:{ev['phenomena']}.{ev['significance']}:{year}:{int(ev['eventid']):04d}"
            rows.append({
                "warning_id": wid,
                "wfo": ev.get("wfo"),
                "phenomena": ev.get("phenomena"),
                "significance": ev.get("significance"),
                "product_name": f"{ev.get('ph_name')} {ev.get('sig_name')}",
                "hvtec_nwsli": ev.get("hvtec_nwsli"),
                "locations": ev.get("locations"),
                "issue_utc": iso(parse_utc(ev.get("issue"))),
                "expire_utc": iso(parse_utc(ev.get("expire"))),
                "product_issue_utc": iso(parse_utc(ev.get("product_issue"))),
                "linked_lids": ";".join(linked),
                "link_method": "hvtec_nwsli" if ev.get("phenomena") == "FL" else "county",
                "url": "https://mesonet.agron.iastate.edu" + (ev.get("uri") or ""),
                "source": "NWS VTEC (via IEM archive)",
                "retrieved_at_utc": retrieved_at(config.RAW_DIR / "iem_vtec" / f"vtec_AL_{year}.json"),
            })
    return pd.DataFrame(rows).drop_duplicates(subset=["warning_id"]).reset_index(drop=True)


def build_storm_reports(refresh: bool = False) -> pd.DataFrame:
    rows = []
    for event in config.EVENTS.values():
        for p in iem.local_storm_reports("AL", event.start_utc, event.end_utc, event.key, refresh):
            if "FLOOD" not in str(p.get("typetext", "")).upper():
                continue
            linked = [g.lid for g in config.GAUGES.values()
                      if str(p.get("county", "")).lower() == g.county.lower()]
            rows.append({
                "lsr_id": f"LSR:{p.get('product_id')}:{p.get('lat')}:{p.get('lon')}",
                "event": event.key,
                "valid_utc": iso(parse_utc(p.get("valid"))),
                "type": p.get("typetext"),
                "county": p.get("county"),
                "city": p.get("city"),
                "remark": p.get("remark"),
                "lat": p.get("lat"),
                "lon": p.get("lon"),
                "source_type": p.get("source"),
                "linked_lids": ";".join(linked),
                "source": "NWS Local Storm Reports (via IEM)",
            })
    return pd.DataFrame(rows).drop_duplicates(subset=["lsr_id"]).reset_index(drop=True)


# --------------------------------------------------------------------------
def build_all(refresh: bool = False) -> dict[str, pd.DataFrame]:
    tables = {
        "gauges": build_gauges(refresh),
        "observations": build_observations(refresh),
        "forecasts": build_forecasts(refresh),
        "warnings": build_warnings(refresh),
        "storm_reports": build_storm_reports(refresh),
    }
    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(config.PROCESSED_DIR / f"{name}.csv", index=False)
    return tables


def load_tables() -> dict[str, pd.DataFrame]:
    names = ["gauges", "observations", "forecasts", "warnings", "storm_reports"]
    missing = [n for n in names if not (config.PROCESSED_DIR / f"{n}.csv").exists()]
    if missing:
        raise FileNotFoundError(
            f"Processed tables missing ({missing}). Run scripts/01_ingest.py and scripts/02_curate.py first.")
    return {n: pd.read_csv(config.PROCESSED_DIR / f"{n}.csv") for n in names}
