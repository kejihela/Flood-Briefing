"""Step 7: inter-rater agreement on the filled rubric sheet (Cohen's kappa).

Usage: python scripts/07_agreement.py [path/to/rubric_sheet.csv]
"""
import sys

import _bootstrap  # noqa: F401
import pandas as pd

from floodbrief import config
from floodbrief.evaluation.agreement import agreement_table

path = sys.argv[1] if len(sys.argv) > 1 else config.OUTPUT_DIR / "forms" / "rubric_sheet.csv"
df = pd.read_csv(path, keep_default_na=False)
key = pd.read_csv(config.OUTPUT_DIR / "forms" / "reader_key.csv")
df = df.merge(key[["briefing_code", "generator"]], on="briefing_code", how="left")
print(agreement_table(df).round(3).to_string(index=False))
