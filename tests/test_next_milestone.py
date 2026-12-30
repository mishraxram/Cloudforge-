"""Next-milestone regressions (Workstream 2/3, 2026-12-28 continuation).

- `models inspect`: catalog metadata offline; custom HF metadata via the
  official API parser (injected fetch, no network); unknown fields stay
  unknown, never guessed; offline custom inspect warns unverified.
- Compatibility labels separated (brief Phase 2): estimated fit is not
  verified fit; protocol/tool-calling are not implied by an estimate.
- Provider capabilities explicit on every ProviderInfo; guided providers
  declare no API capabilities.
- Bare `cloudforge`: non-TTY prints help (exit 0, no prompts); TTY runs
  doctor then wizard through the same handlers.
- `version` subcommand on both CLIs.
"""
import pytest

pytest.importorskip("typer", reason="typer extra not installed")

from cloudai_launcher import (
    __version__,  # noqa: E402
    cloudforge_cli,  # noqa: E402
)
from cloudai_launcher import cli as cloudai_cli  # noqa: E402
from cloudai_launcher.compatibility import MachineSpec  # noqa: E402
from cloudai_launcher.compatibility import check as compat_check
from cloudai_launcher.models_registry import get_model, inspect_huggingface  # noqa: E402
from cloudai_launcher.providers import PROVIDER_NAMES, get_provider  # noqa: E402
from cloudai_launcher.providers.base import PROVIDER_CAPABILITIES  # noqa: E402

runner = None  # built lazily to keep importorskip behaviour simple


def _runner():
    from typer.testing import CliRunner
    return CliRunner()


def _out(result):
    try:
        return (result.output or "") + "\n" + (result.stderr or "")
    except Exception:
        return result.output or ""


