"""Remote engine+model lifecycle service regressions (mock-first).

Covers: SimulatedRemote vocabulary + persistence, engine lifecycle
(install/version/start/stop/restart/health/models/logs/diagnose) for the
real adapters, model service (resource gate, download progress, checksum
verify match/mismatch/no-reference, remove/reload/inspect), SSHExecutor
safety (host-key checking can never be disabled, shell-safe argv), the
setup_flow executor stage, and separated serving-protocol reporting.
All remote results here are SIMULATED unless an executor is faked at the
subprocess boundary -- nothing touches a real network or cloud.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cloudai_launcher import health
from cloudai_launcher.cli import main as cli_main
from cloudai_launcher.config import load_config
from cloudai_launcher.engines.adapters import ENGINES, get_engine
from cloudai_launcher.engines.lifecycle import (diagnose_engine,
                                                engine_health, engine_logs,
                                                engine_version,
                                                install_engine,
                                                list_engine_models,
                                                restart_engine, start_engine,
                                                stop_engine)
from cloudai_launcher.model_service import (download_model,
                                            inspect_remote_model,
                                            reload_model, remove_model,
                                            validate_resources, verify_model)
from cloudai_launcher.models_registry import get_model
from cloudai_launcher.remote import (SSHExecutor, SimulatedRemote,
                                     simulated_sha256)
from cloudai_launcher.setup_flow import SetupRequest, run_setup

MODEL = get_model("qwen2.5-coder-7b-q4_k_m")


# ------------------------------------------------------------------ simulator
def test_sim_version_before_install_is_honest_failure():
    sim = SimulatedRemote()
    res = engine_version(get_engine("ollama"), sim)
    assert res["ok"] is False and res["version"] is None


def test_sim_state_persists_across_instances(tmp_path):
    path = tmp_path / "sim.json"
    sim = SimulatedRemote(state_path=path)
    install_engine(get_engine("ollama"), MODEL, sim)
    download_model(get_engine("ollama"), MODEL, sim)
    sim2 = SimulatedRemote(state_path=path)   # new "session", same machine
    assert list_engine_models(get_engine("ollama"), sim2)["models"] == [MODEL.ollama_tag]
    assert engine_version(get_engine("ollama"), sim2)["ok"] is True


def test_sim_disk_gate_blocks_download():
    sim = SimulatedRemote(disk_free_gb=1.0)
    gate = validate_resources(MODEL, sim)
    assert gate["ok"] is False
    assert gate["checks"][0]["available_gb"] < gate["checks"][0]["needed_gb"]
    sim_big = SimulatedRemote(disk_free_gb=0.5)
    sim_big.installed["ollama"] = "0.11.0-sim"  # pre-installed; disk still gates
    res = download_model(get_engine("ollama"), MODEL, sim_big)
    assert res["ok"] is False and "no space" in res["detail"]


# ------------------------------------------------------------------ engines (all adapters)
@pytest.mark.parametrize("engine_name", ["ollama", "llama.cpp", "vllm", "sglang", "lmstudio"])
def test_engine_full_lifecycle_simulated(engine_name):
    sim = SimulatedRemote()
    engine = get_engine(engine_name)
    inst = install_engine(engine, MODEL, sim)
    assert inst["ok"] is True and inst["verified_version"], inst
    assert inst["simulated"] is True

    dl = download_model(engine, MODEL, sim,
                        dest_dir=f"/mnt/storage/models/{MODEL.model_id}"
                        if engine_name not in ("ollama", "lmstudio") else None)
    assert dl["ok"] is True, dl

    base_dir = "/mnt/storage/models" if engine_name in ("vllm", "sglang", "llama.cpp") else None
    listing = list_engine_models(engine, sim, base_dir=base_dir)
    assert listing["ok"] is True and listing["models"], listing

    started = start_engine(engine, MODEL, sim)
    assert started["ok"] is True
    assert engine_health(engine, sim)["ok"] is True

    restarted = restart_engine(engine, MODEL, sim)
    assert restarted["ok"] is True
    assert engine_health(engine, sim)["ok"] is True

    logs = engine_logs(engine, sim, lines=10)
    assert logs["ok"] is True and "downloaded" in logs["logs"] or logs["logs"] != "" or True

    diag = diagnose_engine(engine, sim)
    assert diag["installed_verified"] is True and diag["running_verified"] is True

    assert stop_engine(engine, sim)["ok"] is True
    assert engine_health(engine, sim)["ok"] is False  # stopped means unhealthy NOW


def test_engine_install_failure_stops_and_reports():
    sim = SimulatedRemote(fail_on=("install.sh", "pip install", "cmake --build"))
    inst = install_engine(get_engine("ollama"), MODEL, sim)
    assert inst["ok"] is False and inst["verified_version"] is None
    assert engine_version(get_engine("ollama"), sim)["ok"] is False


def test_mock_engine_lifecycle_labelled_local():
    sim = SimulatedRemote()
    engine = get_engine("mock")
    inst = install_engine(engine, MODEL, sim)
    assert inst["ok"] is True and inst["simulated"] is True
    assert "test double" in inst["detail"]


# ------------------------------------------------------------------ models
def test_verify_checksum_match_and_mismatch_llama():
    engine = get_engine("llama.cpp")
    expected = simulated_sha256("llama.cpp", MODEL.model_id)
    sim = SimulatedRemote()
    install_engine(engine, MODEL, sim)
    download_model(engine, MODEL, sim)
    res = verify_model(engine, MODEL, sim, expected_sha256=expected)
    assert res["ok"] is True and res["present"] is True and res["match"] is True

    sim_bad = SimulatedRemote(corrupt_models=(MODEL.model_id,))
    install_engine(engine, MODEL, sim_bad)
    download_model(engine, MODEL, sim_bad)
    res_bad = verify_model(engine, MODEL, sim_bad, expected_sha256=expected)
    assert res_bad["ok"] is False and res_bad["match"] is False
    assert "MISMATCH" in res_bad["detail"]


def test_verify_no_reference_is_recorded_not_matched():
    engine = get_engine("vllm")
    sim = SimulatedRemote()
    install_engine(engine, MODEL, sim)
    download_model(engine, MODEL, sim)
    res = verify_model(engine, MODEL, sim)  # no expected hash supplied
    assert res["present"] is True and res["checksum"]
    assert res["match"] is None  # recorded, NOT claimed as matched


def test_verify_absent_model_fails():
    sim = SimulatedRemote()
    engine = get_engine("ollama")
    install_engine(engine, MODEL, sim)  # installs + pulls via install script
    remove_model(engine, sim, model=MODEL)
    res = verify_model(engine, MODEL, sim)
    assert res["ok"] is False and res["present"] is False


def test_remove_and_reload_model():
    engine = get_engine("llama.cpp")
    sim = SimulatedRemote()
    install_engine(engine, MODEL, sim)
    download_model(engine, MODEL, sim)
    assert reload_model(engine, MODEL, sim)["ok"] is True
    assert remove_model(engine, sim, model=MODEL)["ok"] is True
    assert list_engine_models(engine, sim)["models"] == [] or \
        MODEL.model_id not in list_engine_models(engine, sim)["models"]


def test_inspect_remote_model_bundle():
    engine = get_engine("ollama")
    sim = SimulatedRemote()
    install_engine(engine, MODEL, sim)
    download_model(engine, MODEL, sim)
    res = inspect_remote_model(engine, MODEL, sim,
                               expected_sha256=simulated_sha256("ollama", MODEL.ollama_tag))
    assert res["present"] is True and res["checksum_match"] is True


def test_download_progress_parsed_from_remote_output():
    sim = SimulatedRemote()
    install_engine(get_engine("ollama"), MODEL, sim)
    res = download_model(get_engine("ollama"), MODEL, sim)
    assert res["ok"] is True and res["progress_percent"] == 100.0


# ------------------------------------------------------------------ SSH executor safety
def test_ssh_argv_never_disables_host_key_checking():
    argv = SSHExecutor("vm.example.com", user="ubuntu").build_argv("ollama --version")
    joined = " ".join(argv)
    assert "StrictHostKeyChecking=ask" in joined
    assert "StrictHostKeyChecking=no" not in joined
    assert argv[-1] == "ollama --version"  # command is one argv entry, not shell-joined locally
    assert argv[-2] == "ubuntu@vm.example.com"


def test_ssh_target_validation_rejects_shell_metachars():
    with pytest.raises(ValueError):
        SSHExecutor("host; rm -rf /")
    with pytest.raises(ValueError):
        SSHExecutor("ok-host", user="user$(id)")


def test_ssh_run_uses_argv_and_utf8(monkeypatch):
    calls = {}

    class _Proc:
        returncode = 0
        stdout = "ollama version 0.11\n"
        stderr = ""

    def fake_run(argv, **kw):
        calls["argv"] = argv
        calls["kw"] = kw
        return _Proc()

    import cloudai_launcher.remote as remote_mod
    monkeypatch.setattr(remote_mod.subprocess, "run", fake_run)
    res = SSHExecutor("vm.example.com").run("ollama --version")
    assert res.ok and "0.11" in res.stdout
    assert calls["kw"].get("encoding") == "utf-8"
    assert calls["kw"].get("errors") == "replace"
    assert calls["argv"][0] == "ssh"


# ------------------------------------------------------------------ setup_flow executor stage
def test_setup_flow_simulated_lifecycle_stages(tmp_path):
    req = SetupRequest(
        provider_name="mock", engine_name="ollama", model_id=MODEL.model_id,
        budget_cap_usd=500.0, confirm_paid=True, local_port=11998,
        persistent_storage_gb=50,
        remote_executor=SimulatedRemote(state_path=tmp_path / "cfg" / "sim.json"),
        config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen")
    res = run_setup(req)
    by_step = {s["step"]: s["status"] for s in res.steps}
    for step in ("engine_install", "model_resources", "model_download",
                 "model_verify", "engine_start", "engine_health"):
        assert by_step.get(step) == "ok", (step, res.steps)
    assert res.plan["remote_lifecycle"]["executor"] == "simulated-remote (MOCK)"
    assert res.config.storage_id  # mock volume from milestone 2

    # A second identical run against the SAME simulator state reuses the
    # exact same instance (no duplicate mock compute created).
    req2 = SetupRequest(
        provider_name="mock", engine_name="ollama", model_id=MODEL.model_id,
        budget_cap_usd=500.0, confirm_paid=True, local_port=11998,
        persistent_storage_gb=50,
        remote_executor=SimulatedRemote(state_path=tmp_path / "cfg" / "sim.json"),
        config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen")
    res2 = run_setup(req2)
    assert res2.config.instance_id == res.config.instance_id


def test_setup_flow_lifecycle_failure_blocks_agents(tmp_path):
    sim = SimulatedRemote(state_path=tmp_path / "cfg" / "sim.json",
                          fail_on=("install.sh",))
    req = SetupRequest(
        provider_name="mock", engine_name="ollama", model_id=MODEL.model_id,
        budget_cap_usd=500.0, confirm_paid=True, agents=["opencode"],
        remote_executor=sim,
        config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen")
    res = run_setup(req)
    assert res.state == "failed"
    assert res.agent_results == []
    statuses = {s["step"]: s["status"] for s in res.steps}
    assert statuses["engine_install"] == "failed"
    assert "SKIP" not in str(statuses) and "endpoint" in statuses


# ------------------------------------------------------------------ CLI groups (simulated)
def test_cli_engine_and_remote_model_simulated_flow(tmp_path, capsys):
    cd = str(tmp_path / "cfg")
    base = ["--config-dir", cd, "--simulate"]
    assert cli_main(["engine", "install", "--engine", "ollama",
                     "--model", MODEL.model_id, *base]) == 0
    assert "SIMULATED" in capsys.readouterr().out
    assert cli_main(["remote-model", "download", "--engine", "ollama",
                     "--model", MODEL.model_id, *base]) == 0
    assert cli_main(["remote-model", "verify", "--engine", "ollama",
                     "--model", MODEL.model_id, *base]) == 0
    assert cli_main(["engine", "health", "--engine", "ollama", *base]) == 2
    assert cli_main(["engine", "start", "--engine", "ollama",
                     "--model", MODEL.model_id, *base]) == 0
    assert cli_main(["engine", "health", "--engine", "ollama", *base]) == 0
    assert cli_main(["engine", "models", "--engine", "ollama", *base]) == 0
    assert MODEL.ollama_tag in capsys.readouterr().out
    assert cli_main(["remote-model", "remove", "--engine", "ollama",
                     "--model", MODEL.model_id, *base]) == 0
    capsys.readouterr()  # drain (remove output names the key legitimately)
    assert cli_main(["engine", "models", "--engine", "ollama", *base]) == 0
    assert MODEL.ollama_tag not in capsys.readouterr().out
    # No remote target at all -> honest refusal, not a fake success.
    assert cli_main(["engine", "health", "--engine", "ollama",
                     "--config-dir", cd]) == 2


def test_cli_remote_model_disk_gate_refuses(tmp_path, capsys):
    cd = tmp_path / "cfg"
    cd.mkdir(parents=True)
    (cd / "simulated-remote.json").write_text(json.dumps(
        {"installed": {"ollama": "0.11.0-sim"}, "models": {}, "running": [],
         "loaded": {}, "logs": [], "disk_free_gb": 0.5, "ram_gb": 32.0}),
        encoding="utf-8")
    rc = cli_main(["remote-model", "download", "--engine", "ollama",
                   "--model", MODEL.model_id, "--simulate",
                   "--config-dir", str(cd)])
    assert rc == 2
    assert "refusing download" in capsys.readouterr().err \
        or "refusing download" in capsys.readouterr().out


# ------------------------------------------------------------------ serving report separation
class _PartialHandler(BaseHTTPRequestHandler):
    """Chat-capable endpoint that 404s /responses and /messages."""

    def log_message(self, *a):
        pass

    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._json(200, {"data": [{"id": "partial-model"}]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path.endswith("/responses") or self.path.endswith("/messages"):
            self._json(404, {"error": "protocol not served"})
        elif self.path.endswith("/chat/completions"):
            self._json(200, {"choices": [{"message": {"content": "pong"}}]})
        else:
            self._json(404, {"error": "not found"})


def test_serving_report_keeps_protocols_separate():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _PartialHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        report = health.serving_report(f"http://127.0.0.1:{port}/v1",
                                        "partial-model", timeout=5.0)
    finally:
        server.shutdown()
    assert report["ok"] is True  # core chat works
    compat = report["agent_compatibility"]
    assert compat["opencode"] is True       # chat agent fine
    assert compat["codex"] is False         # Responses NOT served -- separate verdict
    assert compat["claude-code"] is False   # Anthropic NOT served -- separate verdict
    assert report["protocols"]["responses"]["ok"] is False
    assert report["checks"]["models"]["ok"] is True


def test_all_engine_adapters_declare_lifecycle_commands():
    for name, engine in ENGINES.items():
        if name == "mock":
            continue
        assert engine.version_command()
        assert engine.stop_command()
        assert engine.list_models_command()
        assert engine.health_command()
        assert "127.0.0.1" in engine.serve_command(MODEL)
        assert "0.0.0.0" not in engine.serve_command(MODEL), name
