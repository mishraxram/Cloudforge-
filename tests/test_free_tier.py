"""Free-only cloud discovery: categories, strict policy, ARM64 engines,
limited-machine model recommendations, CLI surfaces. Fully offline
(no cloud, no network): provider facts come from the registry and the
offline fixtures captured from official docs on 2026-12-28.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cloudai_launcher.engines.adapters import engines_supporting
from cloudai_launcher.errors import ProviderError
from cloudai_launcher.free_tier import (
    EXCLUDED_OPTIONS,
    FREE,
    FREE_WITH_LIMITS,
    PAID,
    PROVIDER_FREE_TIERS,
    SHARED_INFERENCE_OPTIONS,
    TRIAL_CREDIT,
    assert_free_only,
    category_label,
    free_tier_for,
    recommend_models_for_limited_machine,
)
from cloudai_launcher.providers import PROVIDER_NAMES, get_provider
from cloudai_launcher.remote import SSHExecutor
from cloudai_launcher.setup_flow import SetupRequest, run_setup
from cloudai_launcher.tunnel import build_tunnel_command

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def run_cli(*args, extra_env=None):
    env = dict(os.environ)
    env.update({"PYTHONPATH": str(ROOT / "src"),
                "PYTHONIOENCODING": "utf-8"})
    env.setdefault("CLOUDAI_CONFIG_DIR", str(ROOT / ".test-cli-config"))
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "cloudai_launcher", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=ROOT, env=env, timeout=120)


# ---------------------------------------------------------------- categories

def test_categories_are_distinct_with_honest_labels():
    labels = {category_label(c) for c in
              (FREE, FREE_WITH_LIMITS, TRIAL_CREDIT, PAID, "EXCLUDED")}
    assert labels == {"FREE", "FREE WITH LIMITS", "TRIAL / CREDIT", "PAID",
                      "EXCLUDED"}


def test_registry_covers_every_provider_and_matches_provider_info(tmp_path):
    for name in PROVIDER_NAMES:
        rec = free_tier_for(name)
        assert rec is not None, f"{name} missing from free-tier registry"
        info = get_provider(name, tmp_path).info
        assert info.free_category == rec.category, (
            f"{name}: ProviderInfo.free_category={info.free_category!r} "
            f"!= registry category={rec.category!r}")


def test_registry_classification():
    assert PROVIDER_FREE_TIERS["mock"].category == FREE
    assert PROVIDER_FREE_TIERS["mock"].simulated is True
    assert PROVIDER_FREE_TIERS["oci"].category == FREE_WITH_LIMITS
    assert PROVIDER_FREE_TIERS["oci"].ram_gb == 12.0
    assert PROVIDER_FREE_TIERS["oci"].storage_gb_free == 200.0
    assert PROVIDER_FREE_TIERS["gcp"].category == TRIAL_CREDIT
    assert PROVIDER_FREE_TIERS["aws"].category == TRIAL_CREDIT
    assert PROVIDER_FREE_TIERS["runpod"].category == PAID
    assert PROVIDER_FREE_TIERS["vast"].category == PAID
    # Non-VM options are never provisionable SSH hosts.
    zg = SHARED_INFERENCE_OPTIONS["zerogpu"]
    assert zg.category == FREE_WITH_LIMITS and zg.provisionable_vm is False
    assert zg.kind == "shared-inference"
    colab = EXCLUDED_OPTIONS["colab"]
    assert colab.category == "EXCLUDED" and colab.provisionable_vm is False


# --------------------------------------------------------------- strict gate

def test_free_only_allows_mock_and_oci():
    ev = assert_free_only("mock")
    assert ev["category"] == FREE and ev["simulated"] is True
    ev = assert_free_only("oci", hourly_usd=0.0, storage_gb=150.0)
    assert ev["category"] == FREE_WITH_LIMITS and ev["simulated"] is False


def test_free_only_refuses_paid_trial_and_unknown():
    for name in ("runpod", "vast", "gcp", "aws", "zerogpu", "colab",
                 "no-such-provider"):
        with pytest.raises(ProviderError, match="free-only refused"):
            assert_free_only(name)


def test_free_only_refuses_priced_offer_and_paid_storage():
    with pytest.raises(ProviderError, match="priced"):
        assert_free_only("oci", hourly_usd=0.01)
    with pytest.raises(ProviderError, match="free persistent storage"):
        assert_free_only("oci", hourly_usd=0.0, storage_gb=250.0)
    # Mock's fictional price is excepted but stays labelled simulated.
    ev = assert_free_only("mock", hourly_usd=0.42, storage_gb=999.0)
    assert ev["simulated"] is True


def test_provider_guard_free_only(tmp_path):
    with pytest.raises(ProviderError):
        get_provider("runpod", tmp_path).guard_free_only()
    ev = get_provider("mock", tmp_path).guard_free_only()
    assert ev["category"] == FREE


def test_setup_flow_free_only_refuses_paid_before_provisioning(tmp_path):
    req = SetupRequest(provider_name="runpod", engine_name="ollama",
                       model_id="qwen2.5-coder-7b-q4_k_m",
                       free_only=True, dry_run=True,
                       configure_agents=False,
                       config_dir=tmp_path / "cfg",
                       output_dir=tmp_path / "out")
    with pytest.raises(ProviderError, match="--free-only refused"):
        run_setup(req)
    # Nothing could have been provisioned: the gate fires before offers.


def test_setup_flow_free_only_mock_ok_step_recorded(tmp_path):
    req = SetupRequest(provider_name="mock", engine_name="mock",
                       model_id="qwen2.5-coder-7b-q4_k_m",
                       free_only=True, dry_run=True, configure_agents=False,
                       config_dir=tmp_path / "cfg",
                       output_dir=tmp_path / "out")
    result = run_setup(req)
    steps = {s["step"]: s["status"] for s in result.steps}
    assert steps.get("free_only") == "ok"
    assert result.state != "failed"


# ------------------------------------------------------------------- engines

def test_arm64_engine_support_is_honest():
    arm = set(engines_supporting("arm64"))
    assert {"ollama", "llama.cpp", "vllm", "mock"} <= arm
    # No verified ARM64 builds: must not be planned for ARM machines.
    assert "sglang" not in arm
    assert "lmstudio" not in arm
    x86 = set(engines_supporting("x86_64"))
    assert x86 == {"ollama", "vllm", "llama.cpp", "sglang", "lmstudio",
                   "mock"}
    assert engines_supporting("riscv") == ["mock"]  # simulator only
    assert set(engines_supporting("")) == x86


# ------------------------------------------------------------- recommendations

def test_recommend_for_oracle_a1_shape():
    recs = recommend_models_for_limited_machine(ram_gb=12.0, arch="arm64")
    ids = [r["model_id"] for r in recs]
    assert "qwen2.5-coder-7b-q4_k_m" in ids
    arm_ok = set(engines_supporting("arm64"))
    for r in recs:
        assert r["required_memory_gb"] <= 12.0
        assert r["engines"] and set(r["engines"]) <= arm_ok
        assert "CPU-only" in r["notes"]  # honest slowness warning


def test_recommend_respects_ram_ceiling():
    assert recommend_models_for_limited_machine(ram_gb=4.0, arch="arm64") == []
    small = recommend_models_for_limited_machine(ram_gb=12.0)
    assert all(r["required_memory_gb"] <= 12.0 for r in small)
    assert small  # 7B Q4 class fits a 12 GB box


# ------------------------------------------------------------------ fixtures

def test_oracle_fixture_matches_registry():
    fx = json.loads((FIXTURES / "oracle_free_tier.json").read_text())
    oci = PROVIDER_FREE_TIERS["oci"]
    assert fx["compute"]["home_region_only"] is True
    a1 = next(s for s in fx["compute"]["shapes"] if "A1" in s["shape"])
    assert a1["cpu_arch"] == "arm64" and a1["ram_gb_total"] == 12
    assert fx["storage"]["block_volume_gb_total"] == oci.storage_gb_free
    assert fx["idle_reclamation"]["window_days"] == 7
    assert "home region" in oci.region_notes.lower()
    assert "reclaim" in oci.idle_reclamation.lower()


def test_zerogpu_fixture_classification():
    fx = json.loads((FIXTURES / "zerogpu.json").read_text())
    assert fx["provisionable_vm"] is False
    assert fx["kind"] == "shared-inference"
    assert fx["daily_quota_minutes_included"]["free_account"] == 5


# ---------------------------------------------------------------- host-key modes

def test_verified_alias_maps_to_openssh_yes():
    for mode in ("verified", "yes"):
        argv = build_tunnel_command("example.com",
                                    strict_host_key_checking=mode)
        assert "StrictHostKeyChecking=yes" in argv
    argv = build_tunnel_command("example.com",
                                strict_host_key_checking="accept-new")
    assert "StrictHostKeyChecking=accept-new" in argv
    argv = build_tunnel_command("example.com")  # default stays ask
    assert "StrictHostKeyChecking=ask" in argv
    ex = SSHExecutor("example.com", strict_host_key_checking="verified")
    assert "StrictHostKeyChecking=yes" in ex.build_argv("true")


@pytest.mark.parametrize("mode", ["no", "", "off", "bogus"])
def test_host_key_checking_can_never_be_disabled(mode):
    with pytest.raises(ValueError):
        build_tunnel_command("example.com", strict_host_key_checking=mode)
    with pytest.raises(ValueError):
        SSHExecutor("example.com", strict_host_key_checking=mode)


# ------------------------------------------------------------------------ CLI

def test_cli_providers_default_shows_categories():
    out = run_cli("providers")
    assert out.returncode == 0, out.stderr
    for label in ("FREE", "FREE WITH LIMITS", "TRIAL / CREDIT", "PAID",
                  "EXCLUDED"):
        assert label in out.stdout
    assert "zerogpu" in out.stdout and "colab" in out.stdout


def test_cli_providers_free_only_filters_paid_and_trial():
    out = run_cli("providers", "--free-only")
    assert out.returncode == 0, out.stderr
    assert "\noci" in out.stdout and "FREE WITH LIMITS" in out.stdout
    assert "\nrunpod" not in out.stdout
    assert "\ngcp" not in out.stdout
    assert "\naws" not in out.stdout
    assert "zerogpu" in out.stdout  # labelled non-VM, still informative


def test_cli_init_free_only_refuses_paid_provider(tmp_path):
    cfg = tmp_path / "cfg"
    out = run_cli("init", "--provider", "runpod", "--free-only",
                  "--dry-run", "--no-agents",
                  extra_env={"CLOUDAI_CONFIG_DIR": str(cfg)})
    assert out.returncode != 0
    assert "--free-only refused" in (out.stdout + out.stderr)
    assert "PAID" in (out.stdout + out.stderr)


def test_cli_init_free_only_mock_records_free_step(tmp_path):
    cfg = tmp_path / "cfg"
    out = run_cli("init", "--provider", "mock", "--free-only",
                  "--dry-run", "--no-agents",
                  extra_env={"CLOUDAI_CONFIG_DIR": str(cfg)})
    assert out.returncode == 0, out.stdout + out.stderr
    assert "free_only" in out.stdout
    assert "FREE (simulated)" in out.stdout


def test_cli_models_recommend_arm64(tmp_path):
    out = run_cli("models", "recommend", "--ram", "12", "--vram", "0",
                  "--arch", "arm64",
                  extra_env={"CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg")})
    assert out.returncode == 0, out.stderr
    assert "qwen2.5-coder-7b-q4_k_m" in out.stdout
    assert "ollama" in out.stdout


def test_cli_tunnel_verified_mode_prints_yes(tmp_path):
    out = run_cli("tunnel", "--host", "example.com", "--print-only",
                  "--strict-host-key-checking", "verified",
                  extra_env={"CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg")})
    assert out.returncode == 0, out.stderr
    assert "StrictHostKeyChecking=yes" in out.stdout
    assert "StrictHostKeyChecking=no" not in out.stdout


def test_cli_ssh_status_unknown(tmp_path):
    pin = tmp_path / "kh"
    out = run_cli("ssh", "status", "--host", "127.0.0.1",
                  "--known-hosts-file", str(pin),
                  extra_env={"CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg")})
    assert out.returncode == 0, out.stderr
    assert "unknown" in out.stdout


# ------------------------------------------------- Oracle eligibility correction
# Zero-payment-method policy: Oracle stays FREE WITH LIMITS for EXISTING
# tenancies, but new signups demand payment-method verification (with a
# possible temporary authorization), so CloudForge must disclose that
# everywhere it recommends providers and must NOT recommend creating a
# new Oracle account.

def test_oci_discloses_payment_method_signup_requirements():
    rec = free_tier_for("oci")
    assert rec.category == FREE_WITH_LIMITS  # category unchanged
    assert rec.payment_method_required is True
    va = rec.verification_authorization.lower()
    assert "temporary" in va and "authorization" in va
    sr = rec.signup_restrictions.lower()
    assert "payment-method" in sr
    assert "not recommended" in sr
    assert "zero-payment-method" in sr
    # Existing tenancy: usable only with explicit confirmation.
    assert "existing" in sr
    assert "no paid resources" in sr
    assert "no outstanding billing exposure" in sr
    assert "never" in sr and "upgrades" in sr
    rl = rec.resource_limits.lower()
    assert "home region only" in rl
    assert "200 gb" in rl and "12 gb" in rl
    assert rec.eligibility_verified_at == "2026-12-28"


def test_free_only_evidence_carries_signup_disclosure():
    ev = assert_free_only("oci", hourly_usd=0.0)
    assert ev["payment_method_required"] is True
    assert "temporary" in ev["verification_authorization"].lower()
    assert "not recommended" in ev["signup_restrictions"].lower()
    assert ev["eligibility_verified_at"] == "2026-12-28"
    # Non-payment providers do not fabricate a disclosure.
    ev_mock = assert_free_only("mock")
    assert ev_mock["payment_method_required"] is False


def test_oci_guidance_never_recommends_new_account(tmp_path):
    p = get_provider("oci", tmp_path)
    text = (p.auth_instructions()
            + p._provision_guidance(None)).lower()
    assert "create a free account yourself" not in text
    assert "payment-method" in text
    assert "temporary authorization" in text
    assert "not recommended" in text
    assert "zero-payment-method" in text
    assert "no paid resources" in text
    assert "never" in text  # never creates / never upgrades


def test_setup_flow_oci_step_discloses_signup_payment(tmp_path):
    req = SetupRequest(provider_name="oci", engine_name="ollama",
                       model_id="qwen2.5-coder-7b-q4_k_m",
                       free_only=True, dry_run=True, configure_agents=False,
                       config_dir=tmp_path / "cfg",
                       output_dir=tmp_path / "out")
    result = run_setup(req)
    step = next(s for s in result.steps if s["step"] == "free_only")
    assert step["status"] == "ok"
    detail = step["detail"].lower()
    assert "payment-method" in detail
    assert "temporary authorization" in detail
    assert "not recommended" in detail
    assert "no paid resources" in detail


def test_cli_providers_disclose_oracle_payment_requirement(tmp_path):
    env = {"CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg")}
    out = run_cli("providers", "--free-only", extra_env=env)
    assert out.returncode == 0, out.stderr
    low = out.stdout.lower()
    assert "payment-method" in low
    assert "not recommended" in low
    assert "zero-payment-method" in low
    assert "temporary authorization" in low
    out2 = run_cli("providers", extra_env=env)
    assert "payment-method" in out2.stdout.lower()
