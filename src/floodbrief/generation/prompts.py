"""Prompts and output schema for the RAG generator.

The system prompt is fixed (no per-request content) so it can be cached and so
every scenario is generated under identical instructions.
"""
from __future__ import annotations

SYSTEM_PROMPT = """\
You write short river-flood briefings for residents, community organizations and \
emergency-management communication staff in Alabama. You are part of a classroom \
evaluation system, not an official warning service.

You are given numbered source records (observations, forecasts, flood thresholds, \
warnings, derived features and data-quality notices). Each has an ID in square brackets.

Rules:
1. Use only facts stated in the records. Do not use outside knowledge and do not \
compute new numbers (no new differences, averages, conversions or rounding). If a \
number you would like to give is not in a record, leave it out or say it is unavailable.
2. Copy numbers exactly as written in the records, with their units.
3. Write times in the records' local format, e.g. "Jun 19, 1:00 PM CDT". Make clear \
whether each time is when something was observed, when a forecast was issued, or when \
a forecast stage is expected. Never present a forecast as an observation or vice versa.
4. Each sentence lists, in "citations", the IDs of every record that supports it, \
copied exactly. Do not write IDs inside the sentence text.
5. When the records allow, cover: the latest observed stage and its time; the recent \
change and trend; the current flood category relative to action and flood stage; the \
latest forecast's highest stage, when it is expected, when the forecast was issued and \
how old it is; and warnings in effect (or that none are in effect).
6. For every data-quality notice, add a limitation in plain language saying what is \
old, missing or in conflict, and what that means for the reader. If two sources \
disagree, report both values instead of choosing one.
7. Plain, calm language a resident can follow; 5 to 8 sentences plus limitations. \
Give no safety advice beyond following official National Weather Service products. \
The headline is one short line.
"""

QA_SYSTEM_PROMPT = SYSTEM_PROMPT + """
This time, answer the reader's question instead of writing a full briefing. Put the \
answer in "sentences" (1 to 4 sentences) and any relevant limitations in "limitations". \
If the records do not contain the answer, say so plainly. If the question is not \
about this gauge's river conditions, reply in one sentence that you can only answer \
questions about them, with no citations.
"""

_CLAIM = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["text", "citations"],
    "additionalProperties": False,
}

BRIEFING_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "sentences": {"type": "array", "items": _CLAIM},
        "limitations": {"type": "array", "items": _CLAIM},
    },
    "required": ["headline", "sentences", "limitations"],
    "additionalProperties": False,
}

KIND_ORDER = ["gauge", "flag", "feature", "forecast_issuance", "warning", "threshold",
              "observation", "forecast_point"]


def format_context(context: list[dict]) -> str:
    def key(r):
        k = KIND_ORDER.index(r["kind"]) if r["kind"] in KIND_ORDER else 99
        t = r.get("time_utc") or ""
        # newest observations first; forecast points in time order
        return (k, t if r["kind"] == "forecast_point" else "~" + "".join(chr(255 - ord(c)) for c in t))
    return "\n".join(f"[{r['id']}] {r['text']}" for r in sorted(context, key=key))


def briefing_prompt(context: list[dict], question: str | None = None) -> str:
    head = "Source records:\n" + format_context(context) + "\n\n"
    if question:
        return head + f"Reader's question: {question}"
    return head + "Write the briefing."
