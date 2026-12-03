"""Step 5: score all briefings in data/outputs/briefings and write results tables.

Outputs in data/outputs/eval/: briefing_scores.csv, claims.csv, summary_by_run.csv,
summary_by_corruption.csv, summary_by_phase.csv, flag_recall_by_type.csv, decision.md
"""
import _bootstrap  # noqa: F401
import pandas as pd

from floodbrief.evaluation.report import EVAL_DIR, evaluate_all

pd.set_option("display.width", 200)
out = evaluate_all()
print(out["summary_by_run"].round(3).to_string(index=False))
print()
print((EVAL_DIR / "decision.md").read_text())
