"""Provider-agnostic structured-JSON generation.

Resolves (provider, model) from explicit arg → settings table → env → defaults,
then routes a JSON-schema call to the Claude CLI, the Anthropic SDK, or an
OpenAI-compatible endpoint. Factored out of `lesson_gen` so lessons, derivation
walkthroughs, and drills all share ONE cost-disciplined generation path
(Claude CLI by default — see [[feedback-llm-provider]]).
"""
from __future__ import annotations

import sqlite3
from typing import Any

from .config import GEN_MODEL, GEN_PROVIDER
from .db import connect


def read_settings() -> dict[str, str]:
    """All key/value pairs from the settings table ({} if the table is missing)."""
    try:
        with connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}
    except sqlite3.OperationalError:
        return {}


def resolve_provider_and_model(explicit_model: str | None = None) -> tuple[str, str]:
    """Pick (provider, model) from explicit arg → settings → env → defaults.

    Provider is normalized to one of: 'claude_cli', 'anthropic', 'deepseek', 'openai'.
    """
    settings = read_settings()
    provider = (settings.get("gen_provider") or GEN_PROVIDER or "claude_cli").strip().lower()
    model = explicit_model or settings.get("gen_model") or GEN_MODEL
    if provider in ("anthropic_api", "claude_api"):
        provider = "anthropic"
    if provider in ("claude-cli", "cli", "subscription"):
        provider = "claude_cli"
    return provider, model


def _via_claude_cli(*, system: str, user_text: str, schema: dict, model: str) -> Any:
    from . import llm_claude_cli
    return llm_claude_cli.call_json(
        system=system, user_text=user_text, schema=schema, model=model,
    )


def _via_anthropic(*, system: str, user_text: str, schema: dict, model: str) -> Any:
    from . import llm
    return llm.call_json(
        system=system,
        user_blocks=[{"type": "text", "text": user_text}],
        schema=schema,
        cache_system=True,
        model=model,
    )


def _via_openai(*, system: str, user_text: str, schema: dict, model: str) -> Any:
    """DeepSeek + any OpenAI-compatible endpoint, routed by model name."""
    from . import llm_openai
    return llm_openai.call_json_openai(
        system=system, user_text=user_text, schema=schema, model=model,
    )


DISPATCH = {
    "claude_cli": _via_claude_cli,
    "anthropic": _via_anthropic,
    "deepseek": _via_openai,
    "openai": _via_openai,
}


def dispatch_json(*, provider: str, model: str, system: str, user_text: str, schema: dict) -> Any:
    """Route a structured-JSON call to an already-resolved provider."""
    fn = DISPATCH.get(provider)
    if fn is None:
        raise ValueError(
            f"Unknown gen_provider {provider!r}. Set one of: {', '.join(DISPATCH)}."
        )
    return fn(system=system, user_text=user_text, schema=schema, model=model)


def generate_json(*, system: str, user_text: str, schema: dict, model: str | None = None) -> Any:
    """Resolve provider+model, then dispatch a structured-JSON call."""
    provider, use_model = resolve_provider_and_model(model)
    return dispatch_json(
        provider=provider, model=use_model, system=system, user_text=user_text, schema=schema,
    )
