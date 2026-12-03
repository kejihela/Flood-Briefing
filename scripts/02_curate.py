"""Step 2: build the curated tables in data/processed and run quality checks.

Usage:  python scripts/02_curate.py
"""
import json

import _bootstrap  # noqa: F401
from floodbrief import config
from floodbrief.curation import normalize, quality

tables = normalize.build_all(refresh=False)
for name, df in tables.items():
    print(f"{name:14s} {len(df):7d} rows")
summary, detail = quality.run_checks(tables)
summary.to_csv(config.PROCESSED_DIR / "qc_summary.csv", index=False)
(config.PROCESSED_DIR / "qc_detail.json").write_text(json.dumps(detail, indent=1))
print(summary.to_string(index=False))
