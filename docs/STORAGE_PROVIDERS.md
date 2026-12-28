# Provider storage research (RunPod + Vast.ai)

Researched 2026-12-28 against the official documentation (sources cited
inline). This document records what the adapters implement, what stays
disabled, and why. **Zero-cost policy applies throughout: no real
credentials were used, no volume was created, and every potentially
billable operation is disabled in code** — the disabled methods raise
before any HTTP request is made (asserted in
`tests/test_provider_storage_contracts.py`).

## RunPod — network volumes (API v2)

Sources:
- List/create/delete/billing API reference:
  https://docs.runpod.io/api-reference-v2/network-volumes/list-network-volumes
  (and siblings for create/delete)
- Pricing semantics: https://www.runpod.io/blog/network-volume-pricing
- Network volumes guide: https://docs.runpod.io/storage/network-volumes

| Aspect | Documented behaviour |
|---|---|
| Resource | Network volume: persistent NVMe storage in one data center, exists independently of any Pod |
| List | `GET /v2/network-volumes` → `{"networkVolumes":[{id,name,size,dataCenter,type}], "pagination":{nextCursor,hasNextPage}}`; scope `volumes:read`; cursor pagination |
| Create | `POST /v2/network-volumes` `{name, size, dataCenter, type?}` (`STANDARD` \| `HIGH_PERFORMANCE`) |
| Delete | `DELETE /v2/network-volumes/{id}` → 204, permanent |
| Attach | At Pod creation, or later via `mounts` on Pod update; replaces the Pod volume disk at `/workspace`; Secure Cloud Pods only; up to 4 network volumes + 1 global per Pod |
| Size | 10–4,096 GB self-service; can increase, **cannot decrease** |
| Billing | STANDARD **$0.09/GB/month billed hourly from creation until deletion**, charged on reserved size whether attached or not, continues while a Pod is stopped; HIGH_PERFORMANCE is a per-DC premium. `GET /v2/billing/network-volumes?networkVolumeId=` reports charged volumes |
| Lifecycle risk | Unpaid balance → Pods stopped, charges keep accruing, volume may eventually be terminated (data loss) |

Separate from network volumes, Pods also have a container disk (`disk`
in pod creation) and machine-bound persistent volumes via `mounts` —
those die with the machine/pod family and are not what our
`StorageVolume` abstraction models.

**CloudForge adapter today**
- `list_storage()` — implemented, read-only, parses the documented
  shape (offline fixture: `tests/fixtures/runpod_network_volumes.json`).
  Foreign volumes carry `purpose=""` (unknown) and `status="unknown"`
  (the list shape has no attachment field); STANDARD monthly cost is
  computed from the documented rate, HIGH_PERFORMANCE stays `None`.
- `estimate_storage_cost()` — documented STANDARD rate with explicit
  basis string (unverified against a live account).
- `create_storage` / `attach_storage` / `detach_storage` /
  `delete_storage` — **disabled** (`ProviderError`, zero HTTP calls).
- Capability `persistent_storage` stays `False` (creation/attach not
  enabled), so `init --persistent-storage-gb` records an honest
  "unsupported, plan only" step for RunPod.

## Vast.ai — local volumes

Sources:
- Volumes guide: https://docs.vast.ai/guides/instances/storage/volumes
- List volumes API: https://docs.vast.ai/api-reference/volumes/list-volumes
- Delete volume API: https://docs.vast.ai/api-reference/volumes/delete-volume
- Instance creation (`volume_info`):
  https://docs.vast.ai/api-reference/creating-instances-with-api

| Aspect | Documented behaviour |
|---|---|
| Resource | *Local* volume: physically tied to one machine; cannot move or attach elsewhere; size fixed at creation; Docker instances only (not VM instances) |
| Find offers | `vastai search volumes` (host-priced offers, max capacity per machine) |
| Create | `vastai create volume <offer_id> -s <GB> -n <name>` (name ≤64 chars, alphanumerics/underscore). API equivalent follows the same offer model |
| List | `GET /api/v0/volumes` → `{"volumes":[{id, status, machine_id, disk_space, storage_total_cost, instances[], ...}]}` (`vastai show volumes`) |
| Attach | Only at instance creation via `volume_info` in `PUT /api/v0/asks/{offer_id}/`: link existing `{create_new:false, volume_id, mount_path}` or create new `{create_new:true, volume_id:<offer id>, size, mount_path}` |
| Delete | `DELETE /api/v0/volumes` `{id}` → success/error object; **only works when no instance uses the volume** (instance must be destroyed first); permanent data loss |
| Billing | Host-set price per GB from volume offers (no flat documented rate); storage charges apply while the volume exists |

**CloudForge adapter today**
- `list_storage()` — implemented, read-only, parses the documented
  shape defensively (offline fixture:
  `tests/fixtures/vast_volumes.json`). `storage_total_cost` semantics
  are not documented as a monthly rate, so `monthly_usd` stays `None`.
- `estimate_storage_cost()` — unknown (offer-priced), honest `None`.
- `create_storage` / `attach_storage` / `detach_storage` /
  `delete_storage` — **disabled** (zero HTTP calls). Note Vast attach
  is creation-time only, so a future implementation belongs in the
  provisioning spec (`volume_info`), not a standalone attach call.
- Capability `persistent_storage` stays `False`.

## Mock provider

The mock implements the full storage surface against persisted local
state (create/list/attach/detach/confirm-gated delete, volumes survive
compute deletion) and is the only provider with
`persistent_storage=True`. It exists so the whole lifecycle —
including `init --persistent-storage-gb` — can be exercised offline.

## Enabling billable operations later (gate checklist)

1. Live verification with a user-supplied account on a **free/test**
   scope only (smallest volume, immediate delete, balance watched).
2. `budget_cap_usd` accounting extended to storage buckets (hourly
   accrual from creation for RunPod; offer price for Vast), including
   stopped/unattached accrual warnings.
3. Explicit per-operation confirmation in CLI/wizard (create/attach
   show size, DC/machine locality, monthly cost, deletion semantics).
4. Capability flip to `True` only after (1)–(3) pass with real API
   responses recorded as fixtures.

## SSH transport validation (companion milestone work)

`SSHExecutor` and the tunnel were validated against a real local
OpenSSH daemon (`tests/ssh_harness.py`, `tests/test_ssh_transport.py`,
`tests/test_ssh_tunnel_real.py`): execution, exit codes, UTF-8,
timeouts, quoting, host-key seeding/verification/mismatch rejection,
unknown-host fail-closed + accept-new onboarding (transport-level
trust-on-first-use only -- NOT fingerprint verification; see the explicit
trust workflow in docs/FREE_TIER.md), connection-failure
recovery, real `-L` forwarding to a loopback mock inference server,
auth enforcement, fake-agent-through-tunnel, and termination cleanup.
Inference behind the tunnel remains the mock server — real model
inference was not exercised.
