# Requirement Traceability — CloudForge

Maps requirements to implementation evidence. Status keys: **Implemented+tested** (code + passing automated test), **Implemented-unverified** (code exists; no automated/live proof), **Partial**, **Not implemented**, **Blocked** (needs user/external action). Original audit ref: `arena/2af269ae-cloudforge` @ `04764c6`, 2026-12-28; updated for 0.4.0 on 2026-12-30 (see §6).

## 0. Reference documents (master-task list)

| Document | Exists? | Notes |
|---|---|---|
| `CLOUDFORGE_CODING_AGENT_IMPLEMENTATION_BRIEF.md` | **MISSING** | never existed on any ref (`git log --all --name-only`) |
| `CLOUDFORGE_EXISTING_AGENTS_FIRST_IMPLEMENTATION.md` | **MISSING** | never existed on any ref |
| `PHASES_0_4_IMPLEMENTATION_REPORT.md` | **MISSING** | never existed on any ref |
| `CLOUDFORGE_FINAL_VERIFICATION.md` | **MISSING** | never existed on any ref |
| `IMPLEMENTATION_STATUS.md` | ✅ | primary status source, honestly labelled |
| `docs/IMPLEMENTATION_PLAN.md` | ✅ | findings audit + phases 1–4 with status markers |
| `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/FREE_TIER.md`, `docs/STORAGE_PROVIDERS.md`, `RESEARCH.md` | ✅ | consistent with code on spot checks |
| Checkpoint `e5c13ab` | **UNAVAILABLE** | not on GitHub (HTTP 422), not in any local clone/bundle/session history — treated as lost |

The four missing briefs are **recorded as never-existing**, not silently omitted. The in-repo spec (`docs/spec/CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md`) is used as the requirement source below.

## 1. Spec §12 Final success criteria (user journey)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | One-command install (Win/mac/Linux) | Implemented+tested | Shared `scripts/bootstrap.py`; `install.sh/.ps1/.command` local + piped modes; `tests/test_installer.py`; Linux local/piped installs exercised 2026-12-30; installer smoke job configured for Ubuntu/Windows/macOS in CI (`.github/workflows/ci.yml` `installer-smoke`; first run pending push) |
| 2 | Interactive wizard | Implemented+tested | `wizard.py` + scripted full-run tests (`test_ui.py`, mock provider); human-TTY polish open |
| 3 | Provider select | Implemented+tested | `providers/`, `cloudai providers` live output |
| 4 | Official auth | Implemented-unverified | env keys (RunPod/Vast), guided CLI auth (GCP/OCI/AWS); no real account exercised |
| 5 | Provision machine | **Partial** | mock ✅ tested; RunPod/Vast implemented vs docs, never run live; hyperscalers guided-only |
| 6 | Remote engine install | Implemented+tested (simulated) | `engines/lifecycle.py` over `RemoteExecutor`; real-SSH transport tested (harness bug P2-1 pending); real VM not exercised |
| 7 | Enter/select model id | Implemented+tested | catalog + HF search + custom id (`models_registry.py`) |
| 8 | Cloud-side model download | Implemented+tested (simulated) | `model_service.py` (remote gate → download → checksum); injection risk P2-2 open |
| 9 | Start+verify remote server | Implemented+tested (simulated) | serving report + probes (`health.py`), `ready` only after probe |
| 10–11 | Agent select + auto-config | Implemented+tested (mock) | adapters with backup→merge; OpenCode V2 write; protocol gating |
| 12 | Agent on laptop, inference in cloud | **Blocked** | needs real cloud VM (zero-budget policy + no tenancy). Laptop has opencode/codex/claude binaries for the eventual real test |
| 13 | Manage/stop/monitor from CLI | Implemented+tested (simulated) | `instances/storage/connect/costs/config/logs` command groups |

## 2. Spec §10 Deliverables (18)

