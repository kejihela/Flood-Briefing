"""Batch generation over scenarios with resumable JSONL output."""
from __future__ import annotations

import json
from pathlib import Path

from floodbrief import config
from floodbrief.generation.llm import Backend
from floodbrief.generation.rag import generate_rag
from floodbrief.generation.template import generate_template
from floodbrief.scenarios.builder import load_index, load_scenario

BRIEFING_DIR = config.OUTPUT_DIR / "briefings"


def run_tag(generator: str, backend: str | None = None, model: str | None = None, k: int | None = None,
            include_flags: bool = True) -> str:
    if generator == "template":
        return "template"
    safe_model = (model or backend or "").replace("/", "_").replace(":", "_")
    return f"rag-{backend}-{safe_model}-k{k}" + ("" if include_flags else "-noflags")


def load_briefings(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def generate_all(generator: str, split: str, backend: Backend | None = None, k: int = config.RETRIEVAL_TOP_K,
                 include_flags: bool = True, limit: int | None = None, tag: str | None = None,
                 log=print) -> Path:
    idx = load_index()
    if split != "all":
        idx = idx[idx.split == split]
    ids = idx.scenario_id.tolist()[:limit] if limit else idx.scenario_id.tolist()
    tag = tag or run_tag(generator, backend.name if backend else None,
                         getattr(backend, "model", None), k, include_flags)
    BRIEFING_DIR.mkdir(parents=True, exist_ok=True)
    path = BRIEFING_DIR / f"{tag}.jsonl"
    done = {b["scenario_id"] for b in load_briefings(path) if not b.get("error")}
    # drop earlier failed attempts so they are retried
    kept = [b for b in load_briefings(path) if not b.get("error")]
    path.write_text("".join(json.dumps(b) + "\n" for b in kept))
    tokens_in = tokens_out = 0
    for n, sid in enumerate(ids, 1):
        if sid in done:
            continue
        snap = load_scenario(sid)
        b = generate_template(snap) if generator == "template" else generate_rag(snap, backend, k, include_flags)
        b["run_tag"], b["split"] = tag, snap["split"]
        with path.open("a") as fh:
            fh.write(json.dumps(b) + "\n")
        u = b.get("usage") or {}
        tokens_in += u.get("input_tokens") or 0
        tokens_out += u.get("output_tokens") or 0
        log(f"[{n}/{len(ids)}] {sid}: " + (f"ERROR {b['error']}" if b.get("error") else "ok"))
    if tokens_in:
        log(f"tokens: input={tokens_in:,} output={tokens_out:,}")
    return path
