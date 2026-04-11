"""Tests for GitHub Copilot provider payload compaction and retry behavior."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from providers.base import ProviderConfig
from providers.github_copilot.client import (
    _DEFAULT_CODEX_FALLBACK,
    _MAX_GITHUB_BODY_BYTES,
    _MAX_GITHUB_MESSAGES,
    GitHubCopilotProvider,
)


class MockMessage:
    def __init__(self, role: str, content):
        self.role = role
        self.content = content


class MockTool:
    def __init__(self, name: str = "run_terminal", description: str = "x" * 120_000):
        self.name = name
        self.description = description
        self.input_schema = {
            "type": "object",
            "title": "Terminal tool",
            "description": "A" * 120_000,
            "properties": {
                "cmd": {
                    "type": "string",
                    "title": "Command",
                    "description": "B" * 120_000,
                }
            },
            "required": ["cmd"],
        }


class MockRequest:
    def __init__(self, **kwargs):
        self.model = "gpt-5.3-codex"
        self.messages = [MockMessage("user", "hello")]
        self.max_tokens = 120
        self.temperature = None
        self.top_p = None
        self.system = "S" * 30_000
        self.stop_sequences = None
        self.tools = [MockTool()]
        self.tool_choice = None
        for key, value in kwargs.items():
            setattr(self, key, value)


@pytest.fixture(autouse=True)
def mock_rate_limiter():
    """Mock the global rate limiter to avoid waiting during tests."""
    with patch("providers.openai_compat.GlobalRateLimiter") as mock:
        instance = mock.get_instance.return_value
        instance.wait_if_blocked = AsyncMock(return_value=False)

        async def _passthrough(fn, *args, **kwargs):
            return await fn(*args, **kwargs)

        instance.execute_with_retry = AsyncMock(side_effect=_passthrough)
        yield instance


@pytest.fixture
def provider() -> GitHubCopilotProvider:
    config = ProviderConfig(
        api_key="ghu_test_key",
        base_url="https://models.inference.ai.azure.com",
        rate_limit=10,
        rate_window=60,
    )
    return GitHubCopilotProvider(config)


def test_build_request_body_compacts_oversized_payload(provider: GitHubCopilotProvider):
    req = MockRequest()

    body = provider._build_request_body(req)

    assert body["model"] == _DEFAULT_CODEX_FALLBACK
    assert "tools" in body
    tool_fn = body["tools"][0]["function"]
    assert "description" not in tool_fn
    assert "title" not in tool_fn["parameters"]
    assert "description" not in tool_fn["parameters"]
    payload_len = len(str(body).encode("utf-8"))
    assert payload_len < _MAX_GITHUB_BODY_BYTES


@pytest.mark.asyncio
async def test_post_chat_completion_retries_on_413(provider: GitHubCopilotProvider):
    oversized = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "run_terminal",
                    "description": "D" * 80_000,
                    "parameters": {
                        "type": "object",
                        "description": "E" * 80_000,
                        "properties": {
                            "cmd": {"type": "string", "description": "F" * 80_000}
                        },
                    },
                },
            }
        ],
    }

    req = httpx.Request(
        "POST", "https://models.inference.ai.azure.com/chat/completions"
    )
    too_large = httpx.Response(413, request=req, json={"error": "too large"})
    success = httpx.Response(
        200,
        request=req,
        json={
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 1},
        },
    )

    client = AsyncMock()
    client.post = AsyncMock(side_effect=[too_large, too_large, success])

    payload = await provider._post_chat_completion(
        client,
        "https://models.inference.ai.azure.com/chat/completions",
        oversized,
    )

    assert payload["choices"][0]["message"]["content"] == "ok"
    assert client.post.await_count == 3

    first_payload = client.post.await_args_list[0].kwargs["json"]
    second_payload = client.post.await_args_list[1].kwargs["json"]
    third_payload = client.post.await_args_list[2].kwargs["json"]
    assert len(str(second_payload)) <= len(str(first_payload))
    assert len(str(third_payload)) <= len(str(second_payload))


@pytest.mark.asyncio
async def test_post_chat_completion_retries_on_retryable_400(
    provider: GitHubCopilotProvider,
):
    body = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "hello"}],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "run_terminal",
                    "description": "D" * 60_000,
                    "parameters": {
                        "type": "object",
                        "description": "E" * 60_000,
                    },
                },
            }
        ],
    }

    req = httpx.Request(
        "POST", "https://models.inference.ai.azure.com/chat/completions"
    )
    retryable_400 = httpx.Response(
        400,
        request=req,
        json={"error": {"message": "Payload too large for request context"}},
    )
    success = httpx.Response(
        200,
        request=req,
        json={
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 1},
        },
    )

    client = AsyncMock()
    client.post = AsyncMock(side_effect=[retryable_400, success])

    payload = await provider._post_chat_completion(
        client,
        "https://models.inference.ai.azure.com/chat/completions",
        body,
    )

    assert payload["choices"][0]["message"]["content"] == "ok"
    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_post_chat_completion_raises_on_non_retryable_400(
    provider: GitHubCopilotProvider,
):
    body = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hello"}]}
    req = httpx.Request(
        "POST", "https://models.inference.ai.azure.com/chat/completions"
    )
    bad_400 = httpx.Response(
        400,
        request=req,
        json={"error": {"message": "invalid api key"}},
    )

    client = AsyncMock()
    client.post = AsyncMock(return_value=bad_400)

    with pytest.raises(httpx.HTTPStatusError):
        await provider._post_chat_completion(
            client,
            "https://models.inference.ai.azure.com/chat/completions",
            body,
        )


def test_compaction_candidates_include_tools_drop(provider: GitHubCopilotProvider):
    body = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": "S" * 30_000},
            {"role": "user", "content": "U" * 40_000},
            {"role": "assistant", "content": "A" * 40_000},
            {"role": "user", "content": "Z" * 40_000},
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "run_terminal",
                    "description": "D" * 90_000,
                    "parameters": {
                        "type": "object",
                        "description": "E" * 90_000,
                        "properties": {
                            "cmd": {"type": "string", "description": "F" * 90_000}
                        },
                    },
                },
            }
        ],
    }

    candidates = provider._compaction_candidates(body)
    assert len(candidates) >= 4

    saw_tools = any(isinstance(c.get("tools"), list) for c in candidates)
    saw_tools_removed = any("tools" not in c for c in candidates)

    assert saw_tools
    assert saw_tools_removed

    # All compacted candidates (except original/raw base at index 0) should respect
    # the total message cap including optional system message.
    for candidate in candidates[1:]:
        msgs = candidate.get("messages")
        if isinstance(msgs, list):
            assert len(msgs) <= _MAX_GITHUB_MESSAGES


def test_build_request_body_normalizes_tool_choice(provider: GitHubCopilotProvider):
    req = MockRequest(tool_choice={"type": "auto"})
    body = provider._build_request_body(req)
    assert body.get("tool_choice") == "auto"

    req_required = MockRequest(tool_choice={"type": "required"})
    body_required = provider._build_request_body(req_required)
    assert body_required.get("tool_choice") == "required"

    req_tool = MockRequest(tool_choice={"type": "tool", "name": "run_terminal"})
    body_tool = provider._build_request_body(req_tool)
    assert body_tool.get("tool_choice") == {
        "type": "function",
        "function": {"name": "run_terminal"},
    }


def test_compaction_candidates_remove_orphan_tool_messages(
    provider: GitHubCopilotProvider,
):
    body = {
        "model": "gpt-4o",
        "messages": [
            {"role": "system", "content": "sys"},
            {"role": "tool", "tool_call_id": "missing", "content": "orphan"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_ok",
                        "type": "function",
                        "function": {"name": "run_terminal", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_ok", "content": "ok"},
            {"role": "user", "content": "continue"},
        ],
    }

    candidates = provider._compaction_candidates(body)
    assert candidates

    for candidate in candidates:
        msgs = candidate.get("messages", [])
        orphan_exists = any(
            isinstance(m, dict)
            and m.get("role") == "tool"
            and m.get("tool_call_id") == "missing"
            for m in msgs
        )
        assert not orphan_exists


def test_build_request_body_caps_max_tokens(provider: GitHubCopilotProvider):
    req = MockRequest(max_tokens=32000)
    body = provider._build_request_body(req)
    assert body["max_tokens"] == 16384

    req_default = MockRequest(max_tokens=None)
    body_default = provider._build_request_body(req_default)
    assert body_default["max_tokens"] == 4096
