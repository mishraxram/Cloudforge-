"""Cloud provider adapter interface.

Every adapter must: never provision paid resources without explicit
confirmation, never exceed a budget cap, and surface the provider's own
error messages instead of inventing success.
"""
from __future__ import annotations

import math
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..cost import check_budget, validate_amount
from ..errors import PaidConfirmationRequired, ProviderError

# A reviewed price quote is only honoured for this long. After that the
# offer must be re-fetched and re-reviewed (marketplace prices drift).
QUOTE_TTL_SECONDS = 600

PROVENANCE_PROVIDER = "provider_reported"
PROVENANCE_ESTIMATED = "estimated"
PROVENANCE_UNKNOWN = "unknown"


def finite_price_or_zero(value) -> float:
    """Parse a provider-reported price defensively.

    JSON parsers accept NaN/Infinity literals, and providers sometimes
    omit the price field entirely. Both must become 0.0 here ("unknown",
    provenance will say so) so downstream guards can refuse paid
    provisioning instead of comparing against NaN (always False) or
    treating a missing price as free. Negative prices are likewise
    clamped to the unknown sentinel.
    """
    try:
        price = float(value)
    except (TypeError, ValueError):
        return 0.0
    return price if (math.isfinite(price) and price > 0) else 0.0


def call_with_bounded_retries(do_once, *, attempts: int = 3,
                              sleep=None, base_delay: float = 0.5):
    """Run `do_once` with bounded retry/backoff on transient failures.

    Brief Phase 1.9: retry 429/5xx and transport errors with exponential
    backoff -- but ONLY for idempotent operations (GETs). Callers must
    never wrap non-idempotent creates in this; creation is reconciled via
    provider state instead of blind retries.
    """
    import urllib.error

    if sleep is None:
        sleep = time.sleep
    attempts = max(1, int(attempts))
    for attempt in range(attempts):
        try:
            return do_once()
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or 500 <= exc.code < 600
            if not retryable or attempt == attempts - 1:
                raise
            sleep(base_delay * (2 ** attempt))
        except urllib.error.URLError:
            if attempt == attempts - 1:
                raise
            sleep(base_delay * (2 ** attempt))


def quote_age_seconds(quoted_at: float, now: float | None = None) -> float:
    """Age of a quote in seconds (0.0 for 'unknown timestamp')."""
    if not quoted_at:
        return 0.0
    return max(0.0, (time.time() if now is None else now) - quoted_at)


@dataclass
class InstanceSpec:
    gpu_name: str = "NVIDIA GeForce RTX 4090"
    gpu_vram_gb: float = 24.0
    cpu: int = 8
    ram_gb: float = 32.0
    disk_gb: float = 80.0
    region: str = ""
    hourly_usd: float = 0.0  # filled from the live offer at selection time
    # Persistent storage request (brief Phase 2): 0 = none/ephemeral only.
    # Purpose is explicit so weights/cache/workspace are never confused.
    persistent_storage_gb: float = 0.0
    storage_purpose: str = "model_weights"
    image: str = ""
    name: str = "cloudai-inference"
    # Exact provider identifier of the offer the user reviewed (Vast offer
    # id, RunPod GPU-type catalog id). Carried from selection to provision
    # so the instance created is the instance that was reviewed -- adapters
    # must revalidate it immediately before create and stop on drift.
    offer_id: str = ""
    # When (epoch seconds) the price/hardware quote was fetched from the
    # provider. 0.0 = unknown. Adapters reject quotes older than
    # QUOTE_TTL_SECONDS instead of provisioning at a stale price.
    quoted_at: float = 0.0
    # Per-field value provenance: gpu_name / gpu_vram_gb / cpu / ram_gb /
    # disk_gb / hourly_usd -> "provider_reported" | "estimated" | "unknown".
    # Catalogues that do not publish host CPU/RAM must say "estimated",
    # never present a placeholder as a provider fact.
    provenance: dict = field(default_factory=dict)


