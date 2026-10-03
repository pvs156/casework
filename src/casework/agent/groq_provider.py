"""Groq provider (OpenAI-compatible chat completions) with strict JSON-schema output, pacing and bounded retries.

Free-tier reality (check the account's Limits page; env overrides below): ~30 requests/min, ~8,000 tokens/min,
~1,000 requests/day and ~200,000 tokens/day per model. So this provider:
  * paces itself with a sliding one-minute window for requests and tokens (estimated before sending, corrected after),
  * honours `retry-after` on HTTP 429 and backs off on 5xx / network errors (bounded),
  * raises ProviderUnavailable when retries are exhausted (the case is scored as a provider failure),
  * raises ProviderQuotaExhausted when the daily budget is spent, so an evaluation can stop cleanly and be resumed.
Strict structured output cannot be combined with tool use on Groq; Casework's tool calls are code-directed, so it fits.
The API key is read from GROQ_API_KEY only; it is never logged, stored or written to reports.
"""
from __future__ import annotations

import os
import time
from collections import deque
from typing import Any, Callable

import httpx

from .llm import JsonLLMProvider, ProviderQuotaExhausted, ProviderUnavailable
from .provider import ProviderError

DEFAULT_MODEL = "openai/gpt-oss-120b"
BASE_URL = "https://api.groq.com/openai/v1"


