"""Mock cloud provider: the offline test double for the whole workflow.

State persists to <config_dir>/mock-state.json so `cloudai status/stop/
delete` work across CLI invocations. Prices are ILLUSTRATIVE (roughly the
RunPod catalog figures seen in RESEARCH.md) and are labelled mock everywhere
they appear -- they are not quotes.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from ..errors import ProviderError
from .base import (PROVENANCE_ESTIMATED, STORAGE_PURPOSES, CloudProvider,
                   Instance, InstanceSpec, Offer, ProviderInfo,
                   StorageVolume)

MOCK_OFFERS = [
    # (gpu, vram, cpu, ram, illustrative $/hr)
    ("NVIDIA GeForce RTX 4090", 24.0, 8, 32.0, 0.44),
    ("NVIDIA L4", 24.0, 8, 32.0, 0.69),
    ("NVIDIA A100 80GB", 80.0, 16, 64.0, 1.49),
    ("none (CPU only)", 0.0, 4, 16.0, 0.05),
]


class MockProvider(CloudProvider):
    name = "mock"
    free_or_simulated = True  # local simulation; prices illustrative only
    info = ProviderInfo(
        name="mock",
        display_name="Mock (local simulation, no cloud account)",
        auth_summary="None needed -- simulates provisioning locally.",
        free_summary="Free: nothing is created or billed.",
        free_category="FREE",
        gpu_summary="Simulated RTX 4090 / L4 / A100 / CPU offers.",
        automation="full (simulated)",
        capabilities={"offers": True, "provisioning": True, "ssh_details": True,
                      "lifecycle": True, "persistent_storage": True,
                      "billing_usage": False, "snapshots": False,
                      "idempotent_create": False},
    )

    def __init__(self, config_dir: Path):
        self.config_dir = Path(config_dir)
        self.state_path = self.config_dir / "mock-state.json"

    # -- persistence ---------------------------------------------------------
    def _load(self) -> dict:
        if self.state_path.is_file():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _save(self, state: dict) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    # -- interface -----------------------------------------------------------
    def auth_instructions(self) -> str:
        return "Mock provider needs no authentication."

    def is_authenticated(self) -> tuple[bool, str]:
        return True, "mock provider (no credentials)"

    def list_offers(self, min_vram_gb: float = 0.0,
                    max_hourly_usd: float | None = None) -> list[Offer]:
        offers = []
        for gpu, vram, cpu, ram, price in MOCK_OFFERS:
            if vram < min_vram_gb:
                continue
            if max_hourly_usd is not None and price > max_hourly_usd:
                continue
            now = time.time()
            provenance = {k: PROVENANCE_ESTIMATED for k in
                          ("gpu_name", "gpu_vram_gb", "cpu", "ram_gb",
                           "disk_gb", "hourly_usd")}
            offers.append(Offer(
                spec=InstanceSpec(gpu_name=gpu, gpu_vram_gb=vram, cpu=cpu,
                                  ram_gb=ram, disk_gb=100.0,
                                  region="mock-datacenter", hourly_usd=price,
                                  image="mock/ubuntu-24.04 (simulated)",
                                  quoted_at=now, provenance=provenance),
                provider=self.name,
                offer_id=f"mock-offer-{gpu}", quoted_at=now,
                notes="MOCK offer -- illustrative price, creates nothing.",
            ))
        return offers

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  hours_per_day: float = 24.0,
                  allow_uncapped: bool = False) -> Instance:
        # Mock "charges" are simulated, but we still exercise the same guard
        # path as real adapters so tests prove the safety logic works --
        # including the finite-cap requirement (tests pass a real cap or
        # the explicit allow_uncapped opt-in).
        price = spec.hourly_usd
        if price == 0:
            match = [o for o in self.list_offers() if o.spec.gpu_name == spec.gpu_name]
            price = match[0].spec.hourly_usd if match else 0.44
            spec = InstanceSpec(**{**spec.__dict__, "hourly_usd": price})
        self.guard_paid(spec, confirm_paid, budget_cap_usd,
                        hours_per_day=hours_per_day, allow_uncapped=allow_uncapped)
        self.check_quote_fresh(spec)
        instance_id = f"mock-{uuid.uuid4().hex[:8]}"
        record = {
            "id": instance_id,
            "provider": self.name,
            "status": "running",
            "host": "127.0.0.1",
            "ssh_port": 22,
            "ssh_user": "mock",
            "hourly_usd": price,
            "gpu_name": spec.gpu_name,
            "gpu_vram_gb": spec.gpu_vram_gb,
            "region": spec.region or "mock-datacenter",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "raw": {"simulated": True},
        }
        # Persistent storage (simulated): a volume that survives compute
        # deletion. Explicitly requested via spec; never implicit.
        storage_id = ""
        if spec.persistent_storage_gb and spec.persistent_storage_gb > 0:
            volume = self.create_storage(
                name=f"{spec.name}-storage", size_gb=spec.persistent_storage_gb,
                purpose=spec.storage_purpose, attach_to_instance_id=instance_id)
            storage_id = volume.id
            record["storage_id"] = storage_id
        state = self._load()
        state["instances"] = state.get("instances", {})
        state["instances"][instance_id] = record
        self._save(state)
        return Instance(**{k: record[k] for k in
                           ("id", "provider", "status", "host", "ssh_port",
                            "ssh_user", "hourly_usd", "gpu_name",
                            "gpu_vram_gb", "region", "raw")},
                        storage_id=storage_id)

    def _get_record(self, instance_id: str) -> dict:
        record = self._load().get("instances", {}).get(instance_id)
        if not record:
            raise ProviderError(f"mock instance {instance_id!r} not found in local state")
        return record

    def get_instance(self, instance_id: str) -> Instance:
        r = self._get_record(instance_id)
        return Instance(id=r["id"], provider=r["provider"], status=r["status"],
                        host=r["host"], ssh_port=r["ssh_port"], ssh_user=r["ssh_user"],
                        hourly_usd=r["hourly_usd"], gpu_name=r["gpu_name"],
                        gpu_vram_gb=r["gpu_vram_gb"], region=r["region"],
                        storage_id=r.get("storage_id", ""), raw=r.get("raw", {}))

    def start(self, instance_id: str) -> Instance:
        state = self._load()
        state["instances"][instance_id]["status"] = "running"
        self._save(state)
        return self.get_instance(instance_id)

    def stop(self, instance_id: str) -> Instance:
        state = self._load()
        state["instances"][instance_id]["status"] = "stopped"
        self._save(state)
        return self.get_instance(instance_id)

    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError(
                "delete requires confirm=True (this destroys the instance "
                "and its disks). The CLI asks for explicit confirmation."
            )
        state = self._load()
        if instance_id not in state.get("instances", {}):
            # Cleanup of a resource that does not exist is a failure the
            # caller must see -- silently "succeeding" hides drift between
            # local records and reality.
            raise ProviderError(
                f"mock instance {instance_id!r} not found; nothing deleted"
            )
        # Persistent volumes SURVIVE compute deletion (brief Phase 2):
        # detach, never delete. Separate explicit storage delete required.
        storage = state.get("storage", {})
        for vol in storage.values():
            if vol.get("attached_instance_id") == instance_id:
                vol["attached_instance_id"] = ""
                vol["status"] = "available"
        del state["instances"][instance_id]
        self._save(state)

    # -- persistent storage (simulated, persisted in mock-state.json) -----
    def _volumes(self, state: dict) -> dict:
        return state.setdefault("storage", {})

    def _to_volume(self, r: dict) -> StorageVolume:
        return StorageVolume(
            id=r["id"], provider=self.name, name=r.get("name", ""),
            size_gb=float(r.get("size_gb", 0)), purpose=r.get("purpose", "model_weights"),
            status=r.get("status", "available"),
            attached_instance_id=r.get("attached_instance_id", ""),
            persistent=True, monthly_usd=None,
            created_at=r.get("created_at", ""))

    def list_storage(self) -> list[StorageVolume]:
        return [self._to_volume(r) for r in
                self._load().get("storage", {}).values()]

    def create_storage(self, *, name: str = "", size_gb: float = 10.0,
                       purpose: str = "model_weights",
                       attach_to_instance_id: str = "") -> StorageVolume:
        if purpose not in STORAGE_PURPOSES:
            raise ProviderError(
                f"unknown storage purpose {purpose!r}; choose one of {STORAGE_PURPOSES}")
        if not (size_gb and size_gb > 0):
            raise ProviderError("storage size_gb must be positive")
        volume_id = f"mock-vol-{uuid.uuid4().hex[:8]}"
        record = {
            "id": volume_id, "name": name or volume_id,
            "size_gb": float(size_gb), "purpose": purpose,
            "status": "attached" if attach_to_instance_id else "available",
            "attached_instance_id": attach_to_instance_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        state = self._load()
        self._volumes(state)[volume_id] = record
        self._save(state)
        return self._to_volume(record)

    def attach_storage(self, volume_id: str, instance_id: str) -> StorageVolume:
        state = self._load()
        vol = self._volumes(state).get(volume_id)
        if not vol:
            raise ProviderError(f"mock volume {volume_id!r} not found")
        vol["attached_instance_id"] = instance_id
        vol["status"] = "attached"
        self._save(state)
        return self._to_volume(vol)

    def detach_storage(self, volume_id: str) -> StorageVolume:
        state = self._load()
        vol = self._volumes(state).get(volume_id)
        if not vol:
            raise ProviderError(f"mock volume {volume_id!r} not found")
        vol["attached_instance_id"] = ""
        vol["status"] = "available"
        self._save(state)
        return self._to_volume(vol)

    def delete_storage(self, volume_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError(
                "storage delete requires confirm=True -- this destroys the "
                "volume AND its data (model weights/workspace). This is "
                "separate from deleting the compute instance.")
        state = self._load()
        if volume_id not in self._volumes(state):
            raise ProviderError(f"mock volume {volume_id!r} not found; nothing deleted")
        del state["storage"][volume_id]
        self._save(state)

    def estimate_storage_cost(self, size_gb: float,
                              purpose: str = "model_weights") -> dict:
        return {"monthly_usd": None, "size_gb": size_gb, "purpose": purpose,
                "basis": "mock: simulated storage is free; real providers "
                         "bill per GB-month (unknown until quoted)"}
