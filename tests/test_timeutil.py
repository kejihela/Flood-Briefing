from datetime import datetime, timezone

from floodbrief.timeutil import find_times, fmt_local


def test_fmt_local_cdt():
    assert fmt_local(datetime(2026, 6, 19, 18, 0, tzinfo=timezone.utc)) == "Jun 19, 1:00 PM CDT"


def test_fmt_local_cst_and_midnight():
    assert fmt_local(datetime(2025, 1, 10, 6, 0, tzinfo=timezone.utc)) == "Jan 10, 12:00 AM CST"


def test_find_times_round_trip():
    dt = datetime(2026, 6, 19, 18, 0, tzinfo=timezone.utc)
    found = find_times(f"Crest expected {fmt_local(dt)}.", 2026)
    assert [t for _, t in found] == [dt]


def test_find_times_utc_and_iso():
    found = [t for _, t in find_times("at 18:00 UTC Jun 19 and 2026-06-20T06:00Z", 2026)]
    assert found == [datetime(2026, 6, 19, 18, tzinfo=timezone.utc), datetime(2026, 6, 20, 6, tzinfo=timezone.utc)]
