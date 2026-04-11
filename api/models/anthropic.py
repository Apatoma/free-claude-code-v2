"""Pydantic models for Anthropic-compatible requests."""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, field_validator, model_validator

from config.settings import Settings, get_settings


# =============================================================================
# Content Block Types
# =============================================================================
class Role(StrEnum):
    user = "user"
    assistant = "assistant"
    system = "system"


class ContentBlockText(BaseModel):
    type: Literal["text"]
    text: str | int | float | bool | None

    @field_validator("text", mode="before")
    @classmethod
    def coerce_text(cls, v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, str):
            return v
        return str(v)


class ContentBlockImage(BaseModel):
    type: Literal["image"]
    source: dict[str, Any]


class ContentBlockToolUse(BaseModel):
    type: Literal["tool_use"]
    id: str
    name: str
    input: dict[str, Any]


class ContentBlockToolResult(BaseModel):
    type: Literal["tool_result"]
    tool_use_id: str
    content: str | list[Any] | dict[str, Any]


class ContentBlockThinking(BaseModel):
    type: Literal["thinking"]
    thinking: str | int | float | bool | None

    @field_validator("thinking", mode="before")
    @classmethod
    def coerce_thinking(cls, v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, str):
            return v
        return str(v)


class SystemContent(BaseModel):
    type: Literal["text"]
    text: str | int | float | bool | None

    @field_validator("text", mode="before")
    @classmethod
    def coerce_text(cls, v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, str):
            return v
        return str(v)


# =============================================================================
# Message Types
# =============================================================================
class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: (
        str
        | list[
            ContentBlockText
            | ContentBlockImage
            | ContentBlockToolUse
            | ContentBlockToolResult
            | ContentBlockThinking
            | dict[str, Any]
        ]
        | dict[str, Any]
        | int
        | float
        | bool
        | None
    )
    reasoning_content: str | None = None

    @field_validator("content", mode="before")
    @classmethod
    def normalize_content(cls, v: Any) -> Any:
        if v is None:
            return ""
        if isinstance(v, (str, int, float, bool)):
            return str(v)
        if isinstance(v, dict):
            if "type" in v:
                return [v]
            try:
                return json.dumps(v, ensure_ascii=False)
            except TypeError, ValueError:
                return str(v)
        if isinstance(v, list):
            normalized: list[Any] = []
            for item in v:
                if isinstance(item, (str, int, float, bool)) or item is None:
                    normalized.append(
                        {"type": "text", "text": "" if item is None else str(item)}
                    )
                else:
                    normalized.append(item)
            return normalized
        return str(v)


class Tool(BaseModel):
    name: str
    description: str | None = None
    input_schema: dict[str, Any] | list[Any] | None

    @field_validator("name", mode="before")
    @classmethod
    def coerce_name(cls, v: Any) -> str:
        if v is None:
            return "tool"
        if isinstance(v, str):
            return v
        return str(v)

    @field_validator("input_schema", mode="before")
    @classmethod
    def normalize_input_schema(cls, v: Any) -> dict[str, Any]:
        if isinstance(v, dict):
            return v
        if isinstance(v, list):
            return {"type": "object", "properties": {}, "x-original-schema": v}
        return {"type": "object", "properties": {}}


class ThinkingConfig(BaseModel):
    enabled: bool = True


# =============================================================================
# Request Models
# =============================================================================
class MessagesRequest(BaseModel):
    model: str
    max_tokens: int | None = None
    messages: list[Message]
    system: str | list[SystemContent] | None = None
    stop_sequences: list[str] | None = None
    stream: bool | None = True
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    metadata: dict[str, Any] | None = None
    tools: list[Tool] | None = None
    tool_choice: dict[str, Any] | None = None
    thinking: ThinkingConfig | None = None
    extra_body: dict[str, Any] | None = None
    original_model: str | None = None
    resolved_provider_model: str | None = None

    @field_validator("system", mode="before")
    @classmethod
    def normalize_system(cls, v: Any) -> Any:
        if v is None or isinstance(v, str):
            return v
        if isinstance(v, (int, float, bool)):
            return str(v)
        if isinstance(v, dict):
            if "type" in v:
                return [v]
            try:
                return json.dumps(v, ensure_ascii=False)
            except TypeError, ValueError:
                return str(v)
        if isinstance(v, list):
            normalized: list[Any] = []
            for block in v:
                if isinstance(block, dict) and block.get("type") == "text":
                    normalized.append(block)
                elif isinstance(block, (str, int, float, bool)) or block is None:
                    normalized.append(
                        {
                            "type": "text",
                            "text": "" if block is None else str(block),
                        }
                    )
                else:
                    normalized.append({"type": "text", "text": str(block)})
            return normalized
        return str(v)

    @model_validator(mode="after")
    def map_model(self) -> MessagesRequest:
        """Map any Claude model name to the configured model (model-aware)."""
        settings = get_settings()
        if self.original_model is None:
            self.original_model = self.model

        # Allow explicit provider-prefixed model passthrough (provider/model/name).
        if "/" in self.original_model:
            provider = self.original_model.split("/", 1)[0]
            valid_providers = {
                "nvidia_nim",
                "open_router",
                "lmstudio",
                "llamacpp",
                "github_copilot",
            }
            if provider in valid_providers:
                self.resolved_provider_model = self.original_model
                self.model = Settings.parse_model_name(self.original_model)
                return self

        resolved_full = settings.resolve_model(self.original_model)
        self.resolved_provider_model = resolved_full
        self.model = Settings.parse_model_name(resolved_full)

        if self.model != self.original_model:
            logger.debug(f"MODEL MAPPING: '{self.original_model}' -> '{self.model}'")

        return self


class TokenCountRequest(BaseModel):
    model: str
    messages: list[Message]
    system: str | list[SystemContent] | None = None
    tools: list[Tool] | None = None
    thinking: ThinkingConfig | None = None
    tool_choice: dict[str, Any] | None = None

    @field_validator("system", mode="before")
    @classmethod
    def normalize_system(cls, v: Any) -> Any:
        return MessagesRequest.normalize_system(v)

    @field_validator("model")
    @classmethod
    def validate_model_field(cls, v: str, _info) -> str:
        """Map any Claude model name to the configured model (model-aware)."""
        settings = get_settings()
        resolved_full = settings.resolve_model(v)
        return Settings.parse_model_name(resolved_full)
