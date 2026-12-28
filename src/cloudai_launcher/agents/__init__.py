"""Coding-agent adapter registry."""
from __future__ import annotations

from pathlib import Path

from .aider import AiderAgent
from .base import CodingAgent
from .claude_code import ClaudeCodeAgent
from .cline import ClineAgent, RooCodeAgent
from .codex import CodexAgent
from .continue_adapter import ContinueAgent
from .opencode import OpenCodeAgent

AGENT_NAMES = ["opencode", "aider", "continue", "codex", "claude-code", "cline", "roo-code"]


def get_agent(name: str, *, project_dir: Path | None = None,
              write_secret: bool = False) -> CodingAgent:
    key = name.lower()
    if key == "opencode":
        return OpenCodeAgent()
    if key == "aider":
        return AiderAgent(project_dir)
    if key == "continue":
        return ContinueAgent()
    if key == "codex":
        return CodexAgent()
    if key == "claude-code":
        return ClaudeCodeAgent(write_secret=write_secret)
    if key == "cline":
        return ClineAgent()
    if key == "roo-code":
        return RooCodeAgent()
    raise ValueError(f"Unknown agent {name!r}. Choose one of: {', '.join(AGENT_NAMES)}")


def all_agents() -> list[CodingAgent]:
    return [get_agent(n) for n in AGENT_NAMES]
