"""RunPod adapter (REST API v2).

Verified against official docs on 2026-12-28 (see RESEARCH.md):
- Auth: `Authorization: Bearer <RUNPOD_API_KEY>`; keys are scope-limited.
- GPU catalog + prices: GET https://api.runpod.io/v2/catalog/gpus
- Create pod: POST https://api.runpod.io/v2/pods with
  {"name", "gpu": {"id": ..., "count": 1}, "dataCenterIds": [...], "disk": GB}
  Exactly one of gpu/cpu must be set; CUDA constraints live under `gpu`.
- REST v1 is deprecated; v2 is the supported surface.

Lifecycle endpoints (start/stop/delete/pod GET) follow the v2 pods resource
shape. Errors from the API are surfaced verbatim -- this adapter never
claims success it did not receive. Pricing is ALWAYS fetched live; the
figures in RESEARCH.md are dated examples, not constants.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from ..credentials import get_secret
from ..errors import NotAuthenticated, ProviderError
from .base import (PROVENANCE_ESTIMATED, PROVENANCE_PROVIDER,
                   PROVENANCE_UNKNOWN, CloudProvider, Instance, InstanceSpec,
                   Offer, ProviderInfo, StorageVolume,
                   call_with_bounded_retries, finite_price_or_zero)

API_BASE = "https://api.runpod.io/v2"
DEFAULT_IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"


class RunPodProvider(CloudProvider):
    name = "runpod"
    info = ProviderInfo(
        name="runpod",
        display_name="RunPod (GPU pods, pay-per-second)",
        auth_summary="API key from the RunPod console, sent as Bearer token. "
                     "Set RUNPOD_API_KEY in your environment.",
        free_category="PAID",
        free_summary="No permanent free GPU tier. Credits/trials may be "
                     "offered -- check your account; do not assume free.",
        gpu_summary="RTX 4090, L4, A100, H100 etc. via live catalog.",
        automation="full (API v2)",
        capabilities={"offers": True, "provisioning": True, "ssh_details": True,
                      "lifecycle": True, "persistent_storage": False,
                      "billing_usage": False, "snapshots": False,
                      "idempotent_create": False},
    )

    def __init__(self, api_key: str | None = None, timeout: float = 60.0):
        self._api_key = api_key
        self.timeout = timeout

    # -- transport ------------------------------------------------------------
    @staticmethod
    def _quoted(segment: str) -> str:
        """URL-encode one path segment.

        Review fix: RunPod GPU-type ids contain spaces and punctuation
        (e.g. "NVIDIA GeForce RTX 4090"); inserting them raw into a URL
        path produces an invalid/misrouted request. Every identifier
        interpolated into a path goes through here.
        """
        return urllib.parse.quote(str(segment), safe="")

    def _key(self) -> str:
        key = self._api_key or get_secret("RUNPOD_API_KEY")
        if not key:
            raise NotAuthenticated(
                "RUNPOD_API_KEY is not set. Create a scoped API key in the "
                "RunPod console (Settings -> API Keys, pods:write/read as "
                "needed) and export it; never paste it into chat."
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
            # Bounded retries for idempotent GETs only; creates run once.
            if method == "GET":
                return call_with_bounded_retries(_once, sleep=self._retry_sleep)
            return _once()
        except urllib.error.HTTPError as exc:
            # Redact before surfacing: provider error bodies can echo
            # request data; our key must never appear in logs/messages.
            detail = redact(exc.read().decode("utf-8", "ignore")[:300], [key])
            raise ProviderError(
                f"RunPod API {method} {path} failed with HTTP {exc.code}: {detail}"
            ) from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"RunPod API unreachable: {exc.reason}") from exc

    # -- interface ------------------------------------------------------------
    def auth_instructions(self) -> str:
        return (
            "1. Create a RunPod account and enable 2FA.\n"
            "2. Console -> Settings -> API Keys -> create a key scoped to "
            "pods read/write (and catalog read).\n"
            "3. export RUNPOD_API_KEY='<your key>' in the shell that runs "
            "cloudai. The key is sent only to api.runpod.io as a Bearer "
            "token and is never written to agent config files.\n"
            "Alternative official CLI: curl -fsSL https://cli.runpod.net | "
            "sudo bash && runpodctl config --apiKey <key>."
        )

    def is_authenticated(self) -> tuple[bool, str]:
        try:
            self._key()
        except NotAuthenticated as exc:
            return False, str(exc)
        try:
            self._request("GET", "/catalog/gpus")
            return True, "RUNPOD_API_KEY accepted by api.runpod.io/v2"
        except ProviderError as exc:
            return False, str(exc)

    def list_offers(self, min_vram_gb: float = 0.0,
                    max_hourly_usd: float | None = None) -> list[Offer]:
        catalog = self._request("GET", "/catalog/gpus")
        if not isinstance(catalog, dict):
            raise ProviderError(
                f"Malformed RunPod catalog response (expected object, got "
                f"{type(catalog).__name__}). Nothing was inferred."
            )
        now = time.time()
        offers = []
        for gpu in catalog.get("gpus", []):
            if not isinstance(gpu, dict):
                continue
            vram = float(gpu.get("memory", 0) or 0)
            if vram < min_vram_gb:
                continue
            price = finite_price_or_zero((gpu.get("price") or {}).get("secure", 0) or 0)
            if max_hourly_usd is not None and price > max_hourly_usd:
                continue
            # Provenance: the catalog reports GPU type facts (name, memory,
            # price) but NOT host CPU/RAM or a disk size -- those below are
            # planning assumptions and are labelled estimated, never shown
            # as provider-reported host facts.
            provenance = {
                "gpu_name": PROVENANCE_PROVIDER if (gpu.get("name") or gpu.get("id")) else PROVENANCE_UNKNOWN,
                "gpu_vram_gb": PROVENANCE_PROVIDER if gpu.get("memory") else PROVENANCE_UNKNOWN,
                "cpu": PROVENANCE_ESTIMATED,
                "ram_gb": PROVENANCE_ESTIMATED,
                "disk_gb": PROVENANCE_ESTIMATED,
                "hourly_usd": PROVENANCE_PROVIDER if (gpu.get("price") or {}).get("secure") else PROVENANCE_UNKNOWN,
            }
            offers.append(Offer(
                # gpu_name is the human DISPLAY name ("RTX 4090"); the
                # catalog `id` ("NVIDIA GeForce RTX 4090") is the API
                # identifier pod creation requires. They are different
                # fields -- offer_id/spec.offer_id carries the API id,
                # gpu_name stays human-readable. (Verified against
                # docs.runpod.io catalog schema, 2026-12-28.)
                spec=InstanceSpec(gpu_name=gpu.get("name") or gpu.get("id", ""),
                                  gpu_vram_gb=vram, cpu=8, ram_gb=32.0,
                                  disk_gb=80.0, hourly_usd=price,
                                  image=DEFAULT_IMAGE, quoted_at=now,
                                  provenance=provenance,
                                  offer_id=gpu.get("id", "")),
                provider=self.name, offer_id=gpu.get("id", ""), quoted_at=now,
                notes=f"RunPod secure-cloud list price ${price:.2f}/hr "
                      "(community cloud may differ; fetched live).",
            ))
        offers.sort(key=lambda o: o.spec.hourly_usd)
        return offers

    # Price drift beyond this fraction between review and create stops the
    # create and demands a fresh review.
    PRICE_DRIFT_TOLERANCE = 0.05

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  hours_per_day: float = 24.0,
                  allow_uncapped: bool = False) -> Instance:
        """Create a pod of exactly the reviewed GPU type.

        The GPU type is identified by its catalog id (spec.offer_id, e.g.
        "NVIDIA GeForce RTX 4090") -- NOT by the display name. The type is
        re-fetched from the catalog immediately before create; a vanished
        type or a price increase beyond tolerance stops the create.
        """
        estimate = self.guard_paid(spec, confirm_paid, budget_cap_usd,
                                   hours_per_day=hours_per_day,
                                   allow_uncapped=allow_uncapped)
        self.check_quote_fresh(spec)
        gpu_id = spec.offer_id or spec.gpu_name
        if not gpu_id:
            raise ProviderError(
                "No RunPod GPU type selected. Run offer selection first; "
                "the reviewed catalog id is carried into provision."
            )
        self._revalidate_gpu(gpu_id, spec)
        body: dict = {
            "name": spec.name,
            "image": spec.image or DEFAULT_IMAGE,
            "gpu": {"id": gpu_id, "count": 1,
                    "minRamPerGpu": int(spec.ram_gb),
                    "minVcpuCountPerGpu": int(spec.cpu)},
            "disk": int(spec.disk_gb),
        }
        if spec.region:
            body["dataCenterIds"] = [spec.region]
        created = self._request("POST", "/pods", body)
        instance = self._to_instance(created)
        instance.hourly_usd = spec.hourly_usd
        return instance

    def _revalidate_gpu(self, gpu_id: str, spec: InstanceSpec) -> float:
        """Re-fetch the exact GPU type and its current price pre-create.

        Review fix: validation applies identically to the direct
        single-get and the catalog fallback (previously the fallback
        skipped the price check entirely), the returned identity must
        match the requested catalog id exactly, a missing/non-finite
        price is rejected, and drift beyond tolerance stops the create.
        Nothing is ever silently substituted.
        """
        fresh_price: float | None = None
        identity_ok = False
        try:
            fresh = self._request("GET", f"/catalog/gpus/{self._quoted(gpu_id)}")
        except ProviderError:
            fresh = {}
        fresh_gpu = fresh.get("gpu", fresh) if isinstance(fresh, dict) else {}
        if isinstance(fresh_gpu, dict) and str(fresh_gpu.get("id", "")) == gpu_id:
            identity_ok = True
            fresh_price = finite_price_or_zero(
                (fresh_gpu.get("price") or {}).get("secure", 0) or 0)
        if not identity_ok or not fresh_price:
            # Single-get unavailable, identity mismatch, or price missing:
            # fall back to the list catalog -- but only an EXACT id match
            # counts, and its price gets the same validation below.
            match = [o for o in self.list_offers() if o.offer_id == gpu_id]
            if not match:
                raise ProviderError(
                    f"RunPod GPU type {gpu_id!r} is no longer in the "
                    "catalog (or its identity changed). Please review GPU "
                    "types again; nothing was provisioned."
                )
            identity_ok = True
            fresh_price = match[0].spec.hourly_usd
        if not fresh_price or fresh_price <= 0:
            raise ProviderError(
                f"RunPod reported no usable price for {gpu_id!r} (missing/"
                "non-finite). An unknown price is never treated as free; "
                "re-run offer selection; nothing was provisioned."
            )
        reviewed = spec.hourly_usd
        if fresh_price > reviewed * (1 + self.PRICE_DRIFT_TOLERANCE):
            raise ProviderError(
                f"RunPod price for {gpu_id!r} changed since review: "
                f"${reviewed:.2f}/h reviewed, now "
                f"${fresh_price:.2f}/h. Please re-review and confirm; "
                "nothing was provisioned."
            )
        return fresh_price

    def _to_instance(self, raw: dict) -> Instance:
        pod = raw.get("pod", raw) if isinstance(raw, dict) else {}
        gpu_obj = pod.get("gpu") if isinstance(pod.get("gpu"), dict) else {}
        return Instance(
            id=str(pod.get("id", "")),
            provider=self.name,
            status=str(pod.get("status") or pod.get("desiredStatus") or "creating").lower(),
            host=str(pod.get("host", "") or ""),
            ssh_port=int(pod.get("sshPort", 22) or 22),
            # v2 reports the billed rate as `cost` (v1's costPerHr is gone);
            # accept both shapes defensively.
            hourly_usd=finite_price_or_zero(pod.get("costPerHr") or pod.get("cost") or 0),
            gpu_name=str(pod.get("gpuTypeId") or pod.get("gpuDisplayName")
                         or gpu_obj.get("id") or ""),
            region=str(pod.get("dataCenterId", "") or ""),
            raw=pod if isinstance(pod, dict) else {},
        )

    def get_instance(self, instance_id: str) -> Instance:
        return self._to_instance(
            self._request("GET", f"/pods/{self._quoted(instance_id)}"))

    def _action(self, instance_id: str, action: str) -> Instance:
        """Unified v2 lifecycle endpoint: POST /pods/{id}/action."""
        result = self._request(
            "POST", f"/pods/{self._quoted(instance_id)}/action",
            {"action": action})
        return self._to_instance(result) if result else self.get_instance(instance_id)

    def start(self, instance_id: str) -> Instance:
        return self._action(instance_id, "start")

    def stop(self, instance_id: str) -> Instance:
        return self._action(instance_id, "stop")

    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError("delete requires confirm=True")
        self._request("DELETE", f"/pods/{self._quoted(instance_id)}")

    # -- persistent storage: network volumes (docs/STORAGE_PROVIDERS.md) --
    # Read-only listing is implemented from the documented v2 shape
    # (GET /v2/network-volumes -> {"networkVolumes": [...]}, scope
    # volumes:read). Create/attach/detach/delete stay DISABLED: they can
    # incur charges or destroy data and are gated on live verification
    # under the zero-cost policy -- no API call is made for them.
    NETWORK_VOLUME_MONTHLY_USD_PER_GB = 0.09  # documented STANDARD tier rate

    def _storage_billable_disabled(self, op: str):
        raise ProviderError(
            f"RunPod storage operation {op!r} is DISABLED in this build: "
            "creating/attaching/deleting volumes can incur charges "
            "(network volumes bill hourly from creation until deleted) "
            "and is gated on live verification per the zero-cost policy. "
            "No API call was made. Read-only `storage list` is available. "
            "See docs/STORAGE_PROVIDERS.md.")

    def list_storage(self) -> list[StorageVolume]:
        payload = self._request("GET", "/network-volumes")
        volumes = []
        for raw in payload.get("networkVolumes", []) if isinstance(payload, dict) else []:
            if not isinstance(raw, dict):
                continue
            size = float(raw.get("size", 0) or 0)
            tier = str(raw.get("type", "") or "")
            monthly = (size * self.NETWORK_VOLUME_MONTHLY_USD_PER_GB
                       if tier.upper() == "STANDARD" and size > 0 else None)
            volumes.append(StorageVolume(
                id=str(raw.get("id", "")), provider=self.name,
                name=str(raw.get("name", "") or ""),
                size_gb=size, purpose="",  # foreign volumes: purpose unknown
                status="unknown",  # list shape carries no attachment state
                persistent=True, monthly_usd=monthly))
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
        monthly = float(size_gb) * self.NETWORK_VOLUME_MONTHLY_USD_PER_GB
        return {"monthly_usd": monthly, "hourly_usd": monthly / 730.0,
                "size_gb": size_gb, "purpose": purpose,
                "basis": "documented STANDARD network-volume list price "
                         "$0.09/GB/month billed hourly from creation until "
                         "deleted (docs.runpod.io, fetched 2026-12-28); "
                         "HIGH_PERFORMANCE tier varies by data center; "
                         "unverified against a live account"}
