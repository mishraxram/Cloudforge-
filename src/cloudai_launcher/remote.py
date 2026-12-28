"""Remote execution abstraction (brief: remote engine/model lifecycle).

Every remote lifecycle operation (engine install/start/stop, model
download/verify/remove) is expressed as shell commands executed through a
`RemoteExecutor`. Two implementations ship:

- `SSHExecutor`: real SSH with host-key verification ALWAYS on
  (`StrictHostKeyChecking=ask` -- the same posture as the tunnel code;
  there is deliberately no option to disable it).
- `SimulatedRemote`: a deterministic, stateful test double that interprets
  the exact command vocabulary our engine adapters emit. It persists its
  virtual state to JSON so `--simulate` runs are reproducible across CLI
  invocations. Results from it are MOCK results and are labelled as such
  by every caller -- never presented as real-cloud verification.

The lifecycle services (engines/lifecycle.py, model_service.py) only ever
talk to the Protocol, so tests exercise the identical code paths that run
against a real VM.
"""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_target(host: str, user: str) -> None:
    if not _HOST_RE.match(host or ""):
        raise ValueError(f"Unsafe SSH host value: {host!r}")
    if not _HOST_RE.match(user or ""):
        raise ValueError(f"Unsafe SSH user value: {user!r}")


@dataclass
class RemoteResult:
    command: str
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def tail(self, limit: int = 400) -> str:
        text = (self.stdout or "") + (self.stderr or "")
        return text[-limit:].strip()


class RemoteExecutor(Protocol):
    """Anything that can run one shell command on the remote machine."""

    def run(self, command: str, timeout: float | None = None) -> RemoteResult:
        ...


def simulated_sha256(engine_name: str, key: str) -> str:
    """Deterministic fake artifact hash for the simulator (64 hex chars).

    Corruption injection flips the stored value, which is exactly how the
    verify-mismatch failure stage is exercised offline.
    """
    return hashlib.sha256(f"cloudforge-sim:{engine_name}:{key}".encode()).hexdigest()


def _fake_size_gb(key: str) -> float:
    lowered = key.lower()
    for token, size in (("70b", 40.0), ("32b", 19.0), ("30b", 17.0),
                        ("24b", 14.0), ("14b", 8.5), ("7b", 4.7),
                        ("8b", 4.9), ("3b", 2.0)):
        if token in lowered:
            return size
    return 5.0


# ===================================================================== SSH
_STRICT_MODES = ("ask", "yes", "accept-new")

#: CloudForge host-key modes -> OpenSSH values (mirror of tunnel.py).
#: "verified" (== OpenSSH "yes") requires a pinned key -- pin one via
#: the fingerprint trust workflow (`cloudforge ssh trust`). "accept-new"
#: is trust-on-first-use only and never counts as verified.
_STRICT_HOST_KEY_MODES = {"verified": "yes", "yes": "yes", "ask": "ask",
                          "accept-new": "accept-new"}


class SSHExecutor:
    """Real remote execution over SSH. Host-key checking stays on."""

    def __init__(self, host: str, user: str = "ubuntu", port: int = 22,
                 identity_file: str | None = None,
                 connect_timeout: int = 15, timeout: float = 1800.0,
                 known_hosts_file: str | None = None,
                 strict_host_key_checking: str = "ask",
                 batch_mode: bool = False):
        _validate_target(host, user)
        _mode = _STRICT_HOST_KEY_MODES.get(strict_host_key_checking or "")
        if _mode is None:
            raise ValueError(
                f"Refusing StrictHostKeyChecking={strict_host_key_checking!r}: "
                "host-key verification must stay enabled (verified/yes/ask/"
                "accept-new); 'no' is forbidden and accept-new is TOFU, "
                "not verification")
        self.host, self.user, self.port = host, user, int(port)
        self.identity_file = identity_file
        self.connect_timeout = int(connect_timeout)
        self.timeout = float(timeout)
        self.known_hosts_file = known_hosts_file
        self.strict_host_key_checking = _mode
        self.batch_mode = bool(batch_mode)

    def build_argv(self, command: str) -> list[str]:
        argv = ["ssh", "-p", str(self.port),
                "-o", f"StrictHostKeyChecking={self.strict_host_key_checking}",
                "-o", f"ConnectTimeout={self.connect_timeout}",
                "-o", "ServerAliveInterval=30",
                "-o", "ServerAliveCountMax=3"]
        if self.known_hosts_file:
            argv += ["-o", f"UserKnownHostsFile={self.known_hosts_file}"]
        if self.batch_mode:
            # Non-interactive: `ask` then FAILS CLOSED on unknown host keys
            # instead of prompting -- the safe behaviour for automation.
            argv += ["-o", "BatchMode=yes"]
        if self.identity_file:
            argv += ["-i", self.identity_file]
        argv.append(f"{self.user}@{self.host}")
        argv.append(command)  # sshd runs it through the remote shell
        return argv

    def run(self, command: str, timeout: float | None = None) -> RemoteResult:
        argv = self.build_argv(command)
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout or self.timeout, check=False)
            return RemoteResult(command, proc.returncode,
                                proc.stdout or "", proc.stderr or "")
        except subprocess.TimeoutExpired:
            return RemoteResult(
                command, -1, "",
                f"ssh command timed out after {timeout or self.timeout:.0f}s")
        except OSError as exc:
            return RemoteResult(command, -1, "", f"{type(exc).__name__}: {exc}")


