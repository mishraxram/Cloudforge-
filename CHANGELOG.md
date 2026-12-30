# Changelog

All notable changes are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/) — `0.x` means APIs may still shift.

## [Unreleased]

_No unreleased changes yet._

## [0.4.0] — 2026-12-30

### Added
- **One-command installers for every desktop OS** (`install.sh`, `install.ps1`,
  `install.command` → shared `scripts/bootstrap.py`): local-checkout and
  remote (`curl … | bash`, `irm … | iex`) modes, isolated venv under the
  per-user data dir (`CLOUDFORGE_HOME` overrides), upgrade-in-place, guarded
  PATH block / user-PATH update (`--no-path`, `CLOUDFORGE_NO_MODIFY_PATH=1`),
  `--core` zero-dependency fallback, and CLI argument forwarding
  (`install.sh doctor`, `--version`). Piped mode supports `CLOUDFORGE_REPO`,
  `CLOUDFORGE_REF`, and `CLOUDFORGE_ARCHIVE_URL` for pinned/mirrored installs.
- `tests/test_installer.py` (offline bootstrap/argument/fallback/PATH/link
  tests) and `tests/test_packaging.py` (version, empty core deps, entry points,
  SPDX metadata).
- CI quality job: Ruff lint, Python/Bash/PowerShell syntax checks, sdist +
  wheel build, `twine check`, clean-venv wheel smoke with the `cloudforge`
  extra, both CLIs and `doctor`. CI installer-smoke job runs real local and
  piped/scriptblock installs on Ubuntu, Windows and macOS.
- Release workflow hardening: tag ↔ `pyproject.toml` version check, wheel
  smoke test, `SHA256SUMS`, GitHub Release assets. PyPI publishing remains
  unwired (no trusted-publishing credentials yet).
