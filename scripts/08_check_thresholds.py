"""Spot-check: print NWPS flood thresholds for the six study gauges and
write docs/threshold_check.md so each value can be compared by hand with
the gauge page on water.noaa.gov. Standard library only."""
import json, urllib.request
from datetime import datetime, timezone
LIDS = ["MGMA1", "MGYA1", "BWTA1", "FLMA1", "STXA1", "GNVA1"]
LEVELS = ["action", "minor", "moderate", "major"]
def stage(cats, lvl):
    v = (cats.get(lvl) or {}).get("stage")
    return "-" if v is None or v <= -999 else f"{float(v):g}"
rows = []
for lid in LIDS:
    url = f"https://api.water.noaa.gov/nwps/v1/gauges/{lid}"
    req = urllib.request.Request(url, headers={"User-Agent": "floodbrief-classroom-study/1.0"})
    meta = json.load(urllib.request.urlopen(req, timeout=60))
    cats = meta.get("flood", {}).get("categories", {})
    vals = [stage(cats, l) for l in LEVELS]
    print(lid, meta.get("name"), "| action/minor/moderate/major (ft):", " / ".join(vals))
    rows.append(f"| {lid} | {meta.get('name')} | " + " | ".join(vals) + f" | https://water.noaa.gov/gauges/{lid} | |")
now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
head = ["# Flood-threshold spot-check", "", f"NWPS API values retrieved {now} by scripts/08_check_thresholds.py.",
        "Last column: does the gauge page on water.noaa.gov show the same four stages? (Y / N + note)", "",
        "| Gauge | Name | Action ft | Minor ft | Moderate ft | Major ft | Gauge page | Matches website? |",
        "|---|---|---|---|---|---|---|---|"]
open("docs/threshold_check.md", "w").write("\n".join(head + rows) + "\n")
print("Wrote docs/threshold_check.md")
