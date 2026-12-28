"""Continue (VS Code / JetBrains) adapter.

Continue reads ~/.continue/config.yaml with a `models:` list. Entries for
OpenAI-compatible endpoints use provider: openai + apiBase. The apiKey field
accepts an env-var reference in recent Continue versions; when PyYAML is not
available (or the apiKey env form is uncertain for your version) we emit a
snippet file with a placeholder for the user to merge manually instead of
guessing and corrupting their config.
"""
from __future__ import annotations

import os
from pathlib import Path

from .base import PROVIDER_ID, ENV_VAR, AgentResult, CodingAgent, backup, env_snippet


class ContinueAgent(CodingAgent):
    name = "continue"
    display_name = "Continue"
    protocol = "openai"
    binary = ""  # IDE extension; no reliable CLI binary to detect

    def __init__(self, config_path: Path | None = None):
        self._config_path = config_path

    def config_path(self) -> Path:
        if self._config_path:
            return self._config_path
        return Path.home() / ".continue" / "config.yaml"

    def _snippet(self, base_url: str, model_id: str) -> str:
        return (
            "# --- CloudAI Launcher model entry for ~/.continue/config.yaml ---\n"
            "models:\n"
            f"  - name: CloudAI ({PROVIDER_ID})\n"
            "    provider: openai\n"
            f"    model: {model_id}\n"
            f"    apiBase: {base_url.rstrip('/')}\n"
            f"    apiKey: ${{{ENV_VAR}}}\n"
            "    # autocomplete needs its own (usually smaller/faster) model;\n"
            "    # the chat model above is what this launcher configured.\n"
        )

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        path = self.config_path()
        result = AgentResult(agent=self.name, config_path=str(path),
                             env_snippet=env_snippet(base_url, model_id))
        snippet = self._snippet(base_url, model_id)
        try:
            import yaml  # optional dependency
        except ImportError:
            yaml = None

        if yaml is None or not path.is_file():
            snippet_path = path.with_name("config.yaml.cloudai-snippet.yaml")
            snippet_path.parent.mkdir(parents=True, exist_ok=True)
            snippet_path.write_text(snippet, encoding="utf-8")
            result.config_path = str(snippet_path)
            result.warnings.append(
                "PyYAML unavailable or no existing config.yaml: wrote a "
                "snippet to merge manually (contents shown in `cloudai agents`)."
            )
            result.instructions = [f"Merge {snippet_path} into {path}, then reload Continue."]
            return result

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        result.backup_path = backup(path)
        models = data.get("models") or []
        models = [m for m in models if not (isinstance(m, dict) and m.get("model") == model_id and m.get("apiBase") == base_url.rstrip("/"))]
        models.append({
            "name": f"CloudAI ({PROVIDER_ID})",
            "provider": "openai",
            "model": model_id,
            "apiBase": base_url.rstrip("/"),
            "apiKey": "${%s}" % ENV_VAR,
        })
        data["models"] = models
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        result.changed = True
        result.instructions = [
            f"Export {ENV_VAR} for your IDE process, reload Continue, and "
            "select the CloudAI model in the chat model picker.",
        ]
        return result
