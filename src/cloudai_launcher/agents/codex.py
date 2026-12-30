r"""Codex CLI adapter (PROTOCOL-GATED).

Modern Codex CLI is a Responses-API client: `wire_api = "chat"` was removed,
so the endpoint MUST serve POST /v1/responses (check with
`cloudai test-endpoint --responses-probe`). vLLM recent builds, llama.cpp
and SGLang can serve Responses; a plain Chat-Completions-only server will
fail with confusing parse errors. This adapter says so up front.

Config: ~/.codex/config.toml (%USERPROFILE%\.codex\config.toml on Windows)

    model_provider = "astra-cloud"
    model = "<model-id>"
    [model_providers.astra-cloud]
    name = "CloudAI Launcher"
    base_url = "https://host/v1"
    wire_api = "responses"
    env_key = "ASTRA_CLOUD_API_KEY"

Gotchas encoded here: top-level keys go BEFORE the first [table]; never mix
env_key with requires_openai_auth; existing model_provider is preserved
unless force_model.
"""
from __future__ import annotations

import re
from pathlib import Path

from .base import ENV_VAR, PROVIDER_ID, AgentResult, CodingAgent, backup, env_snippet


class CodexAgent(CodingAgent):
    name = "codex"
    display_name = "Codex CLI"
    protocol = "responses"
    binary = "codex"

    def __init__(self, config_path: Path | None = None):
        self._config_path = config_path

    def config_path(self) -> Path:
        if self._config_path:
            return self._config_path
        if Path.home().name == "":
            return Path.home() / ".codex" / "config.toml"
        return Path.home() / ".codex" / "config.toml"

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        path = self.config_path()
        result = AgentResult(
            agent=self.name, config_path=str(path),
            detected_binary=self.detect(),
            env_snippet=env_snippet(base_url, model_id),
            warnings=[
                "Codex requires the Responses API (POST /v1/responses) on the endpoint. Run "
                "`cloudai test-endpoint --responses-probe` first; a "
                "chat-completions-only server will NOT work with Codex.",
            ],
        )
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        result.backup_path = backup(path) if existing else None

        block = (
            f"[model_providers.{PROVIDER_ID}]\n"
            'name = "CloudAI Launcher"\n'
            f'base_url = "{base_url.rstrip("/")}"\n'
            'wire_api = "responses"\n'
            f'env_key = "{ENV_VAR}"\n'
        )
        has_provider = f"[model_providers.{PROVIDER_ID}]" in existing
        has_top_provider = re.search(r"(?m)^model_provider\s*=", existing) is not None
        has_top_model = re.search(r"(?m)^model\s*=", existing) is not None

        text = existing
        if not has_provider:
            if text and not text.endswith("\n"):
                text += "\n"
            text += "\n" + block
        # Insert top-level keys before the first [table] if missing/requested.
        header = ""
        if force_model or not has_top_provider:
            header += f'model_provider = "{PROVIDER_ID}"\n'
        if force_model or not has_top_model:
            header += f'model = "{model_id}"\n'
        if header:
            first_table = text.find("[")
            if first_table == -1:
                text = header + text
            else:
                text = text[:first_table] + header + text[first_table:]
        if has_top_provider and not force_model:
            result.warnings.append(
                "Existing model_provider preserved (pass force to switch Codex to CloudAI)."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        result.changed = True
        result.instructions = [
            f"Export {ENV_VAR} in the shell that launches codex (env_key "
            "names the variable; it does not hold the secret).",
            "Do not combine env_key with requires_openai_auth.",
        ]
        if not result.detected_binary:
            result.warnings.append("codex binary not found on PATH.")
        return result
