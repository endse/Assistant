"""Provider-aware Free LLM Router with token-budgeting, pacing, and 429 cooldown failover."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from research_agent.config import ProviderConfig


class ZeroLLMUnavailableError(RuntimeError):
    """Raised when no configured free LLM provider can serve a request."""


@dataclass
class LLMResponse:
    """Normalized LLM completion response with provider telemetry."""

    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return text


def _extract_json_payload(raw: str) -> Any:
    cleaned = _strip_json_fences(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Try locating first {...} or [...] block
    obj_start = cleaned.find("{")
    arr_start = cleaned.find("[")
    candidates = [idx for idx in (obj_start, arr_start) if idx != -1]
    if not candidates:
        raise ValueError("No JSON object or array found in LLM output")
    start = min(candidates)
    opener = cleaned[start]
    closer = "}" if opener == "{" else "]"
    end = cleaned.rfind(closer)
    if end <= start:
        raise ValueError("Unclosed JSON block in LLM output")
    return json.loads(cleaned[start : end + 1])


def _truncate_prompt(prompt: str, max_chars: int) -> str:
    if len(prompt) <= max_chars:
        return prompt
    notice = "\n\n[...truncated to fit provider token budget...]\n\n"
    keep = max(200, max_chars - len(notice))
    head = int(keep * 0.7)
    tail = keep - head
    return prompt[:head] + notice + prompt[-tail:]


class LLMRouter:
    """Routes OpenAI-compatible chat completions across free cloud providers."""

    def __init__(
        self,
        providers: list[ProviderConfig],
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        disabled: bool = False,
    ) -> None:
        self.providers = [p for p in providers if p.enabled]
        self.disabled = disabled
        self.sleep_fn = sleep_fn
        self.clock_fn = clock_fn
        self._client = httpx.Client(timeout=timeout, transport=transport)
        self._last_call: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}
        self.stats: dict[str, Any] = {
            "calls": 0,
            "successes": 0,
            "failovers": 0,
            "by_provider": {},
            "errors": [],
        }

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> LLMRouter:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def configured_providers(self) -> list[ProviderConfig]:
        if self.disabled:
            return []
        return [p for p in self.providers if p.resolve_api_key()]

    def has_available_provider(self) -> bool:
        return bool(self.configured_providers())

    def effective_max_input_chars(self, prefer_long_context: bool = False) -> int:
        """Return max_input_chars of the highest-priority currently healthy provider."""
        ordered = self._ordered_providers(prefer_long_context=prefer_long_context)
        if not ordered:
            return 16000
        return ordered[0].max_input_chars

    def probe_providers(self) -> dict[str, str]:
        """Perform a minimal live auth/connectivity check for configured providers."""
        results: dict[str, str] = {}
        for provider in self.providers:
            if not provider.enabled:
                results[provider.name] = "DISABLED"
                continue
            api_key = provider.resolve_api_key()
            if not api_key:
                results[provider.name] = f"NO_KEY ({provider.api_key_env})"
                continue
            models = provider.resolve_models()
            model = models[0] if models else ""
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                **provider.extra_headers,
            }
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": "Reply with OK"}],
                "max_tokens": 8,
                "temperature": 0.0,
            }
            try:
                resp = self._client.post(provider.base_url, headers=headers, json=payload)
                if resp.status_code == 200:
                    results[provider.name] = f"OK ({model})"
                else:
                    results[provider.name] = f"FAIL (HTTP {resp.status_code})"
            except httpx.HTTPError as exc:
                results[provider.name] = f"ERROR ({exc})"
        return results

    def _ordered_providers(self, prefer_long_context: bool) -> list[ProviderConfig]:
        now = self.clock_fn()
        configured = self.configured_providers()
        healthy = [p for p in configured if self._cooldown_until.get(p.name, 0.0) <= now]
        if not healthy:
            # If every provider is in cooldown, try the one whose cooldown expires earliest
            healthy = sorted(configured, key=lambda p: self._cooldown_until.get(p.name, 0.0))

        if prefer_long_context:
            long_ctx = [p for p in healthy if p.supports_long_context]
            short_ctx = [p for p in healthy if not p.supports_long_context]
            return long_ctx + short_ctx
        return healthy

    def _pace_provider(self, provider: ProviderConfig) -> None:
        if provider.min_delay_sec <= 0:
            return
        last_ts = self._last_call.get(provider.name)
        now = self.clock_fn()
        if last_ts is not None:
            elapsed = now - last_ts
            if elapsed < provider.min_delay_sec:
                self.sleep_fn(provider.min_delay_sec - elapsed)
        self._last_call[provider.name] = self.clock_fn()

    def _record_provider_stat(self, provider_name: str, key: str, delta: int = 1) -> None:
        bucket = self.stats["by_provider"].setdefault(
            provider_name,
            {"calls": 0, "successes": 0, "failures": 0, "tokens": 0},
        )
        bucket[key] = bucket.get(key, 0) + delta

    def complete_text(
        self,
        system_prompt: str,
        user_prompt: str,
        prefer_long_context: bool = False,
        max_tokens: int | None = None,
        temperature: float = 0.2,
    ) -> LLMResponse:
        if self.disabled:
            raise ZeroLLMUnavailableError("LLM usage disabled (--no-llm).")

        ordered = self._ordered_providers(prefer_long_context=prefer_long_context)
        if not ordered:
            raise ZeroLLMUnavailableError(
                "No free LLM API keys configured (set GEMINI_API_KEY, GROQ_API_KEY, or OPENROUTER_API_KEY)."
            )

        errors: list[str] = []
        attempt_index = 0

        for provider in ordered:
            api_key = provider.resolve_api_key()
            if not api_key:
                continue

            models = provider.resolve_models()
            if not models:
                continue

            budget = max(500, provider.max_input_chars - len(system_prompt))
            trimmed_user = _truncate_prompt(user_prompt, budget)

            for model in models:
                if attempt_index > 0:
                    self.stats["failovers"] += 1
                attempt_index += 1

                self._pace_provider(provider)
                self.stats["calls"] += 1
                self._record_provider_stat(provider.name, "calls", 1)

                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    **provider.extra_headers,
                }
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": trimmed_user},
                    ],
                    "temperature": temperature,
                    "max_tokens": min(
                        max_tokens or provider.max_output_tokens,
                        provider.max_output_tokens,
                    ),
                }

                try:
                    resp = self._client.post(provider.base_url, headers=headers, json=payload)
                except httpx.HTTPError as exc:
                    msg = f"{provider.name}/{model}: network error: {exc}"
                    errors.append(msg)
                    self._record_provider_stat(provider.name, "failures", 1)
                    break  # network failure -> move to next provider

                if resp.status_code == 200:
                    try:
                        data = resp.json()
                        content = data["choices"][0]["message"]["content"]
                        if isinstance(content, list):
                            content = "".join(
                                str(part.get("text", ""))
                                for part in content
                                if isinstance(part, dict)
                            )
                        usage = data.get("usage", {}) or {}
                        prompt_toks = int(usage.get("prompt_tokens", 0) or 0)
                        comp_toks = int(usage.get("completion_tokens", 0) or 0)
                        self.stats["successes"] += 1
                        self._record_provider_stat(provider.name, "successes", 1)
                        self._record_provider_stat(
                            provider.name, "tokens", prompt_toks + comp_toks
                        )
                        return LLMResponse(
                            text=str(content).strip(),
                            provider=provider.name,
                            model=model,
                            prompt_tokens=prompt_toks,
                            completion_tokens=comp_toks,
                        )
                    except (KeyError, IndexError, TypeError, ValueError) as exc:
                        msg = f"{provider.name}/{model}: malformed response: {exc}"
                        errors.append(msg)
                        self._record_provider_stat(provider.name, "failures", 1)
                        continue

                self._record_provider_stat(provider.name, "failures", 1)
                snippet = resp.text[:180].replace("\n", " ")
                errors.append(f"{provider.name}/{model}: HTTP {resp.status_code} ({snippet})")

                if resp.status_code in (401, 403, 429):
                    cooldown = float(provider.cooldown_sec)
                    if resp.status_code == 429:
                        retry_after = resp.headers.get("Retry-After", "").strip()
                        if retry_after:
                            try:
                                parsed_retry = float(retry_after)
                                cooldown = max(5.0, min(300.0, parsed_retry))
                            except ValueError:
                                pass
                    self._cooldown_until[provider.name] = self.clock_fn() + cooldown
                    break  # provider-wide issue -> fail over to next provider
                if resp.status_code in (400, 404):
                    continue  # try next model on same provider
                break  # 5xx or other status -> next provider

        self.stats["errors"].extend(errors[-5:])
        raise ZeroLLMUnavailableError("All configured LLM providers failed: " + "; ".join(errors))

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        prefer_long_context: bool = False,
        max_tokens: int | None = None,
    ) -> tuple[Any, LLMResponse]:
        """Request strict JSON output with one automatic repair retry."""
        json_system = (
            system_prompt.rstrip()
            + "\n\nCRITICAL: Respond with valid JSON only. Do not include commentary outside JSON."
        )
        last_err: Exception | None = None
        prompt = user_prompt
        for attempt in range(2):
            resp = self.complete_text(
                system_prompt=json_system,
                user_prompt=prompt,
                prefer_long_context=prefer_long_context,
                max_tokens=max_tokens,
                temperature=0.1,
            )
            try:
                parsed = _extract_json_payload(resp.text)
                return parsed, resp
            except ValueError as exc:
                last_err = exc
                if attempt == 0:
                    prompt = (
                        f"{user_prompt}\n\nYour previous output was not valid JSON ({exc}). "
                        "Return ONLY valid JSON."
                    )
        raise ValueError(f"Failed to parse JSON from LLM after retry: {last_err}")
