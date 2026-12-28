"""Phase 1 regression tests (docs/IMPLEMENTATION_PLAN.md).

Truthful readiness: no `ready` without a real probe; failed bootstrap stops
dependents; exact offer identity reaches provision; finite budget cap
required by default; cost buckets separate knowns from unknowns.
Provider HTTP is faked at the adapter boundary (documented payload shapes),
never by calling live APIs.
"""
import json
import subprocess
import threading

import pytest

from cloudai_launcher.cost import check_budget, estimate
from cloudai_launcher.errors import BudgetExceeded, ProviderError
from cloudai_launcher.mock_server import serve as serve_mock
from cloudai_launcher.providers.base import InstanceSpec
from cloudai_launcher.providers.mock import MockProvider
from cloudai_launcher.providers.runpod import RunPodProvider
from cloudai_launcher.providers.vast import VastProvider
from cloudai_launcher.setup_flow import SetupRequest, run_setup
from cloudai_launcher.tunnel import build_tunnel_command

MODEL = "qwen2.5-coder-7b-q4_k_m"


# ---------------------------------------------------------------------------
# Truthful readiness
# ---------------------------------------------------------------------------

def test_no_ready_and_no_agents_without_live_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL, agents=["opencode"],
        budget_cap_usd=1000.0, confirm_paid=True, local_port=11999,
        config_dir=tmp_path, output_dir=tmp_path / "gen",
    ))
    # Nothing is listening on the probe port -> NOT ready, agents skipped.
    assert result.state == "instance_created"
    assert result.agent_results == []
    steps = {s["step"]: s["status"] for s in result.steps}
    assert steps["endpoint"] == "probe-failed"
    assert steps["agents"] == "skipped"
    assert result.config.deployment_state == "instance_created"
    assert not (tmp_path / "opencode.json").exists()


def test_ready_requires_real_probe_then_configures_agents(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    server = serve_mock(MODEL, "127.0.0.1", 0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = run_setup(SetupRequest(
            provider_name="mock", model_id=MODEL, agents=["opencode"],
            budget_cap_usd=1000.0, confirm_paid=True,
            probe_url=f"http://127.0.0.1:{port}/v1",
            config_dir=tmp_path, output_dir=tmp_path / "gen",
        ))
    finally:
        server.shutdown()
    assert result.state == "ready", result.steps
    assert result.config.deployment_state == "ready"
    assert result.agent_results and result.agent_results[0]["agent"] == "opencode"
    assert (tmp_path / "opencode.json").is_file()


def test_failed_bootstrap_stops_dependents_and_persists_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, returncode=1,
                                           stdout="", stderr="ssh boom")

    monkeypatch.setattr("cloudai_launcher.setup_flow.subprocess.run", fake_run)
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL, agents=["opencode"],
        budget_cap_usd=1000.0, confirm_paid=True,
        execute_remote=True, ssh_host="203.0.113.10",
        config_dir=tmp_path, output_dir=tmp_path / "gen",
    ))
    assert result.state == "failed"
    assert result.agent_results == []
    steps = {s["step"]: s["status"] for s in result.steps}
    assert steps["remote_execute"] == "failed"
    assert steps["endpoint"] == "skipped"
    assert result.config.deployment_state == "failed"
    dashboard = json.loads((tmp_path / "gen" / "dashboard.json").read_text())
    assert dashboard["state"] == "failed"
    # SSH hardening present on the actual argv used.
    assert "StrictHostKeyChecking=ask" in seen["argv"]
    assert "StrictHostKeyChecking=no" not in seen["argv"]


def test_offer_id_is_carried_into_persisted_config(tmp_path):
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL,
        budget_cap_usd=1000.0, confirm_paid=True, local_port=11998,
        config_dir=tmp_path, output_dir=tmp_path / "gen",
    ))
    assert result.config.offer_id.startswith("mock-offer-")
    assert result.plan["offer_id"] == result.config.offer_id


# ---------------------------------------------------------------------------
# Exact GPU offer selection (Vast)
# ---------------------------------------------------------------------------

def test_vast_provision_requires_exact_offer_id():
    provider = VastProvider(api_key="test-key")
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.50)  # no offer_id
    with pytest.raises(ProviderError, match="exact Vast.ai offer"):
        provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)


def test_vast_vanished_offer_stops_create():
    provider = VastProvider(api_key="test-key")
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.50, offer_id="12345")
    provider._request = lambda method, path, body=None: {"offers": []}  # noqa: SLF001
    with pytest.raises(ProviderError, match="no longer available"):
        provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)


