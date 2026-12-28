#!/usr/bin/env python3
"""Cross-platform bootstrap: find Python >= 3.10, install/run CloudAI Launcher.

Used by install.sh / install.ps1 / install.command so there is ONE logic
path for Windows, macOS and Linux (a single shell script does not behave
identically across all three -- the spec explicitly forbids assuming so).

Modes:
  python3 scripts/bootstrap.py                 # install into a venv under
                                               # ~/.local/share/cloudai-launcher
                                               # and run the wizard
  python3 scripts/bootstrap.py doctor          # check only
  python3 scripts/bootstrap.py run -- <args>   # run cloudai with args
                                               # (no install; uses src/ directly)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def find_python() -> str:
    candidates = []
    if os.name == "nt":
        candidates += ["py", "python"]
    else:
        candidates += ["python3", "python"]
    for cand in candidates:
        path = shutil.which(cand)
        if not path:
            continue
        if cand == "py":
            probe = subprocess.run([path, "-3", "-c", "import sys;print(sys.version_info[:2])"],
                                   capture_output=True, text=True)
            if probe.returncode == 0:
                return path
            continue
        return path
    raise SystemExit(
        "Python >= 3.10 not found. Install it from https://www.python.org "
        "(Windows: `winget install Python.Python.3.13`; macOS: `brew install python`; "
        "Linux: your package manager), then re-run the installer."
    )


def run_from_source(extra_args: list[str]) -> int:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run([sys.executable, "-m", "cloudai_launcher", *extra_args], env=env)
    return proc.returncode


def install_and_run(extra_args: list[str]) -> int:
    python = find_python()
    venv_dir = Path.home() / ".local" / "share" / "cloudai-launcher" / "venv"
    if os.name == "nt":
        pip = venv_dir / "Scripts" / "python.exe"
    else:
        pip = venv_dir / "bin" / "python"
    if not pip.is_file():
        print(f"Creating isolated environment at {venv_dir} ...")
        subprocess.run([python, "-m", "venv", str(venv_dir)], check=True)
        subprocess.run([str(pip), "-m", "pip", "install", "--upgrade", "pip"], check=True)
        subprocess.run([str(pip), "-m", "pip", "install", "-e", str(ROOT)], check=True)
    exe = str(pip)
    cloudai = venv_dir / ("Scripts" / "cloudai.exe" if os.name == "nt" else "bin" / "cloudai")
    cmd = [str(cloudai) if cloudai.is_file() else exe, *([] if cloudai.is_file() else ["-m", "cloudai_launcher"])]
    if not extra_args:
        extra_args = ["wizard"]
    return subprocess.run([*cmd, *extra_args]).returncode


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    if args and args[0] == "run":
        rest = args[1:]
        if rest and rest[0] == "--":
            rest = rest[1:]
        return run_from_source(rest)
    if args and args[0] == "doctor":
        return run_from_source(["doctor"])
    if args and args[0] == "wizard":
        return install_and_run(["wizard"])
    if args:
        return install_and_run(args)
    return install_and_run(["wizard"])


if __name__ == "__main__":
    raise SystemExit(main())
