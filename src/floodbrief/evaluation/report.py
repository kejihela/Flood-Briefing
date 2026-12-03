"""Score every generated briefing and aggregate results tables."""
from __future__ import annotations

import pandas as pd

from floodbrief import config
from floodbrief.evaluation.claims import check_briefing
from floodbrief.evaluation.comprehension import answerability
from floodbrief.evaluation.flags import score_flags
from floodbrief.generation.runner import BRIEFING_DIR, load_briefings
from floodbrief.retrieval.records import build_records
from floodbrief.scenarios.builder import load_scenario
from floodbrief.timeutil import parse_utc

EVAL_DIR = config.OUTPUT_DIR / "eval"


def score_one(b: dict, snap: dict, records: list[dict]) -> tuple[list[dict], dict]:
    year = parse_utc(snap["as_of_utc"]).year
    claim_rows, summ = check_briefing(b, records, year)
    row = {"run_tag": b.get("run_tag", b["generator"]), "generator": b["generator"], "backend": b.get("backend"),
           "model": b.get("model"), "scenario_id": snap["scenario_id"], "split": snap["split"],
           "event": snap["event"], "lid": snap["lid"], "phase": snap["phase"],
           "corruption": snap["corruption"] or "historical", "synthetic": snap["synthetic"],
           "error": b.get("error"), **summ, **score_flags(b, snap["lid"], snap["expected_flags"])}
    ans = answerability(b, snap)
    row.update({f"ans_{k}": v for k, v in ans.items()})
    if b["generator"] == "rag":
        # retrieval recall: share of the records the template relies on that RAG retrieved
        from floodbrief.generation.template import generate_template
        need = {c for s in generate_template(snap)["sentences"] + generate_template(snap)["limitations"]
                for c in s["citations"]}
        got = set(b.get("context_ids", []))
        row["retrieval_recall"] = len(need & got) / len(need) if need else None
        u = b.get("usage") or {}
        row.update({"input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens"),
                    "latency_s": b.get("latency_s")})
    for r in claim_rows:
        r.update({"run_tag": row["run_tag"], "scenario_id": snap["scenario_id"], "split": snap["split"]})
    return claim_rows, row


def evaluate_all() -> dict[str, pd.DataFrame]:
    rows, claims, cache = [], [], {}
    for path in sorted(BRIEFING_DIR.glob("*.jsonl")):
        for b in load_briefings(path):
            sid = b["scenario_id"]
            if sid not in cache:
                snap = load_scenario(sid)
                cache[sid] = (snap, build_records(snap))
            snap, recs = cache[sid]
            c, r = score_one(b, snap, recs)
            claims += c
            rows.append(r)
    scores = pd.DataFrame(rows)
    ok = scores[scores.error.isna()] if "error" in scores else scores
    agg = dict(
        n_briefings=("scenario_id", "count"), claim_precision=("claim_precision", "mean"),
        unsupported_numeric_total=("n_unsupported_numeric", "sum"), miscited_total=("n_miscited", "sum"),
        fabricated_total=("n_unsupported_any", "sum"), citation_validity=("citation_validity", "mean"),
        flag_recall=("flag_recall", "mean"), false_alarms_per_briefing=("false_alarms", "mean"),
        answerable_share=("ans_answerable_share", "mean"), mean_claims=("n_claims", "mean"))
    by_run = ok.groupby(["run_tag", "split"]).agg(**agg).reset_index()
    by_corr = ok.groupby(["run_tag", "split", "corruption"]).agg(**agg).reset_index()
    by_phase = ok[ok.corruption == "historical"].groupby(["run_tag", "split", "phase"]).agg(**agg).reset_index()
    flag_cols = [c for c in ok.columns if c.startswith("hit_")]
    by_flag = ok.groupby(["run_tag", "split"])[flag_cols].agg(lambda s: s.dropna().astype(float).mean()
                                                              if s.notna().any() else None).reset_index()
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    out = {"briefing_scores": scores, "claims": pd.DataFrame(claims), "summary_by_run": by_run,
           "summary_by_corruption": by_corr, "summary_by_phase": by_phase, "flag_recall_by_type": by_flag}
    for name, df in out.items():
        df.to_csv(EVAL_DIR / f"{name}.csv", index=False)
    (EVAL_DIR / "decision.md").write_text(decision_report(ok))
    return out


def decision_report(ok: pd.DataFrame, split: str = "test") -> str:
    """Apply the pre-registered decision rule from the proposal."""
    lines = [f"# Decision rule ({split} split)", "",
             "RAG is called 'as accurate' as the template if its claim precision is within 2 percentage points "
             "of the template on held-out scenarios AND it has zero unsupported numeric claims.", ""]
    t = ok[(ok.run_tag == "template") & (ok.split == split)]
    if t.empty:
        return "\n".join(lines + ["No template results on this split yet."])
    tp = t.claim_precision.mean()
    lines.append(f"* template: precision {tp:.3%} over {len(t)} briefings")
    rags = sorted(r for r in ok.run_tag.unique() if r != "template")
    if not [r for r in rags if not ok[(ok.run_tag == r) & (ok.split == split)].empty]:
        lines.append("* no RAG run on this split yet")
    for r in rags:
        g = ok[(ok.run_tag == r) & (ok.split == split)]
        if g.empty:
            continue
        shared = set(g.scenario_id) & set(t.scenario_id)
        rp = g[g.scenario_id.isin(shared)].claim_precision.mean()
        tp_s = t[t.scenario_id.isin(shared)].claim_precision.mean()
        un = int(g.n_unsupported_numeric.sum())
        verdict = "AS ACCURATE" if (tp_s - rp) <= 0.02 and un == 0 else "TEMPLATE PREFERABLE"
        lines.append(f"* {r}: precision {rp:.3%} vs template {tp_s:.3%} on {len(shared)} shared scenarios; "
                     f"unsupported numeric claims = {un} -> **{verdict}**")
    return "\n".join(lines) + "\n"
