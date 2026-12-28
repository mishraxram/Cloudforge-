"""Aider adapter.

Aider talks to OpenAI-compatible endpoints via LiteLLM: the model name needs
an `openai/` prefix, the base URL goes in `.aider.conf.yml` (or
OPENAI_API_BASE), and the key comes from OPENAI_API_KEY.

⚠️  OPENAI_API_KEY is shared with the real OpenAI API -- setting it to your
cloud-proxy token shadows your genuine OpenAI key in any shell that exports
it. The adapter therefore writes only model + api-base into
.aider.conf.yml and returns the env export as an instruction (scoped to the
terminal where you run Aider), instead of silently exporting anything.
"""
from __future__ import annotations

from pathlib import Path

from .base import AgentResult, CodingAgent, backup


class AiderAgent(CodingAgent):
    name = "aider"
    display_name = "Aider"
    protocol = "openai"
    binary = "aider"

    def __init__(self, project_dir: Path | None = None):
        self._project_dir = project_dir or Path.cwd()

    def config_path(self) -> Path:
        return self._project_dir / ".aider.conf.yml"

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        path = self.config_path()
        result = AgentResult(
            agent=self.name, config_path=str(path),
            detected_binary=self.detect(),
            env_snippet=(
                "# in the SAME terminal where you run aider:\n"
                "export OPENAI_API_KEY='your-local-proxy-or-engine-token'\n"
                "# (this shadows any real OpenAI key in that shell only)"
            ),
        )
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        result.backup_path = backup(path) if existing else None
        lines = existing.splitlines()
        def upsert(key: str, value: str) -> None:
            for i, line in enumerate(lines):
                if line.startswith(f"{key}:"):
                    lines[i] = f"{key}: {value}"
                    return
            lines.append(f"{key}: {value}")

        upsert("model", f"openai/{model_id}")
        upsert("openai-api-base", base_url.rstrip("/"))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result.changed = True
        result.instructions = [
            "Run aider from the project directory containing .aider.conf.yml, "
            "with OPENAI_API_KEY exported to your proxy/engine token.",
            "Without the openai/ prefix Aider will not use this endpoint.",
        ]
        if not result.detected_binary:
            result.warnings.append("aider binary not found on PATH (pip install aider-chat).")
        return result
