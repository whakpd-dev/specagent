"""Thin litellm wrapper + provider autodetect.

Why: keep a single seam for LLM calls so tests can monkeypatch `chat` without
pulling in any provider SDK, and so the rest of the agent never sees litellm.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

# Provider autodetect order is an explicit business rule (SPEC §12), not a
# preference — don't reorder without updating the spec.
_PROVIDERS: list[tuple[str, str, str]] = [
    ("groq", "GROQ_API_KEY", "groq/llama-3.3-70b-versatile"),
    ("gemini", "GEMINI_API_KEY", "gemini/gemini-2.0-flash"),
    ("openai", "OPENAI_API_KEY", "openai/gpt-4o-mini"),
    ("openrouter", "OPENROUTER_API_KEY", "openrouter/anthropic/claude-3.5-haiku"),
]


@dataclass
class ChatResponse:
    content: str
    tool_calls: list[dict]
    tokens_in: int = 0
    tokens_out: int = 0
    raw: Any = None


def detect_provider(preferred: str | None = None) -> tuple[str | None, str | None]:
    """Return (provider, default_model) based on env. (None, None) if no key."""
    if preferred and preferred != "auto":
        for name, _env, model in _PROVIDERS:
            if name == preferred:
                return name, model
    for name, env, model in _PROVIDERS:
        if os.environ.get(env):
            return name, model
    return None, None


def resolve_model(model: str | None, provider: str | None = None) -> str | None:
    """Explicit `model` wins; then SPECAGENT_MODEL; then provider default."""
    if model:
        return model
    env_model = os.environ.get("SPECAGENT_MODEL")
    if env_model:
        return env_model
    _, default = detect_provider(provider)
    return default


def chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    model: str | None = None,
    provider: str | None = None,
    temperature: float = 0.2,
) -> ChatResponse:
    """Call litellm.completion and normalize the response.

    Kept tiny on purpose: tests monkeypatch this whole function.
    """
    resolved = resolve_model(model, provider)
    if not resolved:
        raise RuntimeError(
            "No LLM provider configured. Set one of GROQ_API_KEY / GEMINI_API_KEY / "
            "OPENAI_API_KEY / OPENROUTER_API_KEY, or pass --model."
        )

    # Import lazily so `specagent --help` works without litellm initialized.
    from litellm import completion  # type: ignore

    kwargs: dict[str, Any] = {
        "model": resolved,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"

    resp = completion(**kwargs)
    choice = resp.choices[0]
    msg = getattr(choice, "message", choice)
    content = getattr(msg, "content", "") or ""
    raw_calls = getattr(msg, "tool_calls", None) or []
    tool_calls: list[dict] = []
    for tc in raw_calls:
        fn = getattr(tc, "function", None) or tc.get("function", {})
        name = getattr(fn, "name", None) or fn.get("name", "")
        args = getattr(fn, "arguments", None) or fn.get("arguments", "{}")
        tool_calls.append(
            {
                "id": getattr(tc, "id", None) or tc.get("id", ""),
                "name": name,
                "arguments": args,
            }
        )

    usage = getattr(resp, "usage", None)
    tokens_in = getattr(usage, "prompt_tokens", 0) if usage else 0
    tokens_out = getattr(usage, "completion_tokens", 0) if usage else 0

    return ChatResponse(
        content=content,
        tool_calls=tool_calls,
        tokens_in=tokens_in or 0,
        tokens_out=tokens_out or 0,
        raw=resp,
    )
