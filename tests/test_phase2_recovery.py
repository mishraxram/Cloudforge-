"""Phase 2 recovery/regression tests (offline).

Interrupted deployments recover on the SAME instance (no duplicate
provisioning): instance_created -> ready once the engine answers;
bootstrap failure -> failed (persisted, never ready) -> retry succeeds.
Deleted/unknown-state resources are never reused. State persists across
provider/CLI restarts via config + mock state files.
"""
import json
import subprocess
import threading

import pytest

from cloudai_launcher.cli import main as cli_main
from cloudai_launcher.config import load_config, save_config
from cloudai_launcher.errors import ProviderError
from cloudai_launcher.mock_server import serve as serve_mock
from cloudai_launcher.providers.mock import MockProvider
from cloudai_launcher.setup_flow import SetupRequest, run_setup

MODEL = "qwen2.5-coder-7b-q4_k_m"
PORT = 11995  # nothing listens here unless a test starts a mock server


def _req(tmp_path, **overrides):
    kwargs = dict(
        provider_name="mock", model_id=MODEL,
        budget_cap_usd=1000.0, confirm_paid=True, local_port=PORT,
        config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen",
    )
    kwargs.update(overrides)
    return SetupRequest(**kwargs)


def _mock_instances(tmp_path):
    state = json.loads((tmp_path / "cfg" / "mock-state.json").read_text())
    return state.get("instances", {})


@pytest.fixture()
def live_engine():
    server = serve_mock(MODEL, "127.0.0.1", 0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/v1"
    server.shutdown()


# ---------------------------------------------------------------------------
# Interrupted deployment recovery + duplicate prevention
# ---------------------------------------------------------------------------

def test_probe_interrupted_run_recovers_on_same_instance(tmp_path, monkeypatch,
                                                          live_engine):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    # Run 1: engine not up yet (probe fails) -> instance_created, no agents.
    r1 = run_setup(_req(tmp_path, agents=["opencode"]))
    assert r1.state == "instance_created"
    assert r1.agent_results == []
    first_id = r1.config.instance_id

    # Run 2: engine lands; same config dir -> reuse instance, reach ready.
    r2 = run_setup(_req(tmp_path, agents=["opencode"], probe_url=live_engine))
    assert r2.state == "ready", r2.steps
    assert r2.config.instance_id == first_id
    steps = {s["step"]: s["status"] for s in r2.steps}
    assert steps["provision"] == "reused"
    assert len(_mock_instances(tmp_path)) == 1  # NO duplicate instance
    assert r2.agent_results and r2.agent_results[0]["agent"] == "opencode"


def test_failed_bootstrap_persists_then_recovers_same_instance(tmp_path,
                                                                monkeypatch,
                                                                live_engine):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    rc = {"value": 1}

    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, returncode=rc["value"],
                                           stdout="", stderr="boom")

    monkeypatch.setattr("cloudai_launcher.setup_flow.subprocess.run", fake_run)
    common = dict(agents=["opencode"], execute_remote=True,
                  ssh_host="203.0.113.10")
    r1 = run_setup(_req(tmp_path, **common))
    assert r1.state == "failed"
    assert r1.agent_results == []
    persisted = load_config(tmp_path / "cfg")
    assert persisted.deployment_state == "failed"
    assert persisted.instance_id == r1.config.instance_id

    # Operator fixes the remote; re-run recovers on the SAME instance.
    rc["value"] = 0
    r2 = run_setup(_req(tmp_path, probe_url=live_engine, **common))
    assert r2.state == "ready", r2.steps
    assert r2.config.instance_id == r1.config.instance_id
    assert len(_mock_instances(tmp_path)) == 1
    steps = {s["step"]: s["status"] for s in r2.steps}
    assert steps["remote_execute"] == "ok"
    assert steps["provision"] == "reused"


