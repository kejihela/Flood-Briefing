"""Hand-computed checks: stage rises 0.1 ft/h, so 24-h change = 2.40 ft and 6-h change = 0.60 ft."""
from conftest import make_snap


def test_changes_and_trend(snap):
    f = snap["features"]
    assert f["latest_stage_ft"] == 14.8
    assert f["change_24h_ft"] == 2.4
    assert f["change_6h_ft"] == 0.6
    assert f["trend"] == "rising"


def test_category_and_distances(snap):
    f = snap["features"]
    assert f["current_category"] == "action"  # 14.8 >= action 14, < flood 16
    assert f["ft_below_flood"] == 1.2
    assert f["ft_below_action"] == -0.8


def test_forecast_features(snap):
    f = snap["features"]
    assert f["forecast_age_h"] == 6.0
    assert f["forecast_crest_ft"] == 16.5
    assert f["forecast_crest_category"] == "minor"
    assert f["flags"] == []


def test_flags_stale_missing_conflict_revision():
    assert "forecast_stale" in make_snap(fc_age_h=30)["features"]["flags"]
    assert "obs_missing" in make_snap(drop_recent_obs=True)["features"]["flags"]
    assert "source_conflict" in make_snap(nwps_offset=2.0)["features"]["flags"]
    assert "forecast_missing" in make_snap(no_forecast=True)["features"]["flags"]
    assert "forecast_revision" in make_snap(prev_crest=19.0)["features"]["flags"]


def test_small_disagreement_is_not_a_conflict():
    assert "source_conflict" not in make_snap(nwps_offset=0.3)["features"]["flags"]
