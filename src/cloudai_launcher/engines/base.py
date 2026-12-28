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


class InferenceEngine(ABC):
    name: str = ""
    info: EngineInfo

    @abstractmethod
    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        """Shell commands run ON THE REMOTE machine (never locally)."""

    @abstractmethod
    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        """Command that starts the server bound to 127.0.0.1 only."""

    def openai_base_url(self, host: str = "127.0.0.1", port: int | None = None,
                        scheme: str = "http") -> str:
        port = port or self.info.default_port
        return f"{scheme}://{host}:{port}/v1"

    def health_path(self) -> str:
        return "/v1/models"
