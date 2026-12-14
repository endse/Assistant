"""Polite, rate-limited HTTP client with per-host pacing and jittered exponential backoff."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

DEFAULT_HOST_DELAYS: dict[str, float] = {
    "export.arxiv.org": 3.1,
    "arxiv.org": 3.5,
    "api.semanticscholar.org": 1.1,
    "api.openalex.org": 0.2,
    "huggingface.co": 0.3,
    "hn.algolia.com": 0.25,
    "www.reddit.com": 1.5,
}

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class PoliteHttpClient:
    """Wrapper around httpx.Client enforcing per-host intervals and safe retries."""

    def __init__(
        self,
        timeout: float = 30.0,
        max_retries: int = 3,
        host_delays: dict[str, float] | None = None,
        default_delay: float = 0.25,
        user_agent: str = "HermesResearchAgent/0.1 (GitHub-Actions-Automation; polite-crawler)",
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        enforce_rate_limits: bool = True,
    ) -> None:
        self.max_retries = max_retries
        self.host_delays = {**DEFAULT_HOST_DELAYS, **(host_delays or {})}
        self.default_delay = default_delay
        self.sleep_fn = sleep_fn
        self.clock_fn = clock_fn
        self.enforce_rate_limits = enforce_rate_limits
        self._last_request_by_host: dict[str, float] = {}
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": user_agent},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteHttpClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _pace(self, url: str) -> None:
        if not self.enforce_rate_limits:
            return
        host = urlparse(url).netloc.lower()
        delay = self.host_delays.get(host, self.default_delay)
        if delay <= 0:
            return
        last_ts = self._last_request_by_host.get(host)
        now = self.clock_fn()
        if last_ts is not None:
            elapsed = now - last_ts
            if elapsed < delay:
                self.sleep_fn(delay - elapsed)
        self._last_request_by_host[host] = self.clock_fn()

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._pace(url)
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise
                backoff = min(20.0, (1.5**attempt) + random.uniform(0.1, 0.5))
                self.sleep_fn(backoff)
                continue

            if response.status_code not in RETRYABLE_STATUS_CODES or attempt >= self.max_retries:
                return response

            retry_after = response.headers.get("Retry-After")
            wait_sec = 0.0
            if retry_after:
                try:
                    wait_sec = float(retry_after)
                except ValueError:
                    wait_sec = 0.0
            if wait_sec <= 0:
                wait_sec = min(25.0, (2.0**attempt) + random.uniform(0.2, 0.8))
            self.sleep_fn(wait_sec)

        if last_exc:
            raise last_exc
        raise RuntimeError(f"Unexpected retry exit for {url}")

    def get_capped(
        self, url: str, max_bytes: int, **kwargs: Any
    ) -> tuple[int, bytes | None, httpx.Headers]:
        """Stream a GET, returning None content if the body exceeds max_bytes (never buffers more than the cap)."""
        for attempt in range(self.max_retries + 1):
            self._pace(url)
            try:
                with self._client.stream("GET", url, **kwargs) as resp:
                    if resp.status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                        wait = min(25.0, (2.0**attempt) + random.uniform(0.2, 0.8))
                        resp.read()
                        self.sleep_fn(wait)
                        continue
                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_bytes():
                        total += len(chunk)
                        if total > max_bytes:
                            return resp.status_code, None, resp.headers
                        chunks.append(chunk)
                    return resp.status_code, b"".join(chunks), resp.headers
            except httpx.HTTPError:
                if attempt >= self.max_retries:
                    return 0, None, httpx.Headers()
                self.sleep_fn(min(20.0, (1.5**attempt) + random.uniform(0.1, 0.5)))
        return 0, None, httpx.Headers()

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)
