"""GitHub Copilot provider implementation."""

import copy
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
from loguru import logger

from providers.base import ProviderConfig
from providers.common import (
    SSEBuilder,
    append_request_id,
    get_user_facing_error_message,
    map_error,
    map_stop_reason,
)
from providers.openai_compat import OpenAICompatibleProvider

GITHUB_COPILOT_BASE_URL = "https://models.inference.ai.azure.com"

_CODEX_ALIASES = {
    "gpt-5.3-codex",
    "gpt-5-codex",
    "gpt-5-codex-mini",
}
_DEFAULT_CODEX_FALLBACK = "gpt-4o"
_DEFAULT_MAX_COMPLETION_TOKENS = 16_384
_MODEL_MAX_COMPLETION_TOKENS = {
    "gpt-4o": 16_384,
    "gpt-4o-mini": 16_384,
}
_MAX_GITHUB_BODY_BYTES = 120_000
_MAX_GITHUB_SYSTEM_CHARS = 8_000
_MAX_GITHUB_MESSAGES = 10
_MAX_MESSAGE_TEXT_CHARS = 6_000
_MAX_TRANSPORT_RETRIES = 3
_RETRYABLE_400_MARKERS = (
    "payload too large",
    "request too large",
    "context length",
    "maximum context length",
    "too many messages",
    "too many tokens",
    "max tokens",
    "tool",
    "schema",
    "invalid messages",
)
_SCHEMA_DROP_FIELDS = {
    "description",
    "title",
    "examples",
    "example",
    "default",
    "$comment",
    "deprecated",
    "readOnly",
    "writeOnly",
}


