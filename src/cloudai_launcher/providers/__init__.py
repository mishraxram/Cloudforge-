"""Provider registry."""
from __future__ import annotations

from pathlib import Path

from .base import CloudProvider
from .hyperscalers import AwsProvider, GcpProvider, OciProvider
from .mock import MockProvider
from .runpod import RunPodProvider
from .vast import VastProvider

PROVIDER_NAMES = ["mock", "runpod", "vast", "gcp", "oci", "aws"]


def get_provider(name: str, config_dir: Path | None = None) -> CloudProvider:
    name = name.lower()
    if name == "mock":
        from ..credentials import default_config_dir

        return MockProvider(config_dir or default_config_dir())
    if name == "runpod":
        return RunPodProvider()
    if name == "vast":
        return VastProvider()
    if name == "gcp":
        return GcpProvider()
    if name == "oci":
        return OciProvider()
    if name == "aws":
        return AwsProvider()
    raise ValueError(
        f"Unknown provider {name!r}. Choose one of: {', '.join(PROVIDER_NAMES)}"
    )


def all_providers(config_dir: Path | None = None) -> list[CloudProvider]:
    return [get_provider(n, config_dir) for n in PROVIDER_NAMES]