- Launch assets: `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1),
  `SUPPORT.md`, `CITATION.cff`, `.gitattributes`, issue-template config, and
  `docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md` (OSS benchmarks, competitor
  analysis, gap register, launch playbook).
- `ruff` configuration (`E4,E7,E9,F,I`, target py310), `pytest-cov`/`ruff`/
  `build` in `dev` extras, and Python 3.14 coverage in CI and package
  classifiers.

### Changed
- Package version `0.4.0`; PEP 639 metadata (`license = "MIT"`,
  `license-files = ["LICENSE"]`, setuptools ≥ 77), project URLs, keywords, and
  Python 3.10–3.14 classifiers.
- `README.md` rewritten around dated, verified-vs-pending status: accurate test
  count and install commands, honest PyPI/PyPI-pending wording, corrected
  agent labels, mock demo, real-cloud pilot path, protocol matrix and docs
  index.
- CI matrix rebuilt: Ubuntu 3.10–3.14, Windows 3.10/3.13, `macos-15`
  3.10/3.13 (two macOS legs instead of four), `fail-fast: false`, per-job
  `timeout-minutes`; actions pinned to verified full commit SHAs; `all-green`
  now aggregates tests, quality and installer smoke.
- `CONTRIBUTING.md` gate description updated; `IMPLEMENTATION_STATUS.md` and
  `docs/REQUIREMENT_TRACEABILITY.md` refreshed for the verified 0.4.0 state.
- Code-quality cleanup (Ruff baseline): import ordering/unused imports across
  `src/`, `tests/` and `scripts/`; semicolon-joined statements removed in
  `cli.py`; dead locals removed; Typer `ssh status` callback renamed
  `ssh_status` (command name unchanged) to remove an F811 collision; version
  tests now assert `cloudai_launcher.__version__`.

### Fixed
- `install.ps1` argument splatting and native-command error preference
  handling; local-checkout detection; piped/scriptblock mode no longer closes
  the caller's PowerShell host.
- Installer fallback now probes `import typer, rich` instead of trusting
  entry-point file existence, so a failed extras install recommends and
  launches `cloudai` rather than a broken branded command.
- Stale `0.3.0` version assertions in tests.

### Added (pre-0.4.0 unreleased work included in this release)
- **M0 milestone (2026-12-28): Suite green.** Fixed SSH harness keyscan parsing (P2-1) so all 23 real-SSH tests run on OpenSSH 10.x instead of silently skipping; replaced the direct `click` import with Typer-native help rendering so the bare non-TTY `cloudforge` help path works under typer 0.30 (P1-1 regression covered; no `click` dependency needed).
- **M1 milestone (2026-12-28): Injection-safe remote surface.** Model ids validated against a strict grammar before any remote command is built (`InvalidModelId`); remote destination paths validated with `_safe_remote_path` (`UnsafeRemoteInput`) — shell metacharacters rejected outright so `~` expansion keeps working; keyring backend failures now surface loudly instead of silently falling back to plaintext storage (P2-3); `examples/demo-opencode.json` updated to the V2 schema the adapter writes (P2-4). Full suite: **296 passed, 0 failed**.
- Senior engineering audit (2026-12-28): `docs/SENIOR_ENGINEERING_AUDIT.md`,
  `docs/IMPLEMENTATION_ROADMAP.md`, `docs/REQUIREMENT_TRACEABILITY.md`.
  Registered known issues with evidence: bare non-TTY `cloudforge` crashes
  under typer 0.30.1 (direct `click` import, `cloudforge_cli.py:793`);
  `tests/ssh_harness.py` mis-parses `ssh-keyscan` banner lines on
  OpenSSH 10.x (20 real-SSH tests silently skip); user-controlled model
  ids/paths interpolated unquoted into remote shell commands
  (`engines/adapters.py`); keyring failures silently fall back to
  plaintext storage (`credentials.py`); `examples/demo-opencode.json`
  still V1-shaped while the adapter writes V2; `main` CI red (macOS legs
  cancelled) and the dev branch has no CI runs. Oracle Always Free
  entitlement facts re-verified against official docs on 2026-12-28
  (2 OCPU/12 GB A1, no GPU, 200 GB pool, idle-reclamation p95 rules).

### Changed
- Oracle Always Free eligibility correction: category stays FREE WITH LIMITS, but the registry now carries explicit disclosure metadata (`payment_method_required`, `verification_authorization`, `signup_restrictions`, `resource_limits`, `eligibility_verified_at`). New-account signup requires payment-method verification (temporary authorization may occur), so under the zero-payment-method policy CloudForge no longer recommends creating a new Oracle account; an existing tenancy may be used only after confirming no paid resources / no outstanding billing exposure. Disclosure surfaces in `providers` output, the `init --free-only` step record, `assert_free_only` evidence, and OCI guidance (which no longer suggests account creation). Added an end-to-end deployment checklist for an existing free Linux VM to `docs/FREE_TIER.md` (SSH fingerprint verification → engine bootstrap → remote model download → inference test → secure tunnel → OpenCode).

### Added
- Free-only cloud discovery (`docs/FREE_TIER.md`): provider free-tier capability/eligibility model with FREE / FREE WITH LIMITS / TRIAL-CREDIT / PAID / EXCLUDED categories (`free_tier.py`, mirrored on `ProviderInfo.free_category`); strict `--free-only` policy on `init`/`providers` (both CLIs) refusing paid/trial/excluded/unknown providers, priced offers, and paid storage before provisioning; Oracle Always Free guided onboarding (home region, A1 capacity retries without PAYG upgrade, idle-reclamation warning, 200 GB pool); ARM64-aware engine architecture declarations (Ollama/llama.cpp/vLLM have ARM64 builds; SGLang experimental, LM Studio llmster ARM64 unverified) + `models recommend --arch`; HF ZeroGPU evaluated as shared-inference (not an SSH VM), Google Colab explicitly EXCLUDED. Offline fixtures from official docs (2026-12-28) in `tests/fixtures/`.
- SSH host-key trust workflow (security review): `ssh fingerprint|trust|status` on both CLIs. `accept-new` is trust-on-first-use ONLY and never counts as verified; a host is VERIFIED only after out-of-band SHA256 fingerprint comparison and explicit pinning (`tunnel.trust_host` + verified registry). Mode alias `verified` -> OpenSSH `yes` enforced against the pin file (executor auto-upgrades verified hosts); mismatched fingerprints and different-key re-pins are refused. Inference remains loopback-only by default.

### Added
- Real SSH transport validation: hermetic localhost-sshd harness (`tests/ssh_harness.py`) + integration tests for execution/exit-codes/UTF-8/timeout/quoting/host-key onboarding & mismatch/recovery, and real `-L` tunnel tests (auth, forwarding, fake agent through tunnel, termination cleanup). Inference behind the tunnel stays the mock server — labelled as such.
- `SSHExecutor`/`build_tunnel_command`: explicit `known_hosts_file` pinning; `StrictHostKeyChecking=no` rejected by construction (ask/yes/accept-new only); BatchMode option (fail-closed `ask` for automation).

### Changed
- Provider storage: RunPod network-volume + Vast local-volume READ-ONLY listing implemented from documented API shapes (offline fixtures); RunPod estimate uses documented $0.09/GB/mo STANDARD rate. Create/attach/detach/delete remain disabled (zero HTTP calls) pending live-verification gate — see `docs/STORAGE_PROVIDERS.md`.

### Added
- Remote engine + model lifecycle (mock-first): `RemoteExecutor` (SSH with host-key checking always on + labelled `SimulatedRemote`), engine install/start/stop/restart/health/version/models/logs/diagnose, model resource gate → download to remote persistent storage → checksum verify → remove/reload/inspect. Verified-evidence reporting only.
- `health.serving_report`: Chat Completions / Responses / Anthropic Messages results kept strictly separate with per-agent compatibility.
- CLI: `engine …`, `remote-model …`, `mock-lifecycle` (13-stage mock E2E with `--fail-at` injection), `init --simulate-remote/--remote-dest` on both entry points.
- Wizard step 5: persistent-storage GB + purpose selection flowing into setup config.

### Changed
- Subprocess text decoding pinned to UTF-8/`replace` (Windows locale safety); lifecycle services shared by wizard/CLI/setup_flow.

### Added
- Provider-neutral persistent-storage abstraction (mock-backed; real adapters honestly unsupported): volumes survive compute deletion, delete requires explicit confirm. `init --persistent-storage-gb/--storage-purpose`.
- Command groups both CLIs: `instances list/show`, `storage list/create/delete`, `connect status/test`, `costs estimate/usage`, `config show` (redacted), `logs` (redacted).

### Changed
- Credential migration: `CLOUDFORGE_API_KEY` preferred, legacy `ASTRA_CLOUD_API_KEY` honoured (dual-export snippets; new configs write preferred name).
- Atomic `config.json` writes; bounded 429/5xx retries for provider reads only (creates never retried); provider error bodies redacted.
- `run --dry-run`/`--print-env`: full guards + probe, redacted launch plan, executes nothing.

### Added

- Post-review fixes (commit `0eec511`): RunPod GPU/pod IDs URL-encoded in
  paths with exact identity validation; RunPod price revalidation on both
  lookup paths (missing price rejected, >5% drift stops create); monetary
  inputs validated with `math.isfinite` — NaN/Inf/negative/unknown prices
  and caps rejected, zero price from a paid provider treated as unknown;
  proxy rejects chunked `Transfer-Encoding` and duplicate
  `Content-Length` before reading bodies and handles mid-stream upstream
  timeouts/disconnects; instance reuse requires exact provider+offer-id
  match (legacy missing offer id is not a match), stopped instances are
  started+verified or reuse refused, and superseded instances are
  preserved in `config.previous_instance_ids` (never silently orphaned).
- Next milestone: `models inspect` on both CLIs (sourced catalog metadata;
  custom HF ids resolved via the official HF API with revision/license/
  architecture/safetensors totals — unverified estimates labelled);
  compatibility output now separates `model_available`,
  `hardware_fit_estimated`, `hardware_fit_verified`,
  `agent_protocol_compatible`, `tool_calling_verified`; explicit provider
  `capabilities` (offers/provisioning/ssh/lifecycle/storage/billing/
  snapshots/idempotency) declared per provider and shown by `providers`;
  bare `cloudforge` on a TTY runs doctor checks then the wizard (non-TTY
  prints help, exit 0); `version` subcommand on both CLIs; new
  `docs/CLI.md`. Zero-cost: everything mock/offline-testable, no cloud
  provisioning.

- Phase 3 branded `cloudforge` CLI (Typer, optional `cloudforge` extra):
  same handlers/guards/exit codes as `cloudai` (argparse, unchanged);
  core stays stdlib-only, missing-extra path exits 2 with install hint.
- Phase 4 existing-agent launch: `cloudai run <agent> -- …` /
  `cloudforge run <agent> -- …` launch the user's EXISTING agent binary
  only against a `ready` deployment + fresh probe, forward argv after
  `--` unchanged (list argv, never a shell), propagate exit codes
  (signal → 128+N) and forward SIGINT/SIGTERM, always terminate a
  session SSH tunnel. OpenCode adapter now writes the current V2
  `providers` schema (`package`/`settings`/`env`), migrates simple
  legacy V1 entries reversibly (timestamped backup; restore to roll
  back), and leaves non-migratable entries untouched in the legacy
  block. setup_flow protocol-gates Codex (Responses) and Claude Code
  (Anthropic Messages) before configuring them — gated-out agents are
  skipped with an explicit reason; `failed` is never `ready`.

- Phase 1 truthful deployment (see `docs/IMPLEMENTATION_PLAN.md`):
  explicit deployment state machine (`planned → … → ready/failed`)
  persisted in config/dashboard; `ready` requires a real endpoint probe
  and agents are configured only against a `ready` deployment; exact
  offer identity (Vast offer id / RunPod catalog GPU-type id) is carried
  from review to create and revalidated immediately before provisioning
  (drift/vanish stops the create — no silent substitution); cost
  estimates break down compute/storage/network/unknowns and state that
  the budget cap is a client-side estimate ceiling, not a provider
  invoice limit; a finite budget cap is now required for paid
  provisioning (advanced `--allow-uncapped-budget` opt-in prints a
  warning); SSH/tunnel host-key checking is never disabled
  (`StrictHostKeyChecking=ask` + connect timeout + keepalives);
  `cloudai status` shows deployment state; `init` exits non-zero on
  `failed`. RunPod adapter fixes: catalog `id` used for pod creation
  (display name is not an API id), v2 `cost` field, unified
  `/pods/{id}/action` lifecycle. 14 new regression tests (63 total).
- Phase 2 provider/storage/model correctness (see
  `docs/IMPLEMENTATION_PLAN.md` §0.4): proxy hardening — constant-time
  token comparison, request-body cap (413), malformed Content-Length
  rejection (400), concurrency cap (503), upstream idle timeout (502),
  SSE streaming with clean client-disconnect handling, graceful
  shutdown, CLI flags `--max-body-mb/--upstream-timeout/--max-inflight`;
  sanitized RunPod/Vast contract fixtures + tests (malformed, missing
  fields, HTTP 429, expired quotes; doc URLs/dates in
  `tests/fixtures/README.md`); per-field spec provenance
  (provider-reported vs estimated vs unknown) and quote timestamps
  recorded through config/dashboard, with a 600s quote TTL enforced
  before provisioning; duplicate-prevention instance reuse on re-runs
  (`--new-instance` forces fresh) so interrupted deployments recover on
  the same instance; mock `delete()` of unknown instances now errors.
  31 new tests (94 total).

- Branch workflow: `all-green` CI gate job (single required status check
  aggregating the full test matrix + shell-syntax), `development`
  integration branch in the CI triggers, `scripts/setup_protection.sh`
  (one-time, idempotent maintainer script that creates `development` and
  enables `main` branch protection: PR required, strict + `all-green`
  checks, no force-push/deletion), and the workflow documented in
  `CONTRIBUTING.md#branch--merging-workflow`.