@dataclass
class Offer:
    spec: InstanceSpec
    provider: str
    notes: str = ""
    offer_id: str = ""  # marketplace offer id (Vast.ai accepts an ask by id)
    # Epoch seconds when this quote was fetched live from the provider.
    quoted_at: float = 0.0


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
    # Persistent volume attached at provision ("" = none/ephemeral only).
    storage_id: str = ""
    raw: dict = field(default_factory=dict)


STORAGE_PURPOSES = ("model_weights", "model_cache", "workspace",
                    "checkpoints", "logs")


@dataclass
class StorageVolume:
    """Provider-neutral persistent storage record (brief Phase 2)."""
    id: str
    provider: str
    name: str = ""
    size_gb: float = 0.0
    purpose: str = "model_weights"  # one of STORAGE_PURPOSES
    status: str = "available"  # available | attached | detached | deleting
    attached_instance_id: str = ""
    persistent: bool = True  # survives compute deletion (never auto-deleted)
    monthly_usd: float | None = None  # None = unknown/not reported
    created_at: str = ""


# Canonical capability keys (brief Phase 2: capabilities explicit, never
# implied by a CLI being installed). Values: True (supported via API),
# False (not supported/not implemented), absent = unknown.
PROVIDER_CAPABILITIES = (
    "offers", "provisioning", "ssh_details", "lifecycle",
    "persistent_storage", "billing_usage", "snapshots", "idempotent_create",
)


@dataclass
class ProviderInfo:
    name: str
    display_name: str
    auth_summary: str
    free_summary: str
    gpu_summary: str
    automation: str  # full | guided | manual
    capabilities: dict = field(default_factory=dict)
    # Free-tier category (free_tier.py): FREE / FREE_WITH_LIMITS /
    # TRIAL_CREDIT / PAID. "" = unclassified (treated as PAID-strict
    # under --free-only). Kept consistent with free_tier.py by tests.
    free_category: str = ""

    def capability(self, key: str) -> bool | None:
        """True/False if declared, None if unknown (never guessed)."""
        return self.capabilities.get(key)

    def capability_summary(self) -> str:
        parts = []
        for key in PROVIDER_CAPABILITIES:
            value = self.capabilities.get(key)
            parts.append(f"{key}={'yes' if value else 'no' if value is False else 'unknown'}")
        return " ".join(parts)