# ========================================================== SimulatedRemote
_ENGINE_BY_PORT = {11434: "ollama", 8000: "vllm", 8080: "llama.cpp",
                   30000: "sglang", 1234: "lmstudio"}
_ENGINE_VERSIONS = {"ollama": "0.11.0-sim", "vllm": "0.11.0-sim",
                    "llama.cpp": "b7000-sim", "sglang": "0.5.0-sim",
                    "lmstudio": "1.0.0-sim"}


@dataclass
class SimulatedRemote:
    """Stateful simulator for the adapter command vocabulary.

    State (installed engines, downloaded models with deterministic fake
    checksums, running engines, logs, free disk) persists to `state_path`
    JSON when given, so separate CLI invocations share one virtual machine.
    `fail_on` substrings force rc=1 (failure-stage testing);
    `corrupt_models` keys store a zeroed checksum (verify-mismatch stage).
    """
    state_path: Path | None = None
    disk_free_gb: float = 120.0
    ram_gb: float = 32.0
    fail_on: tuple[str, ...] = ()
    corrupt_models: tuple[str, ...] = ()
    # virtual machine state
    installed: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)      # key -> record
    running: set = field(default_factory=set)
    loaded: dict = field(default_factory=dict)      # engine -> model key
    logs: list = field(default_factory=list)
    command_log: list = field(default_factory=list)

    def __post_init__(self):
        if self.state_path is not None:
            self.state_path = Path(self.state_path)
            if self.state_path.is_file():
                try:
                    data = json.loads(self.state_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = {}
                self.installed = dict(data.get("installed", {}))
                self.models = dict(data.get("models", {}))
                self.running = set(data.get("running", []))
                self.loaded = dict(data.get("loaded", {}))
                self.logs = list(data.get("logs", []))
                self.disk_free_gb = float(data.get("disk_free_gb", self.disk_free_gb))
                self.ram_gb = float(data.get("ram_gb", self.ram_gb))

    # -- helpers ---------------------------------------------------------
    def snapshot(self) -> dict:
        return {"simulated": True,
                "installed": dict(self.installed),
                "models": {k: dict(v) for k, v in self.models.items()},
                "running": sorted(self.running),
                "loaded": dict(self.loaded),
                "disk_free_gb": self.disk_free_gb,
                "ram_gb": self.ram_gb}

    def _save(self) -> None:
        if self.state_path is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "installed": self.installed, "models": self.models,
            "running": sorted(self.running), "loaded": self.loaded,
            "logs": self.logs[-200:], "disk_free_gb": self.disk_free_gb,
            "ram_gb": self.ram_gb}, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.state_path)

    def _log(self, line: str) -> None:
        self.logs.append(f"[{time.strftime('%H:%M:%S')}] {line}")

    def _sha_for(self, engine: str, key: str) -> str:
        if key in self.corrupt_models:
            return "0" * 64
        return simulated_sha256(engine, key)

    def _add_model(self, engine: str, key: str, path: str) -> RemoteResult:
        size = _fake_size_gb(key)
        if self.disk_free_gb < size:
            return RemoteResult("", 1, "",
                                f"simulated remote: no space left on device "
                                f"({self.disk_free_gb:.1f} GB free, need ~{size:.1f} GB)")
        self.disk_free_gb -= size
        self.models[key] = {"engine": engine, "key": key, "path": path,
                            "size_gb": size,
                            "sha256": self._sha_for(engine, key)}
        self._log(f"downloaded {key} ({size:.1f} GB) to {path}")
        out = (f"[download] fetching {key}\n"
               f"[download] {size:.1f} GB ... 50%\n"
               f"[download] {size:.1f} GB ... 100%\n"
               f"[download] success: {key} stored at {path}\n")
        return RemoteResult("", 0, out, "")

    def _tokens(self, command: str) -> list[str]:
        # Strip a leading KEY=value env prefix (e.g. OLLAMA_MODELS=...) and
        # shell comment tails so token positions stay predictable.
        body = command.split("#", 1)[0]
        try:
            tokens = shlex.split(body)
        except ValueError:
            tokens = body.split()
        while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
            tokens.pop(0)
        return tokens

    def _version_reply(self, engine: str) -> RemoteResult:
        if engine in self.installed:
            return RemoteResult("", 0,
                                f"{engine} version {self.installed[engine]}\n", "")
        return RemoteResult("", 127, "", f"{engine}: command not found")

    # -- main entry --------------------------------------------------------
    def run(self, command: str, timeout: float | None = None) -> RemoteResult:
        self.command_log.append(command)
        result = self._interpret(command)
        result.command = command
        self._save()
        return result

    def _interpret(self, cmd: str) -> RemoteResult:
        # Composite `stop ; start` commands (adapter restart defaults):
        # interpret each ;-separated segment in order, like a real shell.
        # Semicolons inside quotes (e.g. sglang's python -c) do not split.
        segments, buf, quote = [], [], None
        for ch in cmd:
            if quote:
                buf.append(ch)
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
                buf.append(ch)
            elif ch == ";":
                segments.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        segments.append("".join(buf))
        segments = [s.strip() for s in segments if s.strip()]
        if len(segments) > 1:
            results = [self._interpret_single(seg) for seg in segments]
            last = results[-1]
            return RemoteResult(cmd, last.returncode,
                                "".join(r.stdout for r in results),
                                "".join(r.stderr for r in results))
        return self._interpret_single(cmd)

    def _interpret_single(self, cmd: str) -> RemoteResult:
        for needle in self.fail_on:
            if needle in cmd:
                self._log(f"FAILED (injected): {cmd[:120]}")
                return RemoteResult(cmd, 1, "",
                                    f"simulated failure (fail_on={needle!r})")
        tokens = self._tokens(cmd)

        # --- resource probes -------------------------------------------
        if "df --output=avail" in cmd:
            return RemoteResult(cmd, 0, f"Avail\n{int(self.disk_free_gb)}G\n", "")
        if "/proc/meminfo" in cmd:
            return RemoteResult(cmd, 0,
                                f"MemTotal: {int(self.ram_gb * 1024 * 1024)} kB\n", "")
        if "nvidia-smi -L" in cmd:
            return RemoteResult(cmd, 0,
                                "GPU 0: NVIDIA GeForce RTX 4090 (UUID: GPU-sim-0000)\n", "")

        # --- installers --------------------------------------------------
        if "ollama.com/install.sh" in cmd:
            self.installed["ollama"] = _ENGINE_VERSIONS["ollama"]
            self._log("installer: ollama installed")
            return RemoteResult(cmd, 0, "ollama installed (simulated)\n", "")
        if "lmstudio.ai/install.sh" in cmd:
            self.installed["lmstudio"] = _ENGINE_VERSIONS["lmstudio"]
            self._log("installer: lmstudio (llmster) installed")
            return RemoteResult(cmd, 0, "lmstudio installed (simulated)\n", "")
        if "pip install" in cmd and "vllm" in cmd:
            self.installed["vllm"] = _ENGINE_VERSIONS["vllm"]
            self._log("installer: vllm installed")
            return RemoteResult(cmd, 0, "Successfully installed vllm (simulated)\n", "")
        if "pip install" in cmd and "sglang" in cmd:
            self.installed["sglang"] = _ENGINE_VERSIONS["sglang"]
            self._log("installer: sglang installed")
            return RemoteResult(cmd, 0, "Successfully installed sglang (simulated)\n", "")
        if "cmake --build" in cmd and "llama.cpp" in cmd:
            self.installed["llama.cpp"] = _ENGINE_VERSIONS["llama.cpp"]
            self._log("installer: llama.cpp built")
            return RemoteResult(cmd, 0, "build succeeded (simulated)\n", "")

        # --- version probes ----------------------------------------------
        if tokens[:2] == ["ollama", "--version"]:
            return self._version_reply("ollama")
        if tokens[:2] == ["vllm", "--version"]:
            return self._version_reply("vllm")
        if "llama-server" in cmd and "--version" in cmd:
            return self._version_reply("llama.cpp")
        if tokens[:2] == ["lms", "--version"]:
            return self._version_reply("lmstudio")
        if "import sglang" in cmd:
            return self._version_reply("sglang")

        # --- ollama store --------------------------------------------------
        if tokens[:1] == ["ollama"] and len(tokens) > 1:
            verb = tokens[1]
            if verb == "pull" and len(tokens) > 2:
                if "ollama" not in self.installed:
                    return RemoteResult(cmd, 127, "", "ollama: command not found")
                result = self._add_model("ollama", tokens[2], f"ollama-store/{tokens[2]}")
                result.command = cmd
                return result
            if verb == "list":
                lines = ["NAME                 ID              SIZE    MODIFIED"]
                for key, rec in self.models.items():
                    if rec["engine"] == "ollama":
                        lines.append(f"{key:20s} {rec['sha256'][:12]}    {rec['size_gb']:.1f} GB  simulated")
                return RemoteResult(cmd, 0, "\n".join(lines) + "\n", "")
            if verb == "show" and len(tokens) > 2:
                if tokens[2] in self.models:
                    return RemoteResult(cmd, 0, f"# simulated modelfile for {tokens[2]}\n", "")
                return RemoteResult(cmd, 1, "", f"Error: model {tokens[2]!r} not found (simulated)")
            if verb == "rm" and len(tokens) > 2:
                self.models.pop(tokens[2], None)
                self._log(f"removed model {tokens[2]}")
                return RemoteResult(cmd, 0, f"deleted {tokens[2]}\n", "")

        # --- huggingface-cli downloads (vllm / llama.cpp / sglang)---------
        if tokens[:1] == ["huggingface-cli"] and len(tokens) > 2 and tokens[1] == "download":
            repo = tokens[2]
            dest = "~/.cache/huggingface/hub/" + repo.replace("/", "--")
            if "--local-dir" in tokens:
                idx = tokens.index("--local-dir")
                if idx + 1 < len(tokens):
                    dest = tokens[idx + 1]
            model_id = dest.rstrip("/").split("/")[-1]
            engine = "llama.cpp" if ".gguf" in cmd.lower() or "--include" in cmd and ".gguf" in cmd else "hf"
            result = self._add_model(engine, model_id, dest)
            result.command = cmd
            # keep the repo id reachable for list/verify determinism
            if result.ok and model_id != repo:
                self.models[model_id]["repo"] = repo
            return result

        # --- lmstudio (lms) ------------------------------------------------
        if tokens[:1] == ["lms"] and len(tokens) > 1:
            verb = tokens[1]
            if verb == "get" and len(tokens) > 2:
                if "lmstudio" not in self.installed:
                    return RemoteResult(cmd, 127, "", "lms: command not found")
                result = self._add_model("lmstudio", tokens[2], f"lmstudio-store/{tokens[2]}")
                result.command = cmd
                return result
            if verb == "ls":
                names = [k for k, r in self.models.items() if r["engine"] == "lmstudio"]
                return RemoteResult(cmd, 0, "\n".join(names) + ("\n" if names else ""), "")
            if verb == "unload" and len(tokens) > 2:
                self.models.pop(tokens[2], None)
                self._log(f"unloaded/removed model {tokens[2]}")
                return RemoteResult(cmd, 0, "", "")
            if verb == "server" and len(tokens) > 2 and tokens[2] == "start":
                self.running.add("lmstudio")
                self._pick_loaded("lmstudio")
                return RemoteResult(cmd, 0, "server started on 127.0.0.1:1234 (simulated)\n", "")
            if verb == "server" and len(tokens) > 2 and tokens[2] == "stop":
                self.running.discard("lmstudio")
                return RemoteResult(cmd, 0, "", "")
            if verb == "daemon":
                return RemoteResult(cmd, 0, "daemon up (simulated)\n", "")

        # --- listing / removing file-based models -------------------------
        if tokens[:1] == ["ls"]:
            args = [tok for tok in tokens[1:] if not tok.startswith("-")]
            target = args[0].rstrip("/") if args else ""
            names = sorted({r["path"].rstrip("/").split("/")[-1]
                            for r in self.models.values()
                            if r["path"] == target
                            or r["path"].startswith(target + "/")})
            return RemoteResult(cmd, 0, "\n".join(names) + ("\n" if names else ""), "")
        if tokens[:1] == ["rm"] and "cloudforge-models" in cmd:
            target = tokens[-1].rstrip("/")
            base = target.split("/")[-1]
            for key in [k for k, r in self.models.items()
                        if r["path"] == target or k == base]:
                self.disk_free_gb += self.models[key]["size_gb"]
                del self.models[key]
                self._log(f"removed {key} from disk")
            return RemoteResult(cmd, 0, "", "")

        # --- checksums ------------------------------------------------------
        if "sha256sum" in cmd:
            for key, rec in self.models.items():
                if rec["path"] in cmd:
                    return RemoteResult(cmd, 0, f"{rec['sha256']}  {rec['path']}/artifact\n", "")
            return RemoteResult(cmd, 1, "", "sha256sum: no matching simulated artifact")

        # --- service control --------------------------------------------------
        if "systemctl" in cmd and "ollama" in cmd:
            if "stop" in cmd and "enable" not in cmd:
                self.running.discard("ollama")
                self._log("ollama stopped")
                return RemoteResult(cmd, 0, "", "")
            if "is-active" in cmd:
                if "ollama" in self.running:
                    return RemoteResult(cmd, 0, "active\n", "")
                return RemoteResult(cmd, 3, "inactive\n", "")
            self.running.add("ollama")
            self._pick_loaded("ollama")
            self._log("ollama started (systemctl)")
            return RemoteResult(cmd, 0, "", "")
        if "pkill" in cmd:
            for engine, needle in (("vllm", "vllm"), ("llama.cpp", "llama-server"),
                                   ("sglang", "sglang"), ("ollama", "ollama")):
                if needle in cmd:
                    self.running.discard(engine)
                    self._log(f"{engine} stopped (pkill)")
            return RemoteResult(cmd, 0, "", "")
        if "vllm serve" in cmd:
            if "vllm" not in self.installed:
                return RemoteResult(cmd, 127, "", "vllm: command not found")
            self.running.add("vllm")
            idx = tokens.index("serve") if "serve" in tokens else -1
            if idx >= 0 and idx + 1 < len(tokens):
                self.loaded["vllm"] = Path(tokens[idx + 1]).name
            return RemoteResult(cmd, 0, "vllm serving (simulated)\n", "")
        if "llama-server" in cmd and " -m " in cmd:
            if "llama.cpp" not in self.installed:
                return RemoteResult(cmd, 127, "", "llama-server: command not found")
            self.running.add("llama.cpp")
            self._pick_loaded("llama.cpp")
            return RemoteResult(cmd, 0, "llama-server listening (simulated)\n", "")
        if "sglang.launch_server" in cmd:
            if "sglang" not in self.installed:
                return RemoteResult(cmd, 127, "", "sglang: command not found")
            self.running.add("sglang")
            if "--model-path" in tokens:
                idx = tokens.index("--model-path")
                if idx + 1 < len(tokens):
                    self.loaded["sglang"] = Path(tokens[idx + 1]).name
            return RemoteResult(cmd, 0, "sglang serving (simulated)\n", "")

        # --- remote health curl ----------------------------------------------
        if "curl" in cmd and "127.0.0.1" in cmd:
            match = re.search(r"127\.0\.0\.1:(\d+)", cmd)
            engine = _ENGINE_BY_PORT.get(int(match.group(1))) if match else None
            # The adapter health command wraps curl in shell glue
            # (`curl ... && echo HEALTH-OK || echo HEALTH-FAILED`); mimic
            # the glue so the sim and a real shell agree on the outcome.
            glue = "HEALTH-OK" in cmd
            if engine and engine in self.running:
                model = self.loaded.get(engine) or self._first_model(engine) or "simulated-model"
                payload = json.dumps({"object": "list",
                                      "data": [{"id": model, "object": "model"}]})
                out = payload + "\nHEALTH-OK\n" if glue else payload + "\n"
                return RemoteResult(cmd, 0, out, "")
            if glue:
                return RemoteResult(cmd, 0, "HEALTH-FAILED\n", "")
            return RemoteResult(cmd, 7, "", "curl: (7) Failed to connect (simulated)")

        # --- logs ---------------------------------------------------------------
        if "journalctl" in cmd or ("tail" in cmd and ".log" in cmd):
            text = "\n".join(self.logs[-100:])
            return RemoteResult(cmd, 0, text + ("\n" if text else ""), "")

        # Unknown vocabulary: succeed vacuously but loudly in the log so a
        # missing pattern is visible during development.
        self._log(f"unrecognised simulated command (no-op): {cmd[:100]}")
        return RemoteResult(cmd, 0, "", "")

    def _first_model(self, engine: str) -> str | None:
        for key, rec in self.models.items():
            if rec["engine"] == engine:
                return key
        return None

    def _pick_loaded(self, engine: str) -> None:
        keys = [k for k, r in self.models.items() if r["engine"] == engine]
        if keys:
            self.loaded[engine] = keys[-1]
