# Troubleshooting

## Installer: “Python 3.10 or newer is required” / venv creation failed

- **Windows:** `winget install Python.Python.3.13`, open a new terminal, re-run
  `irm https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.ps1 | iex`.
- **macOS:** `brew install python` (or install from python.org), then re-run
  the installer.
- **Debian/Ubuntu:** `sudo apt update && sudo apt install -y python3 python3-venv`
  then re-run. The `python3-venv` package is required for `python3 -m venv`.
- If `pip` cannot reach PyPI (proxy/offline), the installer says so; from a
  clone you can pre-download wheels and run `pip install --no-build-isolation .`
  inside the venv at `~/.local/share/cloudai-launcher/venv` (macOS:
  `~/Library/Application Support/cloudai-launcher/venv`, Windows:
  `%LOCALAPPDATA%\cloudai-launcher\venv`).

## Installer: `cloudforge: command not found` after install

Open a new terminal (the installer edits `~/.bashrc`/`~/.zshrc`/fish config or
the Windows user `Path`; `--no-path`/`CLOUDFORGE_NO_MODIFY_PATH=1` skips that).
For the current shell on Linux/macOS: `export PATH="$HOME/.local/bin:$PATH"`.
On Windows run `cloudforge` from a new terminal, or call
`%LOCALAPPDATA%\cloudai-launcher\venv\Scripts\cloudforge.exe` directly.
If `~/.local/bin/cloudforge` already existed as an unrelated file, the
installer leaves it untouched and prints a warning — remove or rename it and
re-run.

## Installer: UI extras failed, only `cloudai` is available

The installer probes `import typer, rich` after installing and falls back to
the zero-dependency core if PyPI extras could not be fetched. `cloudai` has
every command (argparse UI). Re-run `./install.sh` (or
`CLOUDFORGE_ARCHIVE_URL=… bash`) once network access is fixed to add
`cloudforge`. On PowerShell, if script execution is blocked when running a
cloned `.\install.ps1`, use `powershell -ExecutionPolicy Bypass -File .\install.ps1`
or the `irm … | iex` form.

## “404 model not found” / `/v1/v1/...` in errors

You set the wrong base URL shape for that client:

- OpenAI-shaped clients (OpenCode, Aider, Continue, Cline, Codex, SDKs):
  base URL **ends in `/v1`** (`https://host:8000/v1`); they append
  `/chat/completions` or `/responses`.
- Claude Code / Anthropic SDKs: `ANTHROPIC_BASE_URL` is the **bare origin**
  (`https://host:8000`, no `/v1`); it appends `/v1/messages`.
  `…/v1` there ⇒ request to `/v1/v1/messages` ⇒ 404 that looks like a model error.

Fix: count the `/v1`s in the failing URL. Also run
`cloudai test-endpoint --base-url … --model … --responses-probe --anthropic-probe`
to see which surfaces your endpoint really serves.

## 401 invalid API key

- Wrong header form: some gateways want `Authorization: Bearer <key>`, others
  `x-api-key: <key>` (Claude Code: `ANTHROPIC_AUTH_TOKEN` ⇒ Bearer,
  `ANTHROPIC_API_KEY` ⇒ x-api-key). Test: `curl -i <base>/models -H "Authorization: Bearer $KEY"`.
- Empty env var: `{env:ASTRA_CLOUD_API_KEY}` / Codex `env_key` expand to
  *empty* if the launching shell didn’t export them. Export in the same
  terminal that starts the agent; IDE-launched agents may need a fresh IDE start.
- Stale `~/.claude/settings.json` `env` block overrides shell vars of the same
  name — check `claude` → `/status`.
- Accidental whitespace/newline from copy-paste is a classic.

## Codex parses/errors immediately, OpenCode works

Codex (≥0.122) is Responses-only. If your endpoint serves only
`/v1/chat/completions`, Codex fails with unhelpful parse errors.
`--responses-probe` tells you. Options: use an engine build that serves
Responses (recent vLLM/llama.cpp/SGLang), or put a translator in front.
Also: never combine `env_key` with `requires_openai_auth` in a Codex provider
block (Codex ≥0.153 then sends *no* Authorization header → 401).

## Claude Code “works” but on the wrong model / gateway default

