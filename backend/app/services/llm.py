"""Thin wrapper over the Anthropic SDK used by every agent.

- Structured outputs via `output_config.format` (JSON schema generated from Pydantic models).
- Server-side refusal fallbacks (`fallbacks: "default"`) when enabled.
- Streaming for chat/report generation.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
Effort = Literal["low", "medium", "high", "xhigh", "max"]

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_UNSUPPORTED_SCHEMA_KEYS = {
    "title", "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minLength", "maxLength", "pattern", "minItems", "maxItems", "examples",
}


class LLMUnavailable(RuntimeError):
    """Raised when no Claude credentials are configured."""


class LLMError(RuntimeError):
    """Raised when Claude returns an unusable response (refusal, truncation, invalid JSON)."""


def to_strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic JSON schema into the subset accepted by structured outputs."""

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(n) for n in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in {"properties", "$defs"} and isinstance(value, dict):
                # keys here are field/definition names, not schema keywords
                out[key] = {name: clean(sub) for name, sub in value.items()}
            elif key not in _UNSUPPORTED_SCHEMA_KEYS:
                out[key] = clean(value)
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        return out

    return clean(copy.deepcopy(model.model_json_schema()))


@dataclass
class StreamEvent:
    type: Literal["text", "final"]
    text: str = ""
    message: Any = None


@dataclass
class ClaudeClient:
    settings: Settings = field(default_factory=get_settings)
    _client: anthropic.Anthropic | None = None
    _async_client: anthropic.AsyncAnthropic | None = None

    @property
    def enabled(self) -> bool:
        return self.settings.llm_is_enabled

    @property
    def client(self) -> anthropic.Anthropic:
        if not self.enabled:
            raise LLMUnavailable("Claude is not configured (set ANTHROPIC_API_KEY).")
        if self._client is None:
            self._client = anthropic.Anthropic(timeout=self.settings.llm_timeout_seconds)
        return self._client

    @property
    def async_client(self) -> anthropic.AsyncAnthropic:
        if not self.enabled:
            raise LLMUnavailable("Claude is not configured (set ANTHROPIC_API_KEY).")
        if self._async_client is None:
            self._async_client = anthropic.AsyncAnthropic(timeout=self.settings.llm_timeout_seconds)
        return self._async_client

    def _extra(self) -> dict[str, Any]:
        if not self.settings.llm_server_fallbacks:
            return {}
        return {"extra_headers": {"anthropic-beta": _FALLBACK_BETA}, "extra_body": {"fallbacks": "default"}}

    @staticmethod
    def _system(system: str) -> list[dict[str, Any]]:
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    @staticmethod
    def _check(message: Any) -> None:
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise LLMError(f"Claude declined the request (category: {category}).")
        if message.stop_reason == "max_tokens":
            raise LLMError("Claude response was truncated (max_tokens reached).")

    @staticmethod
    def text_of(message: Any) -> str:
        return "".join(b.text for b in message.content if getattr(b, "type", None) == "text")

    def structured(
        self,
        *,
        system: str,
        content: str | list[dict[str, Any]],
        output_model: type[T],
        effort: Effort = "medium",
        max_tokens: int = 16000,
    ) -> T:
        schema = to_strict_schema(output_model)
        message = self.client.messages.create(
            model=self.settings.llm_model,
            max_tokens=max_tokens,
            system=self._system(system),
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            **self._extra(),
        )
        self._check(message)
        raw = self.text_of(message)
        try:
            return output_model.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("structured output failed validation: %s", exc)
            raise LLMError(f"Invalid structured output from Claude: {exc}") from exc

    def complete(
        self,
        *,
        system: str,
        content: str | list[dict[str, Any]],
        effort: Effort = "medium",
        max_tokens: int = 64000,
    ) -> str:
        with self.client.messages.stream(
            model=self.settings.llm_model,
            max_tokens=max_tokens,
            system=self._system(system),
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort},
            **self._extra(),
        ) as stream:
            message = stream.get_final_message()
        self._check(message)
        return self.text_of(message)

    async def stream(
        self,
        *,
        system: str,
        messages: Iterable[dict[str, Any]],
        effort: Effort = "low",
        max_tokens: int = 32000,
    ) -> AsyncIterator[StreamEvent]:
        async with self.async_client.messages.stream(
            model=self.settings.llm_model,
            max_tokens=max_tokens,
            system=self._system(system),
            messages=list(messages),
            output_config={"effort": effort},
            **self._extra(),
        ) as stream:
            async for text in stream.text_stream:
                yield StreamEvent(type="text", text=text)
            message = await stream.get_final_message()
        if message.stop_reason == "refusal":
            raise LLMError("Claude declined the request.")
        yield StreamEvent(type="final", message=message)

    def transcribe_image(self, png: bytes) -> str:
        """Vision OCR fallback for scanned pages."""
        message = self.client.messages.create(
            model=self.settings.llm_model,
            max_tokens=16000,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                 "data": base64.b64encode(png).decode()}},
                    {"type": "text", "text": (
                        "Transcribe all text on this scanned financial document page exactly. "
                        "Render tables as rows with cells separated by two spaces, keeping numbers, "
                        "parentheses and column headers (including years) exactly as printed. "
                        "Output only the transcription."
                    )},
                ],
            }],
            output_config={"effort": "low"},
            **self._extra(),
        )
        self._check(message)
        return self.text_of(message)


_default: ClaudeClient | None = None


def get_llm() -> ClaudeClient:
    global _default
    if _default is None:
        _default = ClaudeClient()
    return _default


def set_llm(client: ClaudeClient | None) -> None:
    """Override the shared client (tests)."""
    global _default
    _default = client
