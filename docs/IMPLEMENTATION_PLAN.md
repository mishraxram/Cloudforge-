# Implementation Plan — Truthful, Existing-Agents-First CloudForge

> Phase 0 audit + phased implementation plan, written 2026-12-28 against the
> checkout at `0de18ac` (v0.3.0). Every bug claim below was re-verified
> against the actual source; claims that did not reproduce are marked
> **already-OK**. Product rule for all phases: CloudForge owns provisioning,
> deployment, secure connectivity, cost and lifecycle — it configures and
> launches **existing** coding agents. It does **not** build a native agent,
> a `cloudforge code` command, a custom agent loop, or a tool executor.

## 0.1 Repository baseline (verified)

- Branch `arena/2af269ae-cloudforge` from `main@0de18ac`; working tree clean.
- Package `cloudai_launcher` (`cloudai` entry point), version 0.3.0.
- Offline suite at audit time: **49 passed**
  (`PYTHONPATH=src python3 -m pytest tests -q`).
- Providers: mock, runpod (REST v2), vast, gcp/oci/aws (guided).
  Engines: ollama, vllm, llama.cpp, sglang, lmstudio, mock.
  Agents: opencode, aider, continue, codex, claude_code, cline (+roo guided).

## 0.2 Findings audit — what was claimed vs what the code actually does

### P0 — Deployment state is not truthful — **VERIFIED**

`setup_flow.run_setup()` had no explicit state machine:

- The endpoint step recorded `ok` from a constructed `http://127.0.0.1:<port>/v1`
  URL in **every** branch (mock, SSH host, tunnel, even no-SSH-at-all) without
  ever probing the engine or a tunnel. A plan-only run therefore produced an
  apparently-successful "agent base URL" and agents could be configured
  against a dead endpoint.
- Remote bootstrap failure (`remote_execute` rc != 0) was recorded, but the
  flow **continued**: endpoint step `ok`, dashboard saved, agents configured,
  config `endpoint` persisted. There was no `failed` state, no dependent
  skipping, no recoverable persisted status.
- There was no distinction between `planned`, `provisioning`, `ready`,
  `failed`, etc. `AppConfig` stored provider/instance/endpoint but no
  deployment state at all.

### P0 — Selected-offer identity is lost before provisioning — **VERIFIED**

Two independent breaks:

1. **Vast**: `setup_flow` chose an `Offer` (with `offer_id`) but called
   `provider.provision(chosen_spec, ...)` — the `InstanceSpec` carries no
   offer id. `VastProvider.provision(offer_id=None)` then **re-searched the
   marketplace** and loosely matched by GPU name substring
   (`o.spec.gpu_name.lower() in spec.gpu_name.lower() or ...`), silently
   substituting whatever offer came back first. Price/host the user reviewed
   was not the offer created.
