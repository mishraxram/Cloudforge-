"""Coding-agent adapter interface.

Ground rules (spec sections 6/8):
- Back up any existing config file before touching it.
- Merge; never clobber unrelated providers/settings/keys.
- Never write a real API key as a literal into a config file: reference an
  environment variable (`{env:ASTRA_CLOUD_API_KEY}`) or emit a shell snippet
  the user exports. Config files get committed; env vars don't.
- State protocol requirements honestly: Claude Code needs Anthropic
  Messages, Codex needs the Responses API, most others take OpenAI Chat
  Completions. Pointing the wrong protocol at an agent "configures" it into
  a guaranteed failure -- adapters report that instead of hiding it.
"""
from __future__ import annotations

import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..config import backup_file

PROVIDER_ID = "astra-cloud"
ENV_VAR = "ASTRA_CLOUD_API_KEY"


@dataclass
class AgentResult:
    agent: str
    config_path: str
    backup_path: str | None = None
    changed: bool = False
    detected_binary: str | None = None
    instructions: list[str] = field(default_factory=list)
    env_snippet: str = ""
    warnings: list[str] = field(default_factory=list)


class CodingAgent(ABC):
    name: str = ""
    display_name: str = ""
    # "openai" | "responses" | "anthropic" | "guided"
    protocol: str = "openai"
    binary: str = ""

    def detect(self) -> str | None:
        return shutil.which(self.binary) if self.binary else None

    def home_config_dir(self) -> str:
        return os.path.expanduser("~")

    @abstractmethod
    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        """Merge provider config. base_url INCLUDES /v1 (OpenAI shape)."""


def backup(path) -> str | None:
    result = backup_file(path)
    return str(result) if result else None


def env_snippet(base_url: str, model_id: str, env_var: str = ENV_VAR) -> str:
    return (
        f"# add to your shell profile / agent launch environment:\n"
        f"export {env_var}='your-local-proxy-or-engine-token'\n"
        f"# endpoint: {base_url}   model: {model_id}"
    )