Claude Code silently falls back when the model id isn’t served. Verify with
`GET /v1/models` (exact string match, incl. prefixes like `openai/…` for
Aider) and pin both `ANTHROPIC_MODEL` and `ANTHROPIC_SMALL_FAST_MODEL`
(background turns use a separate small model whose default most gateways don’t serve).

## OOM: “model needs 24.1 GB, card has 24 GB”

The KV cache is real memory: `required ≈ weights×1.15 + kv_bytes/token × context + 1 GB`.
Qwen3-Coder-30B Q4_K_M is ~22.5 GB at 16K context but ~24.1 GB at 32K.
Levers, in order: shorter context (`cloudai models check … --context 16384`),
smaller quant (Q3_K_M), FP8 KV cache (vLLM), bigger GPU. The model-card
context (262K!) is a ceiling, not a sizing recommendation.

## My “stopped” instance still charges money

Normal: storage (and sometimes reserved capacity) bills while stopped —
Vast explicitly bills storage until the instance is **destroyed**; RunPod
shows separate stopped-cost lines. `cloudai stop` stops compute;
`cloudai delete --yes` ends everything (after you’ve exported anything you
need — deletion destroys disks/models). Check your provider’s pricing page
for your exact plan.

## GCP: “I have $300 credit, why can’t I add a GPU?”

By design: Free Trial accounts cannot add GPUs, use Marketplace, or request
quota increases, and the credit doesn’t pay for partner managed-model APIs.
You must upgrade to a paid billing account and get per-region GPU quota
(new projects start at 0) before any GPU VM exists. The credit math in old
blog posts is wrong on this point — see RESEARCH.md.

## OCI: Always Free shape unavailable / instance vanished

Always Free A1 capacity is home-region-only and contended (“out of host
capacity” is common; try another availability domain in-region). Idle
reclamation can delete quiet instances (~7 days under thresholds) — give the
VM a job (the inference server + health checks count as usage; a truly idle
box is at risk). And remember current limits are **2 OCPU/12 GB total**, not
the widely-quoted pre-June-2026 4/24 GB.

## LM Studio lists no models / models vanish

Headless `llmster` JIT loading: ON ⇒ `/v1/models` returns all *downloaded*
models and auto-loads/unloads; OFF ⇒ only *loaded* models are listed and
inference calls fail until `lms load`. Decide which you want, then verify
with `lms ls` + `lms server status`. Treat LM Studio as experimental for
servers; Ollama/vLLM are the boring-reliable paths.

## Ollama is reachable but anyone can use it

That’s by default — Ollama has **no authentication**. Keep the remote bind at
`127.0.0.1:11434` (the generated script does), firewall everything except
SSH, and reach it only via `cloudai tunnel` / `cloudai proxy`. If you ever
find `:11434` open to the internet, close it first and investigate second.

## Tunnel connects but requests time out / 502 from proxy

- Is the tunnel still running? (`cloudai tunnel` holds the foreground; a dead
  laptop terminal = dead tunnel.) The proxy reports upstream-unreachable as 502.
- Remote engine actually up? On the VM: `curl http://127.0.0.1:<port>/v1/models`.
- Port collision locally: pick another `--local-port`.
- RunPod/Vast SSH: keys apply at creation (Vast) — a key added later needs
  the instance-card SSH-key action or a recreate.

## Agent config changed but the agent ignores it

Restart the agent process completely (OpenCode reads config at startup;
`/models` after restart). For IDE agents, reload the IDE window. Confirm
which file you edited (`opencode --version` matters: 1.x vs 2.x config shapes;
this launcher writes the 1.x shape, which 2.x also reads).

## `cloudai doctor` shows provider “manual-step-required”

Expected for GCP/OCI/AWS in this MVP: the CLI is present but account auth +
quota can’t be verified non-interactively. Follow `cloudai offers <provider>`
auth steps, then create the VM and re-run with `--ssh-host … --execute-remote`.

## Something else

`cloudai test-endpoint` output + the provider’s verbatim error + `cloudai doctor`
usually localise it to: wrong `/v1`, wrong protocol, wrong token/header, model
id mismatch, or hardware fit. Check those five before assuming a launcher bug.
