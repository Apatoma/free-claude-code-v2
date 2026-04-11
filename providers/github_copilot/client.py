"""GitHub Copilot provider implementation."""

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
        return body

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
                    response = await self._global_rate_limiter.execute_with_retry(
                        client.post,
                        endpoint,
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Content-Type": "application/json",
                        },
                        json=body,
                    )
                    response.raise_for_status()
                    payload = response.json()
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
