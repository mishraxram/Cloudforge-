"""Cline / Roo Code adapters (guided).

Cline and Roo Code run inside VS Code. Their provider settings live in the
VS Code extension's global state (not a plainly editable documented file
across versions), so this adapter is GUIDED by design: it detects the VS
Code settings file, and produces exact copy-paste values for the extension's
provider form (OpenAI Compatible: base URL, API key, model id) rather than
guessing at undocumented storage. This is the "closest reliable alternative"
the spec asks for when direct surgery is unsafe.
"""
from __future__ import annotations

import os
from pathlib import Path

from .base import AgentResult, CodingAgent, env_snippet


def vscode_settings_candidates() -> list[Path]:
    home = Path.home()
    candidates = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            candidates.append(Path(appdata) / "Code" / "User" / "settings.json")
    elif os.uname().sysname == "Darwin" if hasattr(os, "uname") else False:
        candidates.append(home / "Library/Application Support/Code/User/settings.json")
    else:
        candidates.append(home / ".config/Code/User/settings.json")
    return candidates


class ClineAgent(CodingAgent):
    name = "cline"
    display_name = "Cline (VS Code)"
    protocol = "openai"
    binary = ""

    def __init__(self, display_name: str = "Cline (VS Code)", name: str = "cline"):
        self.display_name = display_name
        self.name = name

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        found = [str(p) for p in vscode_settings_candidates() if p.is_file()]
        result = AgentResult(
            agent=self.name,
            config_path=found[0] if found else "(VS Code extension settings UI)",
            env_snippet=env_snippet(base_url, model_id),
            warnings=[
                "Guided adapter: paste these values into the "
                f"{self.display_name} provider settings (API Provider = "
                "'OpenAI Compatible'). No files on disk were modified."
            ],
            instructions=[
                f"Base URL: {base_url.rstrip('/')}",
                "API Key: your local proxy/engine token (from the env snippet)",
                f"Model ID: {model_id}",
                f"Context window: {context_tokens} (set the extension's "
                "max tokens/context accordingly)",
                "Restart the extension/host and send a test prompt.",
            ],
        )
        return result


class RooCodeAgent(ClineAgent):
    name = "roo-code"
    display_name = "Roo Code (VS Code)"

    def __init__(self):
        super().__init__(display_name="Roo Code (VS Code)", name="roo-code")
