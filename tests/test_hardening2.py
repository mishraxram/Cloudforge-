"""Second hardening round (revised brief): credential migration, atomic
config writes, bounded retries + error redaction, launch dry-run/print-env.

- CLOUDFORGE_API_KEY preferred; legacy ASTRA_CLOUD_API_KEY still honoured
  (env snippet exports both; stored credentials never auto-deleted).
- save_config is atomic (temp + os.replace): a failed write keeps the
  previous valid config.
- Provider GETs retry 429/5xx with bounded backoff; creates never retried;
  provider error bodies are redacted (API key never surfaces).
- `run --dry-run/--print-env`: full guards + probe, exact plan printed
  with env values redacted, nothing executed.
"""
import io
import json
import os
import urllib.error

import pytest

from cloudai_launcher import launcher
from cloudai_launcher.agents.base import env_snippet
from cloudai_launcher.cli import main as cli_main
from cloudai_launcher.config import AppConfig, load_config, save_config
from cloudai_launcher.credentials import get_inference_token
from cloudai_launcher.errors import CloudAILaunchError, ProviderError
from cloudai_launcher.providers import runpod as runpod_mod
from cloudai_launcher.providers.base import call_with_bounded_retries
from cloudai_launcher.providers.runpod import RunPodProvider

BASE = "http://127.0.0.1:4000/v1"
MODEL = "qwen3-coder:30b"


# ---------------------------------------------------------------- credentials
def test_inference_token_prefers_cloudforge_name(monkeypatch, tmp_path):
    monkeypatch.setenv("CLOUDFORGE_API_KEY", "new-token")
    monkeypatch.setenv("ASTRA_CLOUD_API_KEY", "legacy-token")
    assert get_inference_token(tmp_path) == "new-token"
    monkeypatch.delenv("CLOUDFORGE_API_KEY")
    assert get_inference_token(tmp_path) == "legacy-token"  # fallback honoured


def test_env_snippet_exports_both_names():
    snippet = env_snippet(BASE, MODEL)
    assert "export CLOUDFORGE_API_KEY=" in snippet
    assert "export ASTRA_CLOUD_API_KEY=" in snippet  # legacy alias for old configs
    assert "legacy alias" in snippet


# ---------------------------------------------------------------- atomic config
def test_save_config_atomic_and_crash_safe(tmp_path, monkeypatch):
    cfg = AppConfig(provider="mock", instance_id="i-1")
    path = save_config(cfg, tmp_path)
    assert json.loads(path.read_text())["instance_id"] == "i-1"
    assert not list(tmp_path.glob("*.tmp"))  # no temp left behind

    cfg.instance_id = "i-2"
    original_dumps = json.dumps

    def boom(*a, **k):
        raise RuntimeError("simulated crash mid-write")

    monkeypatch.setattr("cloudai_launcher.config.json.dumps", boom)
    with pytest.raises(RuntimeError):
        save_config(cfg, tmp_path)
    monkeypatch.setattr("cloudai_launcher.config.json.dumps", original_dumps)
    # Previous valid config intact (not truncated).
    assert load_config(tmp_path).instance_id == "i-1"


# ---------------------------------------------------------------- retries
def _http_error(code, body=b"err"):
    return urllib.error.HTTPError("http://x", code, "e", {}, io.BytesIO(body))


def test_bounded_retries_then_success():
    calls = {"n": 0}
    sleeps = []

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http_error(429)
        return {"ok": True}

    assert call_with_bounded_retries(flaky, sleep=sleeps.append) == {"ok": True}
    assert calls["n"] == 3 and sleeps == [0.5, 1.0]  # bounded backoff