def test_vast_price_drift_stops_create():
    provider = VastProvider(api_key="test-key")
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.50, offer_id="12345")

    def fake_request(method, path, body=None):
        return {"offers": [{"id": 12345, "gpu_name": "RTX_4090", "gpu_ram": 24,
                            "dph_total": 0.80, "cpu_cores": 8, "cpu_ram": 32,
                            "disk_space": 100}]}

    provider._request = fake_request  # noqa: SLF001
    with pytest.raises(ProviderError, match="changed since review"):
        provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)


# ---------------------------------------------------------------------------
# Exact GPU offer selection (RunPod catalog id, not display name)
# ---------------------------------------------------------------------------

def test_runpod_provision_uses_catalog_id_and_reads_cost_field():
    provider = RunPodProvider(api_key="test-key")
    calls = []

    def fake_request(method, path, body=None):
        calls.append((method, path, body))
        if path.startswith("/catalog/gpus/"):
            return {"gpu": {"id": "NVIDIA GeForce RTX 4090",
                            "name": "RTX 4090", "memory": 24,
                            "price": {"secure": 0.44}}}
        if path == "/pods":
            return {"id": "pod-1", "status": "RUNNING", "cost": 0.44,
                    "gpu": {"id": "NVIDIA GeForce RTX 4090"}, "disk": 80}
        raise AssertionError(f"unexpected {method} {path}")

    provider._request = fake_request  # noqa: SLF001
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.44,
                        offer_id="NVIDIA GeForce RTX 4090")
    instance = provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    create_body = [b for _, p, b in calls if p == "/pods"][0]
    assert create_body["gpu"]["id"] == "NVIDIA GeForce RTX 4090"
    assert instance.id == "pod-1"
    assert instance.hourly_usd == pytest.approx(0.44)


def test_runpod_to_instance_reads_v2_cost_field():
    provider = RunPodProvider(api_key="test-key")
    inst = provider._to_instance({  # noqa: SLF001
        "id": "p1", "status": "RUNNING", "cost": 0.37,
        "gpu": {"id": "NVIDIA GeForce RTX 4090"}})
    assert inst.hourly_usd == pytest.approx(0.37)
    assert inst.gpu_name == "NVIDIA GeForce RTX 4090"


def test_runpod_lifecycle_uses_unified_action_endpoint():
    provider = RunPodProvider(api_key="test-key")
    calls = []

    def fake_request(method, path, body=None):
        calls.append((method, path, body))
        return {"id": "pod-1", "status": "EXITED", "cost": 0.0}

    provider._request = fake_request  # noqa: SLF001
    provider.stop("pod-1")
    assert calls[0][1] == "/pods/pod-1/action"
    assert calls[0][2] == {"action": "stop"}


# ---------------------------------------------------------------------------
# Budget safeguards + cost honesty
# ---------------------------------------------------------------------------

def test_finite_budget_cap_required_by_default():
    with pytest.raises(BudgetExceeded, match="No finite budget cap"):
        check_budget(0.44, budget_cap_usd=0.0)
    est = check_budget(0.44, budget_cap_usd=0.0, allow_uncapped=True)
    assert est["per_30_days_usd"] > 0


def test_mock_provision_enforces_finite_cap(tmp_path):
    mock = MockProvider(tmp_path)
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", hourly_usd=0.44)
    with pytest.raises(BudgetExceeded):
        mock.provision(spec, confirm_paid=True)  # no cap, no opt-in
    inst = mock.provision(spec, confirm_paid=True, allow_uncapped=True)
    assert inst.id.startswith("mock-")


def test_cost_breakdown_separates_knowns_from_unknowns():
    est = estimate(0.44, hours_per_day=8)
    buckets = est["breakdown_per_30_days_usd"]
    assert buckets["compute"] == pytest.approx(0.44 * 8 * 30, abs=0.01)
    # Unreported buckets are unknown (None), never silently free.
    assert buckets["storage_persistent"] is None
    assert buckets["network"] is None
    assert any("persistent storage" in u for u in buckets["unknown"])
    # The cap is an estimate ceiling, not an invoice guarantee -- say so.
    assert "NOT a provider-enforced" in est["disclaimer"]
    # Reported storage joins the known total only when actually reported.
    est2 = estimate(0.44, hours_per_day=8, persistent_storage_usd_per_day=0.10)
    assert est2["breakdown_per_30_days_usd"]["storage_persistent"] == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# SSH / tunnel hardening
# ---------------------------------------------------------------------------

def test_tunnel_never_disables_host_key_checking():
    argv = build_tunnel_command("example.com", remote_port=11434)
    joined = " ".join(argv)
    assert "StrictHostKeyChecking=ask" in joined
    assert "StrictHostKeyChecking=no" not in joined
    assert "ConnectTimeout=15" in argv
    assert "ServerAliveCountMax=3" in argv
