"""Provider storage contract tests (offline fixtures, zero credentials).

RunPod network volumes + Vast local volumes were researched against the
official docs on 2026-12-28 (see docs/STORAGE_PROVIDERS.md). Contract:
- Read-only LISTING is implemented from the documented shapes and
  parsed via monkeypatched transport (fixtures in tests/fixtures/).
- EVERY potentially billable operation (create/attach/detach/delete)
  is DISABLED: it raises before any API call and makes no HTTP request.
- Estimates: RunPod uses the documented STANDARD rate with an explicit
  basis; Vast stays unknown (host-set offer pricing).
- Capability `persistent_storage` stays False for both real providers
  (create/attach disabled); the mock simulator remains True.
No real provider credentials are used anywhere in this file.
"""
import json
from pathlib import Path

import pytest

from cloudai_launcher.errors import ProviderError
from cloudai_launcher.providers.runpod import RunPodProvider
from cloudai_launcher.providers.vast import VastProvider

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _no_http(monkeypatch, provider):
    """Fail loudly if any storage op tries to reach the network."""
    calls = []

    def boom(*a, **k):
        calls.append((a, k))
        raise AssertionError("HTTP call attempted for a disabled storage op")

    monkeypatch.setattr(provider, "_request", boom)
    return calls


# ------------------------------------------------------------------- RunPod
def test_runpod_list_storage_parses_documented_shape(monkeypatch):
    provider = RunPodProvider(api_key="test-key")
    fixture = _load("runpod_network_volumes.json")
    monkeypatch.setattr(provider, "_request", lambda *a, **k: fixture)
    volumes = provider.list_storage()
    assert [v.id for v in volumes] == ["2q9m7x4c", "9k2pd8mz"]
    hp, std = volumes
    assert hp.size_gb == 100 and hp.monthly_usd is None  # premium tier: varies by DC
    assert std.size_gb == 200
    assert std.monthly_usd == pytest.approx(200 * 0.09)  # documented STANDARD rate
    assert all(v.provider == "runpod" and v.persistent for v in volumes)
    assert all(v.purpose == "" for v in volumes)  # foreign volumes: unknown purpose


def test_runpod_billable_storage_ops_disabled_without_http(monkeypatch):
    provider = RunPodProvider(api_key="test-key")
    calls = _no_http(monkeypatch, provider)
    for op in (lambda: provider.create_storage(size_gb=10),
               lambda: provider.attach_storage("v1", "pod1"),
               lambda: provider.detach_storage("v1"),
               lambda: provider.delete_storage("v1", confirm=True)):
        with pytest.raises(ProviderError, match="DISABLED"):
            op()
    assert calls == []  # absolutely no API call was made


def test_runpod_storage_estimate_uses_documented_rate():
    provider = RunPodProvider(api_key="test-key")
    est = provider.estimate_storage_cost(100)
    assert est["monthly_usd"] == pytest.approx(9.0)
    assert est["hourly_usd"] == pytest.approx(9.0 / 730.0)
    assert "$0.09/GB/month" in est["basis"]
    assert "unverified" in est["basis"]


# ------------------------------------------------------------------- Vast
def test_vast_list_storage_parses_documented_shape(monkeypatch):
    provider = VastProvider(api_key="test-key")
    monkeypatch.setattr(provider, "_request",
                        lambda *a, **k: _load("vast_volumes.json"))
    volumes = provider.list_storage()
    assert [v.id for v in volumes] == ["12345", "12346"]
    attached, free = volumes
    assert attached.status == "attached"
    assert attached.attached_instance_id == "987654"
    assert attached.size_gb == 100
    assert free.status == "available" and free.attached_instance_id == ""
    # storage_total_cost semantics are not documented as a monthly rate:
    assert all(v.monthly_usd is None for v in volumes)


def test_vast_billable_storage_ops_disabled_without_http(monkeypatch):
    provider = VastProvider(api_key="test-key")
    calls = _no_http(monkeypatch, provider)
    for op in (lambda: provider.create_storage(size_gb=10),
               lambda: provider.attach_storage("12345", "987654"),
               lambda: provider.detach_storage("12345"),
               lambda: provider.delete_storage("12345", confirm=True)):
        with pytest.raises(ProviderError, match="DISABLED"):
            op()
    assert calls == []


def test_vast_storage_estimate_stays_unknown():
    provider = VastProvider(api_key="test-key")
    est = provider.estimate_storage_cost(50)
    assert est["monthly_usd"] is None
    assert "host" in est["basis"]


# ------------------------------------------------------------------- capabilities + CLI surface
def test_storage_capability_flags_truthful():
    assert RunPodProvider(api_key="k").info.capability("persistent_storage") is False
    assert VastProvider(api_key="k").info.capability("persistent_storage") is False


def test_cli_storage_create_on_real_providers_is_refused_cleanly(tmp_path, capsys):
    from cloudai_launcher.cli import main as cli_main
    for provider_name in ("runpod", "vast"):
        rc = cli_main(["storage", "create", "--provider", provider_name,
                       "--config-dir", str(tmp_path / "cfg"),
                       "--size-gb", "10"])
        assert rc == 2, provider_name  # clean refusal, never a fake volume
