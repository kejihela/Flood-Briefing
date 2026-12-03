"""Step 3: build historical + labelled synthetic scenarios into data/scenarios.

Usage:  python scripts/03_build_scenarios.py
"""
import _bootstrap  # noqa: F401
from floodbrief.curation.normalize import load_tables
from floodbrief.scenarios.builder import build_scenarios, save_scenarios

idx = save_scenarios(build_scenarios(load_tables()))
print(idx.drop(columns=["synthetic"]).to_string(index=False))
print(f"\n{len(idx)} scenarios | by split: {idx.split.value_counts().to_dict()} | "
      f"synthetic: {int(idx.synthetic.sum())}")
