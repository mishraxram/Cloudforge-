# CloudForge CLI

Two entry points, **same handlers, guards, output and exit codes**:

| Command | Stack | When to use |
|---|---|---|
| `cloudforge` | Typer + Rich (optional `cloudforge` extra) | Preferred brand. Rich help, shell completion, interactive home on a TTY. |
| `cloudai` | argparse (stdlib-only core) | Backward-compatible legacy alias; identical behavior, works without optional extras. |

The Python package (`cloudai_launcher`), config directory and state files are
shared — switching commands never migrates or loses your setup.

## Install

The recommended path is the one-command installer — it creates an isolated
venv and installs the `cloudforge` extra (Typer/Rich), falling back to the
zero-dependency core if the extras cannot be fetched. The package is **not yet
published on PyPI**, so use the installer or install from a clone:

```bash
# From a clone (Linux/macOS; on Windows use .\install.ps1)
./install.sh                            # installs cloudforge + cloudai, upgrades in place
./install.sh --core                     # zero-dependency cloudai only
./install.sh doctor                     # install, then run a command
CLOUDFORGE_HOME=~/cf ./install.sh       # custom data dir (default: per-user app data)
./install.sh --no-path                  # don't edit shell startup files / user PATH
```

Manual install from a clone (no PyPI publication):

```bash
pipx install ".[cloudforge]"            # branded cloudforge + wizard TUI + cloudai
pipx install ".[tui]"                   # + Rich wizard only
pipx install .                          # core cloudai (stdlib-only)
```

Without the `cloudforge` extra, the `cloudforge` command prints the install
hint and exits `2`; `cloudai` keeps working (the core is stdlib-only, ADR-001).
The installer detects this and recommends `cloudai` automatically.

## Bare invocation

- `cloudforge` on a **real terminal**: welcome → `doctor` system checks → the
  interactive setup wizard (same service functions as the subcommands).
- `cloudforge` **piped / non-TTY**: prints help and exits `0` — scripts and CI
  never block on prompts. `cloudai` with no command prints help and exits `2`.

## Commands

Both CLIs expose:

```text
version                 print version and exit
doctor                  local readiness + provider/agent visibility
providers               provider comparison incl. explicit capabilities
offers <provider>       live offers + auth steps (--min-vram)
models list|search|check|recommend|inspect
engines                 inference engine comparison
agents list|configure   per-agent backed-up merge into agent config files
wizard                  interactive step-by-step setup (steps 1-9)
init                    non-interactive setup (mock by default-safe flags)
bootstrap-script        generate the remote setup script only
test-endpoint           verify /models, chat, streaming (+protocol probes)
serve-mock              local mock inference server (tests/demo only)
proxy                   authenticated local proxy (see docs/SECURITY.md)
tunnel                  SSH tunnel to the remote engine (localhost only)
ssh fingerprint|trust|status
                        SSH host-key fingerprint trust workflow (see below)
status                  dashboard for the saved setup (deployment state)
run <agent> -- <args>   launch an EXISTING agent vs a ready deployment
start|stop|delete       recorded-instance lifecycle (delete requires --yes)
```

### Target flow (`cloudforge` on a TTY)

```bash
cloudforge                                        # checks + wizard
cloudforge doctor                                 # diagnose machine/auth
cloudforge providers                              # capabilities per provider
cloudforge offers runpod --min-vram 24            # live priced offers
cloudforge models inspect Qwen/Qwen3-Coder-30B-A3B-Instruct
cloudforge models check qwen3-coder-30b-a3b-q4_k_m --vram 48
cloudforge init --provider runpod --model qwen3-coder-30b-a3b-q4_k_m \
    --budget-cap 200 --yes-paid --agent opencode  # finite cap required
cloudforge status                                 # truthful deployment state
cloudforge run opencode -- --model astra-cloud/qwen3-coder-30b-a3b-q4_k_m
```

Safety invariants (all commands): a finite budget cap is required for paid
provisioning unless the explicit `--allow-uncapped-budget` opt-in is passed;
`ready` is only ever reported after a real endpoint probe passes; agents are
configured/launched only against `ready` deployments; `--dry-run` mutates
nothing. Exit codes: `0` ok, `2` refusal/usage/user-actionable error.

### `models inspect`

Prints sourced metadata. Catalog models print catalog fields (license,
quants, GGUF repo, engines, KV bytes). Custom HF ids print an explicit
**UNVERIFIED** warning and best-effort metadata from the official HF model
API (revision sha, license, architecture, safetensors totals, file list);
unknown fields stay `unknown` — nothing is guessed silently.

### `models check` labels

Fit output separates: `model_available`, `hardware_fit_estimated` (arithmetic
estimate at the stated context), `hardware_fit_verified` (only ever true
after a live engine load on the target — offline checks always say `no`),
`agent_protocol_compatible` (`unknown` until probed), and
`tool_calling_verified` (`no` until probed live).


## Remote engine + model lifecycle (`engine`, `remote-model`, `mock-lifecycle`)

Every verb targets a remote via `--ssh-host HOST` (real SSH, host-key
checking always on) or `--simulate` (labelled local simulator; state in
`<config-dir>/simulated-remote.json`). No target = exit 2, never a fake
success. Simulated output is prefixed `[SIMULATED REMOTE -- mock results]`.

