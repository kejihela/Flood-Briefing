"""Automated claim-level fact checking (adapted from FActScore-style atomic scoring).

Each briefing sentence is split into atomic, checkable claims:
  * numeric claims with a unit (ft, cfs, hours)
  * time claims ("Jun 19, 1:00 PM CDT", "18:00 UTC Jun 19", ISO)
  * flood-category claims ("minor flooding", "no flooding", ...)

A claim is
  supported    if a record the sentence cites contains the value,
  miscited     if only some *other* record in the scenario contains it,
  unsupported  if no record in the scenario contains it (fabricated or computed).

Numbers match when the claim is the record value rounded to the claim's printed
precision (e.g. "21.1 ft" matches 21.07). Times match to the minute.
"""
from __future__ import annotations

import re
from datetime import datetime

from floodbrief.timeutil import find_times, parse_utc

_NUM_RE = re.compile(r"(?<![\w.:])([+-]?\d{1,3}(?:,\d{3})+|[+-]?\d+(?:\.\d+)?)\s*(ft|feet|foot|cfs|hours?|hrs?)\b",
                     re.IGNORECASE)
_CAT_RE = re.compile(r"\b(no flooding|minor flood(?:ing)?|moderate flood(?:ing)?|major flood(?:ing)?)\b", re.I)
_UNIT = {"ft": "ft", "feet": "ft", "foot": "ft", "cfs": "cfs", "hour": "h", "hours": "h", "hr": "h", "hrs": "h"}


def _field_unit(name: str) -> str | None:
    if name.endswith("_h") or name == "hours":
        return "h"
    if "cfs" in name:
        return "cfs"
    if name.endswith("_ft"):
        return "ft"
    return None


def _decimals(s: str) -> int:
    return len(s.split(".")[1]) if "." in s else 0


def numbers_in(text: str, mask_times: bool = True, year: int = 2026) -> list[dict]:
    """Numeric claims with units; numbers inside time expressions are ignored."""
    spans = []
    if mask_times:
        for m, _ in find_times(text, year):
            i = text.find(m)
            if i >= 0:
                spans.append((i, i + len(m)))
    out = []
    for m in _NUM_RE.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        raw = m.group(1).replace(",", "")
        out.append({"type": "number", "text": m.group(0), "value": abs(float(raw)),
                    "decimals": _decimals(raw), "unit": _UNIT[m.group(2).lower()]})
    return out


def extract_claims(text: str, year: int) -> list[dict]:
    claims = numbers_in(text, year=year)
    for m, dt in find_times(text, year):
        claims.append({"type": "time", "text": m, "value": dt})
    for m in _CAT_RE.finditer(text):
        word = m.group(1).lower().split()[0]
        claims.append({"type": "category", "text": m.group(0), "value": "no_flooding" if word == "no" else word})
    return claims


# --------------------------------------------------------------------------
def _record_numbers(rec: dict, year: int) -> list[tuple[float, str | None]]:
    vals = []
    for k, v in (rec.get("fields") or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v is not None:
            vals.append((abs(float(v)), _field_unit(k)))
    for n in numbers_in(rec["text"], year=year):
        vals.append((n["value"], n["unit"]))
    return vals


def _record_times(rec: dict, year: int) -> list[datetime]:
    out = []
    for k, v in (rec.get("fields") or {}).items():
        if k.endswith("_utc") and v:
            t = parse_utc(v)
            if t:
                out.append(t)
    out += [dt for _, dt in find_times(rec["text"], year)]
    return out


def _supports(rec: dict, claim: dict, year: int) -> bool:
    if claim["type"] == "number":
        tol = 0.5 * 10 ** (-claim["decimals"]) + 1e-6
        for v, unit in _record_numbers(rec, year):
            if (unit is None or unit == claim["unit"]) and abs(v - claim["value"]) <= tol:
                return True
        return False
    if claim["type"] == "time":
        return any(abs((t - claim["value"]).total_seconds()) < 60 for t in _record_times(rec, year))
    if claim["type"] == "category":
        if (rec.get("fields") or {}).get("category") == claim["value"]:
            return True
        phrase = {"no_flooding": "no flooding"}.get(claim["value"], claim["value"] + " flood")
        return phrase in rec["text"].lower()
    return False


def check_briefing(briefing: dict, records: list[dict], year: int) -> tuple[list[dict], dict]:
    """Return (per-claim rows, summary metrics) for one briefing."""
    rmap = {r["id"]: r for r in records}
    rows = []
    n_cites = n_valid_cites = 0
    for part in ("sentences", "limitations"):
        for i, s in enumerate(briefing.get(part, [])):
            cites = s.get("citations", [])
            n_cites += len(cites)
            valid = [rmap[c] for c in cites if c in rmap]
            n_valid_cites += len(valid)
            for c in extract_claims(s["text"], year):
                if any(_supports(r, c, year) for r in valid):
                    status = "supported"
                elif any(_supports(r, c, year) for r in records):
                    status = "miscited"
                else:
                    status = "unsupported"
                rows.append({"part": part, "sentence_idx": i, "sentence": s["text"], "claim_type": c["type"],
                             "claim": c["text"], "status": status, "citations": ";".join(cites)})
    n = len(rows)
    sup = sum(r["status"] == "supported" for r in rows)
    summary = {
        "n_sentences": len(briefing.get("sentences", [])) + len(briefing.get("limitations", [])),
        "n_claims": n,
        "n_supported": sup,
        "n_miscited": sum(r["status"] == "miscited" for r in rows),
        "n_unsupported_any": sum(r["status"] == "unsupported" for r in rows),
        "n_unsupported_numeric": sum(r["status"] != "supported" and r["claim_type"] in ("number", "time")
                                     for r in rows),
        "claim_precision": (sup / n) if n else None,
        "citation_validity": (n_valid_cites / n_cites) if n_cites else None,
        "uncited_sentences": sum(1 for p in ("sentences", "limitations")
                                 for s in briefing.get(p, []) if not s.get("citations")),
    }
    return rows, summary
