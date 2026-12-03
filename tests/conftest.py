"""Shared fixtures: a small hand-built snapshot with hand-computed expected values."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from floodbrief.features.compute import compute_features  # noqa: E402

T0 = datetime(2026, 6, 19, 12, 0, tzinfo=timezone.utc)  # as-of time: Jun 19, 7:00 AM CDT


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_snap(**over):
    """USGS rises linearly 0.1 ft per hour from 10.00 ft at T0-48h to 14.80 ft at T0."""
    obs = []
    for h in range(48, -1, -1):
        t = T0 - timedelta(hours=h)
        st = round(10.0 + 0.1 * (48 - h), 2)
        obs.append({"obs_id": f"OBS:USGS:TEST1:{t:%Y%m%dT%H%MZ}", "source_key": "USGS", "source": "USGS",
                    "valid_utc": _iso(t), "stage_ft": st, "flow_cfs": 1000.0 + h})
        obs.append({"obs_id": f"OBS:NWPS:TEST1:{t:%Y%m%dT%H%MZ}", "source_key": "NWPS", "source": "NWS",
                    "valid_utc": _iso(t), "stage_ft": st + over.get("nwps_offset", 0.0), "flow_cfs": None})
    issued = T0 - timedelta(hours=over.get("fc_age_h", 6))
    prev_issued = issued - timedelta(hours=12)

    def issuance(iss, crest):
        iid = f"FCST:TEST1:{iss:%Y%m%dT%H%MZ}"
        pts = []
        for k in range(0, 48, 6):
            v = iss + timedelta(hours=k + 6)
            pts.append({"fcst_id": f"{iid}:{v:%Y%m%dT%H%MZ}", "valid_utc": _iso(v),
                        "stage_ft": round(min(crest, 14.0 + 1.0 * k / 6), 1)})
        return {"issuance_id": iid, "issued_utc": _iso(iss), "source": "NWS", "points": pts}

    snap = {
        "scenario_id": "test-TEST1-rising", "lid": "TEST1", "event": "test", "split": "test",
        "phase": "rising", "corruption": None, "synthetic": False, "as_of_utc": _iso(T0),
        "gauge": {"lid": "TEST1", "usgs_id": "00000001", "name": "Test River at Testville", "county": "Tuscaloosa",
                  "thresholds": {"action_ft": 14.0, "minor_ft": 16.0, "moderate_ft": 18.0, "major_ft": 20.0}},
        "observations": [o for o in obs if not over.get("drop_recent_obs")
                         or datetime.fromisoformat(o["valid_utc"].replace("Z", "+00:00")) <= T0 - timedelta(hours=6)],
        "forecasts": [] if over.get("no_forecast") else [issuance(prev_issued, over.get("prev_crest", 16.5)),
                                                         issuance(issued, 16.5)],
        "warnings": [],
    }
    snap["features"] = compute_features(snap)
    snap["expected_flags"] = snap["features"]["flags"]
    return snap


@pytest.fixture
def snap():
    return make_snap()
