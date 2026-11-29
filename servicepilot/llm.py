"""Pluggable language-model layer.

* ``RuleEngine``: deterministic, offline, zero keys (default). Same input -> same output.
* ``OpenAICompatLLM``: any OpenAI-compatible chat endpoint. Presets for the Groq and
  Google Gemini free tiers. Keys come only from environment variables.

Every LLM call is *advisory*: callers validate the JSON against an allow-list and fall
back to the rule engine on timeout, HTTP error, invalid JSON or schema violations. The
trace records which engine produced each decision.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx

PRESETS = {
    # Groq free tier (Nov 2026 production models: openai/gpt-oss-20b, openai/gpt-oss-120b)
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-20b", "key_env": "GROQ_API_KEY"},
    # Google AI Studio free tier via its OpenAI-compatible endpoint
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-flash-latest", "key_env": "GEMINI_API_KEY"},
}


class LLMError(Exception):
    pass


@dataclass
class LLMStats:
    calls: int = 0
    ok: int = 0
    fallbacks: int = 0
    total_ms: float = 0.0
    last_error: str | None = None
    tokens: int = 0

    def as_dict(self) -> dict:
        return {"calls": self.calls, "ok": self.ok, "fallbacks": self.fallbacks,
                "avg_ms": round(self.total_ms / self.calls, 1) if self.calls else 0.0,
                "tokens": self.tokens, "last_error": self.last_error}


@dataclass
class RuleEngine:
    """The offline 'LLM'. It never generates JSON decisions itself: callers use rules directly."""
    name: str = "rules"
    model: str = "deterministic-rules-v1"
    stats: LLMStats = field(default_factory=LLMStats)

    @property
    def live(self) -> bool:
        return False

    def complete_json(self, system: str, user: str, max_tokens: int = 400) -> dict:  # pragma: no cover - never called
        raise LLMError("rule engine has no generative model")


@dataclass
class OpenAICompatLLM:
    name: str
    base_url: str
    model: str
    api_key: str
    timeout: float = 12.0
    retries: int = 1
    transport: httpx.BaseTransport | None = None
    stats: LLMStats = field(default_factory=LLMStats)

    @property
    def live(self) -> bool:
        return True

    def complete_json(self, system: str, user: str, max_tokens: int = 400) -> dict:
        """Call the chat endpoint and return a parsed JSON object, or raise LLMError."""
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system + "\nReply with one JSON object only."},
                         {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        err: str = ""
        for attempt in range(self.retries + 1):
            t0 = time.perf_counter()
            self.stats.calls += 1
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport) as c:
                    r = c.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
                self.stats.total_ms += (time.perf_counter() - t0) * 1000
                if r.status_code == 429 or r.status_code >= 500:
                    err = f"HTTP {r.status_code}"
                    time.sleep(0.4 * (attempt + 1))
                    continue
                if r.status_code != 200:
                    err = f"HTTP {r.status_code}: {r.text[:120]}"
                    break
                body = r.json()
                self.stats.tokens += int(body.get("usage", {}).get("total_tokens", 0) or 0)
                content = body["choices"][0]["message"]["content"] or ""
                obj = parse_json_object(content)
                self.stats.ok += 1
                return obj
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                self.stats.total_ms += (time.perf_counter() - t0) * 1000
                err = f"{type(e).__name__}: {str(e)[:120]}"
        self.stats.last_error = err
        raise LLMError(err or "unknown LLM error")


def record_fallback(engine, err: Exception | str) -> str:
    """Count a fallback to rules (transport error OR rejected output) and return a trace note."""
    engine.stats.fallbacks += 1
    engine.stats.last_error = str(err)[:200]
    return f"LLM fallback: {err}"


def parse_json_object(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            raise ValueError("no JSON object in model output")
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise ValueError("model output is not a JSON object")
    return obj


def from_env(transport: httpx.BaseTransport | None = None):
    """Build the engine from env vars.

    SERVICEPILOT_LLM = rules | groq | gemini | openai_compat   (default: rules)
    GROQ_API_KEY / GEMINI_API_KEY / SERVICEPILOT_LLM_API_KEY
    SERVICEPILOT_LLM_MODEL, SERVICEPILOT_LLM_BASE_URL (optional overrides)
    If the chosen provider has no key, we stay in rules mode (never crash).
    """
    provider = os.getenv("SERVICEPILOT_LLM", "rules").strip().lower()
    if provider in ("", "rules", "offline", "none"):
        return RuleEngine()
    preset = PRESETS.get(provider, {"base_url": "", "model": "", "key_env": "SERVICEPILOT_LLM_API_KEY"})
    key = os.getenv(preset["key_env"]) or os.getenv("SERVICEPILOT_LLM_API_KEY")
    base = os.getenv("SERVICEPILOT_LLM_BASE_URL", preset["base_url"])
    model = os.getenv("SERVICEPILOT_LLM_MODEL", preset["model"])
    if not key or not base or not model:
        eng = RuleEngine()
        eng.stats.last_error = f"{provider} selected but no API key/base URL/model set; using offline rules"
        return eng
    return OpenAICompatLLM(name=provider, base_url=base.rstrip("/"), model=model, api_key=key, transport=transport)
