"""Inference-engine adapter interface.

Engines differ where it matters: model format (GGUF vs AWQ/FP8), API
surface (Chat Completions vs Responses vs Anthropic Messages), auth, and
whether they can run headless on a bare Linux VM at all. Adapters must
state these honestly instead of pretending all engines are interchangeable.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..models_registry import ModelInfo


@dataclass
class EngineInfo:
    name: str
    display_name: str
    headless_linux: bool
    default_port: int
    model_formats: str
    auth: str
    apis: str
    notes: str
    # CPU architectures with upstream builds/installers we are aware of.
    # ("x86_64", "arm64") or ("any",) for the mock. Conservative: engines
    # without verified arm64 builds must NOT claim it (free-tier ARM
    # machines like Oracle A1 depend on this being honest).
    architectures: tuple = ("x86_64",)


class InferenceEngine(ABC):
    name: str = ""
    info: EngineInfo

    @abstractmethod
    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        """Shell commands run ON THE REMOTE machine (never locally)."""

    @abstractmethod
    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        """Command that starts the server bound to 127.0.0.1 only."""

    def supports_arch(self, arch: str) -> bool:
        arch = (arch or "").lower()
        if not arch:
            return True
        archs = tuple(a.lower() for a in self.info.architectures)
        return "any" in archs or arch in archs

    def openai_base_url(self, host: str = "127.0.0.1", port: int | None = None,
                        scheme: str = "http") -> str:
        port = port or self.info.default_port
        return f"{scheme}://{host}:{port}/v1"

    def health_path(self) -> str:
        return "/v1/models"

    # -- remote lifecycle vocabulary (brief: engine/model lifecycle) ----
    # Every command below runs ON THE REMOTE machine via a RemoteExecutor
    # (SSH or the labelled simulator). Defaults are conservative fallbacks;
    # each concrete engine overrides what it can do honestly. Lifecycle
    # results are only ever reported ok after remote verification (see
    # engines/lifecycle.py) -- a command string alone proves nothing.

    def version_command(self) -> str:
        return f"{self.name} --version"

    def stop_command(self) -> str:
        return f"pkill -f {self.name} 2>/dev/null || true"

    def load_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        """Load + serve `model` (engine-specific; usually == serve_command)."""
        return self.serve_command(model, api_key_env)

    def restart_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return f"{self.stop_command()} ; {self.load_command(model, api_key_env)}"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return "true"

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        return "true"

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        """Download weights ON THE REMOTE machine (never locally)."""
        return "true"

    def checksum_command(self, model: ModelInfo, dest_dir: str | None = None) -> str | None:
        """Shell command printing a sha256 of the artifact on the remote.

        None means the engine manages its own store (ollama / lmstudio):
        verification then relies on presence in the engine's own listing
        plus its `show`-style probe, not a raw file hash.
        """
        return None

    def model_key(self, model: ModelInfo) -> str:
        """Key under which the remote engine knows this model."""
        return model.hf_id

    def logs_command(self, lines: int = 100) -> str:
        return (f"tail -n {lines} /tmp/{self.info.name}.log 2>/dev/null "
                f"|| journalctl --no-pager -n {lines} 2>/dev/null || true")

    def health_command(self) -> str:
        return (f"curl -fsS http://127.0.0.1:{self.info.default_port}"
                f"{self.health_path()} >/dev/null && echo HEALTH-OK "
                f"|| echo HEALTH-FAILED")
