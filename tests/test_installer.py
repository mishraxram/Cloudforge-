"""Installer / bootstrap tests (offline; no real downloads or installs).

The end-to-end install smoke tests run separately in CI via the
`installer-smoke` job against a real temporary virtual environment. These
tests lock down the shared Python bootstrap logic, argument forwarding,
core-only fallback and shell entry points without touching the network.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_PATH = ROOT / "scripts" / "bootstrap.py"


def _load_bootstrap():
    spec = importlib.util.spec_from_file_location("cloudforge_bootstrap", BOOTSTRAP_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bootstrap = _load_bootstrap()


def test_bootstrap_help_documents_modes():
    proc = subprocess.run(
        [sys.executable, str(BOOTSTRAP_PATH), "--help"],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    for needle in ("--core", "--extras", "--no-path", "run --", "CLOUDFORGE_HOME"):
        assert needle in proc.stdout


def test_bootstrap_run_from_source_forwards_version():
    proc = subprocess.run(
        [sys.executable, str(BOOTSTRAP_PATH), "run", "--", "version"],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "cloudai" in proc.stdout


def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("CLOUDFORGE_HOME", str(tmp_path / "custom"))
    assert bootstrap.data_dir() == tmp_path / "custom"


def test_main_forwards_install_errors(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "ensure_running_python", lambda: None)

    def boom(_extras, _modify_path):
        raise bootstrap.InstallerError("boom")

    monkeypatch.setattr(bootstrap, "install", boom)
    assert bootstrap.main([]) == 1
    assert "Install failed: boom" in capsys.readouterr().err


def test_main_parses_core_and_forwards_command(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(bootstrap, "ensure_running_python", lambda: None)
    seen = {}

    def fake_install(extras, modify_path):
        seen["extras"] = extras
        seen["modify_path"] = modify_path
        return tmp_path / "venv", False

    def fake_launch(venv_dir, command, branded):
        seen["launch"] = (venv_dir, command, branded)
        return 7

    monkeypatch.setattr(bootstrap, "install", fake_install)
    monkeypatch.setattr(bootstrap, "_launch", fake_launch)
    rc = bootstrap.main(["--core", "--no-path", "doctor", "--config-dir", str(tmp_path)])
    assert rc == 7
    assert seen["extras"] == ""
    assert seen["modify_path"] is False
    assert seen["launch"][1] == ["doctor", "--config-dir", str(tmp_path)]
    assert seen["launch"][2] is False


def test_main_prints_next_steps_for_core_fallback(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(bootstrap, "ensure_running_python", lambda: None)
    monkeypatch.setattr(bootstrap, "install", lambda *_: (tmp_path / "venv", False))
    assert bootstrap.main([]) == 0
    out = capsys.readouterr().out
    assert "cloudai doctor" in out
    assert "cloudai --help" in out
    assert "cloudforge --help" not in out


def test_pip_install_falls_back_to_core_when_extras_fail(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        # First call (with extras) fails; second (core) succeeds.
        rc = 1 if len(calls) == 1 else 0
        return SimpleNamespace(returncode=rc)

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    ok = bootstrap._pip_install(Path("/venv/bin/python"), "cloudforge")
    assert ok is False
    assert len(calls) == 2
    assert f"{ROOT}[cloudforge]" in calls[0]
    assert str(ROOT) in calls[1]


def test_pip_install_returns_true_when_extras_succeed(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    assert bootstrap._pip_install(Path("/venv/bin/python"), "cloudforge") is True
    assert len(calls) == 1
    assert "--no-input" in calls[0]


def _fake_venv(tmp_path):
    bin_dir = tmp_path / ("Scripts" if os.name == "nt" else "bin")
    bin_dir.mkdir(parents=True)
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("cloudai", "cloudforge"):
        (bin_dir / f"{name}{suffix}").write_text("", encoding="utf-8")
    return tmp_path


def test_launch_prefers_cloudai_when_core_only(monkeypatch, tmp_path):
    venv = _fake_venv(tmp_path)
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    rc = bootstrap._launch(venv, ["--version"], branded=False)
    assert rc == 3
    assert Path(seen["cmd"][0]).name == ("cloudai.exe" if os.name == "nt" else "cloudai")
    assert seen["cmd"][1:] == ["--version"]


def test_launch_prefers_cloudforge_when_branded(monkeypatch, tmp_path):
    venv = _fake_venv(tmp_path)
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)
    assert bootstrap._launch(venv, ["doctor"], branded=True) == 0
    assert Path(seen["cmd"][0]).name == ("cloudforge.exe" if os.name == "nt" else "cloudforge")


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell startup files / symlinks")
def test_unix_path_update_is_idempotent(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SHELL", "/bin/bash")
    bin_dir = home / ".local" / "bin"
    bin_dir.mkdir(parents=True)

    rc_path = bootstrap._ensure_unix_path(bin_dir, modify_path=True)
    assert rc_path is not None and rc_path.is_file()
    first = rc_path.read_text(encoding="utf-8")
    assert first.count("# >>> CloudForge PATH >>>") == 1
    assert 'export PATH="$HOME/.local/bin:$PATH"' in first

    rc_path_again = bootstrap._ensure_unix_path(bin_dir, modify_path=True)
    assert rc_path_again == rc_path
    assert rc_path.read_text(encoding="utf-8") == first

    # No modification mode must not create another shell file.
    monkeypatch.setenv("SHELL", "/bin/zsh")
    assert bootstrap._ensure_unix_path(bin_dir, modify_path=False) is None
    assert not (home / ".zshrc").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks")
def test_unix_links_never_overwrite_foreign_file(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    venv = _fake_venv(tmp_path / "venv")
    foreign = home / ".local" / "bin" / "cloudai"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")

    _bin_dir, linked = bootstrap._install_unix_links(venv)
    assert "cloudai" not in linked
    assert "cloudforge" in linked
    assert foreign.read_text(encoding="utf-8").startswith("#!")  # untouched
    assert (home / ".local" / "bin" / "cloudforge").is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="requires bash")
def test_install_sh_help_uses_local_checkout():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    proc = subprocess.run(
        [bash, str(ROOT / "install.sh"), "--help"],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CloudForge installer" in proc.stdout
