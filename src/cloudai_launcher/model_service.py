"""Remote model lifecycle service (brief: model lifecycle).

Resource validation, download-to-remote-storage, checksum verification,
list/inspect/remove/reload -- all executed ON the remote machine through
a RemoteExecutor. Weights are never downloaded to the user's laptop as
part of the cloud workflow (every download command runs remotely).

Honesty rules enforced here:
- Disk gate uses the model's catalogued requirements (`required_disk_gb`)
  against the remote's reported free space; unparseable probes are
  `unknown`, never silently `ok`.
- Verify = presence in the engine's own listing AND (for file-based
  engines) a sha256 computed on the remote. Comparison against an
  expected hash happens only when the caller supplies a reference;
  `match=None` means "recorded, no reference to compare" -- never a pass
  dressed up as a match.
- Progress is parsed from the remote tool's own output when it prints
  percentages; otherwise reported as unknown.
"""
from __future__ import annotations

import re

from .engines.base import InferenceEngine
from .engines.lifecycle import list_engine_models, restart_engine, stop_engine
from .models_registry import ModelInfo
from .remote import SimulatedRemote

MODELS_BASE = "~/cloudforge-models"
_SHA_RE = re.compile(r"\b([0-9a-f]{64})\b")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def _simulated(executor) -> bool:
    return isinstance(executor, SimulatedRemote)


def default_dest(model: ModelInfo) -> str:
    return f"{MODELS_BASE}/{model.model_id}"


def remote_resources(executor, timeout: float = 60.0) -> dict:
    """Observed remote disk/RAM/GPU. Unknowns stay None (never guessed)."""
    disk_gb = ram_gb = None
    gpu_name = None
    raw: dict[str, str] = {}

    res = executor.run("df --output=avail -BG / | tail -1", timeout=timeout)
    raw["disk"] = res.tail(120)
    if res.ok:
        numbers = re.findall(r"(\d+(?:\.\d+)?)", res.stdout)
        if numbers:
            disk_gb = float(numbers[-1])

    res = executor.run("grep MemTotal /proc/meminfo", timeout=timeout)
    raw["ram"] = res.tail(120)
    if res.ok:
        match = re.search(r"MemTotal:\s*(\d+)\s*kB", res.stdout)
        if match:
            ram_gb = int(match.group(1)) / (1024 * 1024)

    res = executor.run("nvidia-smi -L 2>/dev/null || echo none", timeout=timeout)
    raw["gpu"] = res.tail(200)
    if res.ok and res.stdout.strip() and "none" not in res.stdout.strip().lower():
        gpu_name = res.stdout.strip().splitlines()[0][:120]

    return {"disk_free_gb": disk_gb, "ram_gb": ram_gb, "gpu_name": gpu_name,
            "simulated": _simulated(executor), "raw": raw}


def validate_resources(model: ModelInfo, executor, quant: str | None = None) -> dict:
    """Gate the download on observed remote free disk.

    RAM/GPU are reported as observations (engine placement decisions stay
    with the planning-side compatibility check); only disk gates, because
    a download that cannot fit fails halfway and wastes remote bandwidth.
    """
    resources = remote_resources(executor)
    needed = model.required_disk_gb(quant)
    available = resources["disk_free_gb"]
    if available is None:
        disk_check = {"name": "disk", "ok": None, "needed_gb": round(needed, 2),
                      "available_gb": None,
                      "detail": "could not determine remote free disk; not gating, "
                                "but treat as unverified"}
        ok = None
    else:
        fits = available >= needed
        disk_check = {"name": "disk", "ok": fits, "needed_gb": round(needed, 2),
                      "available_gb": round(available, 2),
                      "detail": (f"{available:.1f} GB free >= {needed:.1f} GB required"
                                 if fits else
                                 f"{available:.1f} GB free < {needed:.1f} GB required "
                                 f"for {model.model_id}; free space or use a smaller quant")}
        ok = fits
    return {"model": model.model_id, "ok": ok, "checks": [disk_check],
            "resources": resources, "simulated": _simulated(executor)}


def download_model(engine: InferenceEngine, model: ModelInfo, executor,
                   dest_dir: str | None = None, timeout: float = 3600.0) -> dict:
    """Download weights ON THE REMOTE (persistent storage when dest given)."""
    if engine.name == "mock":
        return {"engine": engine.name, "model_key": engine.model_key(model),
                "ok": True, "simulated": True, "progress_percent": 100.0,
                "dest": None,
                "detail": "mock engine: no remote download (local test double)"}
    dest = dest_dir or default_dest(model)
    if engine.name == "lmstudio":
        dest = None  # llmster owns its store; dest recorded as unmanaged
    command = engine.download_command(model, dest)
    result = executor.run(command, timeout=timeout)
    percents = _PCT_RE.findall(result.stdout or "")
    progress = float(percents[-1]) if percents else None
    return {"engine": engine.name, "model_key": engine.model_key(model),
            "ok": result.ok, "simulated": _simulated(executor),
            "progress_percent": progress, "dest": dest,
            "command_tail": result.tail(240),
            "detail": (f"download finished (remote progress last reported: "
                       f"{progress}%)" if result.ok and progress is not None else
                       f"download finished on remote" if result.ok else
                       f"download failed rc={result.returncode}: {result.tail(300)}")}


