# Implementation Roadmap — CloudForge

Sequenced from `docs/SENIOR_ENGINEERING_AUDIT.md` (2026-12-28). Each milestone ends with a verifiable gate. Zero-budget policy applies throughout: no paid provisioning, no paid APIs, no card-required signups; every "free" claim stays honest.

## M0 — Green again (P0 of the process, not of the code)

| Step | Change | Gate |
|---|---|---|
| 1 | `cloudforge_cli.py`: render non-TTY help without importing `click` (typer-native) | `test_bare_cloudforge_non_tty_prints_help` passes on typer 0.30.x |
| 2 | `tests/ssh_harness.py::seed_known_hosts`: parse only key lines (skip `#` banners, match keytype), and **fail loudly** if the scanned fingerprint does not verify | 20 real-SSH tests run (not skip) on OpenSSH ≥10; full suite green |
| 3 | PR from dev branch → CI run; merge dependabot #7/#8/#9; address macOS queue (pin runner or retry) | GitHub CI all-green on the PR; `main` untouched |

## M1 — Injection-safe remote surface + hardening cleanups

| Step | Change | Gate |
|---|---|---|
| 1 | `shlex.quote()` every user-derived value in `engines/adapters.py` + `model_service.py` remote commands; strict model-id regex at CLI entry | new tests: hostile model id / dest path (`; rm -rf`, `$()` , spaces) produce quoted-arg failure, not execution |
| 2 | `credentials.py`: distinguish keyring-missing vs keyring-error; surface backend failures | new test: fake failing keyring → loud message, plaintext fallback only when explicitly absent |
| 3 | Update `examples/demo-opencode.json` to the V2 shape | adapter round-trip test on the example file |
| 4 | Triage the 20 `except Exception` sites: narrow the catches that can hide real failures (start with `launcher.py`) | grep shows no bare silent swallows in launch/config paths |

## M2 — Engineering tooling & packaging

- `ruff` + `mypy` (strict on `providers/`, `remote.py`, `proxy.py`, `tunnel.py` first) + `pytest-cov` with a floor (start 60%) + `pip-audit` — all in CI.
- Fix packaging: decide typer support matrix (either pin tested range or remove the click dependency properly — same root as P1-1); declare `click` never needed at runtime.
- CI: add Python 3.14 leg; pin GitHub Actions by commit SHA; review `release.yml` (permissions, tag protection).
- Gate: all tooling green in CI on the dev PR.

## M3 — Protocol translation (Codex + Claude Code for real)

- Chat-only engines (classic Ollama) cannot serve `/v1/responses` or `/v1/messages`. Options: (a) LiteLLM sidecar on the remote, or (b) minimal in-proxy translator (proxy already models all three surfaces in the mock).
- Keep `compatibility.py`/`setup_flow` gating truthful: translate only what is verified; unknown stays unknown.
- Gate: mock E2E drives a fake Codex (Responses) and a fake Claude Code (Anthropic Messages, incl. tool_use/tool_result + SSE event sequence) through the tunnel; unit tests for tool-call delta reassembly and stop-reason mapping.

## M4 — Real-VM E2E proof (user-supplied free machine)

- Requires the user's existing free VM (e.g. OCI Always Free tenancy confirmed free of billing exposure) — CloudForge never creates accounts/instances (unchanged).
- Flow: `ssh fingerprint/trust` → `engine install` → `remote-model download/verify` → `tunnel` → **real OpenCode session** (installed at `~/.opencode/bin/opencode`) + real Codex/Claude Code once M3 lands.
- Re-verify frozen provider facts (RunPod/Vast/ZeroGPU fixtures) against official docs during this milestone.
- Gate: recorded transcript + updated evidence labels in `IMPLEMENTATION_STATUS.md`; **until then the master Definition of Done stays "not demonstrated"** — no label may change early.

## M5 — Operations & lifecycle polish

- Idle auto-shutdown + cost alerts (spec §5 future work), tunnel supervision (systemd user unit / launchd), `doctor` wording fixes (continue/cline "[ok]" semantics, "Muse" label), pinned/checksummed engine installers, Windows/macOS execution pass.

## Dependency notes

- M4 needs user action (tenancy confirmation); everything else is executable without any account.
- M3 is the largest design decision — present both translator options with a recommendation before implementing.
