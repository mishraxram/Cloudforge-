"""Mock-first end-to-end lifecycle (brief Phase: mock-first E2E).

Runs the COMPLETE central workflow with zero real-cloud interaction:

  mock provider -> mock instance -> persistent volume (mock provider)
  -> simulated-remote engine install -> remote model download
  -> checksum verification -> engine start -> remote health probe
  -> local inference stand-in (mock_server) + separated serving report
  -> tunnel *simulation* (argv constructed and labelled, not executed)
  -> existing-agent configure + launch against a FAKE executable
  -> stop compute -> verify storage survives -> recover + re-probe.

Every result is labelled MOCK. Failure injection (`fail_at`) exercises
each stage's failure path: install / download / verify / start / health /
probe. On failure the workflow stops, records the failed stage, and still
checks storage survival -- failure never fakes success downstream.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from .config import AppConfig, save_config
from .engines.adapters import get_engine
from .engines.lifecycle import (engine_health, install_engine,
                                restart_engine, start_engine)
from .health import serving_report
from .models_registry import get_model, resolve_custom
from .model_service import (download_model, validate_resources,
                            verify_model)
from .providers.base import InstanceSpec
from .providers.mock import MockProvider
from .remote import SimulatedRemote, simulated_sha256
from .tunnel import build_tunnel_command

# NOTE on "download": several adapters' *install* scripts also pull the
# model (ollama pull / hf download / lms get). To attribute a failure to
# the download STAGE specifically, the injected substrings match only the
# orchestrator's download command (explicit persistent-storage dest).
# For lmstudio the install script's `lms get` is indistinguishable, so a
# download failure there honestly surfaces at the install stage.
FAIL_SUBSTRINGS = {
    "install": ("install.sh", "pip install", "cmake --build"),
    "download": ("--local-dir /mnt/storage/models",
                 "OLLAMA_MODELS=/mnt/storage", "lms get"),
    "start": ("systemctl", "vllm serve", "lms server start",
              "sglang.launch_server"),
    "health": ("curl -fsS http://127.0.0.1",),
}
# llama.cpp start goes through `llama-server -m ...`; systemctl substring
# won't match, so "start" also needs the binary name -- but that would
# break version probes; the -m form is specific enough.
FAIL_SUBSTRINGS["start"] = FAIL_SUBSTRINGS["start"] + ("llama-server -m",)

_FAKE_AGENT_BODY = '''import json, os, sys
marker = os.environ.get("FAKE_AGENT_MARKER")
data = {
    "argv": sys.argv[1:],
    "has_token": bool(os.environ.get("CLOUDFORGE_API_KEY")),
    "env_keys": sorted(k for k in os.environ
                       if k.startswith(("CLOUDFORGE", "ASTRA", "FAKE_AGENT"))),
}
if marker:
    with open(marker, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
print("fake agent executed (mock)")
'''


def _agent_model_id(engine_name: str, model) -> str:
    if engine_name == "mock":
        return model.model_id
    if engine_name in ("vllm", "sglang"):
        return model.hf_id
    if engine_name == "ollama" and model.ollama_tag:
        return model.ollama_tag
    return model.hf_id


def _write_fake_agent(bin_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    impl = bin_dir / "fake_opencode_impl.py"
    impl.write_text(_FAKE_AGENT_BODY, encoding="utf-8")
    if os.name == "posix":
        exe = bin_dir / "opencode"
        exe.write_text(f"#!{sys.executable}\n" + _FAKE_AGENT_BODY,
                       encoding="utf-8")
        exe.chmod(0o755)
    else:  # Windows: .cmd shim (shutil.which honours PATHEXT)
        (bin_dir / "opencode.cmd").write_text(
            f'@echo off\r\n"{sys.executable}" "{impl}" %*\r\n',
            encoding="utf-8")


def run_mock_lifecycle(config_dir: Path, *,
                       model_id: str = "qwen2.5-coder-7b-q4_k_m",
                       engine_name: str = "ollama",
                       agent_name: str = "opencode",
                       storage_gb: float = 60.0,
                       fail_at: str | None = None) -> dict:
    """Execute the labelled mock lifecycle. Returns a structured report;
    `state` is "ready" only when every stage (incl. recovery) passed."""
    config_dir = Path(config_dir)
    config_dir.mkdir(parents=True, exist_ok=True)
    steps: list[dict] = []

    def record(stage: str, status: str, detail: str = "") -> None:
        steps.append({"stage": stage, "status": status, "detail": detail})

    result: dict = {"mock": True,
                    "label": "MOCK lifecycle simulation -- no real cloud "
                             "resources were created or touched",
                    "steps": steps, "state": "failed", "failed_stage": None,
                    "engine": engine_name, "model_id": model_id,
                    "agent": agent_name, "fail_at": fail_at}

    def fail(stage: str, detail: str) -> dict:
        record(stage, "failed", detail)
        result["failed_stage"] = stage
        result["state"] = "failed"
        _finish_storage_checks()
        return result

    def _finish_storage_checks() -> None:
        """Record final volume presence (storage must outlive failures)."""
        try:
            vols = provider.list_storage()
            result["storage_present_at_end"] = any(
                v.id == result.get("storage_id") for v in vols)
        except Exception:
            result["storage_present_at_end"] = None

    model = get_model(model_id) or resolve_custom(model_id)
    engine = get_engine(engine_name)
    agent_model_id = _agent_model_id(engine_name, model)
    result["agent_model_id"] = agent_model_id

    # -- 1-3: mock provider + instance + persistent volume ----------------
    provider = MockProvider(config_dir)
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", gpu_vram_gb=24.0,
                        ram_gb=32.0, disk_gb=120.0, hourly_usd=0.44,
                        offer_id="mock-4090", persistent_storage_gb=storage_gb,
                        storage_purpose="model_weights")
    instance = provider.provision(spec, confirm_paid=True, budget_cap_usd=500.0)
    result["instance_id"] = instance.id
    result["storage_id"] = instance.storage_id
    record("mock_provision", "ok",
           f"[MOCK] instance {instance.id} created (simulated billing $0)")
    record("mock_storage", "ok" if instance.storage_id else "failed",
           f"[MOCK] persistent volume {instance.storage_id} attached "
           f"({storage_gb:.0f} GB, model_weights)")
    if not instance.storage_id:
        return fail("mock_storage", "mock provider did not attach a volume")

    # -- simulated remote ---------------------------------------------------
    file_based = engine.checksum_command(model) is not None
    store_key = model.model_id if file_based else engine.model_key(model)
    corrupt = (store_key,) if fail_at == "verify" else ()
    sim = SimulatedRemote(
        state_path=config_dir / "simulated-remote.json",
        fail_on=FAIL_SUBSTRINGS.get(fail_at, ()) if fail_at else (),
        corrupt_models=corrupt)
    result["remote_state_path"] = str(sim.state_path)
    # File engines download INTO a per-model directory under the storage
    # mount; ollama's store root is the mount itself (OLLAMA_MODELS).
    dest_dir = (f"/mnt/storage/models/{model.model_id}" if file_based
                else "/mnt/storage/ollama")
    if engine_name == "lmstudio":
        dest_dir = None

    # -- 4: install engine remotely (simulated) -----------------------------
    inst = install_engine(engine, model, sim)
    if not inst["ok"]:
        return fail("engine_install", inst["detail"])
    record("engine_install", "ok",
           f"[SIMULATED REMOTE] {engine.name} verified version "
           f"{inst['verified_version']}")
    result["engine_version"] = inst["verified_version"]

    # -- 5: resources + download -------------------------------------------
    resources = validate_resources(model, sim)
    if resources["ok"] is False:
        return fail("model_resources", resources["checks"][0]["detail"])
    record("model_resources", "ok", resources["checks"][0]["detail"])
    dl = download_model(engine, model, sim, dest_dir=dest_dir)
    if not dl["ok"]:
        return fail("model_download", dl["detail"])
    record("model_download", "ok",
           f"[SIMULATED REMOTE] {dl['model_key']} downloaded to remote "
           f"storage (dest={dl['dest'] or 'engine-managed store'}"
           + (f", progress {dl['progress_percent']}%)" if dl["progress_percent"] is not None else ")"))

    # -- 6: verify artifacts -------------------------------------------------
    # The simulator attributes HF downloads to engine "hf" (llama.cpp GGUF
    # downloads to "llama.cpp"); ollama/lmstudio key by their own stores.
    if engine_name == "llama.cpp":
        hash_engine = "llama.cpp"
    elif engine_name in ("ollama", "lmstudio"):
        hash_engine = engine_name
    elif file_based:
        hash_engine = "hf"
    else:
        hash_engine = engine_name
    expected_sha = simulated_sha256(hash_engine, store_key)
    ver = verify_model(engine, model, sim, dest_dir=dest_dir,
                       expected_sha256=expected_sha)
    result["checksum"] = ver["checksum"]
    result["checksum_match"] = ver["match"]
    if not ver["ok"]:
        return fail("model_verify", ver["detail"])
    record("model_verify", "ok", "[SIMULATED REMOTE] " + ver["detail"])

    # -- 7: start + remote health ---------------------------------------------
    started = start_engine(engine, model, sim)
    if not started["ok"]:
        return fail("engine_start", started["detail"])
    record("engine_start", "ok", "[SIMULATED REMOTE] " + started["detail"])
    health = engine_health(engine, sim)
    if not health["ok"]:
        return fail("engine_health", health["detail"])
    record("engine_health", "ok", "[SIMULATED REMOTE] " + health["detail"])

    # -- 8-9: local inference stand-in + serving probes ----------------------
    from .mock_server import serve as serve_mock

    server = None
    thread = None
    local_port = 0
    try:
        if fail_at != "probe":
            server = serve_mock(agent_model_id, port=0)
            local_port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
        endpoint = f"http://127.0.0.1:{local_port}/v1"
        report = serving_report(endpoint, agent_model_id, timeout=5.0)
        result["serving"] = {
            "ok": report["ok"],
            "checks": {k: v["ok"] for k, v in report["checks"].items()},
            "protocols": {k: v["ok"] for k, v in report["protocols"].items()},
            "agent_compatibility": report["agent_compatibility"],
        }
        if fail_at == "probe" or not report["ok"]:
            record("serving_probe", "failed",
                   f"[MOCK] local inference stand-in unreachable/failing: "
                   f"{ {k: v['detail'] for k, v in report['checks'].items() if not v['ok']} }")
            result["failed_stage"] = "serving_probe"
            result["state"] = "failed"
            _finish_storage_checks()
            return result
        record("serving_probe", "ok",
               f"[MOCK] discovery+chat+streaming passed locally; protocols "
               f"kept separate: {result['serving']['protocols']}")

        # -- 9: tunnel simulation (constructed, NOT executed) ----------------
        tunnel_argv = build_tunnel_command(
            "203.0.113.10", remote_port=engine.info.default_port,
            local_port=local_port)
        record("tunnel_simulation", "simulated",
               "[SIMULATED] ssh -L argv constructed (host-key checking on), "
               "not executed; the local mock server is the tunnel endpoint "
               f"stand-in: {' '.join(tunnel_argv[:4])} ...")

        # -- 10: configure + launch existing agent (fake executable) ----------
        launch_result = _configure_and_launch_agent(
            config_dir, agent_name, endpoint, agent_model_id)
        result["agent_launch"] = launch_result
        if not launch_result["ok"]:
            record("agent_launch", "failed", launch_result["detail"])
            result["failed_stage"] = "agent_launch"
            result["state"] = "failed"
            _finish_storage_checks()
            return result
        record("agent_launch", "ok",
               f"[MOCK] fake {agent_name} executed: "
               f"argv={launch_result['marker']['argv']} "
               f"token_in_env={launch_result['marker']['has_token']}")

        # -- 11-12: stop compute, storage must survive -------------------------
        provider.stop(instance.id)
        record("compute_stop", "ok", "[MOCK] compute stopped (simulated)")
        volumes = provider.list_storage()
        survives = any(v.id == instance.storage_id for v in volumes)
        result["storage_survives_stop"] = survives
        record("storage_survival", "ok" if survives else "failed",
               f"[MOCK] persistent volume present after compute stop: {survives}")
        if not survives:
            result["failed_stage"] = "storage_survival"
            result["state"] = "failed"
            _finish_storage_checks()
            return result

        # -- 13: recover + re-verify -------------------------------------------
        provider.start(instance.id)
        restarted = restart_engine(engine, model, sim)
        report2 = serving_report(endpoint, agent_model_id, timeout=5.0)
        recovered = bool(restarted["ok"] and report2["ok"])
        result["recovered"] = recovered
        record("recovery", "ok" if recovered else "failed",
               "[MOCK] compute restarted, engine restarted on simulated "
               "remote, endpoint re-probed: "
               + ("ready again" if recovered else "STILL FAILING")
               + " (simulation note: on a real deployment the tunnel must "
                 "be re-established and re-probed the same way)")
        if not recovered:
            result["failed_stage"] = "recovery"
            result["state"] = "failed"
            _finish_storage_checks()
            return result

        result["state"] = "ready"
        result["endpoint"] = endpoint
        result["remote_snapshot"] = sim.snapshot()
        _finish_storage_checks()
        return result
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()

    return result


def _configure_and_launch_agent(config_dir: Path, agent_name: str,
                                endpoint: str, agent_model_id: str) -> dict:
    """Configure an existing agent + launch it via a fake executable.

    The saved config must be `ready` (launcher guard). PATH is prepended
    with the fake binary dir for the launch call only and restored after.
    The child env receives the token via override; the marker proves the
    child saw it, but the token VALUE never enters the returned report.
    """
    from .agents import get_agent
    from .launcher import launch_agent

    bin_dir = config_dir / "fake-bin"
    _write_fake_agent(bin_dir)
    marker = config_dir / "fake-agent-marker.json"
    agent_config = config_dir / f"{agent_name}.json"

    cfg = AppConfig(provider="mock", instance_id="mock-instance",
                    engine="mock", model_id=agent_model_id,
                    endpoint=endpoint, deployment_state="ready")
    save_config(cfg, config_dir)

    old_env = {k: os.environ.get(k)
               for k in ("PATH", "OPENCODE_CONFIG", "FAKE_AGENT_MARKER")}
    try:
        os.environ["OPENCODE_CONFIG"] = str(agent_config)
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
        agent = get_agent(agent_name)
        configured = agent.configure(base_url=endpoint,
                                     model_id=agent_model_id)
        rc = launch_agent(
            agent_name, ["-p", "mock lifecycle smoke"],
            config_dir=config_dir,
            env_overrides={"CLOUDFORGE_API_KEY": "mock-lifecycle-token",
                           "FAKE_AGENT_MARKER": str(marker)},
            skip_probe=True)
    except Exception as exc:  # launcher/guard/config errors are reported, not raised
        return {"ok": False, "detail": f"{type(exc).__name__}: {exc}",
                "configured_path": str(agent_config) if agent_config.exists() else None}
    finally:
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    if rc != 0 or not marker.is_file():
        return {"ok": False,
                "detail": f"fake agent exited rc={rc}; marker present={marker.is_file()}",
                "configured_path": configured.config_path}
    data = json.loads(marker.read_text(encoding="utf-8"))
    return {"ok": True, "detail": "fake agent executed and wrote marker",
            "configured_path": configured.config_path,
            "marker": {"argv": data.get("argv", []),
                       "has_token": bool(data.get("has_token")),
                       "env_keys_present": [k for k in data.get("env_keys", [])
                                            if k != "CLOUDFORGE_API_KEY"]}}
