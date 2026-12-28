"""Provider contract tests (Phase 2, offline).

Transport is stubbed at each adapter's `_request` boundary with sanitized
fixtures from tests/fixtures/ (shapes verified against official docs on
2026-12-28; see tests/fixtures/README.md). These tests prove request and
response handling -- including malformed payloads, missing fields, rate
limits and expired quotes -- without any credentials or cloud resources.
They do NOT prove live API compatibility.
"""
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cloudai_launcher.errors import ProviderError
from cloudai_launcher.providers.base import InstanceSpec
from cloudai_launcher.providers.mock import MockProvider
from cloudai_launcher.providers.runpod import RunPodProvider
from cloudai_launcher.providers.vast import VastProvider
from cloudai_launcher.setup_flow import SetupRequest, run_setup

FIXTURES = Path(__file__).parent / "fixtures"
MODEL = "qwen2.5-coder-7b-q4_k_m"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# RunPod contracts
# ---------------------------------------------------------------------------

def test_runpod_catalog_fixture_parses_with_provenance():
    provider = RunPodProvider(api_key="test-key")
    fixture = load("runpod_catalog_gpus.json")
    provider._request = lambda m, p, b=None: fixture  # noqa: SLF001
    offers = provider.list_offers()
    assert len(offers) == 2
    o4090 = next(o for o in offers if o.offer_id == "NVIDIA GeForce RTX 4090")
    # Exact identity: catalog id vs display name are different fields.
    assert o4090.spec.gpu_name == "RTX 4090"
    assert o4090.spec.offer_id == "NVIDIA GeForce RTX 4090"
    assert o4090.spec.gpu_vram_gb == 24.0
    assert o4090.spec.hourly_usd == pytest.approx(0.44)
    # Provenance: GPU facts reported; host cpu/ram/disk estimated.
    prov = o4090.spec.provenance
    assert prov["gpu_vram_gb"] == "provider_reported"
    assert prov["hourly_usd"] == "provider_reported"
    assert prov["cpu"] == "estimated"
    assert prov["ram_gb"] == "estimated"
    assert prov["disk_gb"] == "estimated"
    assert o4090.quoted_at > 0 and o4090.spec.quoted_at == o4090.quoted_at
    assert offers[0].spec.hourly_usd <= offers[1].spec.hourly_usd  # sorted


def test_runpod_provision_sends_catalog_id_and_parses_pod():
    provider = RunPodProvider(api_key="test-key")
    catalog = load("runpod_catalog_gpus.json")
    single = load("runpod_gpu_single.json")
    pod = load("runpod_pod_created.json")
    calls = []

    def fake_request(method, path, body=None):
        calls.append((method, path, body))
        if path == "/catalog/gpus":
            return catalog
        if path.startswith("/catalog/gpus/"):
            return single
        if path == "/pods":
            return pod
        raise AssertionError(f"unexpected {method} {path}")

    provider._request = fake_request  # noqa: SLF001
    spec = provider.list_offers()[0].spec
    instance = provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    body = [b for _, p, b in calls if p == "/pods"][0]
    assert body["gpu"]["id"] == "NVIDIA GeForce RTX 4090"  # catalog id, not "RTX 4090"
    assert body["gpu"]["count"] == 1
    assert body["disk"] == int(spec.disk_gb)
    assert body["name"] == spec.name
    assert instance.id == "pod-invented-01"
    assert instance.status == "running"
    assert instance.gpu_name == "NVIDIA GeForce RTX 4090"


def test_runpod_malformed_catalog_rejected():
    provider = RunPodProvider(api_key="test-key")
    provider._request = lambda m, p, b=None: ["not", "a", "dict"]  # noqa: SLF001
    with pytest.raises(ProviderError, match="Malformed RunPod catalog"):
        provider.list_offers()


def test_runpod_missing_fields_do_not_crash_or_invent():
    provider = RunPodProvider(api_key="test-key")
    provider._request = lambda m, p, b=None: {  # noqa: SLF001
        "gpus": [{"id": "NVIDIA GeForce RTX 4090"}]}
    offers = provider.list_offers()
    assert len(offers) == 1
    assert offers[0].spec.gpu_vram_gb == 0.0
    assert offers[0].spec.hourly_usd == 0.0
    assert offers[0].spec.provenance["gpu_vram_gb"] == "unknown"
    assert offers[0].spec.provenance["hourly_usd"] == "unknown"


def test_runpod_rate_limit_surfaces_http_status(monkeypatch):
    provider = RunPodProvider(api_key="test-key")

    def fake_urlopen(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests", hdrs=None,
            fp=io.BytesIO(b'{"detail":"rate limited"}'))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ProviderError, match="429"):
        provider._request("GET", "/catalog/gpus")  # noqa: SLF001


# ---------------------------------------------------------------------------
# Vast contracts
# ---------------------------------------------------------------------------