class Pacer:
    """Sliding-window limiter for requests/min and tokens/min plus a daily token budget."""

    def __init__(self, rpm: int, tpm: int, tpd: int, rpd: int, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.rpm, self.tpm, self.tpd, self.rpd = rpm, tpm, tpd, rpd
        self.clock, self.sleep = clock, sleep
        self.window: deque[tuple[float, int]] = deque()  # (time, tokens)
        self.day_tokens = 0
        self.day_requests = 0
        self.waited = 0.0

    def _trim(self, now: float) -> None:
        while self.window and now - self.window[0][0] >= 60:
            self.window.popleft()

    def acquire(self, est_tokens: int) -> int:
        """Block until a request of `est_tokens` fits; returns a ticket (the estimate) to settle with `settle`."""
        if self.day_tokens + est_tokens > self.tpd or self.day_requests + 1 > self.rpd:
            raise ProviderQuotaExhausted(f"daily budget reached ({self.day_tokens}/{self.tpd} tokens, "
                                         f"{self.day_requests}/{self.rpd} requests)")
        if est_tokens > self.tpm:
            raise ProviderUnavailable(f"one request (~{est_tokens} tokens) exceeds the per-minute token limit ({self.tpm})")
        while True:
            now = self.clock()
            self._trim(now)
            used = sum(t for _, t in self.window)
            if len(self.window) < self.rpm and used + est_tokens <= self.tpm:
                self.window.append((now, est_tokens))
                self.day_requests += 1
                self.day_tokens += est_tokens
                return est_tokens
            wake = self.window[0][0] + 60 - now if self.window else 1.0
            delay = max(0.05, wake)
            self.waited += delay
            self.sleep(delay)

    def settle(self, est: int, actual: int) -> None:
        """Replace the estimate with the real token count once the response is known."""
        for i in range(len(self.window) - 1, -1, -1):
            ts, tok = self.window[i]
            if tok == est:
                self.window[i] = (ts, actual)
                break
        self.day_tokens += actual - est


def _int_env(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


class GroqProvider(JsonLLMProvider):
    name = "groq"

    def __init__(self, api_key: str | None = None, model: str | None = None, client: httpx.Client | None = None,
                 pacer: Pacer | None = None, max_retries: int = 4, sleep: Callable[[float], None] = time.sleep,
                 reasoning_effort: str | None = "low", strict: bool = True) -> None:
        self.model = model or os.environ.get("CASEWORK_GROQ_MODEL", DEFAULT_MODEL)
        self._key = api_key or os.environ.get("GROQ_API_KEY")
        self.client = client or httpx.Client(base_url=BASE_URL, timeout=httpx.Timeout(90.0, connect=10.0))
        self.pacer = pacer or Pacer(rpm=_int_env("GROQ_RPM", 28), tpm=_int_env("GROQ_TPM", 7500),
                                    tpd=_int_env("GROQ_TPD", 190_000), rpd=_int_env("GROQ_RPD", 950), sleep=sleep)
        self.max_retries, self.sleep = max_retries, sleep
        self.reasoning_effort, self.strict = reasoning_effort, strict
        self.exhausted = False
        self.max_tokens = 4000  # gpt-oss reasoning tokens count against this; too small truncates the JSON
        self.stats: dict = {"requests": 0, "retries": 0, "rate_limited": 0, "strict_fallbacks": 0, "strict_refusals": []}

    # -------------------------------------------------------------- request
    def _body(self, system: str, user: str, schema_name: str, schema: dict, strict: bool, effort: bool) -> dict:
        body: dict[str, Any] = {
            "model": self.model, "temperature": 0, "seed": 7, "max_completion_tokens": self.max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "strict": strict, "schema": schema}},
        }
        if effort and self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        return body

    def _complete(self, system: str, user: str, schema_name: str, schema: dict) -> tuple[str, int, int]:
        if not self._key:
            raise ProviderUnavailable("GROQ_API_KEY is not set")
        est = int((len(system) + len(user) + len(str(schema))) / 3.2) + 1200  # prompt estimate + room for output/reasoning
        strict, effort = self.strict, True
        attempt = 0
        model_s = 0.0
        self._tl.model_ms = 0.0
        while True:
            try:
                ticket = self.pacer.acquire(est)
            except ProviderQuotaExhausted:
                self.exhausted = True
                raise
            self.stats["requests"] += 1
            t_req = time.perf_counter()
            try:
                res = self.client.post("/chat/completions", json=self._body(system, user, schema_name, schema, strict, effort),
                                       headers={"Authorization": f"Bearer {self._key}"})
                model_s += time.perf_counter() - t_req
                self._tl.model_ms = model_s * 1000
            except httpx.HTTPError as e:
                self.pacer.settle(ticket, 0)
                attempt += 1
                if attempt > self.max_retries:
                    raise ProviderUnavailable(f"network error after {self.max_retries} retries ({type(e).__name__})") from e
                self.stats["retries"] += 1
                self.sleep(min(2 ** attempt, 20))
                continue
            if res.status_code == 200:
                data = res.json()
                usage = data.get("usage", {})
                tin, tout = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
                self.pacer.settle(ticket, tin + tout)
                try:
                    choice = data["choices"][0]
                    text = choice["message"]["content"] or ""
                except (KeyError, IndexError):
                    raise ProviderError("groq: response had no message content") from None
                if choice.get("finish_reason") == "length":
                    if self.max_tokens < 8000:  # truncated: reasoning used the budget. Retry once with more room.
                        self.stats["truncations"] = self.stats.get("truncations", 0) + 1
                        self.max_tokens = min(8000, self.max_tokens * 2)
                        continue
                    raise ProviderError(f"groq: output truncated at {self.max_tokens} completion tokens")
                return text, tin, tout
            self.pacer.settle(ticket, 0)
            if res.status_code == 429:
                self.stats["rate_limited"] += 1
                if "per day" in res.text.lower() or "tokens per day" in res.text.lower():
                    self.exhausted = True
                    raise ProviderQuotaExhausted("Groq reports the daily limit is reached")
                attempt += 1
                if attempt > self.max_retries:
                    raise ProviderUnavailable("rate limited after bounded retries")
                self.stats["retries"] += 1
                self.sleep(min(float(res.headers.get("retry-after", 2 ** attempt)) + 0.5, 90))
                continue
            if res.status_code >= 500:
                attempt += 1
                if attempt > self.max_retries:
                    raise ProviderUnavailable(f"groq server error {res.status_code} after bounded retries")
                self.stats["retries"] += 1
                self.sleep(min(2 ** attempt, 20))
                continue
            if res.status_code == 400 and (strict or effort):
                # an unsupported feature (strict schema or reasoning_effort): relax one thing and retry once each
                if effort and "reasoning" in res.text.lower():
                    effort = False
                elif strict:
                    strict = False
                    self.stats["strict_fallbacks"] += 1
                    self.stats["strict_refusals"].append(f"{schema_name}: {res.text[:200]}")
                else:
                    effort = False
                continue
            raise ProviderError(f"groq request rejected ({res.status_code}): {res.text[:160]}")
