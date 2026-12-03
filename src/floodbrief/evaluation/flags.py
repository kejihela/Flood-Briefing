"""Stress-case behaviour: does a briefing surface each expected data-quality problem?

A flag counts as surfaced if a sentence cites its FLAG record, or if a sentence
uses wording that clearly describes the problem (keyword rules below). Flags a
briefing raises that were not expected are counted as false alarms.
"""
from __future__ import annotations

import re

FLAGS = ["obs_missing", "forecast_missing", "forecast_stale", "source_conflict",
         "forecast_revision", "timestamp_conflict"]

# (subject pattern, problem pattern): both must appear in the same sentence
_RULES = {
    "obs_missing": (r"observ|reading|measure|gauge data|river level data",
                    r"missing|unavailable|not available|no (recent|new|current)|gap|hours? old|outdated|out of date"),
    "forecast_missing": (r"forecast", r"\bno (nws |river |official |new )?(river )?forecast|"
                                      r"forecast (is |was )?(not available|unavailable|missing)|"
                                      r"not available|unavailable"),
    "forecast_stale": (r"forecast", r"stale|out of date|outdated|not current|no longer current|newer forecast|"
                                    r"may have changed|may be old|is old|older than"),
    "source_conflict": (r"usgs|nws|source|report", r"disagree|conflict|inconsistent|discrepan|do not match|"
                                                    r"don't match|mismatch|\bdiffer(s|ed)?\b|not agree"),
    "forecast_revision": (r"forecast", r"revised|revision of|changed (noticeably|significantly|substantially|by)|"
                                       r"was (lowered|raised|cut)|(lower|higher) than (the |its )?(previous|earlier|prior)|"
                                       r"(previous|earlier|prior) forecast (had|was|showed|called)"),
    "timestamp_conflict": (r"time|issued|issuance", r"inconsistent|cannot be trusted|can't be trusted|not be trusted|"
                                                   r"unreliable|timestamp error|conflict|issued after|"
                                                   r"later than (its|the) (own )?(valid|briefing|first)"),
}


def detect_flags(briefing: dict, lid: str) -> set[str]:
    found = set()
    for part in ("sentences", "limitations"):
        for s in briefing.get(part, []):
            for c in s.get("citations", []):
                if c.startswith(f"FLAG:{lid}:"):
                    found.add(c.split(":")[-1])
            text = s["text"].lower()
            for flag, (subj, prob) in _RULES.items():
                if re.search(subj, text) and re.search(prob, text):
                    found.add(flag)
    return found


def score_flags(briefing: dict, lid: str, expected: list[str]) -> dict:
    exp, got = set(expected), detect_flags(briefing, lid)
    out = {"expected_flags": ";".join(sorted(exp)), "detected_flags": ";".join(sorted(got)),
           "flags_hit": len(exp & got), "flags_expected": len(exp), "false_alarms": len(got - exp),
           "flag_recall": (len(exp & got) / len(exp)) if exp else None}
    for f in FLAGS:
        out[f"hit_{f}"] = (f in got) if f in exp else None
    return out
