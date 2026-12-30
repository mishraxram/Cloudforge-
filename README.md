<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
  <img src="assets/logo-light.svg" alt="CloudForge — CloudAI Launcher logo" width="540">
</picture>

**Run open-weight coding models on cloud GPUs. Drive them from coding agents on your laptop.**
**The model lives in the cloud. Your laptop stays light.**

[![CI](https://github.com/mishraxram/Cloudforge-/actions/workflows/ci.yml/badge.svg)](https://github.com/mishraxram/Cloudforge-/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mishraxram/Cloudforge-?label=release)](https://github.com/mishraxram/Cloudforge-/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10–3.14](https://img.shields.io/badge/python-3.10%E2%80%933.14-blue.svg)](pyproject.toml)
[![Status: beta](https://img.shields.io/badge/status-beta-orange.svg)](IMPLEMENTATION_STATUS.md)

[Quickstart](#quickstart) · [What's supported](#whats-supported) · [Commands](#commands) · [Testing](#testing) · [Docs](#documentation) · [Research](docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md)

<img src="assets/wizard-demo.png" alt="CloudForge interactive terminal wizard: provider selection, cost estimate, model fit check, and a completed setup" width="860">

</div>

> **One command installs CloudForge in an isolated environment. One wizard walks you from
> cloud account → GPU machine → model download → secured endpoint → configured coding agent.**
> Large models are downloaded **onto the cloud machine, never onto your laptop**. Paid resources
> are never created without your explicit confirmation and a budget cap. Inference ports are
> never exposed raw to the internet — access goes through an SSH tunnel or an authenticated
> localhost proxy.

## Honest status (v0.4.0 · 2026-12-30)

CloudForge is **beta**. We label what is verified separately from what is implemented but not
yet proven live:

| Capability | Status |
|---|---|
| Offline mock workflow: provider → GPU → model fit → endpoint probe → agent merge → launch | ✅ **Tested** end-to-end against the mock provider and loopback mock engine |
| One-command installers (`install.sh`, `install.ps1`, `install.command`) | ✅ **Tested** locally on Linux (local + piped installs, core + extras); real installer smoke is configured for Ubuntu, Windows and macOS in CI. Upgrades reuse the same isolated venv |
| Real SSH transport and `-L` tunnels | ✅ **Tested** against a real local OpenSSH daemon on loopback (no cloud needed) |
| RunPod / Vast.ai provisioning and lifecycle | 🟡 **Implemented against documented APIs**, contract-tested offline; **not yet live-proven** with a paid account in this repo |
| Full real-cloud session: rented GPU → remote engine → model download → tunnel → real agent | 🟡 **Not yet demonstrated end-to-end** (zero-budget project policy; requires a real VM/GPU account) |
| Codex CLI / Claude Code against Chat-only engines | ❌ **No protocol translator yet** — the launcher probes the endpoint and gates configuration honestly |
| PyPI package | ❌ **Not published yet** — use the installers or the GitHub Release wheel/sdist |

Full evidence and blockers: [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md). Launch
methodology, benchmarks, and competitor analysis: [`docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md`](docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md).

---

## Why this exists

Coding agents (OpenCode, Aider, Continue, Cline, Codex, Claude Code…) are only as good as the
model behind them — but running a 30B-parameter coder locally means a big GPU and multi-GB
downloads on *your* machine. CloudForge flips that: pick a cloud GPU, provision it with a
budget guard, pull the model there, and point your existing local coding agents at it. Your
laptop only runs the agent; the heavy lifting happens remotely.

```text
┌──────────────────────────── Your computer ────────────────────────────┐
│  cloudforge / cloudai CLI ── wizard · init · status · lifecycle      │
│  Coding agents: OpenCode · Aider · Continue · Cline · Roo · Codex ·   │
│                 Claude Code                                           │
│       │  OpenAI-compatible API  (http://127.0.0.1:11434/v1)            │
│       ▼  SSH tunnel  or  authenticated localhost proxy                 │
└───────┼───────────────────────────────────────────────────────────────┘
        │  encrypted, key-based SSH — inference port bound to 127.0.0.1 only
┌───────▼────────────────────── Cloud machine ──────────────────────────┐
│  GPU VM (RunPod / Vast.ai / your own)                                 │
│  Inference engine: Ollama · vLLM · llama.cpp · SGLang · LM Studio     │
│  Model weights on persistent cloud disk (downloaded THERE, not here)  │
└───────────────────────────────────────────────────────────────────────┘
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/SECURITY.md`](docs/SECURITY.md).

---

## Quickstart

### Install (Linux, macOS, Windows)

**Linux / macOS**

```bash
curl -fsSL https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.sh | bash
```

**Windows (PowerShell 5.1+)**

```powershell
irm https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.ps1 | iex
```

Or from a clone: `./install.sh` on Linux/macOS, `.\install.ps1` on Windows.

What the installer does:

- Requires **Python 3.10+** (no admin rights; it creates an isolated virtual environment under
  `~/.local/share/cloudai-launcher` on Linux, `~/Library/Application Support/cloudai-launcher`
  on macOS, or `%LOCALAPPDATA%\cloudai-launcher` on Windows — override with `CLOUDFORGE_HOME`).
- Installs the branded `cloudforge` CLI (Typer + Rich) and exposes `cloudforge`/`cloudai` on
  PATH via `~/.local/bin` symlinks on Unix or the user PATH on Windows.
- Re-running **upgrades in place**; piped installs download a fresh repository archive.
- Never asks for cloud API keys or provisions anything.
- Options: `--core` (zero-dependency `cloudai` only), `--no-path`, `--extras cloudforge`.
- Pin a release with `CLOUDFORGE_REF` (branch, tag, or commit):

```bash
curl -fsSL https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.sh \
  | CLOUDFORGE_REF=v0.4.0 bash
```

Open a new terminal (or source the shell file the installer mentions), then run:

```bash
cloudforge doctor      # local readiness check
cloudforge wizard      # interactive 9-step setup
```

Prefer managing Python yourself? The core is standard-library only, so `cloudai` works without
the UI extras. From a clone: `pipx install ".[cloudforge]"` (or `python -m pip install
".[cloudforge]"`). The package is not yet on PyPI.

### The wizard — a designed screen for every step

`cloudforge wizard` (same engine as `cloudai wizard`) opens a themed terminal UI (Rich): a
banner card, per-step progress, tables for providers/machines/models/agents, a cost card
*before* any confirmation, and a final dashboard. Piped output or `--plain` uses numbered
prompts; `b` goes back and `Ctrl-C` exits safely. Design notes:
[`docs/ADR-004-rich-wizard-ui.md`](docs/ADR-004-rich-wizard-ui.md).

### Try it right now — zero cloud, zero cost (mock demo)

Terminal 1:

```bash
cloudai serve-mock --model qwen3-coder-30b-a3b-q4_k_m --port 11435
```

Terminal 2:

```bash
cloudai init --provider mock --engine mock \
  --model qwen3-coder-30b-a3b-q4_k_m --gpu 4090 \
  --agent opencode --yes-paid --budget-cap 500 --local-port 11435

cloudai test-endpoint --base-url http://127.0.0.1:11435/v1 \
  --model qwen3-coder-30b-a3b-q4_k_m --tool-probe --responses-probe --anthropic-probe
cloudai status
```

`init` probes the endpoint for real: with `serve-mock` running it reaches state `ready` and
merges an OpenCode config (with a timestamped backup, env-ref key only). Without a live engine
it stops at `instance_created`, prints `probe-failed`, and does **not** touch agent configs.

### Fastest real-cloud path (RunPod — implemented, live proof pending)

1. Create a RunPod account and a scoped API key (Settings → API Keys). Never paste it into chat.
2. `export RUNPOD_API_KEY=…`
3. `cloudai offers runpod --min-vram 24` — live catalog prices for your account.
4. Review the plan first:

   ```bash
   cloudai init --provider runpod --gpu 4090 --model qwen3-coder-30b-a3b-q4_k_m \
     --context 16384 --engine ollama --agent opencode --budget-cap 150 --dry-run
   ```

5. Drop `--dry-run` and add `--yes-paid` to provision. Run the generated `remote-setup.sh` on
   the pod (or re-run with `--ssh-host … --execute-remote`), open the tunnel (`cloudai tunnel
   --host <pod-host>`), verify with `test-endpoint`, and launch an agent.

> Real RunPod/Vast provisioning is implemented against their documented APIs but has not been
> exercised against a live paid account in this repository. Treat the first run as a supervised
> pilot, verify the `--dry-run` plan, and keep a finite `--budget-cap`.

Walkthroughs and fixes: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) ·
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).

---

## What's supported

| Area | Supported in 0.4.0 |
|---|---|
| **Providers** | RunPod (REST API v2, full lifecycle) · Vast.ai (REST, full lifecycle) · GCP / OCI / AWS (guided: auth detection + exact steps + generated bootstrap) · **mock** offline simulator |
| **Engines** | Ollama (default) · vLLM · llama.cpp · SGLang · LM Studio `llmster` (experimental headless) · mock test double |
| **Models** | Curated catalog of 9 coding/reasoning/agent models + any Hugging Face id + HF search |
| **Agents** | OpenCode, Aider, Continue, Cline, Roo Code, Codex CLI, Claude Code (with protocol gates where required) |
| **Transport** | SSH tunnel (localhost-only) or authenticated local proxy (upstream key never reaches agent configs) |

### Model catalog (checked Dec 2026 — see [`RESEARCH.md`](RESEARCH.md))

| Model | Params | Q4 size | Context | License | Notes |
|---|---|---|---|---|---|
| Qwen3-Coder-Next | 80B / 3B active | ~44 GB | 256K | Apache-2.0 | Strongest single-card coder; needs a 48 GB GPU |
| Qwen3-Coder 30B-A3B | 30.5B / 3.3B active | ~17 GB | 256K | Apache-2.0 | Default pick on a 24 GB GPU at ≤16K ctx |
| Devstral Small 2 | 24B dense | ~14 GB | 256K | Apache-2.0 | Agentic specialist |
| Qwen2.5-Coder 32B / 14B / 7B | dense | 19 / 9 / 4.7 GB | 128K | Apache-2.0 | Steadier small-context options; 7B runs on CPU |
| DeepSeek-R1-Distill-Qwen 32B | 32B | ~19 GB | 128K | MIT-ish* | Reasoning model; verbose, slower TTFT |
| gpt-oss-20b | 21B / 3.6B active | ~12 GB | 128K | Apache-2.0 | Strong tool calling per GB |
| Qwen3 30B-A3B (general) | 30.5B / 3.3B active | ~17 GB | 256K | Apache-2.0 | General/reasoning sibling of the Coder |

\* Always re-check the exact repo license/gating on Hugging Face. `cloudai models check <id>
--vram 24` checks KV-cache-aware fit before you download anything anywhere.

### Honest free-tier notes (Dec 2026)

- **No provider offers a permanent free GPU tier for this workload.** GCP/AWS GPU free trials
  exist, but fresh accounts start with zero GPU quota and need billing + approval.
- **OCI Always Free** gives an Arm CPU VM (no GPU) — usable for a 7B Q4 smoke test at $0 only
  with an existing tenancy; new signup requires payment-method verification.
- RunPod/Vast are pay-per-second; budget caps + `--yes-paid` guard every create call.

### Agent protocol matrix (the part everyone gets wrong)

| Agent | Wire protocol needed | This launcher |
|---|---|---|
| OpenCode, Aider, Continue, Cline, Roo Code | OpenAI Chat Completions | ✅ Works with every engine |
| Codex CLI | OpenAI **Responses** API | ⚠️ Probed first and gated; verified endpoints include recent vLLM, llama.cpp, SGLang, and the mock server |
| Claude Code | **Anthropic Messages** API | ⚠️ Probed first and gated; verified endpoints include vLLM/llama-server and the mock server |

`cloudai test-endpoint --tool-probe --responses-probe --anthropic-probe` verifies each protocol
against your live endpoint before you configure anything. Chat-only engines are never silently
configured for Codex or Claude Code.

---

## Commands

Both `cloudforge` (branded Typer/Rich CLI) and `cloudai` (stdlib-only argparse CLI) delegate
to the same handlers and guards. Use whichever your install provides.

```bash
cloudforge wizard                 # interactive steps 1–9
cloudforge doctor                 # local readiness + provider/agent visibility
cloudforge providers              # honest provider comparison
cloudai offers runpod             # live GPU offers + prices (needs provider auth)
cloudai models list|search|check|recommend
cloudai engines                   # engine comparison
cloudai agents list|configure     # backup + merge, no literal secrets
cloudai init --help               # non-interactive setup
cloudai bootstrap-script          # generate the remote setup script only
cloudai test-endpoint …           # verify /models, chat, streaming, tool calls, protocols
cloudai tunnel|proxy              # secure local access to the remote engine
cloudai status|start|stop|delete  # deployment lifecycle
```

Full reference: [`docs/CLI.md`](docs/CLI.md).

## Testing

```bash
python -m pip install -e ".[dev]"
python -m pytest tests -q        # 313 offline tests (units, mock E2E, real loopback SSH, installer logic)
python -m ruff check src tests scripts
```

Mocked tests are labelled; nothing in the suite touches a real cloud account, real paid
resources, or the network. The real-SSH tests start a throwaway loopback `sshd` with test-only
keys and skip cleanly where OpenSSH is unavailable. CI (`.github/workflows/ci.yml`) is configured to cover:

- **Tests:** Ubuntu × Python 3.10–3.14, Windows × Python 3.10/3.13, macOS 15 × Python 3.10/3.13
- **Quality:** Ruff, Python/Bash/PowerShell syntax, sdist + wheel build, Twine metadata check,
  and a clean-venv wheel smoke test with the `cloudforge` extra
- **Installer smoke:** local and piped/scriptblock installs on Ubuntu, Windows, and macOS
- **Release:** tag verification, checksums (`SHA256SUMS`), wheel smoke test, and GitHub Release assets

See [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) for exactly what is verified versus
implemented-but-awaiting-a-real-account.

## Safety model (non-negotiables)

- 🔒 **Never** provision paid resources without `--yes-paid` (or explicit wizard confirmation)
  **and** a finite budget cap check.
- 🔒 Inference engines bind `127.0.0.1` on the remote — public access only via SSH tunnel or
  authenticated proxy. Raw Ollama has *no auth*; exposed instances are routinely scanned.
- 🔒 Secrets resolve env → OS keyring → `0600` file (with loud warnings). Agent configs get
  `{env:…}` references, never literal keys. Existing agent configs are backed up before merges.
- 🔒 Models download on the **remote** machine only. The local tool refuses non-localhost proxy
  binds without an explicit exposure acknowledgement.

## Documentation

| Doc | What |
|---|---|
| [`docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md`](docs/DEEP_RESEARCH_LAUNCH_2026-12-30.md) | Launch research, OSS benchmarks, competitor/GAP analysis, prioritized actions |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Design, components, data flow |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Threat model + credential handling |
| [`docs/SUPPORTED_MATRIX.md`](docs/SUPPORTED_MATRIX.md) | Providers × engines × agents × protocols |
| [`docs/CLI.md`](docs/CLI.md) | Command and flag reference |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Failure catalog with fixes |
| [`RESEARCH.md`](RESEARCH.md) | Dated Dec-2026 provider/engine/model/agent research with sources |
| [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) | Verified vs pending, with evidence + blockers |
| [`SUPPORT.md`](SUPPORT.md) | Where to get help |
| [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) | Community standards |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |
| [`docs/spec/`](docs/spec/) | Original master specification |
| ADRs in [`docs/`](docs/) | Why stdlib-only ([ADR-001](docs/ADR-001-python-stdlib-cli.md)), mock-first ([ADR-002](docs/ADR-002-mock-first-ollama-first.md)), tunnel/proxy ([ADR-003](docs/ADR-003-tunnel-proxy-transport.md)), Rich wizard UI ([ADR-004](docs/ADR-004-rich-wizard-ui.md)) |

## Contributing

Contributions welcome — new provider/engine/agent adapters plug into small, documented
interfaces. See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`SUPPORT.md`](SUPPORT.md).

## License

MIT — see [`LICENSE`](LICENSE). Model weights keep their own licenses (check each repo).
Respect provider terms: some forbid certain workloads; trial credits are not "free forever".