def test_vast_offers_fixture_parses_with_provenance():
    provider = VastProvider(api_key="test-key")
    fixture = load("vast_offers.json")
    provider._request = lambda m, p, b=None: fixture  # noqa: SLF001
    offers = provider.list_offers()
    assert [o.offer_id for o in offers] == ["12345678", "87654321"]
    full, sparse = offers
    assert full.spec.gpu_name == "RTX 4090"
    assert full.spec.disk_gb == 120.0
    assert full.spec.provenance["disk_gb"] == "provider_reported"
    assert full.spec.provenance["cpu"] == "provider_reported"
    # Sparse offer: fallbacks are labelled estimated, never reported.
    assert sparse.spec.cpu == 8
    assert sparse.spec.provenance["cpu"] == "estimated"
    assert sparse.spec.provenance["disk_gb"] == "estimated"
    assert sparse.spec.provenance["hourly_usd"] == "provider_reported"
    assert full.quoted_at > 0 and full.spec.quoted_at == full.quoted_at


def test_vast_provision_happy_path_contract():
    provider = VastProvider(api_key="test-key")
    offers_fixture = load("vast_offers.json")
    ask = load("vast_ask_created.json")
    instance = load("vast_instance.json")
    calls = []

    def fake_request(method, path, body=None):
        calls.append((method, path, body))
        if method == "POST" and path == "/bundles/":
            return {"offers": [offers_fixture["offers"][0]]}
        if method == "PUT" and path == "/asks/12345678/":
            return ask
        if method == "GET" and path == "/instances/98765432/":
            return instance
        raise AssertionError(f"unexpected {method} {path}")

    provider._request = fake_request  # noqa: SLF001
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.5123,
                        offer_id="12345678", quoted_at=time.time())
    inst = provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    put_body = [b for _, p, b in calls if p.startswith("/asks/")][0]
    assert put_body["runtype"] == "ssh_direct"
    assert put_body["disk"] == int(spec.disk_gb)
    assert put_body["image"]
    assert inst.id == "98765432"
    assert inst.status == "running"
    assert inst.host == "203.0.113.10"


def test_vast_malformed_create_response_is_not_fake_success():
    provider = VastProvider(api_key="test-key")
    offers_fixture = load("vast_offers.json")

    def fake_request(method, path, body=None):
        if path == "/bundles/":
            return {"offers": [offers_fixture["offers"][0]]}
        if path.startswith("/asks/"):
            return {"success": False}  # no new_contract
        raise AssertionError(f"unexpected {method} {path}")

    provider._request = fake_request  # noqa: SLF001
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.5123,
                        offer_id="12345678", quoted_at=time.time())
    with pytest.raises(ProviderError, match="did not return an instance id"):
        provider.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)


def test_vast_malformed_offers_response_rejected():
    provider = VastProvider(api_key="test-key")
    provider._request = lambda m, p, b=None: ["not-a-dict"]  # noqa: SLF001
    with pytest.raises(ProviderError, match="Malformed Vast.ai offers"):
        provider.list_offers()


# ---------------------------------------------------------------------------
# Quote expiry (explicit policy: reject stale quotes before any mutation)
# ---------------------------------------------------------------------------

def test_expired_quote_rejected_before_any_create_call():
    old = time.time() - 10_000  # way past QUOTE_TTL_SECONDS (600)

    vast = VastProvider(api_key="test-key")
    vast_calls = []
    vast._request = lambda m, p, b=None: vast_calls.append((m, p))  # noqa: SLF001
    spec = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.5,
                        offer_id="12345678", quoted_at=old)
    with pytest.raises(ProviderError, match="expired"):
        vast.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    assert vast_calls == []  # no revalidation fetch, no create attempt

    runpod = RunPodProvider(api_key="test-key")
    rp_calls = []
    runpod._request = lambda m, p, b=None: rp_calls.append((m, p))  # noqa: SLF001
    spec_rp = InstanceSpec(gpu_name="RTX 4090", hourly_usd=0.44,
                           offer_id="NVIDIA GeForce RTX 4090", quoted_at=old)
    with pytest.raises(ProviderError, match="expired"):
        runpod.provision(spec_rp, confirm_paid=True, budget_cap_usd=1000.0)
    assert rp_calls == []


def test_expired_quote_rejected_by_mock_without_creating(tmp_path):
    mock = MockProvider(tmp_path)
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", hourly_usd=0.44,
                        quoted_at=time.time() - 10_000)
    with pytest.raises(ProviderError, match="expired"):
        mock.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    assert not (tmp_path / "mock-state.json").exists()


def test_fresh_quote_passes_freshness_check():
    provider = VastProvider(api_key="test-key")
    fresh = InstanceSpec(quoted_at=time.time())
    provider.check_quote_fresh(fresh)  # must not raise
    provider.check_quote_fresh(InstanceSpec())  # unknown timestamp: no-op here
    with pytest.raises(ProviderError, match="expired"):
        provider.check_quote_fresh(InstanceSpec(quoted_at=time.time() - 601))


# ---------------------------------------------------------------------------
# Provenance recorded through the setup flow
# ---------------------------------------------------------------------------

def test_provenance_and_quote_timestamp_recorded_in_setup(tmp_path):
    result = run_setup(SetupRequest(
        provider_name="mock", model_id=MODEL,
        budget_cap_usd=1000.0, confirm_paid=True, local_port=11996,
        config_dir=tmp_path, output_dir=tmp_path / "gen",
    ))
    assert result.plan["offer_provenance"]["hourly_usd"] == "estimated"
    assert result.plan["offer_quoted_at"] > 0
    assert result.config.offer_quoted_at == result.plan["offer_quoted_at"]
    steps = {s["step"]: s["detail"] for s in result.steps}
    assert "estimated, not provider-reported" in steps["offer_selected"]
