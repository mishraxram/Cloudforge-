"""Storage abstraction + command-group regressions (brief Phase 2/3).

- Mock persistent volumes: create/list/attach/detach/delete(confirm-gated);
  volumes SURVIVE compute deletion; delete(compute) never deletes volumes.
- Unsupported providers say so (no fake volumes).
- setup_flow: --persistent-storage-gb creates+attaches on mock, recorded in
  config/plan; unsupported provider records an explicit unsupported step.
- CLI groups on both entry points: storage / instances / connect / costs /
  config (redacted) / logs -- mapped onto real handlers, no placeholders.
"""
import json

import pytest

pytest.importorskip("typer")

from typer.testing import CliRunner  # noqa: E402

from cloudai_launcher import cli as cloudai_cli  # noqa: E402
from cloudai_launcher import cloudforge_cli  # noqa: E402
from cloudai_launcher.config import load_config  # noqa: E402
from cloudai_launcher.errors import ProviderError  # noqa: E402
from cloudai_launcher.providers.mock import MockProvider  # noqa: E402
from cloudai_launcher.providers.runpod import RunPodProvider  # noqa: E402
from cloudai_launcher.setup_flow import SetupRequest, run_setup  # noqa: E402

MODEL = "qwen2.5-coder-7b-q4_k_m"
runner = CliRunner()


def _out(result):
    try:
        return (result.output or "") + "\n" + (result.stderr or "")
    except Exception:
        return result.output or ""


# ------------------------------------------------------------------- mock storage
def test_mock_storage_crud_and_confirm_gated_delete(tmp_path):
    provider = MockProvider(tmp_path / "cfg")
    vol = provider.create_storage(name="weights", size_gb=50,
                                  purpose="model_weights")
    assert vol.id.startswith("mock-vol-") and vol.persistent
    assert [v.id for v in provider.list_storage()] == [vol.id]
    attached = provider.attach_storage(vol.id, "inst-1")
    assert attached.status == "attached"
    assert attached.attached_instance_id == "inst-1"
    detached = provider.detach_storage(vol.id)
    assert detached.status == "available" and not detached.attached_instance_id
    with pytest.raises(ProviderError, match="confirm=True"):
        provider.delete_storage(vol.id)
    provider.delete_storage(vol.id, confirm=True)
    assert provider.list_storage() == []


def test_mock_storage_bad_purpose_and_size(tmp_path):
    provider = MockProvider(tmp_path / "cfg")
    with pytest.raises(ProviderError, match="unknown storage purpose"):
        provider.create_storage(size_gb=10, purpose="everything")
    with pytest.raises(ProviderError, match="positive"):
        provider.create_storage(size_gb=0)


def test_volume_survives_instance_delete(tmp_path):
    provider = MockProvider(tmp_path / "cfg")
    from cloudai_launcher.providers.base import InstanceSpec
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", hourly_usd=0.44,
                        persistent_storage_gb=80, storage_purpose="model_weights")
    inst = provider.provision(spec, confirm_paid=True, budget_cap_usd=500.0)
    assert inst.storage_id
    provider.delete(inst.id, confirm=True)
    volumes = provider.list_storage()
    assert len(volumes) == 1                      # volume NOT deleted
    assert volumes[0].id == inst.storage_id
    assert volumes[0].status == "available"        # detached, data intact
    assert volumes[0].attached_instance_id == ""


def test_unsupported_provider_storage_says_so(monkeypatch):
    # Updated for the storage-research milestone: read-only listing is
    # implemented (offline contract tests cover parsing), but every
    # billable op stays DISABLED and makes no API call.
    provider = RunPodProvider(api_key="test-key")
    assert provider.info.capability("persistent_storage") is False
    monkeypatch.setattr(provider, "_request",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("HTTP attempted for disabled op")))
    with pytest.raises(ProviderError, match="DISABLED"):
        provider.create_storage(size_gb=10)
    est = provider.estimate_storage_cost(10)
    assert est["monthly_usd"] == pytest.approx(0.9)  # documented $0.09/GB/mo
    assert "$0.09/GB/month" in est["basis"]


