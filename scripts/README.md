# Scripts

Utility scripts for local operations and diagnostics.

## Files

### `claude-auto.ps1`

Starts the proxy server if needed, waits for health, then launches Claude with `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` set.

Usage:

```powershell
./scripts/claude-auto.ps1
./scripts/claude-auto.ps1 -Port 8082 -AuthToken "your-local-token"
```

### `_list_models.py`

Reads local `.env` values and queries provider model catalogs (OpenRouter and GitHub Copilot endpoint) for quick model visibility checks.

Usage:

```bash
uv run python scripts/_list_models.py
```

### `_huge_payload_test.ps1`

Sends a large payload to `/v1/messages` to validate robustness around request size and parser handling.

Usage:

```powershell
./scripts/_huge_payload_test.ps1
```

## Notes

- Keep secrets in `.env`, never hardcode them in scripts.
- Scripts prefixed with `_` are primarily for diagnostics/internal testing.
