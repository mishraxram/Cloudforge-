"""Application configuration + safe config-file backups.

Rule from the spec: never overwrite an existing coding-agent configuration
without a backup and explicit approval. `backup_file()` is used by every
agent adapter before it touches a user's file.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .credentials import default_config_dir

CONFIG_FILENAME = "config.json"


@dataclass
class AppConfig:
    provider: str = ""
    instance_id: str = ""
    instance_host: str = ""
    gpu_name: str = ""
    gpu_vram_gb: float = 0.0
    engine: str = ""
    model_id: str = ""
    # Base URL agents should use, INCLUDING /v1 for OpenAI-shaped clients.
    endpoint: str = ""
    agents: list[str] = field(default_factory=list)
    budget_cap_usd: float = 0.0
    hourly_usd: float = 0.0
    mock: bool = False
    # Truthful deployment state (Phase 1): planned | provisioning |
    # instance_created | waiting_for_ssh | bootstrapping |
    # model_downloading | engine_starting | checking_endpoint | ready |
    # failed | stopping | stopped | deleting | deleted | unknown.
    # `ready` is only ever recorded after a real endpoint probe passes.
    deployment_state: str = "unknown"
    deployment_detail: str = ""
    # Exact provider offer/GPU-type id that was reviewed and created.
    offer_id: str = ""
    # Previously tracked instances that were superseded (new-instance runs,
    # offer mismatch, legacy configs without an offer id). They stay tracked
    # here so a possibly-billable instance is never silently orphaned --
    # the operator must stop/delete them explicitly in the provider console.
    previous_instance_ids: list[str] = field(default_factory=list)
    # Persistent storage attached to the deployment ("" / 0 = none).
    storage_id: str = ""
    storage_purpose: str = ""
    persistent_storage_gb: float = 0.0
    # Epoch seconds when the reviewed quote was fetched (0.0 = unknown).
    offer_quoted_at: float = 0.0
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


def config_path(config_dir: Path | None = None) -> Path:
    return (config_dir or default_config_dir()) / CONFIG_FILENAME


def load_config(config_dir: Path | None = None) -> AppConfig:
    path = config_path(config_dir)
    if not path.is_file():
        return AppConfig()
    try:
        return AppConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return AppConfig()


def save_config(config: AppConfig, config_dir: Path | None = None) -> Path:
    """Persist atomically (temp file + os.replace in the same directory):
    a crash or Ctrl-C mid-write can never leave a truncated config.json
    that loses the recorded deployment/instance tracking."""
    directory = config_dir or default_config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    config.updated_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    path = config_path(directory)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config.to_dict(), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def backup_file(path: Path) -> Path | None:
    """Copy `path` to `<name>.cloudai-backup-<timestamp>` next to it.

    Returns the backup path, or None if the file does not exist.
    """
    path = Path(path)
    if not path.is_file():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    backup = path.with_name(f"{path.name}.cloudai-backup-{stamp}")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.cloudai-backup-{stamp}-{counter}")
        counter += 1
    shutil.copy2(path, backup)
    return backup
