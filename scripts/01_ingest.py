"""Step 1: download raw data (NWPS metadata, USGS 15-min series, IEM HML forecasts and
observations, VTEC warnings, Local Storm Reports) into data/raw with a provenance manifest.

Usage:  python scripts/01_ingest.py [--refresh]
"""
import argparse

import _bootstrap  # noqa: F401
from floodbrief import config
from floodbrief.curation import normalize
from floodbrief.ingestion import iem, nwps, usgs

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--refresh", action="store_true", help="re-download even if cached")
args = ap.parse_args()

for g in config.GAUGES.values():
    nwps.gauge_metadata(g.lid, refresh=args.refresh)
    print(f"[nwps] {g.lid} metadata")
for ev in config.EVENTS.values():
    start, end = normalize._window(ev)
    for g in config.GAUGES.values():
        n1 = len(usgs.continuous(g.usgs_id, usgs.PARAM_STAGE, start, end, ev.key, args.refresh))
        n2 = len(usgs.continuous(g.usgs_id, usgs.PARAM_FLOW, start, end, ev.key, args.refresh))
        n3 = len(iem.hml(g.lid, "forecasts", start, end, ev.key, args.refresh))
        n4 = len(iem.hml(g.lid, "obs", start, end, ev.key, args.refresh))
        print(f"[{ev.key}] {g.lid}: usgs stage={n1} flow={n2} | hml forecast rows={n3} obs rows={n4}")
    iem.local_storm_reports("AL", ev.start_utc, ev.end_utc, ev.key, args.refresh)
for year in sorted({int(e.start_utc[:4]) for e in config.EVENTS.values()}):
    print(f"[vtec] AL {year}: {len(iem.vtec_events('AL', year, refresh=args.refresh))} events")
print(f"Raw data in {config.RAW_DIR} (see manifest.csv)")
