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
import urllib.error
import urllib.request

from ..credentials import get_secret
from ..errors import NotAuthenticated, ProviderError
from .base import CloudProvider, Instance, InstanceSpec, Offer, ProviderInfo

API_BASE = "https://console.vast.ai/api/v0"
DEFAULT_IMAGE = "vastai/base-image:@vastai-automatic-tag"


class VastProvider(CloudProvider):
    name = "vast"
    info = ProviderInfo(
        name="vast",
        display_name="Vast.ai (GPU marketplace, host-set prices)",
        auth_summary="API key from console.vast.ai Keys page; SSH public key "
                     "uploaded in the console. Set VAST_API_KEY.",
        free_summary="Prepaid credits; no free GPU tier. Marketplace prices "
                     "vary by host/reliability -- always query live.",
        gpu_summary="RTX 3090/4090, A100, H100 etc. from individual hosts.",
        automation="full (REST API)",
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

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        url = f"{API_BASE}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self._key()}")
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")[:500]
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
        offers = []
        for raw in result.get("offers", []):
            price = float(raw.get("dph_total", 0) or 0)
            if max_hourly_usd is not None and price > max_hourly_usd:
                continue
            offers.append(Offer(
                spec=InstanceSpec(
                    gpu_name=str(raw.get("gpu_name", "")).replace("_", " "),
                    gpu_vram_gb=float(raw.get("gpu_ram", 0) or 0),
                    cpu=int(raw.get("cpu_cores", 8) or 8),
                    ram_gb=float(raw.get("cpu_ram", 32) or 32),
                    disk_gb=80.0, hourly_usd=price, image=DEFAULT_IMAGE),
                provider=self.name, offer_id=str(raw.get("id", "")),
                notes=f"Vast host offer #{raw.get('id')} reliability="
                      f"{raw.get('reliability')} (fetched live; storage and "
                      "bandwidth billed separately).",
            ))
        return offers

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  offer_id: str | None = None,
                  hours_per_day: float = 24.0) -> Instance:
        self.guard_paid(spec, confirm_paid, budget_cap_usd, hours_per_day=hours_per_day)
        chosen = offer_id
        if not chosen:
            offers = self.list_offers(min_vram_gb=spec.gpu_vram_gb)
            matching = [o for o in offers
                        if o.spec.gpu_name.lower() in spec.gpu_name.lower()
                        or spec.gpu_name.lower() in o.spec.gpu_name.lower()]
            pool = matching or offers
            if not pool:
                raise ProviderError(
                    "No Vast.ai offers match. Lower the VRAM requirement or "
                    "wait for capacity; prices/hosts change constantly."
                )
            chosen = pool[0].offer_id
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
            hourly_usd=float(raw.get("dph_total", 0) or 0),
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
