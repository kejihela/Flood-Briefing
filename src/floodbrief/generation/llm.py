"""LLM backends for the RAG generator.

* AnthropicBackend  Claude via the official Anthropic SDK (default: claude-opus-5-5),
                    JSON-schema structured output, server-side refusal fallback enabled.
* OllamaBackend     an open-weight model served locally by Ollama (cost-free alternative).
* ExtractiveBackend no LLM: copies retrieved record texts verbatim. Only for offline demos
                    of the interface and retrieval; it is NOT the system under test.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

import requests

from floodbrief import config


@dataclass
class LLMResult:
    data: dict | None
    model: str | None
    usage: dict = field(default_factory=dict)
    latency_s: float = 0.0
    error: str | None = None
    raw_text: str | None = None


class Backend:
    name = "base"

    def generate(self, system: str, user: str, schema: dict, context: list[dict] | None = None,
                 focus: list[str] | None = None) -> LLMResult:
        """``focus``: record IDs that matched the reader's question (used only by the extractive stub)."""
        raise NotImplementedError


# --------------------------------------------------------------------------
class AnthropicBackend(Backend):
    name = "anthropic"

    def __init__(self, model: str = config.DEFAULT_MODEL, effort: str = "medium",
                 use_fallbacks: bool = True, max_tokens: int = 16000):
        import anthropic  # imported lazily so the app runs without the package

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()  # credentials from ANTHROPIC_API_KEY or `ant auth login`
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.use_fallbacks = use_fallbacks

    def _call(self, system: str, user: str, schema: dict, fallbacks: bool):
        kwargs = dict(
            model=self.model, max_tokens=self.max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if fallbacks:
            # On a safety-classifier decline, the API re-runs the request on a fallback model.
            return self.client.beta.messages.create(
                **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return self.client.messages.create(**kwargs)

    def generate(self, system, user, schema, context=None, focus=None) -> LLMResult:
        a = self._anthropic
        t0 = time.time()
        try:
            try:
                resp = self._call(system, user, schema, self.use_fallbacks)
            except a.BadRequestError as e:
                if not self.use_fallbacks or "fallback" not in str(e).lower():
                    raise
                resp = self._call(system, user, schema, False)  # platform without fallbacks
        except a.AuthenticationError:
            return LLMResult(None, self.model, error="Anthropic authentication failed: set ANTHROPIC_API_KEY.")
        except a.RateLimitError as e:
            return LLMResult(None, self.model, error=f"Rate limited: {e.message}")
        except a.APIStatusError as e:
            return LLMResult(None, self.model, error=f"API error {e.status_code}: {e.message}")
        except a.APIConnectionError:
            return LLMResult(None, self.model, error="Network error contacting the Anthropic API.")
        latency = time.time() - t0
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
                 "request_id": getattr(resp, "_request_id", None)}
        if resp.stop_reason == "refusal":
            cat = getattr(getattr(resp, "stop_details", None), "category", None)
            return LLMResult(None, resp.model, usage, latency, f"Model declined the request (category: {cat}).")
        if resp.stop_reason == "max_tokens":
            return LLMResult(None, resp.model, usage, latency, "Output truncated at max_tokens.")
        text = "".join(b.text for b in resp.content if b.type == "text")
        try:
            return LLMResult(json.loads(text), resp.model, usage, latency, raw_text=text)
        except json.JSONDecodeError as e:
            return LLMResult(None, resp.model, usage, latency, f"Invalid JSON: {e}", raw_text=text)


# --------------------------------------------------------------------------
class OllamaBackend(Backend):
    name = "ollama"

    def __init__(self, model: str = config.DEFAULT_OLLAMA_MODEL, url: str = config.OLLAMA_URL,
                 max_tokens: int = 2000, num_ctx: int = 8192, timeout_s: int = 300):
        self.model, self.url = model, url.rstrip("/")
        # Small models under JSON-constrained decoding can loop without end (we saw 70k tokens);
        # cap the output and the wait so a runaway answer becomes a reported error.
        self.max_tokens, self.num_ctx, self.timeout_s = max_tokens, num_ctx, timeout_s

    @staticmethod
    def _bounded(schema: dict) -> dict:
        """Copy of the schema with array lengths capped (the briefing asks for 5-8 sentences).

        Ollama compiles the schema into a decoding grammar, so maxItems stops a small model from
        repeating sentences forever. The Claude backend keeps the unmodified schema.
        """
        out = json.loads(json.dumps(schema))
        for key, cap in (("sentences", 10), ("limitations", 6)):
            if key in out.get("properties", {}):
                out["properties"][key]["maxItems"] = cap
        return out

    def generate(self, system, user, schema, context=None, focus=None) -> LLMResult:
        t0 = time.time()
        schema = self._bounded(schema)
        try:
            r = requests.post(f"{self.url}/api/chat", timeout=self.timeout_s, json={
                "model": self.model, "stream": False, "format": schema,
                "options": {"temperature": 0, "num_predict": self.max_tokens, "num_ctx": self.num_ctx},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            })
            r.raise_for_status()
            body = r.json()
        except requests.RequestException as e:
            return LLMResult(None, self.model, error=f"Ollama request failed ({self.url}): {e}")
        text = body.get("message", {}).get("content", "")
        usage = {"input_tokens": body.get("prompt_eval_count"), "output_tokens": body.get("eval_count")}
        if body.get("done_reason") == "length":
            return LLMResult(None, self.model, usage, time.time() - t0,
                             f"Output truncated at {self.max_tokens} tokens (the model did not finish).",
                             raw_text=text)
        try:
            return LLMResult(json.loads(text), self.model, usage, time.time() - t0, raw_text=text)
        except json.JSONDecodeError as e:
            return LLMResult(None, self.model, usage, time.time() - t0, f"Invalid JSON: {e}", raw_text=text)


# --------------------------------------------------------------------------
class ExtractiveBackend(Backend):
    """Retrieval-only baseline: each sentence is a retrieved record, verbatim."""
    name = "extractive"
    ORDER = ["feature", "forecast_issuance", "warning", "observation"]

    def generate(self, system, user, schema, context=None, focus=None) -> LLMResult:
        context = context or []
        if focus:  # question mode: the records that best match the question, verbatim
            rmap = {r["id"]: r for r in context}
            picks = [rmap[i] for i in focus[:3] if i in rmap]
            return LLMResult({"headline": "Records that match your question",
                              "sentences": [{"text": r["text"], "citations": [r["id"]]} for r in picks],
                              "limitations": [{"text": r["text"], "citations": [r["id"]]}
                                              for r in context if r["kind"] == "flag"]},
                             "extractive", {}, 0.0)
        picks, seen = [], set()
        for kind in self.ORDER:
            for r in context:
                if r["kind"] == kind and r["id"] not in seen and len(picks) < 7:
                    if kind == "observation" and any(p["kind"] == "observation" for p in picks):
                        continue
                    if kind == "forecast_issuance" and r["text"].startswith("Previous"):
                        continue
                    picks.append(r)
                    seen.add(r["id"])
        gauge = next((r for r in context if r["kind"] == "gauge"), None)
        cat = next((r for r in context if r["id"].endswith(":category")), None)
        data = {
            "headline": (cat["text"].split(",")[0] if cat else (gauge["text"] if gauge else "River briefing")),
            "sentences": ([{"text": gauge["text"], "citations": [gauge["id"]]}] if gauge else [])
                         + [{"text": r["text"], "citations": [r["id"]]} for r in picks],
            "limitations": [{"text": r["text"], "citations": [r["id"]]} for r in context if r["kind"] == "flag"],
        }
        return LLMResult(data, "extractive", {}, 0.0)


def make_backend(name: str, model: str | None = None, **kw) -> Backend:
    if name == "anthropic":
        return AnthropicBackend(model or config.DEFAULT_MODEL, **kw)
    if name == "ollama":
        return OllamaBackend(model or config.DEFAULT_OLLAMA_MODEL)
    if name == "extractive":
        return ExtractiveBackend()
    raise ValueError(f"unknown backend {name}")


def anthropic_available() -> bool:
    """True if Anthropic credentials appear to be configured (env var or `ant auth login` profile)."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def ollama_models(url: str = config.OLLAMA_URL) -> list[str]:
    """Models installed in a running Ollama server ([] if the server is not reachable)."""
    try:
        r = requests.get(f"{url.rstrip('/')}/api/tags", timeout=2)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except requests.RequestException:
        return []
