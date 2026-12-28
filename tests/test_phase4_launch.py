"""Phase 4: existing-agent adapters + launch (no native agent, no shell strings).

- OpenCode adapter: writes current V2 schema, migrates simple V1 entries
  reversibly (backup preserved), leaves unsafe entries untouched in the
  legacy block, never writes literal secrets.
- Launcher: refuses unless deployment is `ready` AND a fresh probe passes;
  forwards argv unchanged (list argv, no shell); propagates exit codes;
  always terminates a session tunnel; signals forwarded.
- setup_flow protocol gating: Codex/Claude Code are skipped with an
  explicit reason when the endpoint lacks their protocol; state still
  `ready` (gate is per-agent). failed != ready.
"""
import json
import subprocess

import pytest

from cloudai_launcher import launcher
from cloudai_launcher.agents.opencode import OpenCodeAgent
from cloudai_launcher.config import AppConfig, load_config, save_config
from cloudai_launcher.errors import CloudAILaunchError
from cloudai_launcher.setup_flow import SetupRequest, run_setup

BASE = "http://127.0.0.1:4000/v1"
MODEL = "qwen3-coder:30b"


# ---------------------------------------------------------------- OpenCode
def test_opencode_writes_v2_schema(tmp_path):
    path = tmp_path / "opencode.json"
    res = OpenCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    assert res.changed
    data = json.loads(path.read_text())
    block = data["providers"]["astra-cloud"]
    assert block["package"] == "@opencode/ai/providers/openai-compatible"
    assert block["env"] == ["CLOUDFORGE_API_KEY"]
    assert block["settings"] == {"baseURL": BASE}
    assert block["models"][MODEL]["limit"]["context"] == 32768
    assert "npm" not in block and "options" not in block
    assert data["model"] == f"astra-cloud/{MODEL}"


def test_opencode_migrates_v1_reversibly(tmp_path):
    path = tmp_path / "opencode.json"
    original = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "other": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Other",
                "options": {"baseURL": "http://127.0.0.1:9999/v1",
                            "apiKey": "{env:OTHER_KEY}"},
                "models": {"m1": {"name": "M1"}},
            },
            "astra-cloud": {  # our old V1 entry: replaced in V2, not migrated
                "npm": "@ai-sdk/openai-compatible",
                "options": {"baseURL": "http://old:1234/v1",
                            "apiKey": "{env:ASTRA_CLOUD_API_KEY}"},
            },
        },
        "theme": "dark",
    }
    path.write_text(json.dumps(original))
    res = OpenCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    assert res.changed and res.backup_path
    # Reversible: backup holds the exact original bytes.
    assert json.loads(open(res.backup_path).read()) == original

    data = json.loads(path.read_text())
    assert data["theme"] == "dark"
    assert "provider" not in data  # fully migrated
    other = data["providers"]["other"]
    assert other["package"] == "@opencode/ai/providers/openai-compatible"
    assert other["env"] == ["OTHER_KEY"]
    assert other["settings"]["baseURL"] == "http://127.0.0.1:9999/v1"
    assert other["models"] == {"m1": {"name": "M1"}}
    assert data["providers"]["astra-cloud"]["settings"]["baseURL"] == BASE
    assert any("Migrated legacy V1" in w for w in res.warnings)


def test_opencode_leaves_unsafe_v1_entry_untouched(tmp_path):
    path = tmp_path / "opencode.json"
    original = {
        "provider": {
            "weird": {  # literal key + unknown field: do not guess, do not move
                "npm": "@ai-sdk/openai-compatible",
                "options": {"baseURL": "http://x/v1", "apiKey": "sk-live-123"},
                "headers": {"X-Tenant": "t"},
            },
        },
    }
    path.write_text(json.dumps(original))
    res = OpenCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    data = json.loads(path.read_text())
    assert data["provider"]["weird"]["options"]["apiKey"] == "sk-live-123"
    assert "weird" not in data["providers"]
    assert any("Left legacy V1" in w for w in res.warnings)
    # Our block still written in V2.
    assert data["providers"]["astra-cloud"]["env"] == ["CLOUDFORGE_API_KEY"]


def test_opencode_v2_existing_config_preserved(tmp_path):
    path = tmp_path / "opencode.json"
    path.write_text(json.dumps({
        "providers": {"acme": {"package": "@opencode/ai/providers/openai-compatible",
                               "settings": {"baseURL": "https://acme/v1"}}},
        "model": "acme/coder",
    }))
    res = OpenCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    data = json.loads(path.read_text())
    assert data["providers"]["acme"]["settings"]["baseURL"] == "https://acme/v1"
    assert data["model"] == "acme/coder"  # preserved without force