class CloudProvider(ABC):
    name: str = ""
    info: ProviderInfo
    # True only for local simulations (mock): a reported price of 0 there
    # is a placeholder the adapter itself replaces from its own catalog.
    # Real paid providers must NEVER treat an unknown/zero price as
    # zero-cost (review fix: unknown pricing).
    free_or_simulated: bool = False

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
                  hours_per_day: float = 24.0,
                  allow_uncapped: bool = False) -> Instance:
        """Create an instance. MUST raise PaidConfirmationRequired when the
        spec costs money and confirm_paid is False, and BudgetExceeded when
        no finite cap is set (unless allow_uncapped was explicitly chosen).
        MUST create exactly the offer identified by spec.offer_id after
        revalidating it -- never silently substitute a different offer."""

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

    # -- persistent storage (provider-neutral; default: unsupported) -----
    def _storage_unsupported(self, op: str):
        raise ProviderError(
            f"{self.info.display_name} does not support storage operation "
            f"{op!r} via this adapter yet (capability persistent_storage="
            f"{self.info.capability('persistent_storage')}). Compute "
            "provisioning uses provider-ephemeral disk only; nothing was "
            "created."
        )

    def list_storage(self) -> list[StorageVolume]:
        self._storage_unsupported("list")

    def create_storage(self, *, name: str = "", size_gb: float = 10.0,
                       purpose: str = "model_weights",
                       attach_to_instance_id: str = "") -> StorageVolume:
        self._storage_unsupported("create")

    def attach_storage(self, volume_id: str, instance_id: str) -> StorageVolume:
        self._storage_unsupported("attach")

    def detach_storage(self, volume_id: str) -> StorageVolume:
        self._storage_unsupported("detach")

    def delete_storage(self, volume_id: str, *, confirm: bool = False) -> None:
        """Destroy a persistent volume. Separate explicit approval required;
        deleting compute NEVER calls this implicitly."""
        self._storage_unsupported("delete")

    def estimate_storage_cost(self, size_gb: float,
                              purpose: str = "model_weights") -> dict:
        return {"monthly_usd": None, "size_gb": size_gb, "purpose": purpose,
                "basis": "unknown -- provider does not report storage pricing to this adapter"}

    def guard_free_only(self, *, hourly_usd: float | None = None,
                        storage_gb: float = 0.0) -> dict:
        """Strict `--free-only` policy gate (free_tier.assert_free_only).

        Refuses PAID / TRIAL_CREDIT providers, known-positive hourly
        prices, and storage beyond the free entitlement. Raises
        ProviderError before anything is provisioned.
        """
        from ..free_tier import assert_free_only
        return assert_free_only(self.name, hourly_usd=hourly_usd,
                                storage_gb=storage_gb)

    def guard_paid(self, spec: InstanceSpec, confirm_paid: bool,
                   budget_cap_usd: float, hours_per_day: float = 24.0,
                   *, allow_uncapped: bool = False) -> dict:
        """Shared safety gate used by every real adapter.

        Requires explicit paid confirmation AND a finite budget cap;
        uncapped provisioning is only allowed when the caller explicitly
        chose `allow_uncapped=True` (advanced opt-in).

        Review fix (unknown/non-finite pricing): the hourly price is
        validated first -- None (unknown), NaN, +/-inf, negative, and (for
        real paid providers) zero are all refused. An unknown price is
        never interpreted as zero-cost, so paid confirmation and the cap
        can never be bypassed by a missing/garbled price field.
        """
        try:
            price = validate_amount(spec.hourly_usd, "hourly price")
        except Exception as exc:  # BudgetExceeded with money-specific text
            raise ProviderError(
                f"{self.info.display_name}: refusing to provision -- {exc}"
            ) from exc
        if price == 0 and not self.free_or_simulated:
            raise ProviderError(
                f"{self.info.display_name}: refusing to provision {spec.gpu_name} "
                "-- the provider reported no hourly price (unknown billed as "
                "$0.00/hr). An unknown price is never treated as free; "
                "re-run offer selection to fetch a current price."
            )
        if spec.hourly_usd > 0 and not confirm_paid:
            raise PaidConfirmationRequired(
                f"{self.info.display_name} instance {spec.gpu_name} costs "
                f"${spec.hourly_usd:.2f}/hour. Re-run with explicit paid "
                "confirmation (wizard step 4 asks: 'create paid resources?')."
            )
        return check_budget(spec.hourly_usd, budget_cap_usd,
                            hours_per_day=hours_per_day,
                            allow_uncapped=allow_uncapped)

    def check_quote_fresh(self, spec: InstanceSpec,
                          ttl_seconds: float = QUOTE_TTL_SECONDS) -> None:
        """Reject an expired price quote before any mutating call.

        A quote with no timestamp (0.0) is not checked here -- adapters
        revalidate price/identity against the provider immediately before
        create, which is the stronger guarantee. A timestamped quote older
        than the TTL must be re-fetched and re-reviewed by the user.
        """
        age = quote_age_seconds(spec.quoted_at)
        if spec.quoted_at and age > ttl_seconds:
            raise ProviderError(
                f"{self.info.display_name} price quote for {spec.gpu_name} "
                f"is expired (fetched {age/60:.1f} min ago, TTL "
                f"{ttl_seconds/60:.0f} min). Re-run offer selection and "
                "review the current price; nothing was provisioned."
            )
