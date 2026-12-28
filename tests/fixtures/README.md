# Provider contract fixtures (sanitized)

Offline JSON payloads shaped like the real RunPod / Vast.ai APIs. **No real
credentials, ids, or prices**: hostnames, offer/pod ids and prices are
invented; field names/types follow the official schemas below. Tests stub
the adapter transport (`_request`) — nothing here is fetched live, and
default CI never contacts a provider.

| Fixture | Shape source (retrieved 2026-12-28) |
|---|---|
| `runpod_catalog_gpus.json` | GET /v2/catalog/gpus — https://docs.runpod.io/api-reference-v2/catalog/list-gpu-types |
| `runpod_gpu_single.json` | GET /v2/catalog/gpus/{id} — https://docs.runpod.io/api-reference-v2/catalog/get-a-gpu-type |
| `runpod_pod_created.json` | POST /v2/pods response (v2 `cost`, nested `gpu`) — https://docs.runpod.io/api-reference-v2/pods/create-a-pod |
| `vast_offers.json` | POST /api/v0/bundles/ search — https://docs.vast.ai/api-reference (see RESEARCH.md) |
| `vast_ask_created.json` | PUT /api/v0/asks/{id}/ → `{"success", "new_contract"}` (RESEARCH.md) |
| `vast_instance.json` | GET /api/v0/instances/{id}/ (`actual_status`, `public_ipaddr`, …) (RESEARCH.md) |

Provider behaviour notes pinned by these fixtures:

- RunPod catalog `id` is the pod-create identifier ("NVIDIA GeForce RTX
  4090"); `name` ("RTX 4090") is display-only. Catalog entries carry no
  host CPU/RAM/disk — adapters must label those estimated (Phase 2
  provenance), never provider-reported.
- RunPod v2 lifecycle is `POST /v2/pods/{id}/action`; billed rate field is
  `cost` (v1 `costPerHr` is gone).
- Vast offers may omit `cpu_cores`/`cpu_ram`/`disk_space`; fallbacks are
  estimated, not reported.