- Brand identity: committed CloudForge logo (mark + light/dark wordmark
  lockups in `assets/`), a 1280×640 GitHub social-preview image and a
  wizard screenshot for the README hero, all generated reproducibly by
  `scripts/brand_images.py` (see `assets/README.md` for usage + the
  one-time social-preview upload steps).
- Production hygiene: `.github/CODEOWNERS`, Dependabot (pip + GitHub
  Actions, weekly), tag-triggered release workflow
  (`.github/workflows/release.yml`: build sdist/wheel → smoke-test →
  attach to a GitHub Release), and `.editorconfig`.

### Changed

- README hero redesigned (theme-aware logo, 5-badge row incl. live release
  badge, wizard screenshot above the fold, contents list).

## [0.3.0] — 2026-12-28

Interactive wizard UI overhaul (ADR-004): every setup step is now a themed
terminal screen instead of plain prompts.

### Added

- `ui.py` terminal-UI layer with two backends behind one interface:
  **RichUI** (banner card, per-step progress bar, styled tables for
  providers/machines/models/agents, cost + review cards, spinners around
  provider/provisioning calls, styled error screen) and **PlainUI**
  (dependency-free numbered prompts). Auto-selection: Rich when installed
  (`.[tui]` extra) and stdout is a TTY; plain when piped, `TERM=dumb`,
  `CLOUDAI_PLAIN=1`, or `cloudai wizard --plain` (new flag).
