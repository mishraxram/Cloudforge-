"""Local compatibility / readiness checks (`cloudai doctor`)."""
from __future__ import annotations

import platform
import shutil
import sys
from pathlib import Path

from . import __version__
from .agents import all_agents
from .credentials import default_config_dir
from .providers import all_providers


def run_doctor(config_dir: Path | None = None) -> dict:
    config_dir = config_dir or default_config_dir()
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str):
        checks.append({"name": name, "ok": ok, "detail": detail})

    add("python", sys.version_info >= (3, 10),
        f"{sys.version.split()[0]} on {platform.system()} {platform.machine()} "
        f"(CloudAI Launcher {__version__})")
    add("git", shutil.which("git") is not None,
        shutil.which("git") or "not found (needed to clone/update the repo)")
    add("ssh", shutil.which("ssh") is not None,
        shutil.which("ssh") or "not found (needed for tunnels + remote setup)")
    add("config_dir", True, f"{config_dir} (exists={config_dir.is_dir()})")

    for provider in all_providers(config_dir):
        try:
            ok, detail = provider.is_authenticated()
        except Exception as exc:
            ok, detail = False, str(exc)
        checks.append({
            "name": f"provider:{provider.name}",
            "ok": ok,
            "detail": f"{provider.info.display_name} -- {detail}",
            "automation": provider.info.automation,
        })

    for agent in all_agents():
        binary = agent.detect()
        if binary:
            detail = f"{agent.display_name} binary: {binary}"
        elif agent.name in ("continue", "cline", "roo-code"):
            detail = (f"{agent.display_name}: IDE extension -- configured in "
                      "its own UI; no PATH binary expected")
        else:
            detail = f"{agent.display_name} binary not found (not installed)"
        checks.append({
            "name": f"agent:{agent.name}",
            "ok": binary is not None or agent.name in ("continue", "cline", "roo-code"),
            "detail": detail,
            "protocol": agent.protocol,
        })
    return {"checks": checks, "ok": all(c["ok"] for c in checks if not c["name"].startswith("agent:"))}
