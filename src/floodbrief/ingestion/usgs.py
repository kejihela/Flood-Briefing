"""USGS Water Data OGC API client (15-minute continuous values).

The legacy waterservices.usgs.gov API is being retired, so only the OGC API is
used. Parameter codes: 00065 = gage height (ft), 00060 = discharge (cfs).
"""
from __future__ import annotations

from floodbrief import config
from floodbrief.ingestion.http import fetch_json

PARAM_STAGE = "00065"
PARAM_FLOW = "00060"


def continuous(usgs_id: str, parameter_code: str, start_utc: str, end_utc: str,
               tag: str, refresh: bool = False) -> list[dict]:
    """Return a list of {time, value, unit, approval_status} dicts.

    Follows the ``next`` links so long windows are fetched completely.
    """
    url = f"{config.USGS_OGC_API}/collections/continuous/items"
    params = {
        "monitoring_location_id": f"USGS-{usgs_id}",
        "parameter_code": parameter_code,
        "datetime": f"{start_utc}/{end_utc}",
        "f": "json",
        "limit": 10000,
        "properties": "time,value,unit_of_measure,approval_status,qualifier",
    }
    rows: list[dict] = []
    page = 0
    while url:
        dest = config.RAW_DIR / "usgs" / f"{usgs_id}_{parameter_code}_{tag}_p{page}.json"
        data = fetch_json(url, params, dest, refresh=refresh)
        for feat in data.get("features", []):
            p = feat["properties"]
            rows.append({
                "time": p["time"],
                "value": p["value"],
                "unit": p.get("unit_of_measure"),
                "approval_status": p.get("approval_status"),
                "qualifier": p.get("qualifier"),
            })
        nxt = [l["href"] for l in data.get("links", []) if l.get("rel") == "next"]
        url, params, page = (nxt[0], None, page + 1) if nxt else (None, None, page)
    return rows
