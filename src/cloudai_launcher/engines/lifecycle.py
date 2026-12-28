"""Remote engine lifecycle service (brief: engine lifecycle).

Install / start / stop / restart / health / version / model discovery /
logs -- always executed through a RemoteExecutor (real SSH, or the
labelled simulator) and always reported from *verified evidence*:
an engine is "installed" only when every install command returned 0 AND
the version probe answers; "running" only when the remote health curl
succeeds. Structured results carry the command evidence so the CLI,
wizard and dashboard never have to guess.

The mock engine is special-cased: it is a local test double, so its
lifecycle is simulated locally and labelled `simulated: True`.
"""
from __future__ import annotations

from ..models_registry import ModelInfo
from ..remote import RemoteExecutor, RemoteResult, SimulatedRemote
from .base import InferenceEngine


def _is_simulated(executor) -> bool:
    return isinstance(executor, SimulatedRemote)


def _evidence(result: RemoteResult) -> dict:
    return {"command": result.command, "returncode": result.returncode,
            "ok": result.ok, "output_tail": result.tail(300)}


def _run_one(engine: InferenceEngine, command: str, executor,
             timeout: float | None = None) -> RemoteResult:
    return executor.run(command, timeout=timeout)


def engine_version(engine: InferenceEngine, executor) -> dict:
    """Verified version probe (rc==0 + non-empty output)."""
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "version": "mock (local test double)",
                "simulated": True, "detail": "mock engine has no remote binary"}
    result = _run_one(engine, engine.version_command(), executor, timeout=60)
    version = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
    return {"engine": engine.name, "ok": bool(result.ok and version),
            "version": version or None, "simulated": _is_simulated(executor),
            "returncode": result.returncode,
            "detail": result.tail(200) if not result.ok else version}


def install_engine(engine: InferenceEngine, model: ModelInfo, executor,
                   timeout: float = 1800.0) -> dict:
    """Run the engine's remote install commands, then VERIFY via version.

    Stops at the first failing command (no blind continuation). `ok` is
    True only when every command succeeded and the version probe
    verified the binary exists.
    """
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "verified_version": None,
                "simulated": True, "commands": [],
                "detail": "mock engine: nothing to install (local test double)"}
    evidence = []
    for command in engine.remote_install_commands(model):
        result = _run_one(engine, command, executor, timeout=timeout)
        evidence.append(_evidence(result))
        if not result.ok:
            return {"engine": engine.name, "ok": False,
                    "verified_version": None,
                    "simulated": _is_simulated(executor),
                    "commands": evidence,
                    "detail": f"install command failed (rc={result.returncode}): "
                              f"{command[:120]} -- {result.tail(200)}"}
    version = engine_version(engine, executor)
    return {"engine": engine.name, "ok": bool(version["ok"]),
            "verified_version": version["version"],
            "simulated": _is_simulated(executor), "commands": evidence,
            "detail": (f"installed and version-verified: {version['version']}"
                       if version["ok"] else
                       f"install commands ran but version probe failed: "
                       f"{version['detail']}")}


def start_engine(engine: InferenceEngine, model: ModelInfo, executor,
                 api_key_env: str = "CLOUDAI_API_KEY",
                 timeout: float = 300.0) -> dict:
    """Start (load + serve) via the engine's load command. Not yet a
    health guarantee -- call engine_health for that evidence."""
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "commands": [], "detail": "mock engine started locally (test double)"}
    result = _run_one(engine, engine.load_command(model, api_key_env),
                      executor, timeout=timeout)
    return {"engine": engine.name, "ok": result.ok,
            "simulated": _is_simulated(executor),
            "commands": [_evidence(result)],
            "detail": (f"start command accepted: {result.tail(160)}" if result.ok
                       else f"start failed rc={result.returncode}: {result.tail(240)}")}


