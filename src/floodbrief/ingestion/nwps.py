"""NOAA National Water Prediction Service (NWPS) API v1 client.

Used for gauge metadata, flood-category thresholds and the NWPS<->USGS
identifier mapping. NWPS only serves the *current* forecast, so archived
forecasts come from IEM (see iem.py).
"""
from __future__ import annotations

from floodbrief import config
from floodbrief.ingestion.http import fetch_json


def gauge_metadata(lid: str, refresh: bool = False) -> dict:
    dest = config.RAW_DIR / "nwps" / f"gauge_{lid}.json"
    return fetch_json(f"{config.NWPS_API}/gauges/{lid}", None, dest, refresh=refresh)


def stageflow(lid: str, refresh: bool = False) -> dict:
    """Current observed (~30 days) and forecast series, with issuedTime."""
    dest = config.RAW_DIR / "nwps" / f"stageflow_{lid}.json"
    return fetch_json(f"{config.NWPS_API}/gauges/{lid}/stageflow", None, dest, refresh=refresh)