def test_repeated_bootstrap_failure_never_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))

    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, returncode=1,
                                           stdout="", stderr="still broken")

    monkeypatch.setattr("cloudai_launcher.setup_flow.subprocess.run", fake_run)
    common = dict(agents=["opencode"], execute_remote=True,
                  ssh_host="203.0.113.10")
    run_setup(_req(tmp_path, **common))
    r2 = run_setup(_req(tmp_path, **common))
    assert r2.state == "failed"
    assert r2.agent_results == []
    assert load_config(tmp_path / "cfg").deployment_state == "failed"
    assert not (tmp_path / "opencode.json").exists()


def test_new_instance_flag_forces_fresh_provision(tmp_path):
    r1 = run_setup(_req(tmp_path))
    r2 = run_setup(_req(tmp_path, reuse_existing_instance=False))
    assert r2.config.instance_id != r1.config.instance_id
    assert len(_mock_instances(tmp_path)) == 2


# ---------------------------------------------------------------------------
# Cleanup failures / unknown resource states are never reused
# ---------------------------------------------------------------------------

def test_deleted_instance_is_not_reused(tmp_path):
    r1 = run_setup(_req(tmp_path))
    MockProvider(tmp_path / "cfg").delete(r1.config.instance_id, confirm=True)
    r2 = run_setup(_req(tmp_path))
    assert r2.config.instance_id != r1.config.instance_id
    steps = {s["step"]: s["status"] for s in r2.steps}
    assert steps["provision"] == "ok"
    assert len(_mock_instances(tmp_path)) == 1


def test_deleted_status_instance_is_not_reused(tmp_path):
    r1 = run_setup(_req(tmp_path))
    state_path = tmp_path / "cfg" / "mock-state.json"
    state = json.loads(state_path.read_text())
    state["instances"][r1.config.instance_id]["status"] = "deleted"
    state_path.write_text(json.dumps(state))
    r2 = run_setup(_req(tmp_path))
    assert r2.config.instance_id != r1.config.instance_id
    steps = {s["step"]: s["status"] for s in r2.steps}
    assert steps["provision"] == "ok"


def test_mock_delete_unknown_instance_raises(tmp_path):
    mock = MockProvider(tmp_path)
    with pytest.raises(ProviderError, match="not found"):
        mock.delete("mock-does-not-exist", confirm=True)


# ---------------------------------------------------------------------------
# Persistent state across restarts
# ---------------------------------------------------------------------------

def test_persistent_state_across_restarts(tmp_path, live_engine):
    result = run_setup(_req(tmp_path, probe_url=live_engine))
    assert result.state == "ready"
    # Fresh read (as a new CLI invocation would): full state intact.
    cfg = load_config(tmp_path / "cfg")
    assert cfg.deployment_state == "ready"
    assert cfg.instance_id == result.config.instance_id
    assert cfg.offer_id.startswith("mock-offer-")
    assert cfg.offer_quoted_at > 0
    assert cfg.provider == "mock"
    # Provider state also survives a fresh adapter instance.
    inst = MockProvider(tmp_path / "cfg").get_instance(cfg.instance_id)
    assert inst.id == cfg.instance_id
    # Round-trip through save/load keeps the Phase 2 fields.
    save_config(cfg, tmp_path / "cfg")
    assert load_config(tmp_path / "cfg").offer_quoted_at == cfg.offer_quoted_at
    dashboard = json.loads((tmp_path / "gen" / "dashboard.json").read_text())
    assert dashboard["state"] == "ready"
    assert dashboard["config"]["offer_quoted_at"] == cfg.offer_quoted_at


def test_cli_status_shows_persisted_deployment_state(tmp_path, capsys):
    rc = cli_main(["init", "--provider", "mock", "--yes-paid",
                   "--budget-cap", "500", "--local-port", str(PORT),
                   "--config-dir", str(tmp_path / "cfg"),
                   "--output-dir", str(tmp_path / "gen")])
    assert rc == 0
    capsys.readouterr()  # drain init output
    rc = cli_main(["status", "--config-dir", str(tmp_path / "cfg")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "instance_created" in out  # no engine listening -> honest state
