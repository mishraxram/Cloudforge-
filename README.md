<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/logo-light.svg">
  <img src="assets/logo-light.svg" alt="CloudForge — CloudAI Launcher logo" width="540">
</picture>

**Run powerful open-weight AI models on cloud GPUs. Drive them from coding agents on your laptop.**
**The model lives in the cloud. Your laptop stays light.**

[![CI](https://github.com/mishraxram/Cloudforge-/actions/workflows/ci.yml/badge.svg)](https://github.com/mishraxram/Cloudforge-/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/mishraxram/Cloudforge-?label=release)](https://github.com/mishraxram/Cloudforge-/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-49%20passing-brightgreen.svg)](#testing)

[Quickstart](#quickstart) · [Interactive wizard](#the-wizard--a-designed-screen-for-every-step-) · [What's supported](#whats-supported) · [Commands](#commands) · [Testing](#testing) · [Documentation](#documentation)

<img src="assets/wizard-demo.png" alt="CloudForge interactive terminal wizard: provider selection, cost estimate, model fit check, and a completed setup" width="860">

</div>

<details>
<summary><strong>Contents</strong></summary>

- [Why this exists](#why-this-exists)
- [Quickstart](#quickstart) — install, wizard tour, mock demo, RunPod path
- [What's supported](#whats-supported) — providers · engines · models · agents
- [Commands](#commands)
- [Testing](#testing)
- [Safety model (non-negotiables)](#safety-model-non-negotiables)
- [Documentation](#documentation)
- [Contributing](#contributing) · [License](#license)

</details>

> **One command installs everything. One wizard walks you from cloud account → GPU machine →
> model download → secured endpoint → configured coding agent.** Large models are
> downloaded **onto the cloud machine, never onto your laptop**. Paid resources are never
> created without your explicit confirmation and a budget cap. Inference ports are never
> exposed raw to the internet — access goes through an SSH tunnel or an authenticated
> localhost proxy.

---

## Why this exists

Coding agents (OpenCode, Aider, Continue, Cline, Claude Code, Codex…) are only as good as
the model behind them — but running a 30B-parameter coder locally means a big GPU and
multi-GB downloads on *your* machine. CloudForge flips that: pick a cheap cloud GPU
(RunPod RTX 4090 from **$0.89/hr secure / $0.34/hr community**, Dec 2026 list prices),
provision it, pull the model there, and point your existing local coding agents at it.
Your laptop only runs the agent; the heavy lifting happens remotely.

```text
┌──────────────────────────── Your computer ────────────────────────────┐
│  cloudai CLI ── wizard / init / status / lifecycle                    │
│  Coding agents: OpenCode · Aider · Continue · Cline · Codex · Claude  │
│       │  OpenAI-compatible API  (http://127.0.0.1:11434/v1)            │
│       ▼  SSH tunnel  or  authenticated localhost proxy                 │
└───────┼───────────────────────────────────────────────────────────────┘
        │  encrypted, key-based SSH — inference port bound to 127.0.0.1 only
┌───────▼────────────────────── Cloud machine ──────────────────────────┐
│  GPU VM (RunPod / Vast / your own)                                      │
│  Inference engine: Ollama · vLLM · llama.cpp · SGLang · LM Studio       │
│  Model weights on persistent cloud disk (downloaded THERE, not here)  │
└────────────────────────────────────────────────────────────────────────┘
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design and
[`docs/SECURITY.md`](docs/SECURITY.md) for the security model.

---

## Quickstart

### Install (one command, every OS)

```bash
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.sh | bash
# …or from a clone:
./install.sh
```

```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.ps1 | iex
```

Prefer pip? The core is **Python ≥ 3.10, standard library only** — no heavy dependencies:

```bash
pipx install ".[tui]"   # recommended: adds the rich terminal UI (see ADR-004)
pipx install .          # core only; wizard auto-falls-back to plain prompts
cloudai wizard          # interactive 9-step setup
```

### The wizard — a designed screen for every step 🎨

`cloudai wizard` opens a themed terminal UI (Rich): a banner card, a
per-step progress bar, tables for providers/machines/models/agents, a cost
card *before* any confirmation, spinners while it talks to your cloud
account, and a final dashboard. Example (step 2):

```text
STEP 2/9  Choose a cloud provider
██████░░░░░░░░░░░░░░░░░░░░░  2/9

┃ # ┃ Provider              ┃ Free tier             ┃ GPU                   ┃ Automation    ┃
│ 2 │ RunPod (GPU pods,     │ No permanent free GPU │ RTX 4090, L4, A100,   │ full (API v2) │
│ 3 │ Vast.ai (marketplace) │ Prepaid credits       │ RTX 3090/4090, A100   │ full (REST)   │
❯ Provider number [2]: _
```

Type `b` at any prompt to go back, `Ctrl-C` to exit safely (nothing is
provisioned mid-prompt). No Rich installed, output piped, or
`cloudai wizard --plain` / `CLOUDAI_PLAIN=1` → the same flow in plain
numbered prompts. Design rationale: [`docs/ADR-004-rich-wizard-ui.md`](docs/ADR-004-rich-wizard-ui.md).

### Try it right now — zero cloud, zero cost (mock demo)

```bash
cloudai serve-mock --model qwen3-coder-30b-a3b-q4_k_m &   # test-double engine FIRST (port 11435)
cloudai init --provider mock --engine mock \
  --model qwen3-coder-30b-a3b-q4_k_m --gpu 4090 \
  --agent opencode --yes-paid --budget-cap 500 --local-port 11435
# init probes the endpoint for real: with serve-mock running it reaches
# state `ready` and configures OpenCode. Without a live engine it stops at
# `instance_created`, prints `probe-failed`, and does NOT touch agent
# configs -- by design. (Paid runs always need a finite --budget-cap.)

cloudai test-endpoint --base-url http://127.0.0.1:11435/v1 \
  --model qwen3-coder-30b-a3b-q4_k_m --tool-probe --responses-probe --anthropic-probe
cloudai status                         # dashboard (incl. deployment state)
```

### Fastest real-cloud path (RunPod, ~5 minutes)

1. Create a RunPod account + a scoped API key (Settings → API Keys). Never paste it into chat.
2. `export RUNPOD_API_KEY=…`
3. `cloudai offers runpod --min-vram 24` — live catalog prices.
4. `cloudai init --provider runpod --gpu 4090 --model qwen3-coder-30b-a3b-q4_k_m \
     --context 16384 --engine ollama --agent opencode --budget-cap 150 --dry-run`
   Review the plan, then drop `--dry-run` and add `--yes-paid` to provision.
5. Run the generated `remote-setup.sh` on the pod (or re-run with `--ssh-host … --execute-remote`),
   open the tunnel (`cloudai tunnel --host <pod-host>`), verify with `test-endpoint`, launch OpenCode.

Full walkthroughs: [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) ·
[`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) (honest what's-verified list).

---

## What's supported

| Area | Supported in 0.3.0 |
|---|---|
| **Providers** | RunPod (REST API v2, full lifecycle) · Vast.ai (REST, full lifecycle) · GCP / OCI / AWS (guided: auth detection + exact steps + generated bootstrap) · **mock** offline simulator |
| **Engines** | Ollama (default) · vLLM · llama.cpp · SGLang · LM Studio `llmster` (experimental headless) · mock test double |
| **Models** | Curated catalog of 9 coding/reasoning/agent models (below) + any Hugging Face id + HF search |
| **Agents** | OpenCode (merge) · Aider (env+merge) · Continue (merge) · Cline / Roo Code (guided) · Codex (Responses-gated) · Claude Code (Anthropic-gated) |
| **Transport** | SSH tunnel (localhost-only) or authenticated local proxy (upstream key never reaches agent configs) |

### Model catalog (checked Dec 2026 — see [`RESEARCH.md`](RESEARCH.md))

| Model | Params | Q4 size | Context | License | Notes |
|---|---|---|---|---|---|
| Qwen3-Coder-Next | 80B / 3B active | ~44 GB | 256K | Apache-2.0 | Strongest single-card coder; needs a 48 GB GPU |
| Qwen3-Coder 30B-A3B | 30.5B / 3.3B active | ~17 GB | 256K | Apache-2.0 | Default pick on a 24 GB GPU at ≤16K ctx |
| Devstral Small 2 | 24B dense | ~14 GB | 256K | Apache-2.0 | Mistral's agentic specialist, SWE-bench 68% |
| Qwen2.5-Coder 32B / 14B / 7B | dense | 19 / 9 / 4.7 GB | 128K | Apache-2.0 | Steadier small-context options; 7B runs CPU-only |
| DeepSeek-R1-Distill-Qwen 32B | 32B | ~19 GB | 128K | MIT-ish* | Reasoning model; verbose, slower TTFT |
| gpt-oss-20b | 21B / 3.6B active | ~12 GB | 128K | Apache-2.0 | Strong tool calling per GB |
| Qwen3 30B-A3B (general) | 30.5B / 3.3B | ~17 GB | 256K | Apache-2.0 | General/reasoning sibling of the Coder |

\* Always re-check the exact repo license/gating on Hugging Face. VRAM estimates include KV
cache at your chosen context — `cloudai models check <id> --vram 24` tells you the truth
*before* you download anything anywhere.

### Honest free-tier notes (Dec 2026)

- **No provider offers a permanent free GPU tier for this workload.** GCP/AWS GPU free trials
  exist but GPU quota on a fresh account starts at zero and needs paid billing + approval.
- **OCI Always Free** gives an Arm CPU VM (no GPU) — fine for a 7B Q4 smoke test at $0.
- RunPod/Vast are pay-per-second; budget caps + `--yes-paid` guard every create call.

### Agent protocol matrix (the part everyone gets wrong)

| Agent | Wire protocol needed | This launcher |
|---|---|---|
| OpenCode, Aider, Continue, Cline | OpenAI Chat Completions | ✅ works with every engine |
| Muse | OpenAI **Responses** API | ⚠️ probed first; Ollama/vLLM/llama.cpp serve stateless Responses |
| Claude Code | **Anthropic Messages** API | ⚠️ probed first; vLLM/llama-server serve `/v1/messages` |

`cloudai test-endpoint --tool-probe --responses-probe --anthropic-probe` verifies each
protocol against your live endpoint before you configure anything.

---

## Commands

```bash
cloudai wizard                 # interactive steps 1–9 (provider → auth → machine → model → agents → dashboard)
cloudai doctor                 # local readiness + provider/agent visibility
cloudai providers              # honest provider comparison
cloudai offers runpod          # live GPU offers + prices for your account
cloudai models list|search|check|recommend
cloudai engines                # engine comparison
cloudai agents list|configure  # local coding-agent adapters (backup + merge, no literal secrets)
cloudai init …                 # non-interactive setup (see `cloudai init --help`)
cloudai bootstrap-script       # generate the remote setup script only
cloudai test-endpoint …        # verify /models, chat, streaming, tool-calling (+ protocol probes)
cloudai tunnel|proxy           # secure local access to the remote engine
cloudai status|start|stop|delete
```

## Testing

```bash
pip install -e ".[dev]"
python3 -m pytest tests -q     # 49 offline tests: units + mock E2E + wizard UI (both backends)
```

Mocked tests are clearly labelled as such; nothing in the test suite touches a real cloud
account or real money. CI runs the suite on Linux/Windows/macOS × Python 3.10–3.13.
See [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) for exactly what is verified
vs. implemented-but-awaiting-your-account.

## Safety model (non-negotiables)

- 🔒 **Never** provision paid resources without `--yes-paid` (or wizard confirmation) **and** a budget cap check.
- 🔒 Inference engines bind `127.0.0.1` on the remote — public access only via SSH tunnel / authenticated proxy. Raw Ollama has *no auth*; thousands of exposed instances got leaked in 2026 scans.
- 🔒 Secrets resolve env → OS keyring → `0600` file (with loud warnings). Agent configs get `{env:…}` references, never literal keys. Existing agent configs are backed up before merges.
- 🔒 Models download on the **remote** machine only. The local tool refuses non-localhost proxy binds without an explicit exposure acknowledgement.

## Documentation

| Doc | What |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Design, components, data flow |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Threat model + credential handling |
| [`docs/SUPPORTED_MATRIX.md`](docs/SUPPORTED_MATRIX.md) | Providers × engines × agents × protocols |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Failure catalog with fixes |
| [`RESEARCH.md`](RESEARCH.md) | Dated Dec-2026 provider/engine/model/agent research with sources |
| [`docs/spec/`](docs/spec/) | The original master specification this project implements |
| [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) | Verified vs pending, with evidence + blockers |
| ADRs in [`docs/`](docs/ADR-*.md) | Why stdlib-only, mock-first, tunnel/proxy, Rich wizard UI |

## Contributing

Contributions welcome — new provider/engine/agent adapters plug into small, documented
interfaces. See [`CONTRIBUTING.md`](CONTRIBUTING.md).

## License

MIT — see [`LICENSE`](LICENSE). Model weights keep their own licenses (check each repo).
Respect provider terms: some forbid certain workloads; trial credits are not "free forever".
