# Implementation status

**Project:** CloudForge / CloudAI Launcher (implements
`docs/spec/CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md`)
**Last updated:** 2026-12-30 (Asia/Kolkata) · **Version:** 0.4.0
**Environment used:** Python 3.12.16 and 3.14.10 on Linux x86_64, plus CI
matrix configuration for Ubuntu, Windows and macOS. No cloud credentials, no
GPU and no paid budget were provided — development proceeded in research +
local/mocked mode. **No real cloud resource was created, no real model was
downloaded, and no real coding-agent install was modified.**
(One sandbox-local exception: verifying `agents configure` merged into the
sandbox's own throwaway `~/.config/opencode/opencode.json` with a backup —
exactly what the command is designed to do.)

## 0.4.0 launch-readiness pass (2026-12-30)

Public launch hardening without changing product scope. Research and gap
analysis: `docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md`.

| Check (executed 2026-12-30) | Result |
|---|---|
| `python -m pytest tests -q` (Python 3.12.16, Linux, OpenSSH available) | **313 passed**, 0 failed, 0 skipped (~64 s) |
| `python -m pytest tests -q` (fresh Python 3.14.10 venv) | **313 passed**, 0 failed |
| `ruff check src tests scripts` | All checks passed |
| `python -m build` | sdist + wheel `0.4.0` built |
| `twine check dist/*` | PASSED for wheel and sdist |
| Clean-venv wheel install with `[cloudforge]` | `cloudforge --version` / `cloudai --version` → 0.4.0; `cloudai doctor` exit 0 |
| Local `./install.sh --version` (temp `HOME`/`CLOUDFORGE_HOME`, extras) | venv created, `[cloudforge]` installed, `~/.local/bin` links created, `cloudforge 0.4.0` printed; `cloudforge doctor` exit 0 |
| Piped install (`bash < install.sh` via `CLOUDFORGE_ARCHIVE_URL=file://…`) | core fallback path verified locally; extras path runs in CI installer-smoke on Ubuntu/Windows/macOS |
| CI / Release workflows | Rebuilt: 9 test legs (Ubuntu 3.10–3.14, Windows 3.10/3.13, macOS 15 3.10/3.13), quality job (lint/syntax/build/twine/wheel smoke), installer-smoke job, `all-green`; release verifies tag↔version, smoke-tests wheel, publishes `SHA256SUMS`. First GitHub run is pending push of this branch; record the run URL here when the release PR opens. |
| Installer / packaging / metadata unit tests | `tests/test_installer.py`, `tests/test_packaging.py` added |

**Not verified (unchanged):** real RunPod/Vast.ai provisioning, a real remote
GPU session, real agent sessions against a remote model, Windows/macOS
*execution* of the live remote flow (CI runs unit/integration tests and
installer smoke on those OSes). Repository metadata settings (description,
topics, homepage, Discussions, social preview, security features) still need
maintainer UI action — see §6 of the launch research.

---

## Senior engineering audit (2026-12-28, independent)

Independent audit of this branch (`04764c6`) recorded in
`docs/SENIOR_ENGINEERING_AUDIT.md` (roadmap + traceability alongside).
Local evidence on Python 3.13/OpenSSH 10.6: **2 failed / 274 passed /
20 skipped** — both failures root-caused, neither yet fixed on this
branch: (1) typer 0.30.1 no longer ships a standalone `click` module, so
bare non-TTY `cloudforge` crashes at `cloudforge_cli.py:793`;
(2) `tests/ssh_harness.py` takes fingerprint tokens from `ssh-keyscan`'s
`# ... SSH-2.0-...` banner line, so the hermetic-sshd fixture fails and
the 20 real-SSH tests skip silently on modern OpenSSH. Also confirmed:
`main` CI red (macOS legs cancelled mid-run), dev branch has no CI runs,
Oracle Always Free entitlement facts re-verified against official docs
(match). One security-relevant gap registered: unquoted model ids/paths
in remote shell commands (`engines/adapters.py`). Fixes are sequenced in
`docs/IMPLEMENTATION_ROADMAP.md` (M0 = green suite + green PR CI).
Checkpoints `e5c13ab` and the four externally-referenced brief documents
remain unavailable/never-existed — see `docs/REQUIREMENT_TRACEABILITY.md`
§0.