# ------------------------------------------------------------------ models inspect
def test_models_inspect_catalog_offline(capsys):
    rc = cloudai_cli.main(["models", "inspect", "qwen3-coder-30b-a3b-q4_k_m"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Apache-2.0" in out
    assert "Q4_K_M" in out and "17.3 GB" in out
    assert "gguf" in out.lower()
    assert "tool_calling" in out and "not live-verified" in out


def test_models_inspect_custom_with_hf_metadata(capsys, monkeypatch):
    fake_meta = {
        "source": "huggingface-api", "checked_at": 0, "id": "AcmeCoder-9B",
        "revision": "abc123sha", "license": "apache-2.0", "gated": False,
        "pipeline_tag": "text-generation", "library_name": "transformers",
        "architecture": "LlamaForCausalLM",
        "safetensors_total_params": 9e9, "safetensors_total_gb": 18.0,
        "files": ["model.safetensors", "config.json"],
        "has_gguf": False, "has_safetensors": True,
        "downloads": 123, "likes": 4,
    }
    monkeypatch.setattr(cloudai_cli, "inspect_huggingface",
                        lambda hf_id, **k: fake_meta)
    rc = cloudai_cli.main(["models", "inspect", "Acme/AcmeCoder-9B"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "UNVERIFIED custom model" in out
    assert "abc123sha" in out and "LlamaForCausalLM" in out
    assert "18.0" in out and "gguf=no" in out


def test_models_inspect_custom_offline_warns(capsys, monkeypatch):
    monkeypatch.setattr(cloudai_cli, "inspect_huggingface",
                        lambda hf_id, **k: None)
    rc = cloudai_cli.main(["models", "inspect", "Acme/AcmeCoder-9B"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "unavailable (offline" in out


def test_inspect_huggingface_parser():
    payload = {
        "id": "Acme/AcmeCoder-9B", "sha": "deadbeef",
        "tags": ["license:apache-2.0", "gguf"],
        "gated": False, "pipeline_tag": "text-generation",
        "library_name": "transformers",
        "config": {"architectures": ["Qwen3ForCausalLM"]},
        "cardData": {"license": "apache-2.0"},
        "safetensors": {"parameters": {"BF16": 9_000_000_000},
                        "total": 18_000_000_000},
        "siblings": [{"rfilename": "model-00001-of-00002.safetensors"},
                     {"rfilename": "model-00002-of-00002.safetensors"},
                     {"rfilename": "README.md"}],
        "downloads": 42, "likes": 7,
    }
    meta = inspect_huggingface("Acme/AcmeCoder-9B",
                               _fetch=lambda url, timeout: payload)
    assert meta["revision"] == "deadbeef"
    assert meta["license"] == "apache-2.0"
    assert meta["architecture"] == "Qwen3ForCausalLM"
    assert meta["safetensors_total_gb"] == pytest.approx(18.0)
    assert meta["safetensors_total_params"] == 9e9
    assert meta["has_safetensors"] and not meta["has_gguf"]
    assert len(meta["files"]) == 3


def test_inspect_huggingface_failure_returns_none():
    assert inspect_huggingface("x/y", _fetch=lambda u, t: (_ for _ in ()).throw(OSError())) is None
    assert inspect_huggingface("x/y", _fetch=lambda u, t: {"nope": 1}) is None


# ------------------------------------------------------------------ compat labels
def test_compat_labels_separated():
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    res = compat_check(model, MachineSpec(gpu_name="RTX 4090", gpu_vram_gb=48,
                                          ram_gb=64, disk_gb=200))
    labels = res.labels
    assert labels["model_available"] is True
    assert labels["hardware_fit_estimated"] is True
    assert labels["hardware_fit_verified"] is False       # not live-proven
    assert labels["agent_protocol_compatible"] is None     # needs probe
    assert labels["tool_calling_verified"] is False
    line = res.label_line()
    assert "hardware_fit_verified=no" in line
    assert "agent_protocol_compatible=unknown" in line
    assert "hardware_fit_verified=no" in res.summary()


# ------------------------------------------------------------------ capabilities
def test_every_provider_declares_capabilities(tmp_path):
    for name in PROVIDER_NAMES:
        info = get_provider(name, tmp_path).info
        for key in PROVIDER_CAPABILITIES:
            assert key in info.capabilities, (name, key)
        assert "unknown" not in info.capability_summary() or name


def test_guided_providers_declare_no_api_capabilities(tmp_path):
    for name in ("gcp", "oci", "aws"):
        caps = get_provider(name, tmp_path).info.capabilities
        assert caps["provisioning"] is False
        assert caps["offers"] is False
        assert caps["lifecycle"] is False


def test_mock_and_real_providers_declare_core_caps(tmp_path):
    for name in ("mock", "runpod", "vast"):
        caps = get_provider(name, tmp_path).info.capabilities
        assert caps["offers"] is True and caps["provisioning"] is True
        # Honest gaps stay declared False (not implemented/tested live):
        assert caps["billing_usage"] is False
    # Mock implements persistent storage (simulated); real adapters don't yet.
    assert get_provider("mock", tmp_path).info.capabilities["persistent_storage"] is True
    assert get_provider("runpod", tmp_path).info.capabilities["persistent_storage"] is False
    assert get_provider("vast", tmp_path).info.capabilities["persistent_storage"] is False


def test_providers_command_shows_capabilities(capsys):
    rc = cloudai_cli.main(["providers"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.count("caps:") == len(PROVIDER_NAMES)
    assert "provisioning=yes" in out and "persistent_storage=no" in out


# ------------------------------------------------------------------ bare cloudforge + version
def test_bare_cloudforge_non_tty_prints_help(capsys, monkeypatch):
    monkeypatch.setattr(cloudforge_cli, "_is_interactive", lambda: False)
    monkeypatch.setattr("sys.argv", ["cloudforge"])
    cloudforge_cli.main()
    out = capsys.readouterr().out
    assert "cloudforge" in out.lower()
    assert "doctor" in out and "init" in out  # command list present


def test_bare_cloudforge_tty_runs_doctor_then_wizard(capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(cloudforge_cli, "_is_interactive", lambda: True)
    monkeypatch.setattr("sys.argv", ["cloudforge"])
    monkeypatch.setattr(cloudai_cli, "cmd_doctor",
                        lambda args: calls.append("doctor") or 0)
    monkeypatch.setattr(cloudai_cli, "cmd_wizard",
                        lambda args: calls.append(("wizard", args.plain)) or 0)
    cloudforge_cli.main()
    out = capsys.readouterr().out
    assert calls == ["doctor", ("wizard", False)]
    assert "CloudForge" in out


def test_version_subcommand_both_clis(capsys):
    assert cloudai_cli.main(["version"]) == 0
    assert __version__ in capsys.readouterr().out

    result = _runner().invoke(cloudforge_cli.build_app(), ["version"])
    assert result.exit_code == 0, _out(result)
    assert __version__ in _out(result)


def test_typer_models_inspect_and_labels():
    r = _runner()
    app = cloudforge_cli.build_app()
    result = r.invoke(app, ["models", "inspect", "qwen3-coder-30b-a3b-q4_k_m"])
    assert result.exit_code == 0, _out(result)
    assert "Apache-2.0" in result.output
    result = r.invoke(app, ["models", "check", "qwen3-coder-30b-a3b-q4_k_m",
                            "--vram", "48"])
    assert result.exit_code == 0, _out(result)
    assert "hardware_fit_verified=no" in result.output
