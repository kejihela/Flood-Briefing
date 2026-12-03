"""Smoke test: the Streamlit app renders every tab without exceptions (offline, no API key)."""
from pathlib import Path

import pytest

from floodbrief import config

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")
pytestmark = pytest.mark.skipif(not (config.SCENARIO_DIR / "index.csv").exists(),
                                reason="scenarios not built (run scripts 01-03)")


def _app(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("floodbrief.generation.llm.ollama_models", lambda *a, **k: [])  # stay offline
    monkeypatch.setattr("os.path.isdir", lambda p: False if "anthropic" in str(p) else True)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    return at


def test_app_renders(monkeypatch):
    at = _app(monkeypatch)
    assert not at.exception, [e.value for e in at.exception]
    assert at.title and len(at.metric) >= 4


def test_app_synthetic_template_and_question(monkeypatch):
    at = _app(monkeypatch)
    sc = next(s for s in at.selectbox if s.label == "Scenario")
    sc.set_value(sc.options[2]).run()  # a synthetic variant of the rising phase
    assert not at.exception, [e.value for e in at.exception]
    assert any("Synthetic scenario" in w.value for w in at.warning)
    at.radio[0].set_value("Template (baseline)").run()
    assert not at.exception, [e.value for e in at.exception]
    next(t for t in at.text_input if t.label == "Your question").set_value("When was this forecast issued?").run()
    assert not at.exception, [e.value for e in at.exception]
