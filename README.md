# Free Claude Code Proxy

[![Python](https://img.shields.io/badge/python-3.14-blue.svg)](https://www.python.org/)
[![uv](https://img.shields.io/badge/package%20manager-uv-6e56cf.svg)](https://github.com/astral-sh/uv)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Style](https://img.shields.io/badge/style-ruff-black.svg)](https://github.com/astral-sh/ruff)
[![Tests](https://img.shields.io/badge/tests-pytest-0a9edc.svg)](https://pytest.org)

Production-ready Anthropic-compatible proxy for Claude Code and VS Code.

Route Claude traffic to multiple backends with model-level mapping:
- NVIDIA NIM
- OpenRouter
- GitHub Models (via GitHub token)
- LM Studio
- llama.cpp

## Why this project

- Drop-in replacement for Anthropic API endpoints used by Claude tools
- Per-model provider routing (Opus, Sonnet, Haiku can go to different backends)
- Streaming SSE responses in Anthropic format
- Request optimization and token counting
- Built-in provider rate limiting and retry behavior

## Architecture

Claude client -> Anthropic-compatible API routes -> Provider adapter -> Backend model API

The server accepts Anthropic-style requests and adapts payloads to OpenAI-compatible APIs while preserving streaming behavior.

## Supported providers

| Prefix | Backend |
|---|---|
| nvidia_nim/... | NVIDIA NIM |
| open_router/... | OpenRouter |
| github_copilot/... | GitHub Models endpoint |
| lmstudio/... | LM Studio local server |
| llamacpp/... | llama.cpp server |

## Quick start

1. Clone and install dependencies

PowerShell:

git clone <YOUR_REPO_URL>
cd free-claude-code
uv sync

2. Create config

Copy .env.example to .env and set your keys.

3. Start proxy

uv run uvicorn server:app --host 127.0.0.1 --port 8082

4. Run Claude against the proxy

PowerShell:

$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:8082"
$env:ANTHROPIC_AUTH_TOKEN = "freecc"
claude

## One-command launcher (Windows)

This repo includes:
- scripts/claude-auto.ps1

It will:
- Ensure the proxy is running
- Wait for /health
- Export required env vars
- Launch Claude

Usage:

powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\claude-auto.ps1

Optional test mode:

powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\claude-auto.ps1 -NoClaude

## Example model mapping

In .env:

MODEL_OPUS="open_router/deepseek/deepseek-r1-0528:free"
MODEL_SONNET="github_copilot/gpt-5.3-codex"
MODEL_HAIKU="open_router/arcee-ai/trinity-large-preview:free"
MODEL="open_router/arcee-ai/trinity-large-preview:free"

Note:
If a requested Codex alias is not available in your GitHub account, provider fallback is applied automatically.

## Security and publishing checklist

Before publishing your fork:
- Keep .env out of git
- Verify all API keys are empty in .env.example and config/env.example
- Run a secret scan (for ghp_, sk-, nvapi-, tokens)
- Remove private URLs, usernames, internal docs, and local paths

## Development

Run checks:

uv run ruff format
uv run ruff check
uv run ty check
uv run pytest

## License

MIT. See LICENSE.