# ------------------------------------------------------------------- setup_flow plumbing
def _req(tmp_path, **kw):
    base = dict(provider_name="mock", model_id=MODEL, budget_cap_usd=1000.0,
                confirm_paid=True, local_port=11997,
                config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen")
    base.update(kw)
    return SetupRequest(**base)


def test_setup_creates_and_records_persistent_volume(tmp_path):
    res = run_setup(_req(tmp_path, persistent_storage_gb=100,
                         storage_purpose="model_weights"))
    assert res.config.storage_id.startswith("mock-vol-")
    assert res.config.persistent_storage_gb == 100
    assert res.config.storage_purpose == "model_weights"
    vols = MockProvider(tmp_path / "cfg").list_storage()
    assert len(vols) == 1 and vols[0].size_gb == 100
    assert vols[0].attached_instance_id == res.config.instance_id
    assert any(s["step"] == "storage" and s["status"] == "ok" for s in res.steps)


def test_setup_without_storage_creates_no_volume(tmp_path):
    res = run_setup(_req(tmp_path))
    assert res.config.storage_id == ""
    assert MockProvider(tmp_path / "cfg").list_storage() == []


# ------------------------------------------------------------------- CLI groups (argparse)
def test_cli_storage_lifecycle(tmp_path, capsys):
    cd = str(tmp_path / "cfg")
    assert cloudai_cli.main(["storage", "create", "--provider", "mock",
                             "--config-dir", cd, "--size-gb", "25",
                             "--purpose", "workspace"]) == 0
    out = capsys.readouterr().out
    vol_id = [t for t in out.split() if t.startswith("mock-vol-")][0]
    assert vol_id in out
    assert cloudai_cli.main(["storage", "list", "--provider", "mock",
                             "--config-dir", cd]) == 0
    assert vol_id in capsys.readouterr().out
    # Delete without --yes refuses and deletes nothing.
    assert cloudai_cli.main(["storage", "delete", "--provider", "mock",
                             "--config-dir", cd, vol_id]) == 2
    assert cloudai_cli.main(["storage", "list", "--provider", "mock",
                             "--config-dir", cd]) == 0
    assert vol_id in capsys.readouterr().out
    assert cloudai_cli.main(["storage", "delete", "--provider", "mock",
                             "--config-dir", cd, "--yes", vol_id]) == 0
    assert cloudai_cli.main(["storage", "list", "--provider", "mock",
                             "--config-dir", cd]) == 0
    assert "No persistent volumes" in capsys.readouterr().out


def test_cli_storage_unsupported_provider_honest(tmp_path):
    rc = cloudai_cli.main(["storage", "list", "--provider", "runpod",
                           "--config-dir", str(tmp_path / "cfg")])
    assert rc == 2  # ProviderError -> clean error, no fake volume


def test_cli_instances_connect_costs_config(tmp_path, capsys):
    cd = str(tmp_path / "cfg")
    gen = str(tmp_path / "gen")
    rc = cloudai_cli.main(["init", "--provider", "mock", "--model", MODEL,
                           "--budget-cap", "500", "--yes-paid",
                           "--persistent-storage-gb", "40",
                           "--config-dir", cd, "--output-dir", gen])
    assert rc == 0, capsys.readouterr().err
    cfg = load_config(tmp_path / "cfg")
    assert cfg.instance_id and cfg.storage_id

    assert cloudai_cli.main(["instances", "list", "--config-dir", cd]) == 0
    out = capsys.readouterr().out
    assert cfg.instance_id in out and "current" in out
    assert cloudai_cli.main(["instances", "show", "--config-dir", cd,
                             cfg.instance_id]) == 0
    assert "storage:" in capsys.readouterr().out

    assert cloudai_cli.main(["connect", "status", "--config-dir", cd]) == 0
    out = capsys.readouterr().out
    assert cfg.endpoint in out and "instance_created" in out

    assert cloudai_cli.main(["costs", "estimate", "--config-dir", cd]) == 0
    out = capsys.readouterr().out
    assert "per 30 days" in out and "NOT a provider-enforced" in out
    assert cloudai_cli.main(["costs", "usage", "--config-dir", cd]) == 2
    assert "not available" in capsys.readouterr().out

    assert cloudai_cli.main(["config", "show", "--config-dir", cd]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["storage_id"] == cfg.storage_id
    assert data["deployment_state"] == "instance_created"


def test_cli_logs_and_typer_groups(tmp_path):
    cd = str(tmp_path / "cfg")
    gen = str(tmp_path / "gen")
    rc = cloudai_cli.main(["init", "--provider", "mock", "--model", MODEL,
                           "--budget-cap", "500", "--yes-paid",
                           "--config-dir", cd, "--output-dir", gen])
    assert rc == 0
    # dashboard.json lives in output dir; logs searches config dir then
    # ./generated -- point cwd-generated search via config-dir dashboard copy.
    import shutil
    shutil.copy(tmp_path / "gen" / "dashboard.json", tmp_path / "cfg" / "dashboard.json")
    app = cloudforge_cli.build_app()
    result = runner.invoke(app, ["logs", "--config-dir", cd])
    assert result.exit_code == 0, _out(result)
    assert "provision" in result.output

    result = runner.invoke(app, ["storage", "list", "--provider", "mock",
                                 "--config-dir", cd])
    assert result.exit_code == 0, _out(result)
    result = runner.invoke(app, ["costs", "estimate", "--config-dir", cd])
    assert result.exit_code == 0, _out(result)
    assert "per 30 days" in result.output
    result = runner.invoke(app, ["--help"])
    for grp in ("instances", "storage", "connect", "costs", "logs"):
        assert grp in result.output, grp
