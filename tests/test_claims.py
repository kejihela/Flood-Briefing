"""The checker must accept correct claims AND catch wrong ones."""
from floodbrief.evaluation.claims import check_briefing, extract_claims
from floodbrief.generation.template import generate_template
from floodbrief.retrieval.records import build_records


def _one(text, cites, snap):
    rows, summary = check_briefing({"sentences": [{"text": text, "citations": cites}], "limitations": []},
                                   build_records(snap), 2026)
    return rows, summary


def test_extracts_number_time_category():
    kinds = sorted(c["type"] for c in extract_claims("It was 14.80 ft at Jun 19, 7:00 AM CDT (minor flooding).", 2026))
    assert kinds == ["category", "number", "time"]


def test_supported_claim(snap):
    rows, s = _one("The latest reading was 14.80 ft at Jun 19, 7:00 AM CDT.", [snap["features"]["latest_obs_id"]], snap)
    assert [r["status"] for r in rows] == ["supported", "supported"] and s["claim_precision"] == 1.0


def test_rounding_to_printed_precision(snap):
    rows, _ = _one("The river is near 14.8 ft.", [snap["features"]["latest_obs_id"]], snap)
    assert rows[0]["status"] == "supported"


def test_fabricated_number_is_unsupported(snap):
    rows, s = _one("The river is at 15.30 ft.", [snap["features"]["latest_obs_id"]], snap)
    assert rows[0]["status"] == "unsupported" and s["n_unsupported_numeric"] == 1


def test_wrong_time_is_unsupported(snap):
    rows, _ = _one("Observed at Jun 19, 9:00 AM CDT.", [snap["features"]["latest_obs_id"]], snap)
    assert rows[0]["status"] == "unsupported"


def test_true_value_with_wrong_citation_is_miscited(snap):
    rows, _ = _one("The river is at 14.80 ft.", ["THR:TEST1:action"], snap)
    assert rows[0]["status"] == "miscited"


def test_wrong_category_is_caught(snap):
    rows, _ = _one("The forecast reaches major flooding.", ["FEAT:TEST1:forecast_category"], snap)
    assert rows[0]["status"] != "supported"


def test_template_is_fully_supported(snap):
    _, s = check_briefing(generate_template(snap), build_records(snap), 2026)
    assert s["claim_precision"] == 1.0 and s["n_unsupported_numeric"] == 0