# ---------------------------------------------------------------- launcher
class _FakeChild:
    def __init__(self, rc=0):
        self._rc = rc
        self.sent: list = []
        self.killed = False

    def wait(self, timeout=None):
        return self._rc

    def poll(self):
        return self._rc

    def send_signal(self, signum):
        self.sent.append(signum)

    def kill(self):
        self.killed = True


def _save_ready(tmp_path, state="ready"):
    cfg_dir = tmp_path / "cfg"
    cfg = AppConfig(provider="mock", instance_id="i-1",
                    endpoint=BASE, model_id=MODEL, deployment_state=state)
    save_config(cfg, cfg_dir)
    return cfg_dir


def _fake_agent(monkeypatch, name="opencode", binary="opencode"):
    class _A:
        display_name = name.title()
        binary = "definitely-not-a-real-binary-xyz"

        def detect(self):
            return "/usr/bin/" + binary

    monkeypatch.setattr(launcher, "get_agent", lambda n: _A())
    return _A()


def test_run_command_argv_forwarding_both_clis(tmp_path, monkeypatch):
    """`run opencode -- -p 'hi there'` forwards verbatim on BOTH CLIs."""
    import os as _os
    import subprocess as _sp
    import sys as _sys

    _save_ready(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "opencode"
    if _os.name == "posix":
        fake.write_text("#!/bin/sh\necho \"argv:$@\"\nexit 5\n")
        fake.chmod(0o755)
    else:  # Windows: .cmd shim (shutil.which honours PATHEXT)
        # Use %* to preserve original argv without extra quoting
        (bindir / "opencode.cmd").write_text(
            "@echo off\r\necho argv:%*\r\nexit /b 5\r\n", encoding="utf-8")
    env = dict(_os.environ)
    env["PATH"] = str(bindir) + _os.pathsep + env.get("PATH", "")
    from pathlib import Path as _P
    env["PYTHONPATH"] = str(_P(__file__).resolve().parents[1] / "src")

    for mod in (["-m", "cloudai_launcher"], ["-m", "cloudai_launcher.cloudforge_cli"]):
        out = _sp.run(
            [_sys.executable, *mod, "run", "opencode",
             "--config-dir", str(tmp_path / "cfg"), "--skip-probe",
             "--", "-p", "hello world", "--model", "x/y"],
            capture_output=True, text=True, env=env, timeout=60)
        assert out.returncode == 5, (mod, out.stdout, out.stderr)  # exit propagated
        # Windows .cmd may add quotes around args; check both forms
        expected = "argv:-p hello world --model x/y"
        expected_win = 'argv:-p "hello world" --model x/y'
        assert expected in out.stdout or expected_win in out.stdout, \
            (mod, out.stdout)


def test_launch_requires_ready_state(tmp_path):
    cfg_dir = _save_ready(tmp_path, state="failed")
    with pytest.raises(CloudAILaunchError, match="not 'ready'"):
        launcher.launch_agent("opencode", [], config_dir=cfg_dir,
                              probe_fn=lambda *a, **k: {"ok": True})


def test_launch_requires_fresh_probe_ok(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)
    _fake_agent(monkeypatch)
    spawned = []
    with pytest.raises(CloudAILaunchError, match="not reachable"):
        launcher.launch_agent(
            "opencode", [], config_dir=cfg_dir,
            probe_fn=lambda *a, **k: {"ok": False},
            popen_factory=lambda argv, env=None: spawned.append(argv))
    assert spawned == []  # agent never started against a dead endpoint


def test_launch_forwards_argv_and_propagates_exit_code(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)
    _fake_agent(monkeypatch)
    seen = {}

    def fake_popen(argv, env=None):
        seen["argv"] = argv
        seen["env"] = env
        return _FakeChild(rc=7)

    rc = launcher.launch_agent(
        "opencode", ["--model", "astra-cloud/x", "-p", "hello world"],
        config_dir=cfg_dir,
        env_overrides={"ASTRA_CLOUD_API_KEY": "tok"},
        probe_fn=lambda *a, **k: {"ok": True},
        popen_factory=fake_popen)
    assert rc == 7  # exit code propagated verbatim
    # argv forwarded unchanged as a LIST (no shell string anywhere).
    assert seen["argv"] == ["/usr/bin/opencode", "--model",
                            "astra-cloud/x", "-p", "hello world"]
    assert seen["env"]["ASTRA_CLOUD_API_KEY"] == "tok"


def test_launch_signal_death_normalized(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)
    _fake_agent(monkeypatch)
    rc = launcher.launch_agent(
        "opencode", [], config_dir=cfg_dir, skip_probe=True,
        popen_factory=lambda argv, env=None: _FakeChild(rc=-2))
    assert rc == 130  # 128 + SIGINT


def test_launch_terminates_tunnel_on_exit(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)
    _fake_agent(monkeypatch)

    class _Tunnel:
        terminated = False

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    tun = _Tunnel()
    rc = launcher.launch_agent(
        "opencode", [], config_dir=cfg_dir, skip_probe=True,
        tunnel={"host": "h"}, start_tunnel_fn=lambda **kw: tun,
        popen_factory=lambda argv, env=None: _FakeChild(rc=0))
    assert rc == 0 and tun.terminated


def test_launch_refuses_missing_binary(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)

    class _A:
        display_name = "OpenCode"
        binary = "opencode"

        def detect(self):
            return None

    monkeypatch.setattr(launcher, "get_agent", lambda n: _A())
    with pytest.raises(CloudAILaunchError, match="not found on PATH"):
        launcher.launch_agent("opencode", [], config_dir=cfg_dir,
                              probe_fn=lambda *a, **k: {"ok": True})


def test_launch_real_subprocess_no_shell(tmp_path, monkeypatch):
    """End-to-end with a real process: argv list reaches the child intact."""
    import shutil as _sh

    cfg_dir = _save_ready(tmp_path)
    py = _sh.which("python3") or _sh.which("python")
    if not py:
        pytest.skip("no python3 on PATH")

    class _A:
        display_name = "Fake"
        binary = "fake"

        def detect(self):
            return py

    monkeypatch.setattr(launcher, "get_agent", lambda n: _A())
    script = ("import os,sys; "
              "sys.exit(3 if os.environ.get('CF_TEST_TOKEN')=='t ok' else 9)")
    rc = launcher.launch_agent(
        "opencode", ["-c", script],
        config_dir=cfg_dir, skip_probe=True,
        env_overrides={"CF_TEST_TOKEN": "t ok"},
        popen_factory=lambda argv, env=None: subprocess.Popen(argv, env=env))
    assert rc == 3  # real process ran; env passed verbatim; exit propagated


# --------------------------------------------------------- protocol gating
def _run_setup_with_probes(tmp_path, monkeys: dict, agents):
    import cloudai_launcher.setup_flow as as_flow

    originals = {k: getattr(as_flow, k) for k in monkeys}
    for k, v in monkeys.items():
        setattr(as_flow, k, v)
    try:
        req = SetupRequest(
            provider_name="mock", model_id=MODEL, engine_name="mock",
            agents=list(agents), configure_agents=True, dry_run=False,
            local_port=11435, probe_url="http://127.0.0.1:9/v1",
            budget_cap_usd=200.0, confirm_paid=True, hours_per_day=8.0,
        )
        req.config_dir = tmp_path / "cfg"
        req.output_dir = tmp_path / "gen"
        return run_setup(req)
    finally:
        for k, v in originals.items():
            setattr(as_flow, k, v)


def test_setup_gates_codex_without_responses(tmp_path):
    """Chat-ok endpoint lacking /v1/responses: Codex skipped, deployment ready."""
    res = _run_setup_with_probes(
        tmp_path,
        {"_http_probe": lambda *a, **k: {"ok": True, "checks": [
            {"name": "models", "ok": True, "detail": ""},
            {"name": "chat", "ok": True, "detail": ""}]},
         "probe_responses": lambda *a, **k: {"ok": False, "detail": "404"},
         "probe_anthropic_messages": lambda *a, **k: {"ok": True, "detail": ""}},
        agents=["codex", "opencode"])
    assert res.state == "ready"
    assert any(s["step"] == "agent-protocol" and s["status"] == "skipped"
               and "codex" in s["detail"] for s in res.steps)
    configured = {a["agent"] for a in res.agent_results}
    assert "codex" not in configured and "opencode" in configured
    saved = load_config(tmp_path / "cfg")
    assert saved.deployment_state == "ready"


def test_setup_gates_claude_code_without_messages(tmp_path):
    res = _run_setup_with_probes(
        tmp_path,
        {"_http_probe": lambda *a, **k: {"ok": True, "checks": []},
         "probe_responses": lambda *a, **k: {"ok": True, "detail": ""},
         "probe_anthropic_messages": lambda *a, **k: {"ok": False, "detail": "404"}},
        agents=["claude-code"])
    assert res.state == "ready"  # deployment fine; agent merely incompatible
    assert res.agent_results == []
    assert any("claude-code" in s["detail"] for s in res.steps
               if s["step"] == "agent-protocol")


def test_setup_failed_probe_never_ready(tmp_path):
    res = _run_setup_with_probes(
        tmp_path,
        {"_http_probe": lambda *a, **k: {"ok": False, "checks": [
            {"name": "models", "ok": False, "detail": "conn refused"}]},
         "probe_responses": lambda *a, **k: {"ok": True, "detail": ""},
         "probe_anthropic_messages": lambda *a, **k: {"ok": True, "detail": ""}},
        agents=["opencode"])
    assert res.state != "ready"
    assert res.agent_results == []
    saved = load_config(tmp_path / "cfg")
    assert saved.deployment_state != "ready"
