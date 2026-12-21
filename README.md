# Free Claude Code

Use Claude Code CLI or VS Code extension with provider-backed models through a local Anthropic-compatible proxy.

![Python](https://img.shields.io/badge/python-3.14-3776ab?style=for-the-badge&logo=python&logoColor=white)
![Ruff](https://img.shields.io/badge/lint-ruff-f5a623?style=for-the-badge)
![Pytest](https://img.shields.io/badge/tests-pytest-00c0ff?style=for-the-badge)
![License](https://img.shields.io/badge/license-MIT-yellow?style=for-the-badge)

<p align="center">
	<img src="pic.png" alt="Free Claude Code demo" width="760" />
</p>

## What This Project Does

Free Claude Code is a FastAPI proxy that translates Claude/Anthropic requests to provider APIs.

Supported providers:
- NVIDIA NIM
- OpenRouter
- GitHub Copilot
- LM Studio (local)
- llama.cpp (local)

Core capabilities:
- Per-model routing (`MODEL_OPUS`, `MODEL_SONNET`, `MODEL_HAIKU`, `MODEL` fallback)
- SSE streaming compatible with Claude tooling
- Optional request optimizations for low-value internal probes
- Optional Discord/Telegram remote control
- Optional voice transcription backends

## Quick Start

### 1. Requirements

- Python 3.14.4 (stable; `uv` uses the version pinned in `.python-version`)
- `uv`
- Claude Code CLI installed

Install `uv`:

```bash
# Recommended installer
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows (PowerShell alternative):

```powershell
irm https://astral.sh/uv/install.ps1 | iex
```

### 2. Clone and configure

```bash
git clone https://github.com/Apatoma/free-claude-code-v2.git
cd free-claude-code-v2
cp .env.example .env
```

Edit `.env` and set at least one provider key (unless using local-only providers).

### 3. Start server

```bash
uv run uvicorn server:app --host 0.0.0.0 --port 8082
```

### 4. Point Claude to the proxy

Bash:

```bash
ANTHROPIC_BASE_URL="http://localhost:8082" \
ANTHROPIC_AUTH_TOKEN="your-local-token" \
claude
```

PowerShell:

```powershell
$env:ANTHROPIC_BASE_URL = "http://localhost:8082"
$env:ANTHROPIC_AUTH_TOKEN = "your-local-token"
claude
```

## Provider Configuration

Model values must use this format:

```text
provider_prefix/model_name
```

Valid prefixes:
- `nvidia_nim/...`
- `open_router/...`
- `github_copilot/...`
- `lmstudio/...`
- `llamacpp/...`

Example:

```dotenv
MODEL_OPUS="open_router/deepseek/deepseek-r1-0528:free"
MODEL_SONNET="nvidia_nim/moonshotai/kimi-k2.5"
MODEL_HAIKU="lmstudio/unsloth/GLM-4.7-Flash-GGUF"
MODEL="open_router/stepfun/step-3.5-flash:free"
```

## Security Notes (Important)

- Never commit `.env`.
- Keep API keys only in local environment variables or local `.env`.
- Use `ANTHROPIC_AUTH_TOKEN` when exposing the proxy beyond localhost.
- Rotate any credential immediately if you suspect accidental exposure.
- Before pushing, scan for secrets:

```bash
git grep -n -I "API_KEY\|TOKEN\|SECRET\|PRIVATE KEY"
```

## Messaging (Optional)

Set messaging platform in `.env`:

- `MESSAGING_PLATFORM="discord"`
- `MESSAGING_PLATFORM="telegram"`

Minimum Discord variables:
- `DISCORD_BOT_TOKEN`
- `ALLOWED_DISCORD_CHANNELS`

Minimum Telegram variables:
- `TELEGRAM_BOT_TOKEN`
- `ALLOWED_TELEGRAM_USER_ID`

## Voice Notes (Optional)

Install extras:

```bash
uv sync --extra voice_local
uv sync --extra voice
```

Then configure:
- `VOICE_NOTE_ENABLED`
- `WHISPER_DEVICE`
- `WHISPER_MODEL`

## Development

Run checks in this order:

```bash
uv run ruff format
uv run ruff check
uv run ty check
uv run pytest
```

## Project Structure

```text
free-claude-code/
├── server.py
├── api/
├── cli/
├── config/
├── messaging/
├── providers/
├── scripts/
└── tests/
```

## Useful Scripts

- `scripts/claude-auto.ps1`: boots proxy if needed and launches Claude with configured env vars.
- `scripts/_list_models.py`: lists provider model availability.
- `scripts/_huge_payload_test.ps1`: stress test for large payload handling.

## Troubleshooting

- If provider requests fail, verify corresponding key in `.env`.
- If Claude cannot connect, verify `ANTHROPIC_BASE_URL` and server health endpoint (`/health`).
- If streaming appears stuck, reduce concurrency and check timeouts (`HTTP_*_TIMEOUT`).

## Contributing

1. Create a branch from `main`.
2. Keep changes focused.
3. Run full checks before commit.
4. Open a pull request with test notes.

## License

MIT. See `LICENSE`.