- `engine install|start|stop|restart|health|version|models|logs|diagnose
  --engine ollama|vllm|llama.cpp|sglang|lmstudio [--model ID]` —
  install is only reported ok after the remote version probe verifies
  the binary; health is a remote-side loopback curl.
- `remote-model list|download|verify|inspect|remove|reload` —
  download is disk-gated against the remote's reported free space and
  lands on the remote (persistent storage via `--dest`); verify checks
  engine-listing presence + remote sha256 (compared when
  `--expected-sha` is supplied; `match` is otherwise recorded as
  unknown, never faked).
- `init --simulate-remote [--remote-dest DIR]` — runs the same stages
  inside setup (steps `engine_install` → `engine_health`, `[SIMULATED]`
  labelled); a failed stage stops the deployment (`failed`) and agents
  are never configured.
- `mock-lifecycle [--engine E --model ID --agent A --fail-at STAGE
  --json]` — the full 13-stage mock E2E incl. fake-agent launch,
  storage-survival check and recovery re-probe; exit 0 only when the
  mock deployment reaches `ready`.

## Free-only discovery + SSH trust

- `providers [--free-only]` — every provider shows its free-tier
  **category** (FREE / FREE WITH LIMITS / TRIAL / CREDIT / PAID) plus,
  for Oracle, region/capacity/idle-reclamation notes. `--free-only`
  lists only FREE / FREE WITH LIMITS VM providers, then the labelled
  non-VM section (HF ZeroGPU = shared inference, not an SSH host;
  Google Colab = EXCLUDED). See `docs/FREE_TIER.md`.
- `init --free-only` — strict policy: refuses PAID/TRIAL_CREDIT/EXCLUDED
  and unknown providers, any priced offer (mock's simulated price
  excepted), and storage beyond the free entitlement — before anything
  is provisioned.
- `models recommend --ram 12 --vram 0 --arch arm64` — limited-machine
  recommendations restricted to engines with builds for that
  architecture (Oracle A1 = arm64: Ollama/llama.cpp/vLLM; SGLang and
  LM Studio llmster are x86_64-only as far as verified builds go).
- `ssh fingerprint --host H [--ssh-port N]` — fetch the host key and
  print its SHA256 fingerprint; compare it with your provider console.
- `ssh trust --host H [--fingerprint SHA256:...]` — pin the key AFTER
  out-of-band verification (marks the host VERIFIED; mismatches and
  re-pins of different keys are refused). Without `--fingerprint` you
  are prompted to retype the console value.
- `ssh status --host H` — `verified` / `pinned but NOT independently
  verified` (TOFU) / hashed-entry / `unknown`. `accept-new` is
  trust-on-first-use only and never counts as verification.
- `tunnel --strict-host-key-checking verified|yes|ask|accept-new`
  (+`--known-hosts-file`) — `verified`/`yes` enforces a pinned key.

## Not yet implemented (honest list)

Planned command groups from the product brief that do **not** exist yet —
no placeholders are shipped for them: `deploy plan/create/status` as separate
verbs (use `init` + `status`). See `IMPLEMENTATION_STATUS.md` for the current
capability map.

## Storage, instances, connect, costs, config, logs

- `storage list|create|delete --provider P [--size-gb N --purpose
  model_weights|model_cache|workspace|checkpoints|logs] [--yes]` —
  provider-neutral persistent volumes. Only providers whose adapter
  implements storage support this (currently the mock simulator; RunPod
  network volumes and Vast local volumes support READ-ONLY listing with
  real credentials -- see docs/STORAGE_PROVIDERS.md -- while
  create/attach/delete stay disabled and refuse cleanly); others say so
  honestly instead of faking volumes. Delete destroys the volume
  AND its data and requires `--yes`; deleting compute never deletes a
  volume. `init --persistent-storage-gb N --storage-purpose P` creates
  and attaches one during setup where supported.
- `instances list|show <id>` — recorded current + preserved previous
  instances with provider-confirmed status and attached storage.
- `connect status|test` — saved endpoint/deployment state, or a fresh
  probe of the saved endpoint.
- `costs estimate|usage` — estimate from the recorded hourly price
  (labelled client-side, not provider-enforced); `usage` honestly exits
  with "not available" where no adapter reports billing data.
- `config show` — saved config as JSON with secret-looking keys redacted.
- `logs` — saved setup steps (redacted).

## Credential migration, atomic state, retries, launch dry-run

- Local inference token: `CLOUDFORGE_API_KEY` preferred; legacy
  `ASTRA_CLOUD_API_KEY` still honoured during deprecation (env snippets
  export both). New agent configs write the CloudForge name only.
- `config.json` writes are atomic (temp file + rename); a crash mid-write
  keeps the previous valid config.
- Provider reads retry 429/5xx with bounded backoff (idempotent only —
  creates are never blind-retried); provider error bodies are redacted
  before surfacing.
- `run --dry-run` / `run --print-env`: runs all launch guards + probe,
  prints the exact argv and a redacted env summary, executes nothing.