def test_no_retry_on_4xx_or_exhaustion():
    calls = {"n": 0}

    def not_found():
        calls["n"] += 1
        raise _http_error(404)

    with pytest.raises(urllib.error.HTTPError):
        call_with_bounded_retries(not_found, sleep=lambda s: None)
    assert calls["n"] == 1  # 404 is not transient: no retry

    def always_500():
        calls["n"] += 1
        raise _http_error(500)

    with pytest.raises(urllib.error.HTTPError):
        call_with_bounded_retries(always_500, attempts=3, sleep=lambda s: None)
    assert calls["n"] == 4  # exactly attempts more, then gives up


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_runpod_get_retries_and_redacts_errors(monkeypatch):
    provider = RunPodProvider(api_key="super-secret-key-123")
    provider._retry_sleep = lambda s: None
    state = {"n": 0}

    def flaky_urlopen(request, timeout=None):
        state["n"] += 1
        if state["n"] < 3:
            raise _http_error(500, b"boom key=super-secret-key-123")
        return _FakeResponse(b'{"gpus": []}')

    monkeypatch.setattr(runpod_mod.urllib.request, "urlopen", flaky_urlopen)
    assert provider._request("GET", "/catalog/gpus") == {"gpus": []}
    assert state["n"] == 3

    def always_fail(request, timeout=None):
        raise _http_error(500, b"fatal: key super-secret-key-123 rejected")

    monkeypatch.setattr(runpod_mod.urllib.request, "urlopen", always_fail)
    with pytest.raises(ProviderError) as excinfo:
        provider._request("GET", "/catalog/gpus")
    message = str(excinfo.value)
    assert "super-secret-key-123" not in message  # redacted before surfacing
    assert "REDACTED" in message


def test_runpod_create_never_retried(monkeypatch):
    provider = RunPodProvider(api_key="k")
    provider._retry_sleep = lambda s: None
    state = {"n": 0}

    def fail(request, timeout=None):
        state["n"] += 1
        raise _http_error(500, b"nope")

    monkeypatch.setattr(runpod_mod.urllib.request, "urlopen", fail)
    with pytest.raises(ProviderError):
        provider._request("POST", "/pods", {"x": 1})
    assert state["n"] == 1  # non-idempotent create: exactly one attempt


# ---------------------------------------------------------------- launch dry-run
def _save_ready(tmp_path):
    cfg_dir = tmp_path / "cfg"
    save_config(AppConfig(provider="mock", instance_id="i-1", endpoint=BASE,
                          model_id=MODEL, deployment_state="ready"), cfg_dir)
    return cfg_dir


def _fake_agent(monkeypatch):
    class _A:
        display_name = "OpenCode"
        binary = "opencode"

        def detect(self):
            return "/usr/bin/opencode"

    monkeypatch.setattr(launcher, "get_agent", lambda n: _A())


def test_plan_launch_executes_nothing(tmp_path, monkeypatch):
    cfg_dir = _save_ready(tmp_path)
    _fake_agent(monkeypatch)
    plan = launcher.plan_launch(
        "opencode", ["-p", "hi"], config_dir=cfg_dir,
        env_overrides={"CLOUDFORGE_API_KEY": "tok-secret"},
        probe_fn=lambda *a, **k: {"ok": True})
    assert plan["argv"] == ["/usr/bin/opencode", "-p", "hi"]
    assert plan["env_overrides_redacted"] == {"CLOUDFORGE_API_KEY": "***"}
    assert "tok-secret" not in json.dumps(plan)  # value never leaks


def test_plan_launch_refuses_non_ready(tmp_path):
    cfg_dir = tmp_path / "cfg"
    save_config(AppConfig(provider="mock", deployment_state="failed",
                          endpoint=BASE, model_id=MODEL), cfg_dir)
    with pytest.raises(CloudAILaunchError, match="not 'ready'"):
        launcher.plan_launch("opencode", [], config_dir=cfg_dir,
                             probe_fn=lambda *a, **k: {"ok": True})


def test_cli_run_dry_run_executes_nothing(tmp_path, capsys):
    cfg_dir = _save_ready(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "EXECUTED"
    fake = bindir / "opencode"
    if os.name == "posix":
        fake.write_text(f"#!/bin/sh\ntouch {marker}\nexit 0\n")
        fake.chmod(0o755)
    else:  # Windows: .cmd shim (shutil.which honours PATHEXT)
        (bindir / "opencode.cmd").write_text(
            f"@echo off\r\ntype nul > \"{marker}\"\r\nexit /b 0\r\n",
            encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    old = {k: env.get(k) for k in ("PATH",)}
    for k, v in env.items():
        os.environ[k] = v
    try:
        rc = cli_main(["run", "opencode", "--config-dir", str(cfg_dir),
                       "--skip-probe", "--dry-run",
                       "--env", "CLOUDFORGE_API_KEY=tok-secret",
                       "--", "-p", "hello"])
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert rc == 0
    out = capsys.readouterr().out
    assert not marker.exists()          # nothing executed
    assert "tok-secret" not in out      # redacted
    assert "CLOUDFORGE_API_KEY=***" in out
    assert "-p hello" in out
