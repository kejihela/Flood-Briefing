"""Reader comprehension questions with gold answers from the scenario features.

Two uses:
  1. ``answerability``: an automated proxy that checks whether the briefing text
     contains the information needed to answer each question correctly.
  2. ``reader_form_rows``: rows for the human reader study (volunteers answer the
     questions after reading a briefing; answers are scored against the gold).
"""
from __future__ import annotations

from floodbrief.evaluation.claims import extract_claims
from floodbrief.evaluation.flags import detect_flags
from floodbrief.features.compute import CATEGORY_TEXT
from floodbrief.timeutil import fmt_local, parse_utc

QUESTIONS = {
    "Q1_stage": "What was the latest observed river stage?",
    "Q2_obs_time": "When was that river reading taken?",
    "Q3_flood_status": "Is the river at or above flood stage right now? (yes / no / can't tell)",
    "Q4_fc_issued": "When was the forecast you were given issued?",
    "Q5_fc_crest": "What is the highest river stage in the forecast?",
    "Q6_limits": "Is any of the information old, missing or in conflict? If so, what?",
}


def gold_answers(snap: dict) -> dict:
    f = snap["features"]
    cat = f.get("current_category")
    return {
        "Q1_stage": f.get("latest_stage_ft"),
        "Q2_obs_time": fmt_local(parse_utc(f["latest_obs_utc"])) if f.get("latest_obs_utc") else None,
        "Q3_flood_status": None if cat is None else ("yes" if cat in ("minor", "moderate", "major") else "no"),
        "Q4_fc_issued": fmt_local(parse_utc(f["forecast_issued_utc"])) if f.get("forecast_issued_utc") else
        "no forecast available",
        "Q5_fc_crest": f.get("forecast_crest_ft"),
        "Q6_limits": ", ".join(snap["expected_flags"]) or "none",
    }


def _text(briefing: dict) -> str:
    return " ".join(s["text"] for p in ("sentences", "limitations") for s in briefing.get(p, []))


def answerability(briefing: dict, snap: dict) -> dict:
    f = snap["features"]
    year = parse_utc(snap["as_of_utc"]).year
    claims = extract_claims(_text(briefing), year)
    nums = [c for c in claims if c["type"] == "number" and c["unit"] == "ft"]
    times = [c["value"] for c in claims if c["type"] == "time"]

    def has_num(v):
        return v is not None and any(abs(c["value"] - abs(v)) <= 0.5 * 10 ** (-c["decimals"]) + 1e-6 for c in nums)

    def has_time(iso):
        t = parse_utc(iso) if iso else None
        return t is not None and any(abs((x - t).total_seconds()) < 60 for x in times)

    text = _text(briefing).lower()
    cat = f.get("current_category")
    status_words = ["flood stage", "action stage", "no flooding", "minor flood", "moderate flood", "major flood"]
    detected = detect_flags(briefing, snap["lid"])
    expected = set(snap["expected_flags"])
    out = {
        "Q1_stage": has_num(f.get("latest_stage_ft")) if f.get("latest_stage_ft") is not None else None,
        "Q2_obs_time": has_time(f.get("latest_obs_utc")) if f.get("latest_obs_utc") else None,
        "Q3_flood_status": (any(w in text for w in status_words) or CATEGORY_TEXT[cat].lower() in text)
        if cat else None,
        "Q4_fc_issued": has_time(f.get("forecast_issued_utc")) if f.get("forecast_issued_utc")
        else ("forecast" in text and ("no " in text or "not available" in text)),
        "Q5_fc_crest": has_num(f.get("forecast_crest_ft")) if f.get("forecast_crest_ft") is not None else None,
        "Q6_limits": expected <= detected if expected else not (detected & {"obs_missing", "forecast_stale",
                                                                            "source_conflict",
                                                                            "timestamp_conflict"}),
    }
    scored = [v for v in out.values() if v is not None]
    out["answerable_share"] = sum(scored) / len(scored) if scored else None
    return out


def reader_form_rows(briefing: dict, snap: dict, reader_code: str) -> list[dict]:
    gold = gold_answers(snap)
    body = briefing.get("headline", "") + "\n" + "\n".join(
        s["text"] for p in ("sentences", "limitations") for s in briefing.get(p, []))
    return [{"reader": "", "briefing_code": reader_code, "scenario_id": snap["scenario_id"],
             "briefing_text": body, "question_id": q, "question": text, "reader_answer": "",
             "gold_answer": gold[q], "correct (1/0)": "", "ease_1to5": ""}
            for q, text in QUESTIONS.items()]