class GitHubCopilotProvider(OpenAICompatibleProvider):
    """GitHub Copilot provider using OpenAI-compatible API."""

    def __init__(self, config: ProviderConfig):
        super().__init__(
            config,
            provider_name="GITHUB_COPILOT",
            base_url=config.base_url or GITHUB_COPILOT_BASE_URL,
            api_key=config.api_key,
        )

    def _build_request_body(self, request: Any) -> dict:
        """Internal helper for tests and shared building."""
        # Import here to avoid circular dependencies
        from providers.common.message_converter import build_base_request_body

        body = build_base_request_body(request_data=request, default_max_tokens=4096)
        model = body.get("model")
        if isinstance(model, str):
            normalized = model.strip().lower()
            if normalized in _CODEX_ALIASES or "codex" in normalized:
                logger.warning(
                    "GITHUB_COPILOT: model '{}' not available via GitHub Models for this account; using '{}' fallback",
                    model,
                    _DEFAULT_CODEX_FALLBACK,
                )
                body["model"] = _DEFAULT_CODEX_FALLBACK

            # Always sanitize tool payloads for GitHub Models strictness, not only on oversize.
            body["tools"] = self._compact_tools(body.get("tools"))

        normalized_tool_choice = self._normalize_tool_choice(body.get("tool_choice"))
        if normalized_tool_choice is None:
            body.pop("tool_choice", None)
        else:
            body["tool_choice"] = normalized_tool_choice

        # tool_choice is invalid if tools are absent.
        if not body.get("tools"):
            body.pop("tool_choice", None)

        # GitHub Models can reject oversized completion budgets with HTTP 400.
        body["max_tokens"] = self._cap_max_tokens_for_model(
            body.get("model"), body.get("max_tokens")
        )

        return self._compact_request_body(body)

    @staticmethod
    def _cap_max_tokens_for_model(model: Any, max_tokens: Any) -> int:
        """Cap completion tokens by known model limits to avoid provider 400 errors."""
        if not isinstance(max_tokens, int) or max_tokens <= 0:
            return _DEFAULT_MAX_COMPLETION_TOKENS

        model_name = str(model).strip().lower() if isinstance(model, str) else ""
        cap = _MODEL_MAX_COMPLETION_TOKENS.get(
            model_name, _DEFAULT_MAX_COMPLETION_TOKENS
        )
        return min(max_tokens, cap)

    @staticmethod
    def _normalize_tool_choice(tool_choice: Any) -> str | dict[str, Any] | None:
        """Map Anthropic-style tool_choice to OpenAI-compatible format."""
        if tool_choice is None:
            return None

        if isinstance(tool_choice, str):
            normalized = tool_choice.strip().lower()
            if normalized in {"auto", "none", "required"}:
                return normalized
            return None

        if not isinstance(tool_choice, dict):
            return None

        choice_type = str(tool_choice.get("type", "")).strip().lower()
        if choice_type in {"auto", "any"}:
            return "auto"
        if choice_type == "none":
            return "none"
        if choice_type in {"required", "tool"}:
            name = tool_choice.get("name")
            if isinstance(name, str) and name.strip():
                return {"type": "function", "function": {"name": name.strip()}}
            return "required"

        return None

    @staticmethod
    def _body_size_bytes(body: dict[str, Any]) -> int:
        """Return serialized request body size in bytes."""
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        return len(payload.encode("utf-8"))

    @classmethod
    def _compact_schema(cls, schema: Any) -> Any:
        """Remove non-essential schema metadata to keep tool payloads compact."""
        if isinstance(schema, dict):
            compacted: dict[str, Any] = {}
            for key, value in schema.items():
                if key in _SCHEMA_DROP_FIELDS:
                    continue
                compacted[key] = cls._compact_schema(value)
            return compacted
        if isinstance(schema, list):
            return [cls._compact_schema(item) for item in schema]
        return schema

    @classmethod
    def _compact_tools(cls, tools: Any) -> Any:
        """Drop verbose tool description/schema fields while preserving tool calling."""
        if not isinstance(tools, list):
            return tools

        compacted_tools: list[Any] = []
        for tool in tools:
            if not isinstance(tool, dict):
                compacted_tools.append(tool)
                continue

            next_tool = dict(tool)
            fn = next_tool.get("function")
            if isinstance(fn, dict):
                fn_copy = dict(fn)
                fn_copy.pop("description", None)
                if "parameters" in fn_copy:
                    fn_copy["parameters"] = cls._compact_schema(fn_copy["parameters"])
                next_tool["function"] = fn_copy
            compacted_tools.append(next_tool)

        return compacted_tools

    @classmethod
    def _compact_request_body(
        cls,
        body: dict[str, Any],
        *,
        aggressive: bool = False,
    ) -> dict[str, Any]:
        """Compact oversized requests for GitHub Models to avoid HTTP 413 errors."""
        compacted = copy.deepcopy(body)
        original_size = cls._body_size_bytes(compacted)
        if original_size <= _MAX_GITHUB_BODY_BYTES:
            return compacted

        compacted["tools"] = cls._compact_tools(compacted.get("tools"))
        size_after_tools = cls._body_size_bytes(compacted)
        if size_after_tools <= _MAX_GITHUB_BODY_BYTES and not aggressive:
            logger.warning(
                "GITHUB_COPILOT: compacted oversized payload from {} to {} bytes by trimming tool metadata",
                original_size,
                size_after_tools,
            )
            return compacted

        messages = compacted.get("messages")
        if isinstance(messages, list) and messages:
            first = messages[0]
            if (
                isinstance(first, dict)
                and first.get("role") == "system"
                and isinstance(first.get("content"), str)
            ):
                first["content"] = first["content"][:_MAX_GITHUB_SYSTEM_CHARS]

        size_after_system = cls._body_size_bytes(compacted)
        if size_after_system <= _MAX_GITHUB_BODY_BYTES and not aggressive:
            logger.warning(
                "GITHUB_COPILOT: compacted oversized payload from {} to {} bytes by trimming tools + system",
                original_size,
                size_after_system,
            )
            return compacted

        if isinstance(messages, list) and len(messages) > _MAX_GITHUB_MESSAGES:
            start = max(
                1
                if messages
                and isinstance(messages[0], dict)
                and messages[0].get("role") == "system"
                else 0,
                len(messages) - _MAX_GITHUB_MESSAGES,
            )
            if (
                start > 0
                and isinstance(messages[0], dict)
                and messages[0].get("role") == "system"
            ):
                compacted["messages"] = [messages[0], *messages[start:]]
            else:
                compacted["messages"] = messages[-_MAX_GITHUB_MESSAGES:]

        final_size = cls._body_size_bytes(compacted)
        logger.warning(
            "GITHUB_COPILOT: compacted oversized payload from {} to {} bytes (aggressive={})",
            original_size,
            final_size,
            aggressive,
        )
        return compacted

    @classmethod
    def _truncate_message_content(cls, content: Any, max_chars: int) -> Any:
        """Truncate message content while preserving content structure."""
        if isinstance(content, str):
            return content[:max_chars]

        if isinstance(content, list):
            truncated: list[Any] = []
            for block in content:
                if not isinstance(block, dict):
                    truncated.append(block)
                    continue

                block_copy = dict(block)
                if isinstance(block_copy.get("text"), str):
                    block_copy["text"] = block_copy["text"][:max_chars]
                if isinstance(block_copy.get("thinking"), str):
                    block_copy["thinking"] = block_copy["thinking"][:max_chars]
                if isinstance(block_copy.get("content"), str):
                    block_copy["content"] = block_copy["content"][:max_chars]
                truncated.append(block_copy)
            return truncated

        return content

    @classmethod
    def _trim_messages(
        cls,
        messages: Any,
        *,
        keep_last: int,
        max_chars: int,
    ) -> list[Any]:
        """Keep recent messages while preserving optional system message at index 0."""
        if not isinstance(messages, list) or not messages:
            return []

        system_msg: list[Any] = []
        tail: list[Any] = messages
        if isinstance(messages[0], dict) and messages[0].get("role") == "system":
            system_msg = [dict(messages[0])]
            tail = messages[1:]

        tail_limit = keep_last
        if system_msg:
            # keep_last is a total cap, so reserve 1 slot for system.
            tail_limit = max(0, keep_last - 1)
        selected_tail = tail[-tail_limit:] if tail_limit > 0 else []
        out: list[Any] = []
        for msg in selected_tail:
            if not isinstance(msg, dict):
                out.append(msg)
                continue

            msg_copy = dict(msg)
            msg_copy["content"] = cls._truncate_message_content(
                msg_copy.get("content"), max_chars
            )
            out.append(msg_copy)

        if system_msg:
            sys_copy = dict(system_msg[0])
            if isinstance(sys_copy.get("content"), str):
                sys_copy["content"] = sys_copy["content"][:_MAX_GITHUB_SYSTEM_CHARS]
            return [sys_copy, *out]
        return out

    @classmethod
    def _compaction_candidates(cls, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Generate progressive payload variants to survive strict provider limits."""
        candidates: list[dict[str, Any]] = []

        base = copy.deepcopy(body)
        candidates.append(base)

        tools_compact = cls._compact_request_body(base, aggressive=False)
        candidates.append(tools_compact)

        stage_medium = copy.deepcopy(tools_compact)
        stage_medium["messages"] = cls._trim_messages(
            stage_medium.get("messages"),
            keep_last=_MAX_GITHUB_MESSAGES,
            max_chars=_MAX_MESSAGE_TEXT_CHARS,
        )
        candidates.append(stage_medium)

        stage_aggressive = copy.deepcopy(stage_medium)
        stage_aggressive["messages"] = cls._trim_messages(
            stage_aggressive.get("messages"),
            keep_last=6,
            max_chars=3_000,
        )
        stage_aggressive.pop("tools", None)
        stage_aggressive.pop("tool_choice", None)
        if isinstance(stage_aggressive.get("max_tokens"), int):
            stage_aggressive["max_tokens"] = min(stage_aggressive["max_tokens"], 1024)
        candidates.append(stage_aggressive)

        stage_minimal = copy.deepcopy(stage_aggressive)
        stage_minimal["messages"] = cls._trim_messages(
            stage_minimal.get("messages"),
            keep_last=2,
            max_chars=1_500,
        )
        stage_minimal.pop("stop", None)
        candidates.append(stage_minimal)

        # Keep order but remove exact duplicates that can happen on small payloads.
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for candidate in candidates:
            candidate["messages"] = cls._sanitize_message_sequence(
                candidate.get("messages")
            )
            key = json.dumps(candidate, sort_keys=True, ensure_ascii=False)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(candidate)
        return deduped

    @staticmethod
    def _sanitize_message_sequence(messages: Any) -> list[dict[str, Any]]:
        """Remove orphan tool messages that violate OpenAI chat sequencing rules."""
        if not isinstance(messages, list):
            return []

        valid_tool_call_ids: set[str] = set()
        sanitized: list[dict[str, Any]] = []

        for msg in messages:
            if not isinstance(msg, dict):
                continue

            role = msg.get("role")
            if role == "assistant":
                msg_copy = dict(msg)
                tool_calls = msg.get("tool_calls")
                if isinstance(tool_calls, list):
                    if not tool_calls:
                        msg_copy.pop("tool_calls", None)
                        sanitized.append(msg_copy)
                        continue
                    for tc in tool_calls:
                        if not isinstance(tc, dict):
                            continue
                        tc_id = tc.get("id")
                        if isinstance(tc_id, str) and tc_id:
                            valid_tool_call_ids.add(tc_id)
                sanitized.append(msg_copy)
                continue

            if role == "tool":
                tool_call_id = msg.get("tool_call_id")
                if (
                    isinstance(tool_call_id, str)
                    and tool_call_id
                    and tool_call_id in valid_tool_call_ids
                ):
                    sanitized.append(msg)
                continue

            sanitized.append(msg)

        return sanitized

    @staticmethod
    def _extract_error_text(response: httpx.Response) -> str:
        """Extract normalized error text from provider response for classification."""
        text_parts: list[str] = []
        if response.text:
            text_parts.append(response.text)
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    msg = err.get("message")
                    if isinstance(msg, str):
                        text_parts.append(msg)
                elif isinstance(err, str):
                    text_parts.append(err)
                msg2 = payload.get("message")
                if isinstance(msg2, str):
                    text_parts.append(msg2)
        except Exception:
            pass
        return "\n".join(text_parts).lower()

    @classmethod
    def _is_retryable_400(cls, response: httpx.Response) -> bool:
        """Return True when HTTP 400 likely represents payload/schema pressure."""
        if response.status_code != 400:
            return False
        err_text = cls._extract_error_text(response)
        return any(marker in err_text for marker in _RETRYABLE_400_MARKERS)

    async def _post_chat_completion(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Post chat completion with progressive compaction retries on 400/413."""

        async def _send(payload_body: dict[str, Any]) -> httpx.Response:
            last_exc: Exception | None = None
            for attempt in range(1, _MAX_TRANSPORT_RETRIES + 1):
                try:
                    return await self._global_rate_limiter.execute_with_retry(
                        client.post,
                        endpoint,
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload_body,
                    )
                except (
                    httpx.ConnectError,
                    httpx.ConnectTimeout,
                    httpx.ReadTimeout,
                    httpx.WriteTimeout,
                    httpx.RemoteProtocolError,
                ) as exc:
                    last_exc = exc
                    if attempt >= _MAX_TRANSPORT_RETRIES:
                        break
                    logger.warning(
                        "GITHUB_COPILOT: transport retry {}/{} after {}",
                        attempt,
                        _MAX_TRANSPORT_RETRIES,
                        type(exc).__name__,
                    )
            if last_exc is not None:
                raise last_exc
            raise RuntimeError("transport retry loop ended unexpectedly")

        last_response: httpx.Response | None = None
        for idx, candidate in enumerate(self._compaction_candidates(body), start=1):
            size_bytes = self._body_size_bytes(candidate)
            logger.debug(
                "GITHUB_COPILOT: attempt {} sending payload size={} bytes",
                idx,
                size_bytes,
            )
            response = await _send(candidate)
            last_response = response
            if response.status_code not in (400, 413):
                response.raise_for_status()
                payload = response.json()
                return payload if isinstance(payload, dict) else {}

            if response.status_code == 400 and not self._is_retryable_400(response):
                response.raise_for_status()

            error_text = self._extract_error_text(response)

            logger.warning(
                "GITHUB_COPILOT: attempt {} received {} with payload size={} bytes, trying stronger compaction. error='{}'",
                idx,
                response.status_code,
                size_bytes,
                error_text[:220],
            )

        if last_response is None:
            raise RuntimeError("No request attempts were made")
        last_response.raise_for_status()
        payload = last_response.json()
        return payload if isinstance(payload, dict) else {}

    async def stream_response(
        self,
        request: Any,
        input_tokens: int = 0,
        *,
        request_id: str | None = None,
    ) -> AsyncIterator[str]:
        """Stream response in Anthropic SSE format via direct HTTP calls.

        We intentionally avoid the OpenAI SDK for this provider because GitHub Models
        can reject SDK-injected arguments not accepted by the endpoint.
        """
        with logger.contextualize(request_id=request_id):
            body = self._build_request_body(request)
            effective_model = body.get("model", request.model)
            sse = SSEBuilder(f"msg_{uuid.uuid4()}", str(effective_model), input_tokens)
            yield sse.message_start()

            if str(effective_model) != str(request.model):
                logger.info(
                    "GITHUB_COPILOT: effective model switched from '{}' to '{}'",
                    request.model,
                    effective_model,
                )

            endpoint = f"{self._base_url.rstrip('/')}/chat/completions"

            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(
                        self._config.http_read_timeout,
                        connect=self._config.http_connect_timeout,
                        read=self._config.http_read_timeout,
                        write=self._config.http_write_timeout,
                    )
                ) as client:
                    payload = await self._post_chat_completion(client, endpoint, body)
            except Exception as e:
                mapped = map_error(e)
                error_message = append_request_id(
                    get_user_facing_error_message(
                        mapped, read_timeout_s=self._config.http_read_timeout
                    ),
                    request_id,
                )
                for event in sse.emit_error(error_message):
                    yield event
                yield sse.message_delta("end_turn", 0)
                yield sse.message_stop()
                return

            choices = payload.get("choices", []) if isinstance(payload, dict) else []
            choice0 = choices[0] if choices and isinstance(choices[0], dict) else {}
            message = choice0.get("message", {}) if isinstance(choice0, dict) else {}
            content = message.get("content", " ") if isinstance(message, dict) else " "
            finish_reason = (
                choice0.get("finish_reason") if isinstance(choice0, dict) else None
            )

            if isinstance(content, str):
                text = content if content else " "
            else:
                try:
                    text = json.dumps(content, ensure_ascii=False)
                except TypeError, ValueError:
                    text = str(content)

            for event in sse.ensure_text_block():
                yield event
            yield sse.emit_text_delta(text)

            for event in sse.close_all_blocks():
                yield event

            usage = payload.get("usage", {}) if isinstance(payload, dict) else {}
            completion_tokens = usage.get("completion_tokens")
            output_tokens = (
                completion_tokens
                if isinstance(completion_tokens, int)
                else sse.estimate_output_tokens()
            )

            yield sse.message_delta(map_stop_reason(finish_reason), output_tokens)
            yield sse.message_stop()
