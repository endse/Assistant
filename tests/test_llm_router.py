"""Tests for the provider-aware Free LLM Router."""

from __future__ import annotations

import json

import httpx
import pytest

from research_agent.config import ProviderConfig
from research_agent.llm.router import LLMRouter, ZeroLLMUnavailableError


def _providers() -> list[ProviderConfig]:
    return [
        ProviderConfig(
            name="gemini",
            enabled=True,
            api_key_env="TEST_GEMINI_KEY",
            base_url="https://gemini.test/v1/chat/completions",
            models=["gemini-3.8-flash"],
            max_input_chars=60000,
            min_delay_sec=0.0,
            supports_long_context=True,
        ),
        ProviderConfig(
            name="groq",
            enabled=True,
            api_key_env="TEST_GROQ_KEY",
            base_url="https://groq.test/v1/chat/completions",
            models=["llama-3.3-70b-versatile"],
            max_input_chars=1000,
            min_delay_sec=0.0,
            supports_long_context=False,
        ),
        ProviderConfig(
            name="openrouter",
            enabled=True,
            api_key_env="TEST_OR_KEY",
            base_url="https://openrouter.test/v1/chat/completions",
            models=["openrouter/free"],
            max_input_chars=48000,
            min_delay_sec=0.0,
            supports_long_context=True,
        ),
    ]


def test_long_context_priority_and_429_failover(monkeypatch):
    monkeypatch.setenv("TEST_GEMINI_KEY", "g-key")
    monkeypatch.setenv("TEST_GROQ_KEY", "q-key")
    monkeypatch.setenv("TEST_OR_KEY", "o-key")

    seen_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.host == "gemini.test":
            return httpx.Response(429, json={"error": "rate_limited"})
        if request.url.host == "openrouter.test":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "Synthesis from OpenRouter"}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 30},
                },
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "Groq reply"}}]})

    router = LLMRouter(_providers(), transport=httpx.MockTransport(handler))
    resp = router.complete_text("System", "User prompt", prefer_long_context=True)

    # gemini tried first -> 429 -> openrouter prioritized over short-context groq!
    assert seen_hosts == ["gemini.test", "openrouter.test"]
    assert resp.provider == "openrouter"
    assert resp.text == "Synthesis from OpenRouter"
    assert router.stats["failovers"] == 1


def test_groq_token_budget_truncation_and_json_repair(monkeypatch):
    monkeypatch.delenv("TEST_GEMINI_KEY", raising=False)
    monkeypatch.delenv("TEST_OR_KEY", raising=False)
    monkeypatch.setenv("TEST_GROQ_KEY", "q-key")

    calls = {"n": 0, "user_len": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        calls["user_len"] = len(body["messages"][1]["content"])
        if calls["n"] == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "not json yet"}}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '```json\n{"ok": true, "items": [1, 2]}\n```'}}]},
        )

    router = LLMRouter(_providers(), transport=httpx.MockTransport(handler))
    long_prompt = "A" * 5000
    parsed, resp = router.complete_json("Sys", long_prompt)

    assert calls["n"] == 2
    assert calls["user_len"] <= 1000
    assert parsed == {"ok": True, "items": [1, 2]}
    assert resp.provider == "groq"


def test_zero_llm_unavailable_when_no_keys(monkeypatch):
    for var in ("TEST_GEMINI_KEY", "TEST_GROQ_KEY", "TEST_OR_KEY"):
        monkeypatch.delenv(var, raising=False)

    router = LLMRouter(_providers())
    assert router.has_available_provider() is False
    with pytest.raises(ZeroLLMUnavailableError):
        router.complete_text("sys", "usr")


def test_retry_after_cooldown_probe_and_custom_provider(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path

    from research_agent.config import load_config

    repo_root = Path(__file__).resolve().parents[1]
    shutil.copytree(repo_root / "config", tmp_path / "config")
    monkeypatch.setenv("CUSTOM_LLM_BASE_URL", "https://custom.test/v1/chat/completions")
    monkeypatch.setenv("CUSTOM_LLM_API_KEY", "custom-secret")
    monkeypatch.setenv("CUSTOM_LLM_MODEL", "custom-70b")
    monkeypatch.setenv("CUSTOM_LLM_MAX_CHARS", "36000")

    cfg = load_config(tmp_path)
    custom = [p for p in cfg.providers if p.name == "custom"]
    assert len(custom) == 1
    assert custom[0].resolve_models() == ["custom-70b"]
    assert custom[0].supports_long_context is True

    monkeypatch.setenv("TEST_GEMINI_KEY", "g-key")
    monkeypatch.setenv("TEST_GROQ_KEY", "q-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "gemini.test":
            return httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "slow down"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    now_val = 100.0
    router = LLMRouter(
        _providers()[:2],
        transport=httpx.MockTransport(handler),
        clock_fn=lambda: now_val,
    )
    resp = router.complete_text("sys", "hi")
    assert resp.provider == "groq"
    assert router._cooldown_until["gemini"] == 112.0
    assert router.effective_max_input_chars(prefer_long_context=True) == 1000

    probes = router.probe_providers()
    assert probes["gemini"] == "FAIL (HTTP 429)"
    assert probes["groq"] == "OK (llama-3.3-70b-versatile)"
