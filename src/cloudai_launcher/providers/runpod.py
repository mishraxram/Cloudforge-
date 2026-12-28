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
import urllib.error
import urllib.request

from ..credentials import get_secret
from ..errors import NotAuthenticated, ProviderError
from .base import CloudProvider, Instance, InstanceSpec, Offer, ProviderInfo

API_BASE = "https://api.runpod.io/v2"
DEFAULT_IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"


class RunPodProvider(CloudProvider):
    name = "runpod"
    info = ProviderInfo(
        name="runpod",
        display_name="RunPod (GPU pods, pay-per-second)",
        auth_summary="API key from the RunPod console, sent as Bearer token. "
                     "Set RUNPOD_API_KEY in your environment.",
        free_summary="No permanent free GPU tier. Credits/trials may be "
                     "offered -- check your account; do not assume free.",
        gpu_summary="RTX 4090, L4, A100, H100 etc. via live catalog.",
        automation="full (API v2)",
    )

    def __init__(self, api_key: str | None = None, timeout: float = 60.0):
        self._api_key = api_key
        self.timeout = timeout

    # -- transport ------------------------------------------------------------
    def _key(self) -> str:
        key = self._api_key or get_secret("RUNPOD_API_KEY")
        if not key:
            raise NotAuthenticated(
                "RUNPOD_API_KEY is not set. Create a scoped API key in the "
                "RunPod console (Settings -> API Keys, pods:write/read as "
                "needed) and export it; never paste it into chat."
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
        offers = []
        for gpu in catalog.get("gpus", []):
            vram = float(gpu.get("memory", 0) or 0)
            if vram < min_vram_gb:
                continue
            price = float((gpu.get("price") or {}).get("secure", 0) or 0)
            if max_hourly_usd is not None and price > max_hourly_usd:
                continue
            offers.append(Offer(
                spec=InstanceSpec(gpu_name=gpu.get("name") or gpu.get("id", ""),
                                  gpu_vram_gb=vram, cpu=8, ram_gb=32.0,
                                  disk_gb=80.0, hourly_usd=price,
                                  image=DEFAULT_IMAGE),
                provider=self.name, offer_id=gpu.get("id", ""),
                notes=f"RunPod secure-cloud list price ${price:.2f}/hr "
                      "(community cloud may differ; fetched live).",
            ))
        offers.sort(key=lambda o: o.spec.hourly_usd)
        return offers

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  hours_per_day: float = 24.0) -> Instance:
        estimate = self.guard_paid(spec, confirm_paid, budget_cap_usd, hours_per_day=hours_per_day)
        body: dict = {
            "name": spec.name,
            "image": spec.image or DEFAULT_IMAGE,
            "gpu": {"id": spec.gpu_name, "count": 1,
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

    def _to_instance(self, raw: dict) -> Instance:
        pod = raw.get("pod", raw) if isinstance(raw, dict) else {}
        return Instance(
            id=str(pod.get("id", "")),
            provider=self.name,
            status=str(pod.get("status") or pod.get("desiredStatus") or "creating").lower(),
            host=str(pod.get("host", "") or ""),
            ssh_port=int(pod.get("sshPort", 22) or 22),
            hourly_usd=float(pod.get("costPerHr", 0) or 0),
            gpu_name=str(pod.get("gpuTypeId", "") or pod.get("gpuDisplayName", "") or ""),
            region=str(pod.get("dataCenterId", "") or ""),
            raw=pod if isinstance(pod, dict) else {},
        )

    def get_instance(self, instance_id: str) -> Instance:
        return self._to_instance(self._request("GET", f"/pods/{instance_id}"))

    def start(self, instance_id: str) -> Instance:
        result = self._request("POST", f"/pods/{instance_id}/start", {})
        return self._to_instance(result) if result else self.get_instance(instance_id)

    def stop(self, instance_id: str) -> Instance:
        result = self._request("POST", f"/pods/{instance_id}/stop", {})
        return self._to_instance(result) if result else self.get_instance(instance_id)

    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError("delete requires confirm=True")
        self._request("DELETE", f"/pods/{instance_id}")