- `tui` optional extra (`rich>=13.7`); core remains stdlib-only.
- 11 new tests (`tests/test_ui.py` + CLI flag): backend logic, Rich
  rendering via forced-terminal capture, and full scripted wizard runs on
  the mock provider through **both** backends — 49 tests total.

### Fixed (found by exercising the wizard end-to-end)

- Mock-provider wizard crashed at the final step on the paid guard; the
  wizard now treats the simulator as pre-confirmed (CLI `init` stays
  strict) and, more importantly, setup failures render a styled error
  screen with next steps instead of a raw traceback.
- Step 4 now warns immediately when the machine estimate exceeds the
  budget cap (previously only failed at the final run).
- Non-numeric budget/hours answers crashed the wizard; numeric prompts
  now retry with a warning (`ask_float`).
- Step 6's VRAM default now reflects the machine picked at step 4.

### Changed

- Package attribution cleaned up: `pyproject.toml` author is now the sole
  maintainer, and a `.mailmap` unifies the maintainer's commit identities
  so contributor listings show a single contributor.

## [0.2.0] — 2026-12-28

Hardening + correctness pass over the 0.1.0 MVP, plus refreshed Dec-2026
catalog data (RunPod API v2 pricing, Ollama 0.40 / vLLM 0.35, model releases).

