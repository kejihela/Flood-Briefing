"""Iowa Environmental Mesonet (IEM) archives.

* HML archive: past NWS river forecasts (every issuance) and HML observations.
* VTEC archive: Flood / Flash Flood warnings with issue and expire times.
* Local Storm Reports (LSR): independent ground truth of reported flooding.
"""
from __future__ import annotations

import io

import pandas as pd

from floodbrief import config
from floodbrief.ingestion.http import fetch, fetch_json


def _iem_time(iso: str) -> str:
    return iso.replace(":00:00Z", ":00Z")


def hml(lid: str, kind: str, start_utc: str, end_utc: str, tag: str,
        refresh: bool = False) -> pd.DataFrame:
    """kind = "forecasts" or "obs". Returns the raw CSV as a DataFrame."""
    assert kind in ("forecasts", "obs")
    params = {"station": lid, "kind": kind, "tz": "UTC", "fmt": "csv",
              "sts": _iem_time(start_utc), "ets": _iem_time(end_utc)}
    dest = config.RAW_DIR / "iem_hml" / f"{lid}_{kind}_{tag}.csv"
    body = fetch(config.IEM_HML, params, dest, refresh=refresh)
    text = body.decode("utf-8", errors="replace")
    if not text.strip() or text.count("\n") < 1:
        return pd.DataFrame()
    return pd.read_csv(io.StringIO(text))


def vtec_events(state: str, year: int, refresh: bool = False) -> list[dict]:
    dest = config.RAW_DIR / "iem_vtec" / f"vtec_{state}_{year}.json"
    data = fetch_json(config.IEM_VTEC_BYSTATE, {"state": state, "year": year}, dest, refresh=refresh)
    return data.get("events", [])


def local_storm_reports(state: str, start_utc: str, end_utc: str, tag: str,
                        refresh: bool = False) -> list[dict]:
    def fmt(iso: str) -> str:  # LSR endpoint wants YYYYMMDDHHMM
        return iso[:16].replace("-", "").replace("T", "").replace(":", "")
    dest = config.RAW_DIR / "iem_lsr" / f"lsr_{state}_{tag}.json"
    data = fetch_json(config.IEM_LSR, {"sts": fmt(start_utc), "ets": fmt(end_utc), "states": state},
                      dest, refresh=refresh)
    return [f["properties"] for f in data.get("features", [])]
