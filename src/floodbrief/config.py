"""Project-wide configuration: gauges, events, paths, and decision thresholds.

Every tunable number used elsewhere in the pipeline lives here so that the
sensitivity analyses in the report can point to a single place.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("FLOODBRIEF_DATA", REPO_ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
SCENARIO_DIR = DATA_DIR / "scenarios"
OUTPUT_DIR = DATA_DIR / "outputs"

# Local display time zone for every gauge in this study (Alabama = Central).
LOCAL_TZ = ZoneInfo("America/Chicago")

# --------------------------------------------------------------------------
# API endpoints (all public; see docs/data_sources.md)
# --------------------------------------------------------------------------
NWPS_API = "https://api.water.noaa.gov/nwps/v1"
USGS_OGC_API = "https://api.waterdata.usgs.gov/ogcapi/v0"
IEM_HML = "https://mesonet.agron.iastate.edu/cgi-bin/request/hml.py"
IEM_VTEC_BYSTATE = "https://mesonet.agron.iastate.edu/json/vtec_events_bystate.py"
IEM_LSR = "https://mesonet.agron.iastate.edu/geojson/lsr.php"
HTTP_TIMEOUT_S = 120
USER_AGENT = "floodbrief-classroom-study/1.0"


# --------------------------------------------------------------------------
# Study gauges (NWPS LID -> USGS site). Chosen from a survey of all 102
# Alabama NWPS forecast points: these six rose toward or above action stage
# on 18-20 June 2026 and have archived forecast issuances in IEM HML.
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Gauge:
    lid: str
    usgs_id: str
    name: str
    county: str  # used to link county-based warnings (FF/FA) and storm reports


GAUGES: dict[str, Gauge] = {
    g.lid: g
    for g in [
        Gauge("MGMA1", "02419988", "Alabama River at Montgomery", "Montgomery"),
        Gauge("MGYA1", "02419890", "Tallapoosa River at Tallapoosa Water Plant", "Montgomery"),
        Gauge("BWTA1", "02374250", "Conecuh River at Brewton", "Escambia"),
        Gauge("FLMA1", "02375000", "Big Escambia Creek at Flomaton", "Escambia"),
        Gauge("STXA1", "02377570", "Styx River near Elsanor", "Baldwin"),
        Gauge("GNVA1", "02362000", "Choctawhatchee River at Geneva", "Geneva"),
    ]
}


# --------------------------------------------------------------------------
# Events. The development event is used to tune prompts and retrieval; the
# test event is held out and only run once for the final evaluation.
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Event:
    key: str
    label: str
    start_utc: str  # ISO 8601, inclusive
    end_utc: str  # ISO 8601, exclusive
    split: str  # "dev" or "test"


EVENTS: dict[str, Event] = {
    e.key: e
    for e in [
        Event("apr2025", "Early April 2025 rain event", "2025-04-03T00:00:00Z", "2025-04-20T00:00:00Z", "dev"),
        Event("jun2026", "18-20 June 2026 Alabama flash-flood event", "2026-06-16T00:00:00Z", "2026-06-26T00:00:00Z", "test"),
    ]
}

# Extra history loaded before each event window so that 24-h changes and
# "latest forecast" lookups work at the start of the window.
LOOKBACK_HOURS = 72


# --------------------------------------------------------------------------
# Decision thresholds (feature + flag definitions)
# --------------------------------------------------------------------------
OBS_STALE_HOURS = 2.0  # latest observation older than this -> obs_stale
FORECAST_STALE_HOURS = 18.0  # proposal: "more than 12-24 h old"; midpoint used
SOURCE_CONFLICT_FT = 0.5  # |USGS - NWPS| stage disagreement at the same time
FORECAST_REVISION_FT = 1.5  # crest change between consecutive issuances
TREND_STEADY_FT_PER_6H = 0.1  # |6-h change| below this -> "steady"
OBS_MATCH_TOLERANCE_MIN = 20  # nearest-observation lookup window

# Synthetic corruptions (labelled as synthetic in every scenario)
CORRUPT_STALE_LAG_HOURS = 30.0  # hide forecast issuances newer than t - lag
CORRUPT_MISSING_OBS_HOURS = 6.0  # delete observations in (t - 6 h, t]
CORRUPT_CONFLICT_OFFSET_FT = 2.0  # add to the NWPS observed stage
CORRUPT_TIMESTAMP_SHIFT_HOURS = 12.0  # move forecast issue time past its first valid time


# --------------------------------------------------------------------------
# Generation / retrieval defaults
# --------------------------------------------------------------------------
DEFAULT_MODEL = os.environ.get("FLOODBRIEF_MODEL", "claude-opus-5-5")
DEFAULT_OLLAMA_MODEL = os.environ.get("FLOODBRIEF_OLLAMA_MODEL", "llama3.1:8b")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
RETRIEVAL_TOP_K = 6  # records per sub-query
OBS_CONTEXT_HOURS = 48  # observation history placed in the record store
