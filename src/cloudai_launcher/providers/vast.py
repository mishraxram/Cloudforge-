"""Vast.ai adapter (marketplace; prices are host-set and change constantly).

Verified against official docs on 2026-12-28 (see RESEARCH.md):
- Search offers: POST https://console.vast.ai/api/v0/bundles/
  e.g. {"gpu_name": {"in": ["RTX 4090"]}, "num_gpus": {"gte": 1},
        "reliability": {"gte": 0.99}, "verified": {"eq": true},
        "rentable": {"eq": true}, "type": "ondemand", "limit": 5}
- Create instance: PUT /api/v0/asks/{offer_id}/ with at least {"image": ...}.
  On-demand omits `price`; interruptible bids set `price`. Returns
  {"success": true, "new_contract": <instance id>}.
- Billing gotcha (also in TROUBLESHOOTING.md): storage is billed while an
  instance exists, even stopped. Destroy the instance to stop storage cost.
- Auth: Authorization: Bearer <VAST_API_KEY>; SSH public key is uploaded in
  the console (keys apply at container creation).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from ..credentials import get_secret
from ..errors import NotAuthenticated, ProviderError
from .base import (PROVENANCE_ESTIMATED, PROVENANCE_PROVIDER,
                   PROVENANCE_UNKNOWN, CloudProvider, Instance, InstanceSpec,
                   Offer, ProviderInfo, StorageVolume,
                   call_with_bounded_retries, finite_price_or_zero)

API_BASE = "https://console.vast.ai/api/v0"
DEFAULT_IMAGE = "vastai/base-image:@vastai-automatic-tag"


class VastProvider(CloudProvider):
    name = "vast"
    info = ProviderInfo(
        name="vast",
        display_name="Vast.ai (GPU marketplace, host-set prices)",
        auth_summary="API key from console.vast.ai Keys page; SSH public key "
                     "uploaded in the console. Set VAST_API_KEY.",
        free_category="PAID",
        free_summary="Prepaid credits; no free GPU tier. Marketplace prices "
                     "vary by host/reliability -- always query live.",
        gpu_summary="RTX 3090/4090, A100, H100 etc. from individual hosts.",
        automation="full (REST API)",
        capabilities={"offers": True, "provisioning": True, "ssh_details": True,
                      "lifecycle": True, "persistent_storage": False,
                      "billing_usage": False, "snapshots": False,
                      "idempotent_create": False},
    )

    def __init__(self, api_key: str | None = None, timeout: float = 60.0):
        self._api_key = api_key
        self.timeout = timeout

    def _key(self) -> str:
        key = self._api_key or get_secret("VAST_API_KEY")
        if not key:
            raise NotAuthenticated(
                "VAST_API_KEY is not set. Generate one at "
                "https://cloud.vast.ai (Keys page), add your SSH public key "
                "under manage-keys, export VAST_API_KEY, and add prepaid "
                "credits before renting."
            )
        return key

    _retry_sleep = time.sleep  # injectable for tests

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        from ..credentials import redact

        url = f"{API_BASE}{path}"
        data = json.dumps(body).encode() if body is not None else None
        key = self._key()

        def _once() -> dict:
            request = urllib.request.Request(url, data=data, method=method)
            request.add_header("Authorization", f"Bearer {key}")
            request.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw) if raw else {}

        try:
            # Bounded retries for idempotent reads only (GET + Vast search
            # POST is a pure query with no side effects); instance creation
            # (PUT ask) runs exactly once -- reconciled via provider state.
            _QUERY_PATHS = ("/bundles/",)
            if method == "GET" or path in _QUERY_PATHS:
                return call_with_bounded_retries(_once, sleep=self._retry_sleep)
            return _once()
        except urllib.error.HTTPError as exc:
            detail = redact(exc.read().decode("utf-8", "ignore")[:300], [key])
            raise ProviderError(
                f"Vast.ai API {method} {path} failed with HTTP {exc.code}: {detail}"
            ) from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"Vast.ai API unreachable: {exc.reason}") from exc

    def auth_instructions(self) -> str:
        return (
            "1. Create an account at https://cloud.vast.ai and add prepaid "
            "credits (Vast is prepaid).\n"
            "2. Generate an SSH key locally if you have none: "
            "ssh-keygen -t ed25519 -- then upload the PUBLIC key at "
            "cloud.vast.ai/manage-keys/.\n"
            "3. Create an API key on the Keys page and "
            "export VAST_API_KEY='<key>'.\n"
            "Official CLI alternative: curl -fsSL https://vast.ai/install.sh "
            "| bash && vastai set api-key <key>."
        )

    def is_authenticated(self) -> tuple[bool, str]:
        try:
            self._key()
        except NotAuthenticated as exc:
            return False, str(exc)
        try:
            self._request("POST", "/bundles/", {"limit": 1, "rentable": {"eq": True}})
            return True, "VAST_API_KEY accepted by console.vast.ai"
        except ProviderError as exc:
            return False, str(exc)

    def list_offers(self, min_vram_gb: float = 0.0,
                    max_hourly_usd: float | None = None) -> list[Offer]:
        body: dict = {
            "rentable": {"eq": True},
            "verified": {"eq": True},
            "num_gpus": {"gte": 1},
            "type": "ondemand",
            "order": [["dph_total", "asc"]],
            "limit": 25,
        }
        if min_vram_gb:
            body["gpu_ram"] = {"gte": min_vram_gb}
        result = self._request("POST", "/bundles/", body)
        if not isinstance(result, dict):
            raise ProviderError(
                f"Malformed Vast.ai offers response (expected object, got "
                f"{type(result).__name__}). Nothing was inferred."
            )
        now = time.time()
        offers = []
        for raw in result.get("offers", []):
            if not isinstance(raw, dict):
                continue
            price = finite_price_or_zero(raw.get("dph_total", 0) or 0)
            if max_hourly_usd is not None and price > max_hourly_usd:
                continue
            spec, provenance = self._spec_from_raw(raw, now)
            offers.append(Offer(
                spec=spec,
                provider=self.name, offer_id=str(raw.get("id", "")),
                quoted_at=now,
                notes=f"Vast host offer #{raw.get('id')} reliability="
                      f"{raw.get('reliability')} (fetched live; storage and "
                      "bandwidth billed separately).",
            ))
        return offers

    @staticmethod
    def _spec_from_raw(raw: dict, now: float) -> tuple[InstanceSpec, dict]:
        """Build a spec from a raw Vast offer, tracking value provenance.

        Fields the marketplace response actually carries are
        provider-reported; fallbacks (8 CPU / 32 GB RAM / 80 GB disk) are
        labelled estimated so nothing guessed is shown as fact.
        """
        def pick(key, fallback):
            value = raw.get(key)
            return (value, PROVENANCE_PROVIDER) if value else (fallback, PROVENANCE_ESTIMATED)

        cpu_raw, cpu_src = pick("cpu_cores", 8)
        ram_raw, ram_src = pick("cpu_ram", 32)
        disk_raw, disk_src = pick("disk_space", 80)
        provenance = {
            "gpu_name": PROVENANCE_PROVIDER if raw.get("gpu_name") else PROVENANCE_UNKNOWN,
            "gpu_vram_gb": PROVENANCE_PROVIDER if raw.get("gpu_ram") else PROVENANCE_UNKNOWN,
            "cpu": cpu_src,
            "ram_gb": ram_src,
            "disk_gb": disk_src,
            "hourly_usd": PROVENANCE_PROVIDER if raw.get("dph_total") else PROVENANCE_UNKNOWN,
        }
        spec = InstanceSpec(
            gpu_name=str(raw.get("gpu_name", "")).replace("_", " "),
            gpu_vram_gb=float(raw.get("gpu_ram", 0) or 0),
            cpu=int(cpu_raw or 8),
            ram_gb=float(ram_raw or 32),
            disk_gb=float(disk_raw or 80),
            hourly_usd=finite_price_or_zero(raw.get("dph_total", 0) or 0),
            image=DEFAULT_IMAGE, quoted_at=now, provenance=provenance)
        return spec, provenance

    def _offer_by_id(self, offer_id: str) -> Offer | None:
        """Re-fetch one offer by its exact marketplace id (revalidation)."""
        body = {
            "id": {"eq": int(offer_id)} if str(offer_id).isdigit() else {"eq": offer_id},
            "rentable": {"eq": True},
            "verified": {"eq": True},
            "limit": 5,
        }
        result = self._request("POST", "/bundles/", body)
        if not isinstance(result, dict):
            return None
        now = time.time()
        for raw in result.get("offers", []):
            if isinstance(raw, dict) and str(raw.get("id", "")) == str(offer_id):
                spec, _ = self._spec_from_raw(raw, now)
                return Offer(
                    spec=spec,
                    provider=self.name, offer_id=str(raw.get("id", "")),
                    quoted_at=now,
                    notes="Vast offer revalidation fetch (live).",
                )
        return None

    # Above this relative price drift between review and create we stop and
    # demand a fresh review instead of renting a different deal than the
    # one the user approved.
    PRICE_DRIFT_TOLERANCE = 0.05

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  offer_id: str | None = None,
                  hours_per_day: float = 24.0,
                  allow_uncapped: bool = False) -> Instance:
        """Create exactly the offer the user reviewed.

        The offer id (from spec.offer_id or the offer_id kwarg) is
        REQUIRED: there is deliberately no re-search fallback, because a
        fresh search silently substitutes a different host/price than the
        one shown at confirmation time. The offer is re-fetched and
        revalidated immediately before the create call; if it disappeared
        or its price drifted beyond tolerance, we stop and ask for a fresh
        review.
        """
        self.guard_paid(spec, confirm_paid, budget_cap_usd,
                        hours_per_day=hours_per_day, allow_uncapped=allow_uncapped)
        self.check_quote_fresh(spec)
        chosen = offer_id or spec.offer_id
        if not chosen:
            raise ProviderError(
                "No exact Vast.ai offer was selected. Run offer selection "
                "first (the reviewed offer id is carried into provision); "
                "we never re-search and silently substitute a different "
                "host/price than the one you approved."
            )
        fresh = self._offer_by_id(chosen)
        if fresh is None:
            raise ProviderError(
                f"Vast.ai offer {chosen} is no longer available (rented or "
                "delisted between review and create). Please review offers "
                "again and confirm a new selection; nothing was provisioned."
            )
        if (spec.hourly_usd > 0
                and fresh.spec.hourly_usd > spec.hourly_usd * (1 + self.PRICE_DRIFT_TOLERANCE)):
            raise ProviderError(
                f"Vast.ai offer {chosen} price changed since review: "
                f"${spec.hourly_usd:.4f}/h reviewed, now "
                f"${fresh.spec.hourly_usd:.4f}/h. Please re-review and "
                "confirm; nothing was provisioned."
            )
        body = {
            "image": spec.image or DEFAULT_IMAGE,
            "disk": int(spec.disk_gb),
            "runtype": "ssh_direct",
            "label": spec.name,
            "cancel_unavail": True,
        }
        created = self._request("PUT", f"/asks/{chosen}/", body)
        instance_id = str(created.get("new_contract", "") or "")
        if not instance_id:
            raise ProviderError(f"Vast.ai did not return an instance id: {created}")
        return self.get_instance(instance_id)

    def get_instance(self, instance_id: str) -> Instance:
        result = self._request("GET", f"/instances/{instance_id}/")
        raw = result.get("instances", result) if isinstance(result, dict) else {}
        return Instance(
            id=str(raw.get("id", instance_id)),
            provider=self.name,
            status=str(raw.get("actual_status", "unknown")).lower(),
            host=str(raw.get("public_ipaddr", "") or ""),
            ssh_port=int(raw.get("ssh_port", 22) or 22),
            hourly_usd=finite_price_or_zero(raw.get("dph_total", 0) or 0),
            gpu_name=str(raw.get("gpu_name", "")).replace("_", " "),
            gpu_vram_gb=float(raw.get("gpu_ram", 0) or 0),
            raw=raw if isinstance(raw, dict) else {},
        )

    def start(self, instance_id: str) -> Instance:
        self._request("PUT", f"/instances/{instance_id}/", {"target_state": "running"})
        return self.get_instance(instance_id)

    def stop(self, instance_id: str) -> Instance:
        self._request("PUT", f"/instances/{instance_id}/", {"target_state": "stopped"})
        return self.get_instance(instance_id)

    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError("delete requires confirm=True")
        self._request("DELETE", f"/instances/{instance_id}/")

    # -- persistent storage: local volumes (docs/STORAGE_PROVIDERS.md) ----
    # Read-only listing from the documented shape (GET /api/v0/volumes ->
    # {"volumes": [...]}). Create/attach/detach/delete stay DISABLED:
    # volumes are machine-local, billed by host-set offers, attach only
    # happens at instance creation (volume_info), and delete destroys
    # data -- all gated on live verification (zero-cost policy). No API
    # call is made for disabled operations.
    def _storage_billable_disabled(self, op: str):
        raise ProviderError(
            f"Vast.ai storage operation {op!r} is DISABLED in this build: "
            "volume create/attach/delete can incur charges or destroy "
            "data and is gated on live verification per the zero-cost "
            "policy. No API call was made. Read-only `storage list` is "
            "available. See docs/STORAGE_PROVIDERS.md.")

    def list_storage(self) -> list[StorageVolume]:
        payload = self._request("GET", "/volumes")
        volumes = []
        for raw in payload.get("volumes", []) if isinstance(payload, dict) else []:
            if not isinstance(raw, dict):
                continue
            instances = raw.get("instances") or []
            attached_id = ""
            if instances and isinstance(instances[0], dict):
                attached_id = str(instances[0].get("id", "") or "")
            status = str(raw.get("status", "") or "").lower()
            if not status:
                status = "attached" if instances else "available"
            volumes.append(StorageVolume(
                id=str(raw.get("id", "")), provider=self.name,
                name=str(raw.get("name", "") or ""),
                size_gb=float(raw.get("disk_space", 0) or 0),
                purpose="",  # foreign volumes: purpose unknown
                status=status, attached_instance_id=attached_id,
                persistent=True, monthly_usd=None))
        return volumes

    def create_storage(self, **kw) -> StorageVolume:
        self._storage_billable_disabled("create")

    def attach_storage(self, volume_id: str, instance_id: str) -> StorageVolume:
        self._storage_billable_disabled("attach")

    def detach_storage(self, volume_id: str) -> StorageVolume:
        self._storage_billable_disabled("detach")

    def delete_storage(self, volume_id: str, *, confirm: bool = False) -> None:
        self._storage_billable_disabled("delete")

    def estimate_storage_cost(self, size_gb: float,
                              purpose: str = "model_weights") -> dict:
        return {"monthly_usd": None, "size_gb": size_gb, "purpose": purpose,
                "basis": "unknown -- Vast volume pricing is set per host "
                         "offer (search volumes); no documented flat rate"}