def stop_engine(engine: InferenceEngine, executor, timeout: float = 120.0) -> dict:
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "commands": [], "detail": "mock engine stopped (local test double)"}
    result = _run_one(engine, engine.stop_command(), executor, timeout=timeout)
    return {"engine": engine.name, "ok": result.ok,
            "simulated": _is_simulated(executor),
            "commands": [_evidence(result)],
            "detail": (f"stop command accepted" if result.ok
                       else f"stop failed rc={result.returncode}: {result.tail(200)}")}


def restart_engine(engine: InferenceEngine, model: ModelInfo, executor,
                   api_key_env: str = "CLOUDAI_API_KEY",
                   timeout: float = 300.0) -> dict:
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "commands": [], "detail": "mock engine restarted (local test double)"}
    result = _run_one(engine, engine.restart_command(model, api_key_env),
                      executor, timeout=timeout)
    return {"engine": engine.name, "ok": result.ok,
            "simulated": _is_simulated(executor),
            "commands": [_evidence(result)],
            "detail": (f"restart command accepted" if result.ok
                       else f"restart failed rc={result.returncode}: {result.tail(240)}")}


def engine_health(engine: InferenceEngine, executor, timeout: float = 60.0) -> dict:
    """Remote-side health curl against the engine's loopback port."""
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "detail": "mock engine: health is the local HTTP probe's job"}
    result = _run_one(engine, engine.health_command(), executor, timeout=timeout)
    healthy = bool(result.ok and "HEALTH-OK" in result.stdout)
    return {"engine": engine.name, "ok": healthy,
            "simulated": _is_simulated(executor),
            "port": engine.info.default_port, "path": engine.health_path(),
            "detail": (f"remote curl to 127.0.0.1:{engine.info.default_port}"
                       f"{engine.health_path()} succeeded"
                       if healthy else
                       f"remote health check failed rc={result.returncode}: "
                       f"{result.tail(200)}")}


def list_engine_models(engine: InferenceEngine, executor,
                       base_dir: str | None = None,
                       timeout: float = 120.0) -> dict:
    """Installed-model discovery via the engine's own listing command."""
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "models": [], "detail": "mock engine: no remote model store"}
    result = _run_one(engine, engine.list_models_command(base_dir), executor, timeout=timeout)
    models: list[str] = []
    if result.ok:
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or line.startswith(("NAME", "Avail")):
                continue
            # `ollama list` rows start with the tag; directory listings are
            # bare names. Take the first whitespace-separated token.
            models.append(line.split()[0])
    return {"engine": engine.name, "ok": result.ok,
            "simulated": _is_simulated(executor), "models": models,
            "raw": result.stdout,
            "detail": (f"{len(models)} installed model(s)" if result.ok
                       else f"list failed rc={result.returncode}: {result.tail(200)}")}


def engine_logs(engine: InferenceEngine, executor, lines: int = 100,
                timeout: float = 60.0) -> dict:
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "logs": "", "detail": "mock engine logs are local stdout"}
    result = _run_one(engine, engine.logs_command(lines), executor, timeout=timeout)
    return {"engine": engine.name, "ok": result.ok,
            "simulated": _is_simulated(executor),
            "logs": result.stdout[-4000:],
            "detail": (f"{len(result.stdout.splitlines())} log line(s)" if result.ok
                       else f"logs failed rc={result.returncode}: {result.tail(200)}")}


def diagnose_engine(engine: InferenceEngine, executor) -> dict:
    """Bundle: version + installed models + health + log tail. Every field
    is independently verified; nothing is inferred from another field."""
    version = engine_version(engine, executor)
    models = list_engine_models(engine, executor)
    health = engine_health(engine, executor)
    logs = engine_logs(engine, executor, lines=30)
    return {"engine": engine.name,
            "simulated": _is_simulated(executor),
            "version": version, "models": models,
            "health": health, "logs_tail": logs["logs"][-1500:],
            "installed_verified": bool(version["ok"]),
            "running_verified": bool(health["ok"])}
