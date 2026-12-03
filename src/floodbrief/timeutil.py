"""Time helpers. All internal times are timezone-aware UTC; local time is for display only.

The canonical display format ("Jun 19, 1:00 PM CDT") is shared by the template,
the record texts the LLM reads, and the claim checker that parses briefings,
so a time written in a briefing can be matched back to a source record.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pandas as pd

from floodbrief.config import LOCAL_TZ

UTC = timezone.utc


def parse_utc(value) -> datetime | None:
    """Parse an ISO string / pandas Timestamp / datetime into aware UTC."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        return None
    ts = ts.tz_localize(UTC) if ts.tzinfo is None else ts.tz_convert(UTC)
    return ts.to_pydatetime()


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp(dt: datetime) -> str:
    """Compact UTC stamp used inside record IDs, e.g. 20260619T1800Z."""
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%MZ")


def fmt_local(dt: datetime | None) -> str:
    """Canonical display: 'Jun 19, 1:00 PM CDT'."""
    if dt is None:
        return "unknown time"
    loc = dt.astimezone(LOCAL_TZ)
    hour = loc.strftime("%I").lstrip("0") or "12"
    return f"{loc.strftime('%b')} {loc.day}, {hour}:{loc.strftime('%M %p')} {loc.tzname()}"


def fmt_both(dt: datetime | None) -> str:
    """Local time with UTC in parentheses, used in record texts."""
    if dt is None:
        return "unknown time"
    return f"{fmt_local(dt)} ({dt.astimezone(UTC).strftime('%H:%M UTC %b %d')})"


def hours_between(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 3600.0


_LOCAL_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(?:at\s+)?"
    r"(\d{1,2}):(\d{2})\s*([AaPp])\.?\s*[Mm]\.?\s*(CDT|CST|CT|UTC|Z)?",
)
_UTC_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*UTC\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})")
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::\d{2})?\s*(Z|UTC)?")
_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


def find_times(text: str, year: int) -> list[tuple[str, datetime]]:
    """Extract (matched_text, UTC datetime) pairs from free text.

    Understands the canonical local format, 'HH:MM UTC Mon DD', and ISO times.
    Local times without a zone are interpreted in America/Chicago.
    """
    out: list[tuple[str, datetime]] = []
    taken: list[tuple[int, int]] = []
    for m in _UTC_RE.finditer(text):
        hh, mm, mon, day = int(m.group(1)), int(m.group(2)), _MONTHS[m.group(3)], int(m.group(4))
        out.append((m.group(0), datetime(year, mon, day, hh, mm, tzinfo=UTC)))
        taken.append(m.span())
    for m in _LOCAL_RE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        mon, day = _MONTHS[m.group(1)[:3].title()], int(m.group(2))
        hh, mm, ampm, zone = int(m.group(3)), int(m.group(4)), m.group(5).upper(), (m.group(6) or "CT")
        hh = hh % 12 + (12 if ampm == "P" else 0)
        if zone in ("UTC", "Z"):
            dt = datetime(year, mon, day, hh, mm, tzinfo=UTC)
        else:
            dt = datetime(year, mon, day, hh, mm, tzinfo=LOCAL_TZ).astimezone(UTC)
        out.append((m.group(0), dt))
        taken.append(m.span())
    for m in _ISO_RE.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        y, mo, d, hh, mm = (int(m.group(i)) for i in range(1, 6))
        out.append((m.group(0), datetime(y, mo, d, hh, mm, tzinfo=UTC)))
    return out


def round_to_hour(dt: datetime) -> datetime:
    return (dt + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