2. **RunPod**: `list_offers()` set `offer_id=gpu.get("id")` (already the full
   catalog id, e.g. `NVIDIA GeForce RTX 4090`), but `spec.gpu_name` was the
   **display name** (`RTX 4090`). `provision()` then sent
   `{"gpu": {"id": spec.gpu_name}}` → `{"id": "RTX 4090"}`. Verified against
   official docs 2026-12-28: the catalog `id` ("Individual GPU type
   identifier (use for pod creation)", e.g. `NVIDIA GeForce RTX 4090`) differs
   from the display `name` (`RTX 4090`) — see §0.5. The adapter would 422.

Additionally verified while re-checking RunPod v2 (same date):

- Create-pod body shape `{"name","image","gpu":{"id","count",...},"disk",
  "dataCenterIds"}` **is correct** for v2 (`disk` = ephemeral container disk).
- Pod response carries **`cost`**, not `costPerHr`; our `_to_instance` read
  `costPerHr` → hourly always 0.0.
- Lifecycle in v2 is unified: `POST /v2/pods/{id}/action` with
  `{"action":"start|stop|restart|terminate"}`; there are no
  `/pods/{id}/start` or `/stop` endpoints. Deletion stays `DELETE /v2/pods/{id}`.

### P0 — Budget cap is compute-only and "0 = no cap" by default — **VERIFIED**

- `cost.check_budget()` only estimates `hourly * hours * 30` (+ optional flat
  storage/day that no caller ever passes). Storage while stopped, network
  volumes, bandwidth, snapshots and fees are unmodelled and unshown.
- `budget_cap_usd == 0` meant "no cap" in `check_budget`, the CLI
  (`--budget-cap` default 0.0, help "(0 = no cap)"), the wizard, and
  `guard_paid`. A user who forgot the flag got **unbounded** paid provisioning
  with only `--yes-paid`. Mock provider papered over this because its prices
  are simulated (but `guard_paid` threshold logic was shared).
- Nothing told the user the cap is a *client-side estimate ceiling*, not a
  provider-enforced invoice limit.

### P1 — Spec provenance in fits — **PARTIALLY VERIFIED**

- `RunPodProvider.list_offers()` fabricates `cpu=8, ram_gb=32, disk_gb=80`
  for every GPU type (catalog has no host CPU/RAM without
  `include=AVAILABILITY`). `compatibility.check()` consumes these as if real.
- `VastProvider.list_offers()` hardcodes `disk_gb=80.0` while the marketplace
  response carries real `disk_space`; `cpu_cores`/`cpu_ram` have guessed
  fallbacks (8/32) when absent.
- `MachineSpec` has no provenance field, so the wizard/CLI cannot distinguish
  provider-reported from estimated from unknown numbers. GPU VRAM and price
  in both adapters **are** provider-reported — that part was already truthful.

### P1 — Remote execution / SSH / proxy hardening — **PARTIALLY VERIFIED**

- `setup_flow` remote execution: single `subprocess.run(..., timeout=1800)`
  with **no SSH options at all** — no strict host-key checking flags, no
  `ConnectTimeout`, no keepalives, no `BatchMode`. Failure of the tunnel is
  never detected (there is no tunnel step in the flow; the endpoint is
  asserted, not opened).
- `tunnel.build_tunnel_command` already validates host/user/ports and sets
  `ExitOnForwardFailure=yes` + `ServerAliveInterval=30` ✓, but adds no
  host-key policy, `ServerAliveCountMax`, `ConnectTimeout`, or
  `StrictHostKeyChecking` choice.
- Proxy (from prior audit, unchanged): token comparison and limits need the
  constant-time/reload pass; deferred to Phase 2 except where Phase 1 touches
  the same files. *(Verified during Phase 2 scoping, not re-litigated here.)*

### P1 — Agent adapters — **VERIFIED (scoped to Phase 4, notes only)**

- OpenCode adapter writes the V1 schema (`provider`/`npm`/`options`/`models`).
  Current OpenCode docs describe V2 (`providers`/`package`/`settings`/`env`);
  within the V1 system, supported V1 configs are still read and normalized
  by OpenCode itself (migration guide). Writing V1 is therefore *functional*
  but deprecated; a version-aware adapter + reversible migration belongs to
  Phase 4 with the launch work. No Phase 1 change (Phase 1 only gates
  *when* agents may be configured: never against a non-ready deployment).
- Brief-flagged label audit (`agents/codex.py` possible "Muse" text in
  Codex-facing copy) is recorded for Phase 4. Not touched in Phase 1.

### P2 — Test honesty — **VERIFIED**

Offline suite proves the laptop-side workflow only (mock provider/engine/proxy).
No contract fixtures for real RunPod/Vast payloads existed; live keys were
(and remain) unavailable. Phase 1 adds payload-shape contract tests using
documented response fixtures (labelled as fixtures, not live calls).

## 0.3 Phase 1 design (implemented in this session)

> **Status: IMPLEMENTED 2026-12-28** — 63 offline tests green (49 prior +
> 14 new Phase-1 regressions in `tests/test_phase1_truthfulness.py`),
> live mock smokes re-verified (no-engine → `instance_created` + agents
> skipped; no-cap → clean refusal; serve-mock + init → `ready`).

Theme: **truthful readiness, exact offer identity, real cost safeguards,
safe remote-execution failure handling.**

### Deployment state machine (`setup_flow.py`, `config.py`)

Explicit states persisted on `AppConfig.deployment_state` and mirrored in
step records:

```
planned -> provisioning -> instance_created -> waiting_for_ssh ->
bootstrapping -> model_downloading -> engine_starting -> checking_endpoint
-> ready
any failure -> failed (dependents skipped, state persisted, recoverable)
```

- `ready` requires **all** of: instance exists (or mock existing VM), remote
  bootstrap succeeded **or** was never requested but engine probe passes,
  and a real HTTP probe of the local endpoint (`health.test_endpoint`,
  models + chat completion) succeeds. A constructed URL is never `ok`.
- Without `--execute-remote` and without a reachable endpoint, the deployment
  stops at `instance_created`/`planned` with a loud `endpoint: not-checked`
  record — it never claims `ready`.
- Mock provider + mock engine: probe runs against the in-process mock server
  only when `serve-mock` is running; otherwise state is honestly
  `instance_created` with `endpoint: not-checked (no server listening)` —
  except the existing offline E2E harness, which starts the mock server
  itself and passes `probe_url` explicitly.
- Failed bootstrap → state `failed`, `endpoint` step skipped, agents **not**
  configured, dashboard still saved (recoverable), exit path raises/returns
  failure information instead of success.
- `AppConfig` gains `deployment_state`, `offer_id`, `cost` breakdown fields
  (backwards-compatible defaults; `from_dict` already filters unknown keys).

### Exact offer identity (`providers/base.py`, `vast.py`, `runpod.py`, `mock.py`)

- `InstanceSpec` gains `offer_id: str = ""`. `setup_flow` copies the chosen
  offer's id into the spec **and** passes it explicitly to `provision()`.
- **Vast**: `provision()` requires `offer_id` (from spec or kwarg). Missing →
  `ProviderError("...exact offer required; re-run offer selection...")`
  instead of re-searching. Immediately before create it re-fetches the offer
  by id (`GET /bundles/{id}` shape via search-by-id is not a documented
  single-get; implemented as a targeted search filtered to that id) and
  verifies it still exists, is rentable, and its `dph_total` did not exceed
  the reviewed price beyond a small tolerance; any drift →
  `ProviderError("offer changed/disappeared; review again")`. Never silently
  substitutes.
- **RunPod**: `list_offers()` now sets `spec.gpu_name` to the catalog
  **display name** for humans but `spec.offer_id = gpu["id"]` (the API
  identifier, e.g. `NVIDIA GeForce RTX 4090`) and `provision()` sends
  `gpu.id = spec.offer_id or <catalog-id-shaped gpu_name>`. Revalidation:
  re-GET `catalog/gpus/{id}` before create; missing type or price increase
  beyond tolerance → stop and demand fresh review. Also fixed in the same
  pass: `costPerHr` → `cost` (fallback chain), lifecycle via
  `POST /pods/{id}/action`, GPU display name from the nested `gpu.id` when
  present.
- **Mock**: unchanged behaviour, accepts/persists `offer_id`.
- Guided hyperscalers: unchanged (no automated create exists to drift).

### Cost model (`cost.py`, `providers/base.py`, CLI/wizard)

- `estimate()` returns a breakdown: `compute`, `storage_ephemeral`,
  `storage_persistent`, `network`, `unknown` buckets plus the legacy
  `hourly_usd`/`per_day_usd`/`per_30_days_usd` keys (back-compat). Buckets
  the provider did not report are `None` → rendered as "unknown — provider
  may bill separately", never silently 0-as-free. Vast storage is estimated
  from the offer's reported disk only when the provider reports a storage
  price; otherwise `unknown`.
- `check_budget()` requires a **finite positive cap** by default:
  `budget_cap_usd <= 0` raises unless `allow_uncapped=True` (explicit,
  advanced, warning-bearing opt-in, CLI `--allow-uncapped-budget`). The
  error message states plainly that the cap is a client-side estimate, not
  a provider invoice ceiling.
- `guard_paid()` threads `allow_uncapped` through; mock provider keeps its
  simulated guard (finite cap required there too in tests) — real adapters
  enforce for real money.
- CLI: `--budget-cap` help updated; new `--allow-uncapped-budget` flag;
  `init` without a cap and without the opt-in fails **before** any
  provisioning attempt with instructions. Wizard default remains a finite
  cap (50) and zero is treated as "ask again / refuse" rather than "no cap"
  (wizard already warned; now it refuses to proceed uncapped without the
  advanced confirmation).

### Remote execution (`setup_flow.py`, `tunnel.py`)

- SSH argv always includes: `StrictHostKeyChecking=ask` default (never
  disabled; `CLOUDAI_SSH_STRICT_HOST_KEY=...` may only tighten to `yes`),
  `ConnectTimeout=15`, `ServerAliveInterval=30`, `ServerAliveCountMax=3`,
  `BatchMode=yes` when a key/identity flow is used non-interactively
  (kept simple: BatchMode off by default so password/key prompts still work;
  see code), `ExitOnForwardFailure=yes` for tunnels.
- Bootstrap over SSH: bounded timeout (existing 1800s cap retained), failure
  → `failed` state, dependents skipped, **no blind retry** of the create
  step. Tunnel: `tunnel.start_tunnel` gains the same SSH hardening options.
- `--dry-run` invariant strengthened by construction: dry-run never calls
  `provision()`, never runs SSH, never probes, never configures agents,
  never writes config/dashboard (script file in output dir only, as today).

### Readiness probe reuse

`health.test_endpoint()` already does models+chat+streaming probes with
secret redaction; Phase 1 calls it (models + chat only, short timeout) as
the `checking_endpoint` gate. No new probe code.

## 0.4 Phases 2–5

- **Phase 2 — provider/storage/model correctness**: ✅ **IMPLEMENTED
  2026-12-28** (94 offline tests green: 63 prior + 13 contract + 9 proxy
  + 9 recovery; live loopback smokes for proxy CLI flags).
  - *Proxy hardening* (`proxy.py`): constant-time token compare
    (`hmac.compare_digest`); request-body cap (`max_body_bytes`, default
    32 MiB → 413 before reading; malformed/negative `Content-Length` →
    400); concurrency cap (`max_inflight`, default 8 → 503 + Retry-After);
    upstream per-operation idle timeout (`upstream_timeout`, default 300s
    → 502; streaming chunks reset it); SSE forwarded chunk-by-chunk with
    client-disconnect = quiet upstream close; known-length responses
    streamed instead of buffered; daemon threads + CLI `shutdown()` in
    `finally` for prompt Ctrl-C exit; non-localhost bind refusal unchanged.
    CLI: `--max-body-mb`, `--upstream-timeout`, `--max-inflight`.
    Mock server SSE now closes its (close-delimited) stream after `[DONE]`.
  - *Provider contracts* (`tests/fixtures/`, `tests/test_provider_contracts.py`):
    sanitized RunPod/Vast payloads from official docs (retrieved
    2026-12-28, URLs in `tests/fixtures/README.md`); request-body and
    response parsing pinned for catalog/offers/create/get; malformed
    non-object responses rejected (`ProviderError`, never fake success);
    missing fields degrade to 0.0 + `unknown` provenance; HTTP 429 surfaces
    verbatim. Adapters gained defensive `isinstance` guards on list
    responses.
  - *Offer/spec provenance* (`providers/base.py` et al.): every spec field
    carries `provider_reported | estimated | unknown`
    (`InstanceSpec.provenance`); RunPod host cpu/ram/disk are `estimated`
    (catalog doesn't publish them), Vast fields are reported only when the
    marketplace payload carries them. Quotes record `quoted_at` (epoch) on
    Offer + spec + persisted config (`offer_quoted_at`) + plan/dashboard;
    `check_quote_fresh()` rejects quotes older than `QUOTE_TTL_SECONDS`
    (600s) in every provider's `provision()` before any mutating call —
    explicit policy, no silent substitution (Phase 1 revalidation still
    applies). Compatibility checker warns when disk/RAM are estimated.
  - *Recovery* (`setup_flow.py`): duplicate prevention — a re-run in the
    same config dir reuses the recorded instance for the same
    provider+offer when the provider confirms it still exists (never for
    deleted/terminated/error), recorded as step `provision: reused`;
    `--new-instance` forces a fresh create. Probe-interrupted and
    bootstrap-failed runs recover to `ready` on the same instance; repeated
    failure stays `failed` and never reaches `ready` or configures agents.
    Mock `delete()` of an unknown instance now raises instead of silently
    succeeding.
  - Acceptance: offline suite green; no live credentials used; gated live
    tests remain Phase 5.
### Phase 2 acceptance mapping

| Phase 2 criterion | Mechanism |
|---|---|
| Proxy: size/timeout/concurrency limits, safe auth compare, SSE + disconnect, graceful shutdown, no public exposure | `proxy.py` hardening + CLI flags; 9 tests in `tests/test_phase2_proxy.py`; bind refusal pre-existing |
| Sanitized provider fixtures, schema validation, docs URLs/dates recorded, rate-limit/malformed/missing/error coverage | `tests/fixtures/` + `tests/fixtures/README.md` + 13 tests in `tests/test_provider_contracts.py` |
| Exact offer identity preserved; quoted price/timestamp/provider/GPU/storage recorded; expired/changed quotes rejected; no silent substitution | `quoted_at` + `provenance` end-to-end; `QUOTE_TTL_SECONDS` check pre-create; Phase 1 revalidation; persisted in config/dashboard/plan |
| Interrupted recovery, duplicate prevention, persistence across restarts, cleanup failures, unknown states, failed ≠ ready | Reuse-if-exists in `setup_flow` (`--new-instance` override); 9 tests in `tests/test_phase2_recovery.py` |

- **Phase 3 — branded `cloudforge` CLI**: ✅ **IMPLEMENTED 2026-12-28**.
  Typer app (`src/cloudai_launcher/cloudforge_cli.py`, entry point
  `cloudforge`) delegates every command to the same `cmd_*` handlers the
  argparse `cloudai` CLI uses — identical guards/output/exit codes,
  package and config paths unchanged. Core stays stdlib-only (ADR-001):
  Typer+Rich are the optional `cloudforge` extra; without it the command
  prints the install hint and exits 2. Rich-formatted help via Typer.
- **Phase 4 — existing-agent adapters + launch**: ✅ **IMPLEMENTED
  2026-12-28**. OpenCode adapter writes the current V2 `providers`
  schema (verified 2026-12-28 against opencode.ai/docs/providers),
  migrates simple legacy V1 entries reversibly (timestamped backup +
  warning), leaves non-migratable entries untouched in the legacy block.
  Codex label audit: `display_name="Muse"`, protocol
  `responses` — no cross-agent contamination found. `run <agent> -- …`
  (both `cloudai` and `cloudforge`) launches the user's EXISTING agent
  only against a `ready` deployment + fresh probe, forwards argv after
  `--` unchanged (list argv, never a shell string), propagates exit
  codes (signal → 128+N) and forwards SIGINT/SIGTERM, always terminates
  a session tunnel. setup_flow protocol-gates Codex (Responses) and
  Claude Code (Anthropic Messages) before configuring them; gated-out
  agents are skipped with an explicit reason while the deployment stays
  `ready` for the agents it can serve.
- **Phase 5 — real-world validation**: only with explicit authorization and
  a finite spend cap; labelled live, never in default CI.

### Phase 1 acceptance mapping

| Brief criterion | Phase 1 mechanism |
|---|---|
| No `ready` without tunnel + API probe | state machine + `health.test_endpoint` gate |
| Failed SSH/bootstrap/download/start/inference ≠ ready, agents not configured | `failed` state, dependents skipped |
| Changed/unavailable offer → fresh review | pre-create revalidation, exact `offer_id` |
| Paid provisioning: explicit confirm + finite cap (uncapped = conspicuous opt-in) | `guard_paid` + `--allow-uncapped-budget` |
| Cost output separates compute/storage/network/unknown | `cost.estimate()` breakdown |
| `--dry-run`: zero provisioning/SSH mutation/paid ops | unchanged invariant + regression test |
| Existing `cloudai` commands pass | full offline suite green |

## 0.5 Official references re-checked (2026-12-28)

- RunPod catalog GPU type: `id` is the pod-create identifier
  (`"NVIDIA GeForce RTX 4090"`), `name` is display (`"RTX 4090"`), `memory`
  in GB, `price.secure` USD/hr — https://docs.runpod.io/api-reference-v2/catalog/get-a-gpu-type and https://docs.runpod.io/api-reference-v2/catalog/list-gpu-types
- RunPod create pod v2: nested `gpu:{id,count,...}`, top-level `disk`
  (ephemeral container disk), `dataCenterIds`; storage under `mounts` —
  https://docs.runpod.io/api-reference-v2/pods/create-a-pod
- RunPod v1→v2 migration: lifecycle unified under
  `POST /v2/pods/{id}/action {"action": ...}`, delete stays `DELETE`;
  response `costPerHr` → `cost` —
  https://docs.runpod.io/api-reference-v2/migrate-from-v1 and
  https://docs.runpod.io/api-reference-v2/pods/trigger-a-pod-state-transition
- Vast.ai endpoints were verified in the prior pass (RESEARCH.md) and were
  not re-fetched here; offer-id create (`PUT /asks/{id}/`) unchanged.

Endpoints/behaviour not re-verified with a live key (none available):
RunPod catalog pagination beyond `gpus[]`, Vast single-offer GET shape.
Both are handled defensively (missing → error, never guessed success).
