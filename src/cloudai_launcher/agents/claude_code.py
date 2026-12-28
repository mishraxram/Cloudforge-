"""Claude Code adapter (PROTOCOL-GATED + secret-safe by default).

Claude Code speaks the Anthropic Messages API: it POSTs /v1/messages on the
bare origin (ANTHROPIC_BASE_URL has NO /v1 -- adding one yields
/v1/v1/messages 404s). A typical Ollama/vLLM OpenAI endpoint therefore does
NOT work directly; you need an endpoint that also serves Messages
(llama.cpp / newer Ollama / vLLM builds do; otherwise put a translator such
as LiteLLM in front). Run `cloudai test-endpoint --anthropic-probe`.

Secret handling: ~/.claude/settings.json `env` values are LITERALS, so
writing the token there puts a secret in a file editors love to sync. By
default this adapter writes NOTHING to settings.json and instead returns a
shell snippet. Pass write_secret=True only with explicit user approval.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .base import AgentResult, CodingAgent, backup


def anthropic_origin(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


class ClaudeCodeAgent(CodingAgent):
    name = "claude-code"
    display_name = "Claude Code"
    protocol = "anthropic"
    binary = "claude"

    def __init__(self, config_path: Path | None = None, write_secret: bool = False):
        self._config_path = config_path
        self.write_secret = write_secret

    def config_path(self) -> Path:
        return self._config_path or (Path.home() / ".claude" / "settings.json")

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        origin = anthropic_origin(base_url)
        result = AgentResult(
            agent=self.name, config_path=str(self.config_path()),
            detected_binary=self.detect(),
            env_snippet=(
                "# export in the shell that launches `claude` (preferred):\n"
                f"export ANTHROPIC_BASE_URL='{origin}'\n"
                "export ANTHROPIC_AUTH_TOKEN='your-local-proxy-or-engine-token'\n"
                f"export ANTHROPIC_MODEL='{model_id}'\n"
                f"export ANTHROPIC_SMALL_FAST_MODEL='{model_id}'"
            ),
            warnings=[
                "Claude Code needs POST /v1/messages (Anthropic shape) on "
                "the endpoint -- verify with --anthropic-probe. An "
                "OpenAI-chat-only endpoint will fail; use a Messages-"
                "capable engine build or a LiteLLM translator.",
                "ANTHROPIC_BASE_URL takes the bare origin WITHOUT /v1.",
            ],
        )
        if not self.write_secret:
            result.instructions = [
                "No files changed (secret-safe default). Export the env "
                "snippet, start a NEW shell, run `claude`, then /status "
                "should show your base URL.",
                "settings.json env block overrides shell env vars of the "
                "same name -- check there first if values look stale.",
            ]
            return result

        path = self.config_path()
        token_env = (os.environ.get("CLOUDFORGE_API_KEY")
                         or os.environ.get("ASTRA_CLOUD_API_KEY", ""))
        if not token_env:
            result.warnings.append(
                "write_secret requested but neither CLOUDFORGE_API_KEY nor legacy ASTRA_CLOUD_API_KEY is set "
                "in the environment; refusing to write an empty token."
            )
            return result
        data: dict = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                result.warnings.append(f"Existing settings.json is invalid JSON ({exc}); refusing.")
                return result
            result.backup_path = backup(path)
        env = data.setdefault("env", {})
        env["ANTHROPIC_BASE_URL"] = origin
        env["ANTHROPIC_AUTH_TOKEN"] = token_env
        env["ANTHROPIC_MODEL"] = model_id
        env["ANTHROPIC_SMALL_FAST_MODEL"] = model_id
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        result.changed = True
        result.warnings.append(
            "Token written literally into settings.json (0600). Prefer the "
            "shell-env path; rotate the token if this file is ever shared."
        )
        result.instructions = ["Restart Claude Code; run /status to confirm."]
        return result
