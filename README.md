# CloudAI Launcher

**Run powerful open-weight AI models on cloud GPU machines. Drive them from coding agents on your laptop. No multi-GB model downloads on your personal computer.**

Your laptop runs the CLI + your coding agent (OpenCode, Aider, Continue, Codex, Claude Code, Cline…). The model itself runs on a rented cloud machine (RunPod, Vast.ai, or a VM you create on GCP/OCI/AWS), served by Ollama/vLLM/llama.cpp/SGLang behind a private, authenticated endpoint.

```
Your computer                              Cloud machine (you rent it)
─────────────────                          ───────────────────────────
cloudai wizard / init                      ┌─ inference engine ─────────┐
coding agent (opencode, aider, …)          │  Ollama / vLLM / …         │
        │                                  │  model files (cloud disk)  │
        ├── SSH tunnel ───────────────────▶│  binds 127.0.0.1 ONLY      │
        └── or local proxy (token auth) ──▶└────────────────────────────┘
```

> **Status:** runnable MVP (v0.1.0). The full laptop-side workflow is implemented and tested offline against a mock provider + mock inference server (37 tests). Real cloud provisioning works via the RunPod and Vast.ai REST APIs when *you* supply *your* API key and explicitly confirm paid resources. GCP/OCI/AWS are guided adapters (official CLI login + generated remote script) — see [docs/SUPPORTED_MATRIX.md](docs/SUPPORTED_MATRIX.md) for exactly what is automated vs guided, and [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for evidence and blockers. Nothing in this repo has been run against a paid account yet — by design, no credentials were provided during development.

---

## One-command install

**Windows** (PowerShell):

```powershell
git clone https://github.com/mishraxram/Cloudforge-.git Cloudforge-
cd Cloudforge-
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

**macOS / Linux:**

```bash
git clone https://github.com/mishraxram/Cloudforge-.git Cloudforge- && cd Cloudforge-
./install.sh            # or double-click install.command on macOS
```

Both just find Python ≥ 3.10 and hand off to `scripts/bootstrap.py`, which creates an isolated venv (`~/.local/share/cloudai-launcher/venv`) and opens the setup wizard. Prefer your own toolchain? The core has **zero required dependencies** (stdlib only):

```bash
pipx install .          # or: pip install .
cloudai wizard
```

## Try it now — offline demo (no cloud account, no GPU, no downloads)

```bash
# terminal 1: mock inference server (a test double, not a real model)
cloudai serve-mock --port 11435

# terminal 2: full setup flow against the mock provider
cloudai init --provider mock --engine mock \
  --model qwen2.5-coder-7b-q4_k_m --agent opencode \
  --local-port 11435 --budget-cap 200 --yes-paid

cloudai status
cloudai test-endpoint --base-url http://127.0.0.1:11435/v1 \
  --model qwen2.5-coder-7b-q4_k_m --tool-probe \
  --responses-probe --anthropic-probe
```

## Real cloud quickstart (RunPod example)

1. Create a scoped API key in the RunPod console and export it — never paste keys into chat or config files:
   ```bash
   export RUNPOD_API_KEY='…'   # pods:write scope
   ```
2. See live offers + exact auth steps:
   ```bash
   cloudai offers runpod --min-vram 24
   ```
3. Plan first (no charges, no agent edits), then run for real:
   ```bash
   cloudai init --provider runpod --gpu 4090 \
     --model qwen3-coder-30b-a3b-q4_k_m --context 16384 \
     --budget-cap 150 --dry-run
   cloudai init --provider runpod --gpu 4090 \
     --model qwen3-coder-30b-a3b-q4_k_m --engine ollama --context 16384 \
     --agent opencode --budget-cap 150 --yes-paid
   # (--context 16384: Qwen3-Coder-30B Q4_K_M needs ~24.1GB at 32K ctx incl.
   #  KV cache -- just over a 24GB card; ~22.5GB at 16K. `models check` shows this.)
   ```
   `--yes-paid` is the explicit “yes, create paid resources” confirmation. Without it, provisioning is refused. The budget cap is checked against the live hourly price × your hours/day.
4. Generate + review the remote script, run it **on the cloud machine**:
   ```bash
   cloudai bootstrap-script --engine ollama \
     --model qwen3-coder-30b-a3b-q4_k_m --output remote-setup.sh
   # on the VM:  export CLOUDAI_API_KEY=$(openssl rand -hex 32); bash remote-setup.sh
   ```
   Or let the launcher run it over SSH: add `--ssh-host <vm-host> --ssh-user ubuntu --execute-remote`.
5. Reach the model privately and verify:
   ```bash
   cloudai tunnel --host <vm-host> --remote-port 11434 --local-port 11434
   # in another terminal, optionally front it with the token-auth proxy:
   cloudai proxy --upstream http://127.0.0.1:11434/v1 --token "$(openssl rand -hex 16)" \
     --upstream-key-env CLOUDAI_API_KEY
   cloudai test-endpoint --base-url http://127.0.0.1:4000/v1 --model qwen3-coder:30b --tool-probe
   ```
6. Use your agent. Don’t forget the env snippet the wizard prints (agents reference `{env:ASTRA_CLOUD_API_KEY}` — keys never live in config files):
   ```bash
   export ASTRA_CLOUD_API_KEY='<your proxy token>'
   opencode   # /models → astra-cloud/qwen3-coder:30b
   ```
7. Stop/delete when done — stopped cloud disks can still bill:
   ```bash
   cloudai stop
   cloudai delete --yes
   ```

GCP/OCI/AWS: `cloudai offers gcp` (etc.) prints the official login flow and the honest constraints — notably, **GCP’s $300 free trial cannot attach GPUs**, and **OCI Always Free has no GPU at all** (2 Arm CPU + 12 GB RAM, home region). Create the VM per those instructions, then use `--ssh-host … --execute-remote` with the same generated script. Details: [RESEARCH.md](RESEARCH.md).

## The wizard (steps 1–9)

`cloudai wizard` walks through: compatibility check → provider → official authentication → machine + cost estimate (explicit paid confirmation) → remote environment → model selection (with a fit check that includes KV-cache memory) → secured model server → coding-agent configuration (with config backups) → dashboard. Type `b` to go back.

## Commands

| Command | What it does |
|---|---|
| `cloudai doctor` | Python/git/ssh, provider auth visibility, agent detection |
| `cloudai providers` / `cloudai offers <p>` | Honest provider comparison / live offers + auth steps |
| `cloudai models list|search|check|recommend` | Catalog (with licenses + VRAM math), HF search, fit checks |
| `cloudai engines` | Ollama vs vLLM vs llama.cpp vs SGLang vs LM Studio, honestly |
| `cloudai agents list|configure` | Agent adapters + protocol requirements |
| `cloudai init …` | Non-interactive setup (`--dry-run`, `--yes-paid`, `--budget-cap`, `--no-agents`, `--ssh-host/--execute-remote`) |
| `cloudai bootstrap-script` | Generate the remote setup script only |
| `cloudai test-endpoint` | Verify models/chat/streaming/tool-calls (+ `--responses-probe`, `--anthropic-probe`) |
| `cloudai serve-mock` | Local mock inference server (tests/demo) |
| `cloudai proxy` | Authenticated localhost proxy (agents hold only the local token) |
| `cloudai tunnel` | SSH tunnel to the remote engine |
| `cloudai status` / `start` / `stop` / `delete` | Dashboard + lifecycle for the recorded instance |

## Safety guarantees

- **No silent charges.** Paid provisioning requires `--yes-paid` (or an explicit “yes” in the wizard) and respects `--budget-cap`.
- **No public raw inference ports.** Engines bind `127.0.0.1` on the remote; access is via SSH tunnel or the token-auth local proxy. (Ollama has *no* built-in auth — exposing :11434 is how thousands of instances got leaked in 2026 scans.)
- **No secrets in agent configs.** OpenCode/Codex/Continue reference env vars; Claude Code defaults to a shell snippet (its `settings.json` holds literals — see Troubleshooting).
- **Config backups.** Every agent adapter backs up the existing file (`*.cloudai-backup-<timestamp>`) and merges instead of clobbering. Invalid JSON → refusal, not a rewrite.
- **No local model downloads.** Model pulls happen inside the remote script, on the remote disk, after a free-space check.
- **Redacted logs.** Keys/bodies are never logged; provider errors are surfaced verbatim.

## Documentation

- [RESEARCH.md](RESEARCH.md) — dated findings on providers, engines, models, agents (with sources)
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components, protocol matrix (the `/v1` rules), security model
- [docs/SUPPORTED_MATRIX.md](docs/SUPPORTED_MATRIX.md) — what’s implemented / guided / experimental / blocked, per provider·engine·agent
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — 404 `/v1/v1`, 401 header forms, OOM/KV cache, stopped-but-billing storage, LM Studio JIT quirks…
- [docs/SECURITY.md](docs/SECURITY.md) — threat model and transport choices
- [docs/ADR-001-python-stdlib-cli.md](docs/ADR-001-python-stdlib-cli.md) (+002/003) — architecture decisions
- [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) — checklist, test evidence, blockers, next actions
- [CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md](CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md) — the original specification this project implements

## Repository layout

```
src/cloudai_launcher/
  cli.py            entry point + all subcommands
  wizard.py         interactive steps 1–9
  setup_flow.py     shared non-interactive orchestration (testable)
  providers/        mock · runpod · vast · hyperscalers (gcp/oci/aws guided)
  engines/          ollama · vllm · llama.cpp · sglang · lmstudio · mock
  agents/           opencode · aider · continue · codex · claude-code · cline · roo-code
  models_registry.py  compatibility.py  cost.py     catalog + VRAM/KV math + budget guards
  remote_bootstrap.py tunnel.py  proxy.py  health.py  mock_server.py
  credentials.py    config.py  doctor.py
remote/             reference docker-compose files (localhost-bound)
scripts/bootstrap.py  install.sh  install.ps1  install.command
tests/              37 tests: units + offline E2E through mock→proxy→agent config
```

## License / model licenses

This code: MIT (see `pyproject.toml`). **Models are not included** and each carries its own license (catalog shows Apache-2.0/MIT/check-the-repo per model). “Uncensored” marketing doesn’t override a model’s license, a provider’s terms, or the law — run models you’re entitled to run, on providers that allow it.

## Development

```bash
python3 -m pytest tests -q     # 37 tests, offline, no cloud/GPU needed
```
