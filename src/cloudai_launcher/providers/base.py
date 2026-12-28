"""Cloud provider adapter interface.

Every adapter must: never provision paid resources without explicit
confirmation, never exceed a budget cap, and surface the provider's own
error messages instead of inventing success.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..cost import check_budget
from ..errors import PaidConfirmationRequired


@dataclass
class InstanceSpec:
    gpu_name: str = "NVIDIA GeForce RTX 4090"
    gpu_vram_gb: float = 24.0
    cpu: int = 8
    ram_gb: float = 32.0
    disk_gb: float = 80.0
    region: str = ""
    hourly_usd: float = 0.0  # filled from the live offer at selection time
    image: str = ""
    name: str = "cloudai-inference"


@dataclass
class Offer:
    spec: InstanceSpec
    provider: str
    notes: str = ""
    offer_id: str = ""  # marketplace offer id (Vast.ai accepts an ask by id)


@dataclass
class Instance:
    id: str
    provider: str
    status: str  # creating|running|stopped|deleted|unknown
    host: str = ""
    ssh_port: int = 22
    ssh_user: str = "ubuntu"
    hourly_usd: float = 0.0
    gpu_name: str = ""
    gpu_vram_gb: float = 0.0
    region: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class ProviderInfo:
    name: str
    display_name: str
    auth_summary: str
    free_summary: str
    gpu_summary: str
    automation: str  # full | guided | manual


class CloudProvider(ABC):
    name: str = ""
    info: ProviderInfo

    @abstractmethod
    def auth_instructions(self) -> str:
        """Exact official steps to authenticate. Never asks for passwords."""

    @abstractmethod
    def is_authenticated(self) -> tuple[bool, str]:
        """(ok, human-readable detail). Must not mutate anything."""

    @abstractmethod
    def list_offers(self, min_vram_gb: float = 0.0,
                    max_hourly_usd: float | None = None) -> list[Offer]:
        """Discoverable machines that fit the request. Prices come from the
        provider at call time -- never cached constants."""

    @abstractmethod
    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  hours_per_day: float = 24.0) -> Instance:
        """Create an instance. MUST raise PaidConfirmationRequired when the
        spec costs money and confirm_paid is False."""

    @abstractmethod
    def get_instance(self, instance_id: str) -> Instance:
        ...

    @abstractmethod
    def start(self, instance_id: str) -> Instance:
        ...

    @abstractmethod
    def stop(self, instance_id: str) -> Instance:
        ...

    @abstractmethod
    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        """Destroy an instance. MUST require confirm=True (data loss)."""

    def guard_paid(self, spec: InstanceSpec, confirm_paid: bool,
                   budget_cap_usd: float, hours_per_day: float = 24.0) -> dict:
        """Shared safety gate used by every real adapter."""
        if spec.hourly_usd > 0 and not confirm_paid:
            raise PaidConfirmationRequired(
                f"{self.info.display_name} instance {spec.gpu_name} costs "
                f"${spec.hourly_usd:.2f}/hour. Re-run with explicit paid "
                "confirmation (wizard step 4 asks: 'create paid resources?')."
            )
        return check_budget(spec.hourly_usd, budget_cap_usd,
                            hours_per_day=hours_per_day)