### Added
- Model catalog: **Devstral Small 2 24B** (Apache-2.0; replaces the ambiguous
  "devstral-small-24b" entry that pointed at the older modified-license
  artifact) and **Qwen3-Coder-Next 80B/3B MoE** for 48 GB-class GPUs.
- CI: GitHub Actions matrix (Linux/Windows/macOS × Python 3.10–3.13) plus a
  shell-syntax job over the shipped/generated remote scripts.
- `CONTRIBUTING.md`, `SECURITY.md`, issue/PR templates, this changelog.

### Fixed
- `cloudai init` failed hard when a model didn't fit the chosen GPU at the
  requested context (e.g. Qwen3-Coder-30B on a 24 GB RTX 4090 at 32K ctx).
  Setup now retries at 16K/8K/4K context and records a loud
  `context-reduced` step instead of erroring out.
- `cloudai init --local-port` was accepted but silently ignored (never
  plumbed into `SetupRequest`); agents now get the requested port.
- `cloudai agents configure …` crashed on first use: the subparser never
  defined `--config-dir`, referenced an undefined `--local-port`, and passed
  `local_port=` to adapters that don't accept it. Added a regression test.
- OpenCode warning referenced a non-existent `cloudai agents test` command;
  now points at `cloudai test-endpoint`.

### Changed
- Root README rewritten (badges, architecture diagram, honest free-tier and
  agent-protocol matrices, mock demo + RunPod quickstarts).
- Regenerated `examples/` artifacts with 0.2.0 (demo dashboard + remote
  setup script + OpenCode config with env-ref key only).

## [0.1.0] — 2026-12-28

Initial MVP implementing `docs/spec/CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md`:

- Cross-platform CLI (`cloudai`), 9-step interactive wizard, non-interactive
  `init`, `doctor` diagnostics.
- Provider adapters: **mock** (offline simulator), **RunPod** (REST API v2),
  **Vast.ai** (REST), **GCP/OCI/AWS** (guided: auth detection + steps +
  generated bootstrap). Paid provisioning guarded by `--yes-paid` + budget cap.
- Inference engines: Ollama, vLLM, llama.cpp, SGLang, LM Studio (llmster
  headless, experimental), plus a local **mock inference server** test double.
- Curated model catalog (8 models) with KV-cache-aware VRAM checks, custom
  Hugging Face ids, HF search.
- Coding-agent adapters: OpenCode, Aider, Continue, Cline, Roo Code, Codex,
  Claude Code — backup + merge, env-ref secrets, protocol probes.
- Secure transport: SSH tunnel builder + authenticated localhost proxy.
- 37 offline tests (units + mock end-to-end). See `IMPLEMENTATION_STATUS.md`
  for the verified-vs-pending breakdown; real-cloud E2E awaits a user account.
