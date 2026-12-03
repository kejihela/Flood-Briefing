from floodbrief.generation.llm import Backend, ExtractiveBackend, LLMResult
from floodbrief.generation.rag import generate_rag
from floodbrief.retrieval.index import BM25Index, retrieve_for_briefing
from floodbrief.retrieval.records import build_records


def test_record_ids_unique(snap):
    ids = [r["id"] for r in build_records(snap)]
    assert len(ids) == len(set(ids))


def test_bm25_finds_thresholds(snap):
    hits = BM25Index(build_records(snap)).search("flood stage threshold", k=3)
    assert any(r["kind"] == "threshold" for r, _ in hits)


def test_briefing_retrieval_covers_key_records(snap):
    ctx, _ = retrieve_for_briefing(build_records(snap))
    ids = {r["id"] for r in ctx}
    assert {"GAUGE:TEST1", "FEAT:TEST1:category", snap["features"]["forecast_issuance_id"]} <= ids


def test_flag_ablation_removes_flags():
    from conftest import make_snap
    s = make_snap(fc_age_h=30)
    ctx, _ = retrieve_for_briefing(build_records(s), include_flags=False)
    assert not any(r["kind"] == "flag" for r in ctx)


class FakeLLM(Backend):
    name = "fake"

    def generate(self, system, user, schema, context=None):
        return LLMResult({"headline": "h", "sentences": [
            {"text": "x", "citations": ["GAUGE:TEST1", "OBS:MADE:UP"]}], "limitations": []}, "fake")


def test_invalid_citations_are_reported(snap):
    b = generate_rag(snap, FakeLLM())
    assert b["sentences"][0]["invalid_citations"] == ["OBS:MADE:UP"]


def test_extractive_backend_runs_offline(snap):
    b = generate_rag(snap, ExtractiveBackend())
    assert b["error"] is None and b["sentences"]


def test_off_topic_question_is_not_answered(snap):
    b = generate_rag(snap, ExtractiveBackend(), question="how are you")
    assert b["not_answerable"] and not b["sentences"]


def test_question_answer_uses_matching_records(snap):
    b = generate_rag(snap, ExtractiveBackend(), question="Is the river rising?")
    assert not b.get("not_answerable") and b["sentences"]
    assert any(":trend" in c or "change" in c for s in b["sentences"] for c in s["citations"])
