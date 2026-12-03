"""Retrieval-augmented briefing generator.

Pipeline per scenario:
  1. build the scenario's source records (retrieval.records)
  2. retrieve with fixed briefing sub-queries (+ an optional reader question) via BM25
  3. ask the LLM for a structured briefing that cites record IDs
  4. validate the citations against the retrieved context
"""
from __future__ import annotations

from datetime import datetime, timezone

from floodbrief import config
from floodbrief.generation.llm import Backend
from floodbrief.generation.prompts import BRIEFING_SCHEMA, QA_SYSTEM_PROMPT, SYSTEM_PROMPT, briefing_prompt
from floodbrief.retrieval.index import question_hits, retrieve_for_briefing
from floodbrief.retrieval.records import build_records


def generate_rag(snap: dict, backend: Backend, k: int = config.RETRIEVAL_TOP_K,
                 include_flags: bool = True, question: str | None = None) -> dict:
    records = build_records(snap)
    focus = None
    if question:
        pool = records if include_flags else [r for r in records if r["kind"] != "flag"]
        focus = question_hits(pool, question, k=k)
        if not focus:  # nothing in the records is about this question: answer without the LLM
            return _not_answerable(snap, backend, question, k, include_flags)
    context, hits = retrieve_for_briefing(records, k=k, extra_query=question, include_flags=include_flags)
    if focus:
        ids = {r["id"] for r in context}
        context += [r for r in records if r["id"] in set(focus) - ids]
    system = QA_SYSTEM_PROMPT if question else SYSTEM_PROMPT
    result = backend.generate(system, briefing_prompt(context, question), BRIEFING_SCHEMA, context=context,
                              **({"focus": focus} if focus else {}))

    ctx_ids = {r["id"] for r in context}
    out = {
        "scenario_id": snap.get("scenario_id"), "generator": "rag", "backend": backend.name,
        "model": result.model, "question": question,
        "settings": {"k": k, "include_flags": include_flags},
        "headline": "", "sentences": [], "limitations": [],
        "context_ids": [r["id"] for r in context], "retrieval_hits": hits,
        "usage": result.usage, "latency_s": round(result.latency_s, 2),
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": result.error,
    }
    if result.data:
        out["headline"] = result.data.get("headline", "")
        for part in ("sentences", "limitations"):
            for s in result.data.get(part, []):
                cites = [c.strip().strip("[]") for c in s.get("citations", [])]
                out[part].append({"text": s.get("text", ""), "citations": cites,
                                  "invalid_citations": [c for c in cites if c not in ctx_ids]})
    return out


def _not_answerable(snap: dict, backend: Backend, question: str, k: int, include_flags: bool) -> dict:
    name = snap.get("gauge", {}).get("name", "this gauge")
    return {
        "scenario_id": snap.get("scenario_id"), "generator": "rag", "backend": backend.name, "model": None,
        "question": question, "settings": {"k": k, "include_flags": include_flags},
        "not_answerable": True,
        "headline": "", "sentences": [], "limitations": [],
        "message": (f"No source record matches this question. Ask about river conditions at {name} "
                    "(stage, trend, flood category, forecast, warnings or data quality)."),
        "context_ids": [], "retrieval_hits": {}, "usage": {}, "latency_s": 0.0,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "error": None,
    }
