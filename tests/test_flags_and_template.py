from conftest import make_snap

from floodbrief.evaluation.comprehension import answerability
from floodbrief.evaluation.flags import detect_flags, score_flags
from floodbrief.generation.template import generate_template


def test_no_flooding_is_not_forecast_missing():
    b = {"sentences": [{"text": "The forecast peak corresponds to no flooding.", "citations": []}]}
    assert detect_flags(b, "TEST1") == set()


def test_keyword_detection():
    b = {"limitations": [{"text": "USGS and NWS readings disagree by 2.00 ft.", "citations": []},
                         {"text": "This forecast is out of date.", "citations": []}]}
    assert detect_flags(b, "TEST1") == {"source_conflict", "forecast_stale"}


def test_template_surfaces_every_flag():
    for kw in ({"fc_age_h": 30}, {"drop_recent_obs": True}, {"nwps_offset": 2.0}, {"no_forecast": True}):
        snap = make_snap(**kw)
        s = score_flags(generate_template(snap), "TEST1", snap["expected_flags"])
        assert s["flag_recall"] == 1.0 and s["false_alarms"] == 0, kw


def test_template_answers_comprehension_questions(snap):
    assert answerability(generate_template(snap), snap)["answerable_share"] == 1.0
