# Senior Engineering Audit — CloudForge

**Date:** 2026-12-28 · **Auditor:** independent senior-engineering review (ZCode session; subagent reviewers were cut short by provider quota — this audit is the lead's own direct review, all findings reproduced or read-verified at file:line)
**Audited ref:** `arena/2af269ae-cloudforge` @ `04764c6` ("Oracle eligibility correction"), 16 commits ahead of `main` @ `0de18ac`
**Environment:** Kali Linux x64, OpenSSH 10.6p2, Python 3.13.18 venv (`pytest` 8.x, `typer` 0.30.1, `rich`, `PyYAML`)

---

## 1. Executive verdict

CloudForge is an unusually honest codebase for its stage: a stdlib-only core (~10.5k LOC src, ~6.5k LOC tests, 31 test files) with truthful deployment states, a real SSH-transport test harness, strict free-tier classification, and cost guards that refuse paid provisioning before any create call. Documentation claims are consistently labelled (mock/simulated vs real) and no false "free GPU" claim was found.

However, **the headline claims are not currently reproducible on a modern machine**: the full suite is **red (2 failed, 274 passed, 20 skipped)** on Python 3.13/OpenSSH 10.6, GitHub `main` CI is **red**, and the development branch has **never** had a CI run on GitHub. The 20 silently-skipped tests include the entire "real SSH transport validated" suite. One security-relevant class of defect (unquoted user-controlled strings in remote shell commands) was confirmed by reading. The end-to-end product flow (Definition of Done: laptop → free remote machine → engine → model → tunnel → coding agent) remains **demonstrated only in simulation** — real-cloud E2E is honestly declared blocked on a user account, and stays blocked.

**Verdict: sound architecture, honest docs, real but fixable defects. Do not grow features until M0/M1 (below) make the suite green and the remote command surface injection-safe.**

## 2. Repository & Git state

- Official repo verified: `github.com/mishraxram/Cloudforge-`, remotes intact, `main` untouched, history linear (no force-pushes observed).
- Fresh persistent clone at `~/Projects/Cloudforge-` (primary workspace), dev branch checked out.
- **Checkpoint `e5c13ab` is unavailable** — not on GitHub (API: "No commit found", HTTP 422), not in either pre-existing local clone (`~/Cloudforge-` and nested `~/Cloudforge-/Cloudforge-`, both clean `main` clones), no bundle/patch found anywhere on disk, not in ZCode session history. Any work unique to that checkpoint must be considered **lost**; nothing in this audit assumes it.
- CI: latest `main` run (`0de18ac`) = **failure** — `all-green` failed because both macOS legs were **cancelled after ~65 min with zero steps executed** (runner queue starvation), all 11 executed legs green. The `arena/*` dev branch has **0 CI runs** (CI triggers only on `main`/`development` push and PRs) — the 16 newest commits were never CI-tested.
- Three dependabot PRs open (#7 release-action, #8 setup-python, #9 checkout).

## 3. Architecture assessment

**Strengths**
- Clean layering: CLI (`cli.py` argparse / `cloudforge_cli.py` Typer, which delegates to the same `cmd_*` handlers — `cloudforge_cli.py:77,109-240`) → setup flow / lifecycle services → provider & engine adapters → transport (`remote.py`, `tunnel.py`, `proxy.py`).
- Real seams: `RemoteExecutor` protocol (SSH + labelled `SimulatedRemote`), one `CloudProvider` ABC, per-engine adapters, per-agent adapters with backup→merge discipline.
- Explicit deployment state machine on `AppConfig.deployment_state` (`config.py:36-41`) with the critical invariant documented: `ready` only after a passing endpoint probe.
- Cost/safety gates before effects: `guard_paid` (`providers/base.py:286-320`), `guard_free_only`/`assert_free_only` (`free_tier.py:200+`, `providers/base.py:274-283`), budget caps with `math.isfinite` validation, exact-offer identity reuse.

**Weak spots**
- `cli.py` is a 1,384-line god-module holding most command handlers; acceptable now, extract command groups as it grows.
- `except Exception` appears 20× in `src/` (several are deliberate "optional dep missing" fallbacks, e.g. `credentials.py:57`, `wizard.py:289`; some genuinely swallow errors, e.g. `launcher.py:46,171-201`, `models_registry.py:296,357`) — needs triage into narrow catches.
- No lint/type/coverage tooling at all (no ruff/mypy/pytest-cov/pip-audit config).
- Protocol translation is absent by design (see P1-2).

## 4. Critical defects

| ID | Sev | Title | Evidence | Confidence | Fix |
|---|---|---|---|---|---|
| P1-1 | P1 | Bare non-TTY `cloudforge` crashes: `ModuleNotFoundError: No module named 'click'` | `cloudforge_cli.py:793` imports `click` directly; installed typer 0.30.1 no longer declares click (`site-packages/typer-0.30.1.dist-info/METADATA` has no click Requires-Dist; venv has no click). `--help` works (typer vendored path); the non-TTY `_home()` help path does not | **REPRODUCED** (`pytest tests/test_next_milestone.py::test_bare_cloudforge_non_tty_prints_help`) | Drop the direct `click` import — render help via typer's own API; add a regression test pinned to typer>=0.30 |
| P1-2 | P1 | No Chat→Responses/Anthropic translator: Codex CLI and Claude Code cannot work against Chat-only engines (classic Ollama) | `codex.py:3` ("`wire_api='chat'` was removed"); `claude_code.py` needs `/v1/messages`; proxy forwards `/v1/*` passthrough only (`proxy.py:156-160`); only the mock server speaks minimal Responses/Anthropic. Honestly gated (`setup_flow` protocol gating, `docs/ARCHITECTURE.md` protocol matrix) — but the master Definition of Done needs these two agents | CONFIRMED-BY-READING | Milestone M3: LiteLLM sidecar or a minimal in-proxy translator; keep gating truthful |
| P2-1 | P2 | SSH harness mis-parses `ssh-keyscan` output → **20 real-SSH tests silently skip** on modern OpenSSH | `tests/ssh_harness.py:161-171`: takes `scan.stdout.split()[1:3]` of the **first** line; OpenSSH 10.6 first prints `# 127.0.0.1:PORT SSH-2.0-...` banner line. Reproduced on loopback: fingerprint matches when the real key line is used | **REPRODUCED** | Filter `#` comment lines / select the `ssh-ed25519` key line; fail loudly instead of skipping when the scan parses but doesn't verify |
| P2-2 | P2 | User-controlled model ids / dest paths interpolated **unquoted** into remote shell commands | e.g. `engines/adapters.py:51` `f"ollama pull {tag}"`, `:83`, `:148,206,211,256,260` (`huggingface-cli download {hf_id} --local-dir {dest}`, `sha256sum {dest}/...`); executed through `SSHExecutor.run()` (remote default shell). No model-id validation exists anywhere (`cli.py`, `setup_flow.py`, `models_registry.py`). Model ids also arrive from the HF search API (`models_registry.py:293`) | CONFIRMED-BY-READING | `shlex.quote()` every interpolated value + strict id regex (`[A-Za-z0-9][A-Za-z0-9._/-]*`) at CLI entry; regression tests with hostile ids |
| P2-3 | P2 | Keyring failures silently fall back to plaintext file storage | `credentials.py:57-58, 91-92, 109-114` — `except Exception: pass` conflates "keyring not installed" with "keyring backend errored" | CONFIRMED-BY-READING | Catch import error separately; surface backend errors; keep 0600 file as explicit last resort |
| P2-4 | P2 | Repo self-contradiction on OpenCode schema: example is V1, adapter writes V2 | `examples/demo-opencode.json` (`provider`/`npm`/`options`) vs `agents/opencode.py:7-13` (V2 `providers`/`package`/`settings`/`env`) | CONFIRMED | Update the example to the V2 shape the adapter emits |
| P2-5 | P2 | GitHub CI red on `main`; dev branch never CI-tested | Run 52233429342 (`0de18ac`): 2 macOS legs cancelled at 65 min (0 steps) → `all-green` failure; `arena/*` branch: 0 runs | CONFIRMED (gh API) | Re-run/queue macOS (or pin `macos-14`), merge dependabot PRs, run CI on dev via draft PR |
| P2-6 | P2 | Packaging/tooling debt | `pyproject.toml` `cloudforge`/`dev` extras lack `click` (related to P1-1); typer bound `>=0.12` untested against current code; no ruff/mypy/coverage/pip-audit; CI matrix lacks Python 3.14 (laptop runs 3.14.11) | CONFIRMED-BY-READING | See roadmap M2 |
| P3 | P3 | (a) `doctor.py:47` reports missing `continue`/`cline`/`roo-code` binaries as `[ok]` (intentional for IDE extensions but label misleads); (b) codex agent described as "Muse binary" in doctor output; (c) engine installers use unpinned `curl … | sh` (`adapters.py:50,283`) — standard but unpinned upstream RCE-by-design | file:line above | CONFIRMED-BY-READING | (a/b) wording; (c) record pinned versions/checksums when adding M4 verification |

**No P0 found.** No secret leakage path, no paid-provisioning path reachable without explicit `--yes-paid` + budget-cap guards, no plaintext secrets in agent configs, no `StrictHostKeyChecking=no` path (rejected by construction, `tunnel.py:48-50`, `remote.py:109`).

## 5. Security findings

**Solid (verified at file:line):** proxy binds loopback and refuses non-local bind (`proxy.py:256-260`); constant-time token compare (`proxy.py:82`); 32 MiB body cap → 413 (`proxy.py:44,145-149`); inflight cap 8 → 503; upstream idle timeout; chunked-TE/duplicate-Content-Length rejection (regression-tested); argv-only subprocess everywhere (`remote.py:122-133`, `tunnel.py:60-78`, launcher); `StrictHostKeyChecking=no` rejected (`tunnel.py:48-50`); TOFU (`accept-new`) honestly never counted as verified — explicit fingerprint pin workflow; secrets: env → keyring → 0600-file with loud warning (`credentials.py:47-67`); agent configs get env-var *names*, never literals (`opencode.py` `env:[...]`, `codex.py` `env_key`, Claude Code secret-safe default `claude_code.py:50-70`); atomic config writes (`config.py:89-91`); timestamped backups before touching any agent config (`config.py:95-110`); mock server loopback default (`mock_server.py:210`); logs/errors redacted; `.gitignore` blocks `secrets.json`/`config.json`/generated agent configs.

**Risks:** P2-2 (remote shell interpolation) is the one real security-relevant defect; P2-3 (silent plaintext fallback); unpinned upstream installers (P3c). Trust boundary is otherwise clean: agents stay local, engines bind loopback on the remote, the only crossing is the tunnel.

## 6. Infrastructure limitations (free-tier truth)

- **Oracle Always Free — DOC-VERIFIED 2026-12-28** against official docs (docs.oracle.com Always Free page): A1 = 1,500 OCPU-h + 9,000 GB-h/mo (= 2 OCPU / 12 GB), Chuncheon excluded; E2.1.Micro ×2 = 1/8 OCPU, 1 GB; **no GPU**; 200 GB block pool; idle reclamation = 7-day p95 CPU<20% AND network<20% AND memory<20% (A1 only). Repo code/docs/fixtures match. Two sub-claims stay **UNVERIFIED**: the "halved from 4/24 GB in June 2026" history, and "signup requires payment-method verification / temporary authorization" (the official page does not state card requirements; the repo's conservative disclosure is the safe direction and is retained).
- **RunPod / Vast / ZeroGPU facts** are frozen as offline fixtures ("official docs fetched 2026-12-28") and classified honestly (PAID / PAID / shared-inference not-a-VM); not independently re-verified in this audit (reviewer capacity lost) — re-verification scheduled in M4.
- Billable ops (pod/instance/volume create-attach-delete) are **disabled and asserted to make zero HTTP calls** (tests: `test_provider_storage_contracts.py`); free-only gates refuse before provisioning.
- Real-cloud E2E remains **Blocked** by the zero-budget policy + no user tenancy — honestly labelled throughout (`docs/FREE_TIER.md` checklist is explicitly "not live-run").

## 7. Test evidence (actually executed)

| Check | Result |
|---|---|
| `python -m pytest tests -q` (py3.13.18, fresh venv `.[dev]`) | **2 failed, 274 passed, 20 skipped, 40.67 s** — log: `audit-logs/pytest-py313.txt` (workspace) |
| Failure 1 root cause | P1-1 (click import) — REPRODUCED |
| Failure 2 / 20 skips root cause | P2-1 (keyscan banner) — REPRODUCED via throwaway loopback sshd: correct-line fingerprint **matches** |
| Python 3.14 run | **Not completed** (venv build failure — `pygments` missing in test venv; environmental, not a code finding) |
| CLI smoke, isolated `HOME` | `cloudai --help` ✅ · `cloudai doctor` ✅ (no writes outside isolated HOME) · `cloudai providers --free-only` ✅ (Oracle disclosure rendered) · `cloudforge --help` ✅ · **bare `cloudforge` non-TTY = crash (P1-1)** |
| GitHub CI (`main` @ `0de18ac`) | failure (macOS legs cancelled); 11/11 executed legs green |
| Loopback sshd harness | starts, serves; seeding step broken (P2-1) |

## 8. Cross-platform status

Core is stdlib-only, no Python-3.11+-only syntax found (`tomllib`/`Self`/`except*` absent), `APPDATA` vs `XDG` handled (`credentials.py:26-30`), argv-only subprocess is Windows-safe. **Only Linux is execution-verified locally**; Windows/macOS rely on CI (currently red). sshd-dependent tests skip cleanly where sshd is unavailable — but see P2-1 (they also skip silently where it *is* available but the harness mis-parses).

## 9. Priority-ranked recommendations

1. **M0 — make the suite green everywhere** (P1-1, P2-1, CI rerun, dependabot merge, macOS queue).
2. **M1 — injection-safe remote surface** (P2-2: quoting + id validation + hostile-input regression tests) and P2-3/P2-4/P2-5 cleanups.
3. **M2 — engineering tooling** (ruff + mypy + coverage floor + pip-audit in CI; typer/click packaging fix; Python 3.14 leg; actions pinned to SHAs).
4. **M3 — protocol translation** (Codex Responses + Claude Code Anthropic against Chat-only engines) behind truthful gating.
5. **M4 — real-VM E2E proof** on a user-supplied free VM (existing OCI tenancy or any free box): fingerprint trust → engine install → remote model pull → tunnel → a *real* OpenCode session; record live evidence, update all labels.
6. **M5 — operations** (idle auto-shutdown, cost alerts, tunnel supervision units), doctor wording, installer pinning.

## 10. Exact next implementation milestone

**M0 "Green again"** — smallest verifiable step: (a) remove the `click` import in `cloudforge_cli.py:793` and make `test_bare_cloudforge_non_tty_prints_help` pass on typer 0.30; (b) fix `seed_known_hosts` line parsing in `tests/ssh_harness.py` so all 20 real-SSH tests run on OpenSSH 10.x; (c) full suite green locally (276+ passed, 0 failed); (d) open a PR from the dev branch to get a real CI run and merge dependabot bumps. Done when: suite green locally **and** GitHub CI green on the PR, without touching `main`.
