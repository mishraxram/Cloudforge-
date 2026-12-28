"""Mock-first E2E lifecycle (brief: complete mock workflow, steps 1-13).

The orchestrator must: create mock instance+volume, install engine on
the simulated remote, download+verify model there, start+health-check,
pass separated serving probes against the local stand-in, simulate the
tunnel, configure+launch an existing agent via a fake executable, stop
compute while storage survives, and recover to ready. Every failure
stage must stop honestly (no downstream fake success) while storage
still survives. All results labelled MOCK/SIMULATED.
"""
import json

import pytest

from cloudai_launcher import cli as cloudai_cli
from cloudai_launcher.config import load_config
from cloudai_launcher.mock_workflow import run_mock_lifecycle
from cloudai_launcher.ui import PlainUI
from cloudai_launcher.wizard import run_wizard

HAPPY_STAGES = ["mock_provision", "mock_storage", "engine_install",
                "model_resources", "model_download", "model_verify",
                "engine_start", "engine_health", "serving_probe",
                "tunnel_simulation", "agent_launch", "compute_stop",
                "storage_survival", "recovery"]


def test_mock_lifecycle_happy_path_all_stages(tmp_path):
    res = run_mock_lifecycle(tmp_path / "cfg")
    assert res["mock"] is True and "MOCK" in res["label"]
    assert res["state"] == "ready" and res["failed_stage"] is None
    stages = [s["stage"] for s in res["steps"]]
    assert stages == HAPPY_STAGES, stages
    assert all(s["status"] in ("ok", "simulated") for s in res["steps"])
    # Storage: created, attached, survives compute stop, present at end.
    assert res["storage_id"].startswith("mock-vol-")
    assert res["storage_survives_stop"] is True
    assert res["storage_present_at_end"] is True
    assert res["recovered"] is True
    # Checksum verified (ollama digest-prefix evidence in simulation).
    assert res["checksum_match"] is True
    # Serving: core ok, protocols reported separately (mock server serves
    # all three -- recorded per-protocol, not as a blanket claim).
    assert res["serving"]["ok"] is True
    assert res["serving"]["checks"]["chat_completion"] is True
    assert res["serving"]["protocols"]["responses"] is True
    assert res["serving"]["agent_compatibility"]["codex"] is True
    # Agent launch: fake executable ran, token reached child env, and the
    # token VALUE appears nowhere in the report.
    launch = res["agent_launch"]
    assert launch["ok"] is True
    assert launch["marker"]["argv"] == ["-p", "mock lifecycle smoke"]
    assert launch["marker"]["has_token"] is True
    assert "mock-lifecycle-token" not in json.dumps(res)
    # Simulated state persisted on disk for inspection.
    assert (tmp_path / "cfg" / "simulated-remote.json").is_file()


@pytest.mark.parametrize("fail_at,expected_stage", [
    ("install", "engine_install"),
    ("download", "model_download"),
    ("verify", "model_verify"),
    ("start", "engine_start"),
    ("health", "engine_health"),
    ("probe", "serving_probe"),
])
def test_mock_lifecycle_failure_stages_stop_honestly(tmp_path, fail_at, expected_stage):
    res = run_mock_lifecycle(tmp_path / "cfg", fail_at=fail_at)
    assert res["state"] == "failed"
    assert res["failed_stage"] == expected_stage
    failed = [s for s in res["steps"] if s["status"] == "failed"]
    assert failed and failed[0]["stage"] == expected_stage
    # No downstream success faked: agent never launched, never ready.
    assert not any(s["stage"] == "agent_launch" and s["status"] == "ok"
                   for s in res["steps"])
    # ...but persistent storage still survives the failure.
    assert res.get("storage_present_at_end") is True


def test_mock_lifecycle_llama_and_vllm_engines(tmp_path):
    for engine in ("llama.cpp", "vllm"):
        res = run_mock_lifecycle(tmp_path / engine, engine_name=engine)
        assert res["state"] == "ready", (engine, res["steps"])
        assert res["checksum_match"] is True


def test_mock_lifecycle_cli_and_fail_exit_codes(tmp_path, capsys):
    cd = str(tmp_path / "cfg")
    rc = cloudai_cli.main(["mock-lifecycle", "--config-dir", cd])
    assert rc == 0
    out = capsys.readouterr().out
    assert "MOCK lifecycle simulation" in out and "state: ready" in out

    rc = cloudai_cli.main(["mock-lifecycle", "--config-dir", str(tmp_path / "cfg2"),
                           "--fail-at", "verify"])
    assert rc == 2
    out = capsys.readouterr().out
    assert "state: failed" in out and "failed_stage=model_verify" in out


def test_wizard_storage_selection_flows_to_config(tmp_path, monkeypatch):
    """Wizard step 5 asks persistent storage; values reach SetupRequest."""
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    monkeypatch.setenv("CLOUDAI_CONFIG_DIR", str(tmp_path / "cfg"))
    # provider, machine, budget, hours, engine, storage-GB=42, purpose,
    # ssh(blank), model, vram, agents, confirm
    answers = iter(["1", "", "500", "", "", "42", "", "", "", "", "", ""])

    def scripted(prompt=""):
        return next(answers)

    ui = PlainUI(input_fn=scripted)
    outcome = run_wizard(tmp_path / "cfg", tmp_path / "out", ui=ui)
    assert outcome["cancelled"] is False
    cfg = load_config(tmp_path / "cfg")
    assert cfg.persistent_storage_gb == 42
    assert cfg.storage_purpose == "model_weights"
    assert cfg.storage_id.startswith("mock-vol-")  # mock provider honoured it
    assert outcome["result"].config.storage_id == cfg.storage_id