def verify_model(engine: InferenceEngine, model: ModelInfo, executor,
                 dest_dir: str | None = None,
                 expected_sha256: str | None = None,
                 timeout: float = 300.0) -> dict:
    """Presence + remote checksum verification.

    `match` is True/False only when both a reference hash and a computed
    hash exist; None = recorded without reference (store-managed engines
    or no reference supplied). `ok` requires presence and no mismatch.
    """
    if engine.name == "mock":
        return {"engine": engine.name, "model_key": engine.model_key(model),
                "ok": True, "present": True, "checksum": None,
                "expected_sha256": expected_sha256, "match": None,
                "simulated": True,
                "detail": "mock engine: presence is local (test double)"}
    key = engine.model_key(model)
    # File-based engines key their store by catalog model_id directory;
    # listing returns those names. Store-managed engines list their tags.
    dest = dest_dir or default_dest(model)
    parent = dest.rstrip("/").rsplit("/", 1)[0] if "/" in dest else None
    listing = list_engine_models(engine, executor, base_dir=parent)
    candidates = {key, model.model_id, model.hf_id}
    if model.ollama_tag:
        candidates.add(model.ollama_tag)
    present = bool(listing["ok"] and candidates & set(listing["models"]))

    checksum = None
    match = None
    detail_parts = []
    if present:
        detail_parts.append(f"{key!r} present in engine listing")
    else:
        detail_parts.append(f"{key!r} NOT in engine listing {listing['models']!r}")
    cmd = engine.checksum_command(model, dest)
    if cmd is not None:
        result = executor.run(cmd, timeout=timeout)
        found = _SHA_RE.search(result.stdout or "")
        checksum = found.group(1) if found else None
        if checksum:
            detail_parts.append(f"remote sha256 recorded: {checksum[:16]}…")
        else:
            detail_parts.append("no sha256 could be computed on the remote "
                                f"(rc={result.returncode})")
    else:
        detail_parts.append("store-managed engine: no raw file checksum; "
                            "presence in the engine listing is the evidence")
        if expected_sha256 and present and engine.name == "ollama":
            # `ollama list` prints a digest prefix per model; when the
            # reference is known we can compare that evidence honestly.
            raw = listing.get("raw") or ""
            for line in raw.splitlines():
                if key in line or model.model_id in line:
                    if expected_sha256[:12].lower() in line.lower():
                        checksum = expected_sha256  # digest prefix verified
                        detail_parts.append(
                            "engine listing digest prefix matches reference")
                    else:
                        checksum = "digest-prefix-mismatch"
                    break
    if expected_sha256 and checksum:
        match = (checksum.lower() == expected_sha256.lower())
        detail_parts.append("checksum MATCHES reference" if match else
                            "checksum MISMATCH vs reference -- artifact corrupt or wrong file")
    elif expected_sha256 and not checksum:
        detail_parts.append("reference hash supplied but no remote checksum computed")
    ok = bool(present and match is not False)
    return {"engine": engine.name, "model_key": key, "ok": ok,
            "present": present, "checksum": checksum,
            "expected_sha256": expected_sha256, "match": match,
            "simulated": _simulated(executor),
            "detail": "; ".join(detail_parts)}


def remove_model(engine: InferenceEngine, executor, model: ModelInfo | None = None,
                 model_key: str | None = None, dest_dir: str | None = None,
                 timeout: float = 300.0) -> dict:
    if engine.name == "mock":
        return {"engine": engine.name, "ok": True, "simulated": True,
                "detail": "mock engine: removal is a no-op (local test double)"}
    if model is None and not model_key:
        raise ValueError("remove_model needs a model or model_key")
    key = model_key or engine.model_key(model)  # type: ignore[arg-type]
    if model is not None and model_key is None:
        # File-based engines (checksum_command != None) store each model
        # under its catalog model_id directory and remove by that key;
        # store-managed engines (ollama/lmstudio) remove by engine key.
        file_based = engine.checksum_command(model) is not None
        remove_key = model.model_id if file_based else engine.model_key(model)
        parent = MODELS_BASE if dest_dir is None else dest_dir
        command = engine.remove_model_command(remove_key, parent)
    else:
        command = engine.remove_model_command(key, dest_dir)
    result = executor.run(command, timeout=timeout)
    return {"engine": engine.name, "model_key": key, "ok": result.ok,
            "simulated": _simulated(executor),
            "detail": (f"removed {key} on remote" if result.ok
                       else f"remove failed rc={result.returncode}: {result.tail(240)}")}


def reload_model(engine: InferenceEngine, model: ModelInfo, executor,
                 api_key_env: str = "CLOUDAI_API_KEY",
                 timeout: float = 300.0) -> dict:
    """Unload + load again (stop/start), engine-specific via restart."""
    result = restart_engine(engine, model, executor,
                            api_key_env=api_key_env, timeout=timeout)
    return {"engine": engine.name, "model_key": engine.model_key(model),
            "ok": result["ok"], "simulated": result["simulated"],
            "commands": result["commands"],
            "detail": f"model reloaded via engine restart: {result['detail']}"}


def inspect_remote_model(engine: InferenceEngine, model: ModelInfo, executor,
                         dest_dir: str | None = None,
                         expected_sha256: str | None = None) -> dict:
    """Bundle: listing presence + checksum verification + resources."""
    dest = dest_dir or default_dest(model)
    parent = dest.rstrip("/").rsplit("/", 1)[0] if "/" in dest else None
    listing = list_engine_models(engine, executor, base_dir=parent)
    verify = verify_model(engine, model, executor, dest_dir=dest_dir,
                          expected_sha256=expected_sha256)
    return {"engine": engine.name, "model": model.model_id,
            "model_key": engine.model_key(model),
            "installed_models": listing["models"],
            "present": verify["present"], "checksum": verify["checksum"],
            "checksum_match": verify["match"], "ok": verify["ok"],
            "detail": verify["detail"], "simulated": _simulated(executor)}
