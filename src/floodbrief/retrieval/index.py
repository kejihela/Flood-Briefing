"""A small BM25 keyword index with a recency prior.

The record store per scenario is small (a few hundred records), so an
in-memory BM25 is enough and keeps the pipeline free of embedding models. A
recency prior breaks ties between near-identical records (e.g. hourly
observations) in favour of the most recent ones.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from floodbrief.timeutil import parse_utc

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_STOP = {"the", "a", "an", "of", "at", "to", "in", "is", "and", "for", "on", "by", "was", "it", "this",
         "that", "from", "with", "as", "be"}

# Fixed sub-queries that make up a briefing request.
BRIEFING_QUERIES = {
    "current": "latest current observed river stage now observation usgs",
    "change": "stage change rose fell past 24 hours 6 hours trend rising falling",
    "category": "current flood category flood stage action stage threshold below above",
    "forecast": "latest nws river forecast issued highest forecast stage crest hours old",
    "warnings": "flood warning advisory watch in effect issued until",
    "quality": "data quality notice missing stale old conflict disagree revision timestamp",
}


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class BM25Index:
    def __init__(self, records: list[dict], k1: float = 1.4, b: float = 0.75,
                 recency_weight: float = 0.15):
        self.records = records
        self.k1, self.b, self.recency_weight = k1, b, recency_weight
        self.docs = [Counter(tokenize(r["text"] + " " + r["kind"].replace("_", " "))) for r in records]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avgdl = sum(self.lens) / max(len(self.lens), 1)
        df = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        times = [parse_utc(r["time_utc"]) for r in records]
        valid = [t for t in times if t is not None]
        lo, hi = (min(valid), max(valid)) if valid else (None, None)
        span = (hi - lo).total_seconds() if valid and hi != lo else 1.0
        self.recency = [0.0 if t is None else (t - lo).total_seconds() / span for t in times]

    def score(self, query: str) -> list[float]:
        q = tokenize(query)
        scores = []
        for d, dl, rec in zip(self.docs, self.lens, self.recency):
            s = 0.0
            for t in q:
                tf = d.get(t, 0)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            scores.append(s * (1 + self.recency_weight * rec) if s > 0 else 0.0)
        return scores

    def search(self, query: str, k: int = 6, kinds: set[str] | None = None) -> list[tuple[dict, float]]:
        scored = [(r, s) for r, s in zip(self.records, self.score(query))
                  if s > 0 and (kinds is None or r["kind"] in kinds)]
        scored.sort(key=lambda x: -x[1])
        return scored[:k]


# Words that carry no topic in a reader's question ("how are you", "what is it").
_QUESTION_STOP = _STOP | {"how", "what", "when", "where", "why", "who", "which", "are", "you", "your", "i",
                          "me", "my", "we", "our", "do", "does", "did", "can", "could", "will", "would",
                          "should", "there", "any", "about", "tell", "please", "hi", "hello", "thanks",
                          "thank", "doing", "today", "much", "many", "has", "have", "been", "not"}


# Reader wording -> the words the records use.
_QUESTION_SYNONYMS = {
    "warnings": "warning advisory", "warned": "warning", "alert": "warning advisory", "alerts": "warning advisory",
    "date": "stale old missing", "outdated": "stale old", "current": "latest", "up": "latest",
    "fast": "change trend", "quickly": "change trend", "rising": "rising trend change",
    "falling": "falling trend change", "high": "highest stage crest", "peak": "highest crest",
    "crest": "highest crest", "flooding": "flood category", "flooded": "flood category",
    "level": "stage", "levels": "stage", "height": "stage", "water": "stage",
    "reliable": "conflict disagree stale missing", "trust": "conflict disagree stale missing",
    "accurate": "conflict disagree stale missing", "wrong": "conflict disagree",
    "issued": "issued forecast", "predicted": "forecast", "prediction": "forecast", "expected": "forecast",
}
# Summary records answer most questions better than individual points/thresholds.
_QUESTION_KIND_WEIGHT = {"feature": 1.6, "flag": 1.6, "forecast_issuance": 1.5, "warning": 1.4,
                         "observation": 1.0, "threshold": 0.8}


def question_hits(records: list[dict], question: str, k: int = 6) -> list[str]:
    """IDs of the records that best match the question's topic words (empty if none match).

    Function words ("how are you") are ignored, reader wording is expanded to record wording,
    individual forecast points are left out (the issuance record summarizes them), and summary
    records (features, notices, issuances, warnings) are preferred.
    """
    terms = [t for t in tokenize(question) if t not in _QUESTION_STOP]
    terms += [w for t in terms for w in _QUESTION_SYNONYMS.get(t, "").split()]
    if not terms:
        return []
    pool = [r for r in records if r["kind"] not in ("gauge", "forecast_point")]
    scored = [(r, s * _QUESTION_KIND_WEIGHT.get(r["kind"], 1.0))
              for r, s in zip(pool, BM25Index(pool).score(" ".join(terms))) if s > 0]
    scored.sort(key=lambda x: -x[1])
    return [r["id"] for r, _ in scored[:k]]


def retrieve_for_briefing(records: list[dict], k: int = 6, extra_query: str | None = None,
                          include_flags: bool = True) -> tuple[list[dict], dict[str, list[str]]]:
    """Run the fixed briefing sub-queries; return the de-duplicated context and per-query hits.

    The gauge record is always included so the model knows the location and as-of time.
    ``include_flags=False`` is the ablation in which data-quality notices are not retrievable.
    """
    pool = records if include_flags else [r for r in records if r["kind"] != "flag"]
    index = BM25Index(pool)
    queries = dict(BRIEFING_QUERIES)
    if extra_query:
        queries["user"] = extra_query
    context, seen, hits = [], set(), {}
    for r in pool:
        if r["kind"] == "gauge":
            context.append(r)
            seen.add(r["id"])
    for name, q in queries.items():
        hits[name] = []
        for r, _ in index.search(q, k=k):
            hits[name].append(r["id"])
            if r["id"] not in seen:
                seen.add(r["id"])
                context.append(r)
    return context, hits
