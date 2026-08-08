"""Claude client wrapper.

Structured output only — the caller always gets a validated dict or a typed failure,
never free-form prose it has to parse. Refusals, missing keys and SDK-version drift all
degrade to a clear ``AIUnavailable`` rather than a 500.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from app.core.config import settings

log = logging.getLogger(__name__)

# Opt into server-side fallbacks so a safety decline is re-served rather than lost.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIUnavailable(RuntimeError):
    """Raised when the model could not produce a usable result."""


@dataclass(slots=True)
class AIResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    used_fallback: bool = False


def is_configured() -> bool:
    return bool(settings.anthropic_api_key)


def _extract_json(message: Any) -> dict[str, Any]:
    for block in getattr(message, "content", []) or []:
        if getattr(block, "type", None) == "text":
            text = getattr(block, "text", "") or ""
            if not text.strip():
                continue
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise AIUnavailable(f"model returned non-JSON output: {exc}") from exc
            if isinstance(parsed, dict):
                return parsed
    raise AIUnavailable("model returned no text content")


async def generate_structured(
    *,
    system: str,
    prompt: str,
    schema: dict[str, Any],
    max_tokens: int | None = None,
) -> AIResult:
    if not is_configured():
        raise AIUnavailable("ANTHROPIC_API_KEY is not configured")

    try:
        from anthropic import AsyncAnthropic
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise AIUnavailable("the anthropic SDK is not installed") from exc

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    request: dict[str, Any] = {
        "model": settings.ai_model,
        "max_tokens": max_tokens or settings.ai_max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": prompt}],
        "output_config": {
            "effort": settings.ai_effort,
            "format": {"type": "json_schema", "schema": schema},
        },
    }

    used_fallback = False
    try:
        try:
            # Preferred path: server-side fallbacks cover a safety decline in-call.
            async with client.beta.messages.stream(
                **request,
                betas=[_FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                message = await stream.get_final_message()
            used_fallback = True
        except TypeError:
            # Older SDK without the fallbacks parameter.
            async with client.messages.stream(**request) as stream:
                message = await stream.get_final_message()
        except Exception as exc:
            if "beta" not in str(exc).lower() and "fallback" not in str(exc).lower():
                raise
            log.info("server-side fallbacks unavailable (%s) — using the standard path", exc)
            async with client.messages.stream(**request) as stream:
                message = await stream.get_final_message()
    except AIUnavailable:
        raise
    except Exception as exc:
        raise AIUnavailable(f"model request failed: {exc}") from exc
    finally:
        await client.close()

    stop_reason = getattr(message, "stop_reason", None)
    if stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise AIUnavailable(
            f"the model declined this request{f' ({category})' if category else ''}"
        )
    if stop_reason == "max_tokens":
        log.warning("summary truncated at max_tokens — raising AI_MAX_TOKENS may help")

    usage = getattr(message, "usage", None)
    return AIResult(
        data=_extract_json(message),
        model=getattr(message, "model", settings.ai_model),
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        used_fallback=used_fallback,
    )