### 0.2.0 hardening pass (2026-12-28)

Deep re-audit of the 0.1.0 MVP before publishing. Fixes (see `CHANGELOG.md`):
context auto-reduction instead of hard-fail on 24 GB GPUs; `--local-port`
plumbing on `init`; three latent crashes on the `agents configure` CLI path
(undefined `--config-dir`, undefined `--local-port`, `local_port=` passed to
adapters that don't accept it) — each reproduced live, fixed, and covered by
a new regression test; catalog updated (Devstral Small 2 replaces the
ambiguous Devstral entry; Qwen3-Coder-Next added); CI matrix added. The 0.1.0
research evidence below remains valid; refreshed Dec-2026 facts are in
`RESEARCH.md`.

## How to read this file

- ✅ Done + verified by an automated test or a recorded command below.
- 🟡 Implemented against documented APIs, awaiting a real-account run.
- 🔲 Not done / future work.
- 🚧 Blocked on the user (exact unblocking action given).

## Evidence (actually executed, 2026-12-28)

| Check | Result |
|---|---|
| `python3 -m pytest tests -q` | **170 passed** (156 after Phase 0–4 + review fixes, +14 next-milestone tests; E2E: mock provider → mock engine → authenticated proxy → probes → agent config) |
| Post-review fixes (`0eec511`) | RunPod URL-encoded ids + identity check; both-path price revalidation; NaN/inf/unknown pricing rejected (`math.isfinite`); proxy chunked/duplicate-CL rejection + mid-stream timeout handling; exact-offer-only reuse, stopped start+verify, `previous_instance_ids` preservation — 39 regression tests ✅ |
| Next milestone (Workstreams 2–3) | `models inspect` (catalog + official HF API metadata, unverified-labelled); separated compat labels (`hardware_fit_verified=no` offline, protocol/tool-calling unknown until probed); explicit provider `capabilities` on all 6 providers (guided declare all-False); bare `cloudforge` TTY home (doctor→wizard) / non-TTY help; `version` subcommand both CLIs; `docs/CLI.md` ✅ (14 tests) |
| Phase 2 proxy hardening (tests + live smoke) | constant-time token compare, 413 oversized body, 400 bad Content-Length, 503 concurrency cap, 502 upstream timeout, SSE chunk streaming + client-disconnect survival, prompt graceful shutdown — all ✅ (live: no/wrong token 401, right token 200 models+chat+stream) |
| Phase 2 provider contracts | sanitized RunPod/Vast fixtures (docs retrieved 2026-12-28, URLs in `tests/fixtures/README.md`); malformed/missing-field/429/expired-quote cases pass offline ✅ |
| Phase 2 provenance + quote TTL | per-field provenance recorded end-to-end (RunPod cpu/ram/disk = estimated); `quoted_at` persisted in config/dashboard/plan; expired quotes (600s TTL) rejected pre-create in all providers ✅ |
| Phase 2 recovery | interrupted probe/bootstrap runs recover to `ready` on the SAME instance (step `provision: reused`, exactly 1 mock instance); deleted/unknown-status never reused; `--new-instance` forces fresh; failed ≠ ready on repeated failure ✅ |
| Phase 3 `cloudforge` CLI | Typer entry point delegating to the same handlers as `cloudai`; rich help; optional `cloudforge` extra keeps core stdlib-only; missing-extra exits 2 with hint ✅ (117-test suite) |
| Phase 4 agent adapters + launch | OpenCode V2 schema write + reversible V1 migration (backup preserved, unsafe entries untouched); Codex label audit clean; setup_flow protocol-gates Codex/Claude Code; `run <agent> -- …` on both CLIs forwards argv unchanged (list argv), requires `ready` + fresh probe, propagates exit codes/signals, always cleans up tunnel ✅ (live smoke: fake agent argv/env/exit=5 verified on both CLIs) |
| `cloudai init` (mock, no engine listening) | endpoint step `probe-failed`, agents `skipped`, persisted state `instance_created` — no fake `ok`, no agent config touched ✅ |
| `cloudai init --yes-paid` (mock, **no** `--budget-cap`) | clean refusal: "No finite budget cap set…", no traceback ✅ |
| `cloudai serve-mock` + `init --agent opencode` (mock) | live probe passes → state `ready`, OpenCode configured, dashboard `deployment_state: ready` ✅ |
| `cloudai serve-mock` + `test-endpoint --tool-probe --responses-probe --anthropic-probe` | all 6 probes **ok** against the mock server (re-run 2026-12-28 for 0.2.0) |
| `cloudai init --provider mock --engine mock --model qwen3-coder-30b-a3b-q4_k_m --gpu 4090 --agent opencode --budget-cap 200 --yes-paid --local-port 11435` | provisioned mock instance; **context auto-reduced 32768→16384 with loud `[context-reduced]` step** (0.2.0 fix), endpoint honoured `--local-port 11435`, wrote dashboard + remote script, merged OpenCode config (env-ref key only) |
| `cloudai agents configure opencode --base-url …/v1 --model …` (fresh HOME) | crashed with AttributeError/TypeError before 0.2.0 (3 latent bugs); now merges `~/.config/opencode/opencode.json` with timestamped backup, env-ref key only ✅ |
| Wizard (Rich) scripted full run on mock provider, forced-terminal capture | all 9 step screens render (banner/progress/tables/cards/spinner); completes with dashboard + remote script + OpenCode config; context-reduction surfaced ✅ |
| Wizard error path (budget cap $1) | styled error screen with "What to try next", **no traceback** ✅ (0.3.0 fix; previously uncaught exception) |
| Wizard (Plain) scripted full run + piped-stdin smoke | plain fallback completes the same flow; auto-selected when stdout is not a TTY ✅ |
| `cloudai models check qwen3-coder-30b-a3b-q4_k_m --vram 24` | ✅ fits at 16K ctx (22.5 GB), ❌ correctly refuses at 32K ctx (24.1 GB incl. KV cache) |
| `bash -n examples/remote-setup.ollama.sh` | syntax OK |
| Budget guard demo | init with an undersized cap was refused with the estimated $/30d shown (guard works before any create call) |

Bugs found *by* the tests/demo and fixed during development: engines list
showed ids not display names; Codex warning wording; Qwen3-Coder 24 GB
fit claim corrected with KV math; provider budget guard now respects
`--hours-per-day`; `--context`/`--local-port` exposed on `init`.

## Oracle eligibility correction — payment-method signup disclosure (2026-12-28)

Correction to the free-only milestone's Oracle handling. The resource
category is unchanged (FREE WITH LIMITS), but new-account signup is no
longer presented as an eligible free-only path: Oracle requires
payment-method verification at signup (a temporary authorization may
occur). Under the zero-payment-method policy CloudForge must not
recommend creating a new Oracle account. `free_tier.FreeTierInfo`
gained explicit metadata — `payment_method_required`,
`verification_authorization`, `signup_restrictions`,
`resource_limits`, `eligibility_verified_at` — populated for OCI and
surfaced in `providers` output, the `init --free-only` step record,
and `assert_free_only` evidence. Guidance (`auth_instructions`,
`_provision_guidance`) no longer suggests account creation; existing
Always Free tenancies remain usable only after the user confirms no
paid resources and no outstanding billing exposure. CloudForge still
never creates accounts/instances and never upgrades one. Tests:
`test_oci_discloses_payment_method_signup_requirements`,
`test_free_only_evidence_carries_signup_disclosure`,
`test_oci_guidance_never_recommends_new_account`,
`test_setup_flow_oci_step_discloses_signup_payment`,
`test_cli_providers_disclose_oracle_payment_requirement`.
`docs/FREE_TIER.md` gained an end-to-end deployment checklist for an
existing free Linux VM (fingerprint verification → engine bootstrap →
remote model download → inference test → secure tunnel → OpenCode);
labelled as assembled from the verified command surface, **not** live-
run against real Oracle hardware. Suite: **296 passed**.

## Free-only cloud discovery + SSH trust workflow (2026-12-28)

Free-tier model (`free_tier.py`, docs/FREE_TIER.md): every provider and
free option classified FREE / FREE WITH LIMITS / TRIAL-CREDIT / PAID /
EXCLUDED (mock=FREE simulated; OCI Always Free=FREE WITH LIMITS;
GCP/AWS=TRIAL; RunPod/Vast=PAID; HF ZeroGPU=shared-inference
FREE WITH LIMITS, not a VM; Colab=EXCLUDED). `ProviderInfo.free_category`
mirrors the registry (test-enforced). Strict `--free-only`
(`init`/`providers`, both CLIs; setup-flow category + offer/storage
gates; `Provider.guard_free_only`) refuses paid/trial/excluded/unknown
providers, priced offers, and storage beyond free entitlement before
provisioning. Oracle guidance upgraded to honest guided onboarding:
user creates the A1 instance in the OCI console (home region, AD
choice, out-of-capacity retries without PAYG upgrade, idle-reclamation
rule, 200 GB pool) -- CloudForge automates none of it. ARM64 engine map
declared per engine (Ollama/llama.cpp/vLLM ARM64 builds; SGLang
experimental; LM Studio llmster ARM64 explicitly unverified);
`models recommend --arch` + library recommender for limited machines
(12 GB A1 -> 7B-Q4 class only, CPU-only slowness labelled). Offline
fixtures from official docs fetched 2026-12-28
(`tests/fixtures/oracle_free_tier.json`, `zerogpu.json`).

**Security-review correction:** earlier wording billed `accept-new`
host-key onboarding as a trust feature. It is trust-on-first-use
(TOFU) -- OpenSSH records whatever key is presented, with no
independent verification (on many distros as hashed `|1|` entries).
New explicit fingerprint workflow (`tunnel.py` +
`cloudforge|cloudai ssh fingerprint|trust|status`): scan -> compare
SHA256 fingerprint out-of-band -> pin + verified registry; only then
is a host "verified" (enforced via pin file + StrictHostKeyChecking
yes, alias `verified`). Executor auto-upgrades verified hosts;
mismatched fingerprints and different-key re-pins refused; inference
stays loopback-only by default. Tests: `tests/test_free_tier.py`,
`tests/test_ssh_trust.py` (real loopback sshd). Suite: **291 passed**
(257 prior + 34 new; local Linux, sshd tests skip cleanly where
unavailable). No real cloud contacted,
no account/resource created, no live free-hardware inference claimed.

## Real SSH transport validation + provider storage research (2026-12-28)

Transport is now validated against a **real local OpenSSH daemon**
(loopback-only hermetic harness, test-only keys, fingerprint-verified
known_hosts; skips cleanly where sshd is unavailable):

- `SSHExecutor` + tunnel: remote execution, exit-code propagation,
  UTF-8 stdout/stderr separation, safe quoting round-trip, bounded
  timeout + recovery, host-key mismatch rejection, unknown-host
  fail-closed (`ask`+BatchMode) and `accept-new` onboarding, closed-port
  failure → recovery, wrong-key denial without secret leakage.
  `strict_host_key_checking="no"` is now rejected by construction in
  both `SSHExecutor` and `build_tunnel_command`; explicit
  `known_hosts_file` pinning supported.
- Real `-L` tunnel to a loopback mock inference server: `/v1/models`
  and chat through the forward, 401-without-token / 200-with-token,
  serving report through the tunnel, fake agent process reaching the
  endpoint through the tunnel, termination closes the local port.
  **Levels kept separate:** transport = real SSH; inference = mock
  server; no real model/agent compatibility claimed.

Provider storage research (official docs fetched 2026-12-28,
`docs/STORAGE_PROVIDERS.md`): RunPod network volumes (v2 list/create/
delete, $0.09/GB/mo STANDARD billed hourly from creation, increase-only
size, Secure-Cloud attach at `/workspace`) and Vast local volumes
(machine-bound, offer-priced, attach at instance creation via
`volume_info`, delete only when unused). Adapters now implement
**read-only listing** from the documented shapes (offline fixtures in
`tests/fixtures/`) and RunPod's documented estimate; **every billable
create/attach/detach/delete remains disabled** and makes zero HTTP
calls (asserted). No real credentials used. Suite: **257 passed**
(local Linux; Windows/macOS via CI matrix when pushed — sshd-dependent
tests skip cleanly there if unavailable).

## Remote engine + model lifecycle (mock-first, 2026-12-28)

Central workflow completed end-to-end **in simulation** (no real cloud
touched, zero cost): mock provider → instance → persistent volume →
simulated-remote engine install (version-verified) → resource gate →
model download ON REMOTE → checksum verify → start → remote health →
local serving probes (separated protocols) → tunnel simulation →
existing-agent configure + fake-executable launch → compute stop →
storage survival → recovery re-probe (`mock_workflow.py`, CLI
`mock-lifecycle`, `--fail-at` exercises every failure stage).

- `remote.py`: `RemoteExecutor` protocol; `SSHExecutor` (host-key
  checking always on, shell-safe argv) + `SimulatedRemote` (stateful,
  JSON-persisted, failure/corruption injection, interprets the exact
  adapter vocabulary incl. composite restart commands).
- `engines/lifecycle.py` + adapter lifecycle vocabulary (version /
  stop / restart / list / remove / download / checksum / logs per
  engine): results only from verified evidence.
- `model_service.py`: remote disk/RAM/GPU observation + disk gate,
  download with parsed progress to remote persistent storage, checksum
  verification (reference comparison when supplied; digest-prefix
  evidence for ollama listings; mismatch ⇒ not ok), remove/reload/inspect.
- `health.serving_report`: chat/streaming/tool + Responses + Anthropic
  kept separate; per-agent compatibility derived per-protocol only.
- CLI: `engine …`, `remote-model …`, `mock-lifecycle`, `init
  --simulate-remote` on both entry points; wizard step 5 gained the
  persistent-storage selection flowing into setup config.
- Cross-platform: atomic writes, UTF-8 subprocess decoding, argv-only
  SSH/tunnel, pathlib state; CI matrix already spans
  ubuntu/windows/macos × py3.10–3.13 (see `.github/workflows/ci.yml`).
  This sandbox verifies Linux behaviour only — Windows/macOS results
  are CI-verified once pushed, not locally claimed.

Suite: **234 passed**. Real-VM SSH lifecycle verification remains gated
by the zero-cost policy (mock/simulation evidence only). **Next
milestone:** real-provider verification path readiness (RunPod/Vast
storage + engine bootstrap over SSHExecutor against a user-supplied
free/test VM), then native-agent Phase 5 design gate.

## Storage abstraction + command groups (brief Phase 2/3)

Provider-neutral `StorageVolume` surface on `CloudProvider` (purposes:
model_weights / model_cache / workspace / checkpoints / logs). Mock
implements persisted volumes (CRUD, attach/detach; volumes survive
compute deletion, delete is confirm-gated and destroys data). Real
adapters honestly report `persistent_storage=False` until implemented
live. `init --persistent-storage-gb/--storage-purpose` creates+attaches
where supported and records the step otherwise.

Command groups on both CLIs, all mapped to real handlers: `instances
list/show`, `storage list/create/delete`, `connect status/test`,
`costs estimate/usage`, `config show` (redacted), `logs` (redacted).

Hardening (brief Phase 1.9/1.5/1.7): `CLOUDFORGE_API_KEY` preferred with
legacy `ASTRA_CLOUD_API_KEY` honoured (dual-export snippets, new configs
write the preferred name); atomic `config.json` writes; bounded retry
(429/5xx, reads only — creates never blind-retried) + provider error
redaction; `run --dry-run/--print-env` (guards + probe, redacted plan,
executes nothing). Suite: **190 passed**.

## Checklist vs spec sections

### §2 Research — ✅ (`RESEARCH.md`, checked 2026-12-28, sources inline)
- ✅ Providers compared incl. free/trial/GPU-quota truth table (GCP trial
  GPU block, OCI Always-Free halved to 2 OCPU/12 GB & no GPU, AWS zero-quota
  start, RunPod v2 API, Vast marketplace billing incl. stopped-storage).
- ✅ Engines compared (Ollama/vLLM/llama.cpp/SGLang/LM Studio llmster
  headless/LocalAI noted); LM Studio verified headless-capable but
  experimental for servers.
- ✅ Models compared (coding/reasoning/tool-calling/VRAM/KV/licence);
  curated catalog of 9 + custom HF id support; GLM excluded with reason.
- ✅ Agents researched incl. the Chat-vs-Responses-vs-Anthropic protocol
  matrix and the `/v1` duplication failure mode.

### §3 One-command cross-platform experience
- ✅ `install.sh` / `install.ps1` / `install.command` → `scripts/bootstrap.py`
  (venv install or run-from-source); also `pipx install .`.
- ✅ Wizard steps 1–9 (`cloudai wizard`): welcome/doctor → provider →
  official auth → machine+cost+explicit paid confirmation → remote env →
  model (fit-checked) → secured server → agents (backups) → dashboard.
  `b` goes back. **0.3.0: each step is a themed Rich screen** (banner card,
  step progress bar, provider/machine/model/agent tables, cost + review
  cards, spinners, styled error screen) via the new `ui.py` layer with an
  auto plain fallback (piped/`--plain`/`CLOUDAI_PLAIN=1`); rationale in
  ADR-004. *Verified by full scripted wizard runs through both backends on
  the mock provider (forced-terminal capture + plain), not a human TTY
  session — 🟡 final human polish pass remains.*
- ✅ Step 6 model picker: catalog list, `--tag` filters, HF search
  (`models search`), custom id, pre-download fit/disk check. Model files
  download **only** inside the remote script.

### §4 Architecture — ✅
Local CLI/agents ↔ SSH tunnel or authenticated localhost proxy ↔ remote
engine binding 127.0.0.1 only. No public raw ports; no raw SSH creds exposed.

### §5 Cost — ✅ (mechanisms) / 🚧 (live prices need your account)
Live price discovery (RunPod catalog, Vast search), estimates before
provisioning, budget caps, paid confirmation, stop/delete lifecycle,
stopped-storage warnings. Idle auto-shutdown: 🔲 (documented future work;
manual stop/delete shipped).

### §6 Security — ✅
Env→keyring→0600-file credential resolution with warnings; redacted logs;
TLS-by-transport (SSH/proxy patterns in `docs/SECURITY.md`); key-based SSH;
no hardcoded creds; argv-only subprocess (tunnel); config backups; localhost
invariants asserted in tests.

### §7 Software architecture — ✅ modular package (see `docs/ARCHITECTURE.md`)
CLI/wizard, provider adapters, provisioning flow, remote bootstrapper,
engine adapters, model registry, compatibility, endpoint (tunnel+proxy),
agent adapters, credentials, health, cost/lifecycle, config, doctor.

### §8 Build the actual project — ✅ MVP, stages:
1. ✅ Research → `RESEARCH.md`; architecture choices → ADRs 001–003.
2. ✅ Mock provider + mock engine + full offline E2E (49 tests incl. wizard UI).
3. 🟡 RunPod (v2 REST) + Vast.ai (REST) adapters — implemented vs official
   docs; **not yet run against real accounts** (no keys/budget provided).
4. 🟡 GCP/OCI/AWS guided adapters (auth detection + exact steps + quota
   truth + generated bootstrap). Full auto-provisioning 🔲 (needs
   per-account Terraform/CLI quota work — intentionally not faked).
5. ✅ First engine fully scripted: Ollama remote install/pull/systemd
   localhost unit + health check; vLLM/llama.cpp/SGLang/LM Studio command
   generators + reference compose files.
6. ✅ Agent integrations: OpenCode (merge), Aider (merge), Continue
   (merge/snippet), Codex (Responses-gated merge), Claude Code
   (Anthropic-gated, secret-safe default), Cline/Roo (guided).
7. ✅ Docs: README, ARCHITECTURE, SUPPORTED_MATRIX, TROUBLESHOOTING,
   SECURITY, ADRs, this status file.

### §9 Testing
- ✅ 49 automated tests (above), all offline. Mocked vs real clearly labelled.
- 🔲 Real-OS matrix (Windows/macOS execution): installers are thin and
  logic is OS-agnostic stdlib, but only Linux execution is verified here.
- 🚧 Real cloud E2E (provision → remote install → model pull → inference →
  real agent): blocked on user account/key/budget (below).

### §10 Deliverables
1 ✅ Source repo (this directory) · 2 ✅ one-command install · 3 ✅ wizard ·
4 🟡 offical-auth workflows (RunPod/Vast env keys; hyperscaler CLI logins —
never passwords in-app) · 5 🟡 automated provisioning (RunPod/Vast live-API;
hyperscalers guided) · 6 ✅ remote engine install script · 7 ✅ model
search/select · 8 ✅ cloud-side download (in remote script) · 9 ✅ secured
endpoint pattern (tunnel/proxy) · 10 ✅ agent integration · 11 ✅ lifecycle ·
12 ✅ cost estimator + guards · 13 ✅ diagnostics (`doctor`, probes) ·
14 ✅ automated tests · 15 ✅ setup docs · 16 ✅ troubleshooting ·
17 ✅ architecture docs/diagram · 18 ✅ supported matrix.

### §12 Success criteria
1 ✅ one command (Linux verified; Win/mac installers shipped, unexecuted) ·
2 ✅ wizard · 3 ✅ provider select · 4 🟡 official auth (needs your login) ·
5 🟡 provision (mock ✅ / real 🚧) · 6 ✅ remote install script ·
7 ✅ model id entry · 8 ✅ cloud download path · 9 ✅ server verify (mock ✅) ·
10 ✅ agent select · 11 ✅ agent auto-config (mock-verified) ·
12 🟡 real agent-on-laptop + cloud inference (needs step 5 real) · 13 ✅ CLI manage.

## Blockers — exact next actions for the owner (pick one)

**Fastest real-cloud proof (RunPod):**
1. Create account + scoped API key at runpod.io; `export RUNPOD_API_KEY=…`
2. `cloudai offers runpod --min-vram 24` (verify live prices)
3. `cloudai init --provider runpod --gpu 4090 --model qwen3-coder-30b-a3b-q4_k_m --context 16384 --engine ollama --agent opencode --budget-cap 150 --dry-run` (review)
4. Same without `--dry-run`, plus `--yes-paid` (this spends money — your call)
5. Run `examples/remote-setup.ollama.sh` on the pod (or `--ssh-host … --execute-remote` on re-run), tunnel, `test-endpoint`, launch OpenCode.

**Cheapest real GPU (Vast.ai):** add prepaid credits + SSH public key +
`VAST_API_KEY`, then `cloudai offers vast --min-vram 24` first (prices are
host-set and move).

**Free path:** OCI Always Free Arm VM (home region) + 7B Q4 CPU model —
expect slow tokens; it smoke-tests the pipeline for $0. GCP/AWS need paid
billing + GPU quota approval before any GPU exists (see RESEARCH.md).

**Never needed:** passwords in chat, keys pasted into configs, or model
files on your laptop.

## Remaining work (prioritised)

1. 🚧 Real-account E2E for RunPod + Vast (above) — the only unverified link.
2. 🔲 Hyperscaler provisioning via Terraform templates (post-quota) + OCI/GCP/AWS lifecycle via their CLIs.
3. 🔲 Idle auto-shutdown + cost alerts; tunnel supervision (systemd/launchd units).
4. 🔲 Windows/macOS execution pass; wizard arrow-key/mouse selection if ever needed (Rich numbered tables shipped in 0.3.0; Textual deferred per ADR-004).
5. 🔲 LiteLLM translator bundle for Chat-only endpoints → Codex/Claude Code.
6. 🔲 Live HF metadata (params/files/gating) in `models check` for custom ids.
7. 🔲 LocalAI engine adapter; GPU-family→engine auto-recommendation refinement.