1 Source repo ✅ · 2 one-command install ✅ (#1; local + CI smoke) · 3 wizard ✅ · 4 secure auth workflow ✅ (patterns; live 🟡) · 5 automated provisioning 🟡 (mock-tested; real adapters unverified) · 6 remote engine install ✅ (simulated) · 7 model search/select ✅ · 8 cloud-side download ✅ (simulated) · 9 secure remote API ✅ (tunnel/proxy + tests) · 10 agent integration ✅ (6 adapters; real-agent run 🟡) · 11 lifecycle controls ✅ · 12 cost monitoring ✅ (guards; idle-shutdown 🔲) · 13 diagnostics ✅ (`doctor`, probes) · 14 automated tests ✅ (31 files; currently 2 red — see audit) · 15 setup docs ✅ · 16 troubleshooting ✅ (`docs/TROUBLESHOOTING.md`) · 17 architecture diagram ✅ · 18 supported matrix ✅.

## 3. Spec §9 Testing requirements (16 items)

| Requirement | Status | Evidence |
|---|---|---|
| Cross-platform testing | Implemented+tested (CI) / Partial (local) | 0.4.0 CI matrix: Ubuntu py3.10–3.14, Windows py3.10/3.13, macOS 15 py3.10/3.13 + quality + installer smoke; 313 tests pass locally on Linux py3.12/3.14; real-cloud execution on Windows/macOS still unverified |
| Install / provider auth / discovery / provisioning / remote install / model download / startup / endpoint / streaming / agent integration / stop-restart / credentials / recovery / cleanup / backups / cost warnings | Implemented+tested (mocked/loopback) | `tests/test_e2e_mock.py`, `test_mock_workflow_e2e.py` (13-stage, `--fail-at`), `test_phase1_truthfulness.py`, `test_phase2_recovery.py`, `test_provider_contracts.py`, `test_review_fixes.py`, `test_agents.py`, `test_phase4_launch.py`, `test_free_tier.py` |
| Real localhost SSH tests | Implemented+tested | `tests/ssh_harness.py` + 20 tests — **currently skip on OpenSSH 10.6 (P2-1)** |
| Clearly distinguish mocked vs real | Implemented+tested | `docs/ARCHITECTURE.md` "Transport validation levels"; labels in tests |
| Failure cases with gaps | Partial | missing: model-download resume/disk-full, tunnel drop+reconnect under load, credential-migration failure, price drift beyond 5% mid-run |

## 4. Master-task product vision (8 capabilities)

1 Discover/auth providers ✅ · 2 discover genuinely free compute ✅ (free_tier model, Oracle DOC-VERIFIED 2026-12-28; ZeroGPU/Colab honestly excluded) · 3 remote engine install ✅ (simulated; 5 engines) · 4 model search/custom HF id ✅ · 5 remote weight download ✅ (simulated) · 6 secure SSH tunnels ✅ (fingerprint trust workflow; TOFU never "verified") · 7 connect local agents ✅ (OpenCode/Codex/Claude Code/Aider/Continue/Cline adapters; Codex+Claude Code need M3 translation vs Chat-only engines) · 8 unified CLI/TUI ✅ (two CLIs, delegating handlers).

**Master Definition of Done (laptop → free remote → engine → model → tunnel → agent session): NOT demonstrated end-to-end.** All evidence to date is mock/loopback; real-cloud leg is Blocked on a user-supplied free VM. This status is stated nowhere as complete — keep it that way until M4 produces live evidence.

## 5. Known gaps register (from audit)

P1-1 click crash · P1-2 no protocol translator · P2-1 SSH-harness skip · P2-2 remote-command quoting/validation · P2-3 keyring silent fallback · P2-4 V1/V2 example · P2-5 CI red/dev-never-tested · P2-6 tooling debt · e5c13ab lost. Full detail: `docs/SENIOR_ENGINEERING_AUDIT.md`.

## 6. 0.4.0 closure status (2026-12-30)

Closed from the audit register: **P1-1** (no direct `click` import; regression
covered), **P2-1** (harness parses key lines; 23 real-SSH tests run), **P2-2**
(strict model-id grammar + remote path validation), **P2-3** (keyring failures
surface), **P2-4** (V2 example), **P2-5** (CI matrix rebuilt + timeouts +
installer smoke; `all-green` gate configured — first run pending push), **P2-6**
(Ruff, Python 3.14 CI, PEP 639 metadata, SHA-pinned actions, installer tests;
`mypy`/`pip-audit`/coverage floor remain open). Still open: **P1-2** protocol
translator (M3), **M4** real-VM proof (needs account), upstream installer
pinning, and maintainer-only GitHub metadata/security settings. Full research:
`docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md`.
