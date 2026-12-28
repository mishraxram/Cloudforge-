"""Phase 3: branded `cloudforge` (Typer) CLI alongside `cloudai` (argparse).

Both entry points delegate to the same handlers, so guards and output are
identical. These tests drive the Typer app in-process (CliRunner) with no
network and no cloud credentials. If Typer is absent (core-only install),
the module-level graceful-degradation path is tested instead.
"""
import pytest

pytest.importorskip("typer", reason="typer extra not installed (cloudforge CLI)")

from typer.testing import CliRunner  # noqa: E402

from cloudai_launcher import cli as cloudai_cli  # noqa: E402
from cloudai_launcher import cloudforge_cli  # noqa: E402

runner = CliRunner()


def _combined(result) -> str:
    out = result.output or ""
    try:
        err = result.stderr
    except Exception:
        err = ""
    return out + "\n" + (err or "")


def test_help_lists_core_commands():
    result = runner.invoke(cloudforge_cli.build_app(), ["--help"])
    assert result.exit_code == 0, _combined(result)
    for cmd in ("init", "status", "wizard", "doctor", "proxy", "tunnel",
                "models", "agents", "test-endpoint"):
        assert cmd in result.output, cmd


def test_version_flag(capsys):
    import cloudai_launcher

    result = runner.invoke(cloudforge_cli.build_app(), ["--version"])
    assert result.exit_code == 0, _combined(result)
    assert cloudai_launcher.__version__ in _combined(result)


def test_status_with_empty_config(tmp_path):
    result = runner.invoke(
        cloudforge_cli.build_app(),
        ["status", "--config-dir", str(tmp_path / "cfg")])
    assert result.exit_code == 0, _combined(result)
    assert "No setup recorded" in _combined(result)


def test_init_dry_run_writes_plan_only(tmp_path):
    result = runner.invoke(
        cloudforge_cli.build_app(),
        ["init", "--provider", "mock", "--dry-run",
         "--config-dir", str(tmp_path / "cfg"),
         "--output-dir", str(tmp_path / "gen")])
    assert result.exit_code == 0, _combined(result)
    assert "dry-run" in _combined(result)
    assert (tmp_path / "gen" / "remote-setup.sh").is_file()
    assert not (tmp_path / "cfg" / "config.json").exists()


def test_init_without_cap_refused_cleanly(tmp_path):
    result = runner.invoke(
        cloudforge_cli.build_app(),
        ["init", "--provider", "mock", "--yes-paid",
         "--config-dir", str(tmp_path / "cfg"),
         "--output-dir", str(tmp_path / "gen")])
    assert result.exit_code == 2
    assert "No finite budget cap" in _combined(result)
    assert "Traceback" not in _combined(result)
    assert not (tmp_path / "cfg" / "mock-state.json").exists()


def test_models_list_and_check():
    app = cloudforge_cli.build_app()
    result = runner.invoke(app, ["models", "list"])
    assert result.exit_code == 0, _combined(result)
    assert "qwen3-coder-30b-a3b-q4_k_m" in result.output

    # 48 GB card fits at the default 32K context -> OK + exit 0.
    result = runner.invoke(
        app, ["models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "48"])
    assert result.exit_code == 0, _combined(result)
    assert "OK" in result.output
    # 24 GB at 32K is borderline-over (~24.1 GB): honest refusal, exit 2.
    result = runner.invoke(
        app, ["models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "24"])
    assert result.exit_code == 2, _combined(result)
    assert "DOES NOT FIT" in result.output


def test_cloudai_argparse_entrypoint_untouched():
    parser = cloudai_cli.build_parser()
    args = parser.parse_args(["status"])
    assert args.command == "status"
    args = parser.parse_args(["init", "--provider", "mock"])
    assert args.command == "init" and args.provider == "mock"


def test_missing_typer_degrades_gracefully(monkeypatch, capsys):
    monkeypatch.setattr(cloudforge_cli, "typer", None)
    with pytest.raises(SystemExit) as excinfo:
        cloudforge_cli.main()
    assert excinfo.value.code == 2
    assert "cloudforge" in capsys.readouterr().err
