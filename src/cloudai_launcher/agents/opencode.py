"""OpenCode adapter.

Config: ~/.config/opencode/opencode.json (global) or ./opencode.json
(project). Custom provider shape (1.x, also read by 2.x per research):

    {"$schema": "https://opencode.ai/config.json",
     "provider": {"astra-cloud": {
        "npm": "@ai-sdk/openai-compatible",
        "name": "CloudAI Launcher",
        "options": {"baseURL": "https://host/v1",
                    "apiKey": "{env:ASTRA_CLOUD_API_KEY}"},
        "models": {"<model-id>": {"name": "...",
                    "limit": {"context": N, "output": M}}}}}}

- The key is an env-var reference, never a literal.
- Existing providers/models are preserved; only our provider block and
  (with force_model) the default model change.
- Restart OpenCode after editing; `/models` should list our model.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .base import PROVIDER_ID, ENV_VAR, AgentResult, CodingAgent, backup, env_snippet


def default_opencode_config() -> Path:
    override = os.environ.get("OPENCODE_CONFIG")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    if os.name == "nt":
        # OpenCode honours XDG-style paths via its installers; fall back to
        # %USERPROFILE%\.config\opencode as documented for Windows installs.
        base = Path.home() / ".config"
    return base / "opencode" / "opencode.json"


class OpenCodeAgent(CodingAgent):
    name = "opencode"
    display_name = "OpenCode"
    protocol = "openai"
    binary = "opencode"

    def __init__(self, config_path: Path | None = None):
        self._config_path = config_path

    def config_path(self) -> Path:
        return self._config_path or default_opencode_config()

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        path = self.config_path()
        result = AgentResult(agent=self.name, config_path=str(path),
                             detected_binary=self.detect(),
                             env_snippet=env_snippet(base_url, model_id))
        data: dict = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                result.warnings.append(
                    f"Existing {path} is not valid JSON ({exc}); refusing to "
                    "rewrite it. Fix or move it, then re-run."
                )
                return result
            result.backup_path = backup(path)
        providers = data.setdefault("provider", {})
        if not isinstance(providers, dict):
            result.warnings.append('"provider" in existing config is not an object; refusing.')
            return result
        providers[PROVIDER_ID] = {
            "npm": "@ai-sdk/openai-compatible",
            "name": "CloudAI Launcher",
            "options": {
                "baseURL": base_url.rstrip("/"),
                "apiKey": "{env:%s}" % ENV_VAR,
            },
            "models": {
                model_id: {
                    "name": model_id,
                    "limit": {"context": int(context_tokens), "output": 16384},
                }
            },
        }
        if force_model or "model" not in data:
            data["model"] = f"{PROVIDER_ID}/{model_id}"
        data.setdefault("$schema", "https://opencode.ai/config.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result.changed = True
        result.instructions = [
            f"Export {ENV_VAR} in the shell that launches OpenCode "
            "(see env snippet; the token is NOT stored in this file).",
            "Restart OpenCode completely, then run /models and select "
            f"{PROVIDER_ID}/{model_id}.",
        ]
        if not result.detected_binary:
            result.warnings.append(
                "opencode binary not found on PATH. Install it, then run "
                "`cloudai test-endpoint --base-url <endpoint> --model <id>`."
            )
        return result
