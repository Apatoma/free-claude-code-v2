import json
import os
import urllib.request
from pathlib import Path

type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"'))


def fetch_json(url: str, headers: dict[str, str]) -> JsonValue:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def main() -> None:
    load_env(Path(".env"))

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "")
    github_key = os.environ.get("GITHUB_COPILOT_API_KEY", "")

    if openrouter_key:
        data = fetch_json(
            "https://openrouter.ai/api/v1/models",
            {"Authorization": f"Bearer {openrouter_key}"},
        )
        model_data = data.get("data") if isinstance(data, dict) else None
        models = model_data if isinstance(model_data, list) else []
        free_models = [
            m.get("id")
            for m in models
            if isinstance(m, dict) and ":free" in str(m.get("id", ""))
        ]
        print("OPENROUTER_FREE_COUNT", len(free_models))
        print("OPENROUTER_FREE_SAMPLE", free_models[:40])
    else:
        print("OPENROUTER_FREE_COUNT", 0)
        print("OPENROUTER_FREE_SAMPLE", [])

    if github_key:
        try:
            data = fetch_json(
                "https://models.inference.ai.azure.com/models",
                {"Authorization": f"Bearer {github_key}"},
            )
            if isinstance(data, dict):
                model_data = data.get("data")
                models = model_data if isinstance(model_data, list) else []
                gh_models = [m.get("id") for m in models if isinstance(m, dict)]
            elif isinstance(data, list):
                gh_models = [m.get("id") for m in data if isinstance(m, dict)]
            else:
                gh_models = []
            print("GITHUB_MODELS_COUNT", len(gh_models))
            print("GITHUB_MODELS_SAMPLE", gh_models[:60])
        except Exception as exc:
            print("GITHUB_MODELS_ERR", type(exc).__name__, str(exc))
    else:
        print("GITHUB_MODELS_COUNT", 0)
        print("GITHUB_MODELS_SAMPLE", [])


if __name__ == "__main__":
    main()
