"""Step 6: export the manual-scoring sheet (two raters) and the blinded reader study form.

  data/outputs/forms/rubric_sheet.csv   one row per briefing sentence; raters fill rater1_label / rater2_label
  data/outputs/forms/reader_form.csv    blinded briefings + comprehension questions for volunteer readers
  data/outputs/forms/reader_key.csv     briefing code -> generator (keep away from readers)

Usage: python scripts/06_export_forms.py --rag-tag <run_tag> [--split test] [--n 12] [--seed 551]
"""
import argparse
import random

import _bootstrap  # noqa: F401
import pandas as pd

from floodbrief import config
from floodbrief.evaluation.comprehension import reader_form_rows
from floodbrief.generation.runner import BRIEFING_DIR, load_briefings
from floodbrief.scenarios.builder import load_index, load_scenario

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--rag-tag", required=True)
ap.add_argument("--split", default="test")
ap.add_argument("--n", type=int, default=12, help="scenarios in the shared subset (stratified by corruption)")
ap.add_argument("--seed", type=int, default=551)
args = ap.parse_args()

tmpl = {b["scenario_id"]: b for b in load_briefings(BRIEFING_DIR / "template.jsonl")}
rag = {b["scenario_id"]: b for b in load_briefings(BRIEFING_DIR / f"{args.rag_tag}.jsonl") if not b.get("error")}
idx = load_index()
idx = idx[(idx.split == args.split) & idx.scenario_id.isin(tmpl) & idx.scenario_id.isin(rag)]
rng = random.Random(args.seed)
# stratified sample: round-robin over corruption types
groups = {k: list(g.scenario_id) for k, g in idx.groupby(idx.corruption.replace("", "historical"))}
for g in groups.values():
    rng.shuffle(g)
picked = []
while len(picked) < args.n and any(groups.values()):
    for g in groups.values():
        if g and len(picked) < args.n:
            picked.append(g.pop())

rubric, reader, key = [], [], []
for sid in picked:
    snap = load_scenario(sid)
    pair = [("template", tmpl[sid]), ("rag", rag[sid])]
    rng.shuffle(pair)
    for gen, b in pair:
        code = f"B{len(key) + 1:03d}"
        key.append({"briefing_code": code, "scenario_id": sid, "generator": gen})
        for part in ("sentences", "limitations"):
            for i, s in enumerate(b[part]):
                rubric.append({"briefing_code": code, "scenario_id": sid, "part": part, "idx": i,
                               "sentence": s["text"], "citations": ";".join(s["citations"]),
                               "rater1_label": "", "rater2_label": "", "notes": ""})
        reader += reader_form_rows(b, snap, code)

out = config.OUTPUT_DIR / "forms"
out.mkdir(parents=True, exist_ok=True)
pd.DataFrame(rubric).to_csv(out / "rubric_sheet.csv", index=False)
pd.DataFrame(reader).to_csv(out / "reader_form.csv", index=False)
pd.DataFrame(key).to_csv(out / "reader_key.csv", index=False)
print(f"{len(picked)} scenarios x 2 generators -> {out}")
print("Rubric labels: supported | partially_supported | unsupported | misleading (see docs/rubric.md)")
