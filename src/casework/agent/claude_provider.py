"""Claude via the Anthropic SDK. Needs ANTHROPIC_API_KEY; never used by the keyless demo/CI.

Roles, prompts, schemas and parsing live in `llm.JsonLLMProvider`; this class only performs the chat call.
Results from any model are labelled with that model's exact ID (see `model`).
"""
from __future__ import annotations

import json
import os
from typing import Any

from .llm import JsonLLMProvider
from .provider import ProviderError

# USD per million tokens. Estimates for budgeting only; override by env if pricing differs.
PRICE_IN = float(os.environ.get("CASEWORK_PRICE_IN_PER_MTOK", "3.0"))
PRICE_OUT = float(os.environ.get("CASEWORK_PRICE_OUT_PER_MTOK", "15.0"))


class AnthropicProvider(JsonLLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str | None = None, model: str | None = None, client: Any | None = None) -> None:
        self.model = model or os.environ.get("CASEWORK_MODEL", "claude-sonnet-5-5")
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))
        self.client = client

    def _cost(self, tin: int, tout: int) -> float:
        return tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT

    def _complete(self, system: str, user: str, schema_name: str, schema: dict) -> tuple[str, int, int]:
        prompt = f"{user}\n\nJSON schema for your answer:\n{json.dumps(schema)}"
        try:
            resp = self.client.messages.create(model=self.model, max_tokens=2000, system=system,
                                               messages=[{"role": "user", "content": prompt}])
        except Exception as e:  # SDK/network failure: a per-case provider failure, never a silent drop
            raise ProviderError(f"anthropic call failed: {type(e).__name__}") from e
        text = "".join(getattr(b, "text", "") for b in resp.content)
        return text, getattr(resp.usage, "input_tokens", 0), getattr(resp.usage, "output_tokens", 0)


def make_provider(name: str | None = None):
    from ..config import get_settings
    from .provider import FakeProvider

    name = name or get_settings().provider
    if name == "fake":
        return FakeProvider()
    if name == "anthropic":
        return AnthropicProvider()
    if name == "groq":
        from .groq_provider import GroqProvider

        return GroqProvider()
    raise ValueError(f"unknown provider: {name}")
