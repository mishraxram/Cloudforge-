"""Offline end-to-end: mock provider -> mock engine -> proxy -> probes -> agent config.

This is the mocked test path described in the spec. It proves the laptop-side
workflow with zero cloud accounts, zero GPUs and zero model downloads. It
does NOT prove real cloud provisioning (see IMPLEMENTATION_STATUS.md).
"""
import json
import threading
import urllib.error
import urllib.request

import pytest

from cloudai_launcher.health import (
    probe_anthropic_messages,
    probe_responses,
)
from cloudai_launcher.health import test_endpoint as health_test_endpoint
from cloudai_launcher.mock_server import serve as serve_mock
from cloudai_launcher.proxy import serve_proxy
from cloudai_launcher.setup_flow import SetupRequest, run_setup

MODEL = "qwen2.5-coder-7b-q4_k_m"
UPSTREAM_KEY = "upstream-secret-token"
LOCAL_TOKEN = "local-proxy-token"


@pytest.fixture()
def mock_upstream():
    server = serve_mock(MODEL, "127.0.0.1", 0, api_key=UPSTREAM_KEY)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/v1"
    server.shutdown()


@pytest.fixture()
def proxy(mock_upstream):
    server = serve_proxy(mock_upstream, LOCAL_TOKEN, listen_port=0,
                         upstream_key=UPSTREAM_KEY)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/v1"
    server.shutdown()


def test_mock_server_requires_auth(proxy):
    # No token -> 401 from the proxy.
    req = urllib.request.Request(f"{proxy}/models")
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        urllib.request.urlopen(req, timeout=5)
    assert excinfo.value.code == 401


def test_endpoint_probes_through_proxy(proxy):
    result = health_test_endpoint(proxy, MODEL, api_key=LOCAL_TOKEN, tool_probe=True)
    assert result["ok"], result
    names = {c["name"] for c in result["checks"]}
    assert {"models", "chat_completion", "streaming", "tool_calling"} <= names


def test_wrong_upstream_key_is_not_masked(mock_upstream):
    server = serve_proxy(mock_upstream, LOCAL_TOKEN, listen_port=0,
                         upstream_key="wrong-key")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = health_test_endpoint(f"http://127.0.0.1:{port}/v1", MODEL, api_key=LOCAL_TOKEN)
        assert not result["ok"]
    finally:
        server.shutdown()


def test_responses_and_anthropic_probes(proxy):
    assert probe_responses(proxy, MODEL, LOCAL_TOKEN)["ok"]
    assert probe_anthropic_messages(proxy, MODEL, LOCAL_TOKEN)["ok"]


def test_full_mock_setup_flow(tmp_path, proxy, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    # Phase 1 truthfulness: run_setup only reaches `ready` (and only then
    # configures agents) after a REAL probe passes. Point the probe at the
    # running proxy fixture; the recorded agent endpoint stays local_port.
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL,
        agents=["opencode"], budget_cap_usd=1000.0, confirm_paid=True,
        local_port=11435, config_dir=tmp_path, output_dir=tmp_path / "gen",
        probe_url=proxy, probe_api_key=LOCAL_TOKEN,
    ))
    assert result.state == "ready", result.steps
    assert result.config is not None
    assert result.config.provider == "mock"
    assert result.config.instance_id.startswith("mock-")
    assert result.config.deployment_state == "ready"
    assert result.bootstrap_script.startswith("#!")
    assert (tmp_path / "gen" / "dashboard.json").is_file()
    steps = {s["step"]: s["status"] for s in result.steps}
    assert steps["provision"] == "ok"
    assert steps["compatibility"] == "ok"
    assert steps["endpoint"] == "ok"
    # OpenCode config written under the real HOME would be intrusive; the
    # flow records the agent result (config_path) -- assert it was attempted
    # and contains no literal upstream secret.
    assert result.agent_results and result.agent_results[0]["agent"] == "opencode"
    cfg_text = (tmp_path / "opencode.json").read_text()
    assert UPSTREAM_KEY not in cfg_text and LOCAL_TOKEN not in cfg_text
    # Phase 4: OpenCode config is V2-shaped; credential is an env-var NAME.
    assert json.loads(cfg_text)["providers"]["astra-cloud"]["env"] == ["ASTRA_CLOUD_API_KEY"]


def test_dry_run_provisions_nothing(tmp_path):
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL, dry_run=True,
        config_dir=tmp_path, output_dir=tmp_path / "gen",
    ))
    assert result.steps[-2]["status"] == "dry-run" or any(
        s["status"] == "dry-run" for s in result.steps)
    assert not (tmp_path / "mock-state.json").exists()
    # Phase 1: dry-run is plan-only -- no persisted config, state planned.
    assert result.state == "planned"
    assert not (tmp_path / "config.json").exists()
    steps = {s["step"]: s["status"] for s in result.steps}
    assert steps["endpoint"] == "planned"
