# CloudForge CLI

Two entry points, **same handlers, guards, output and exit codes**:

| Command | Stack | When to use |
|---|---|---|
| `cloudforge` | Typer + Rich (optional `cloudforge` extra) | Preferred brand. Rich help, shell completion, interactive home on a TTY. |
| `cloudai` | argparse (stdlib-only core) | Backward-compatible legacy alias; identical behavior, works without optional extras. |

The Python package (`cloudai_launcher`), config directory and state files are
shared — switching commands never migrates or loses your setup.

## Install

```bash
pipx install .                          # cloudai + cloudforge (core)
pipx install ".[cloudforge]"            # + Typer/Rich branded CLI & wizard TUI
pipx install ".[tui]"                   # + Rich wizard only
```

Without the `cloudforge` extra, the `cloudforge` command prints the install
hint and exits `2`; `cloudai` keeps working (the core is stdlib-only, ADR-001).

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

## Not yet implemented (honest list)

Planned command groups from the product brief that do **not** exist yet —
no placeholders are shipped for them: `deploy plan/create/status` as separate
verbs (use `init` + `status`), `instances list/show <id>`, provider-neutral
`storage *` management, `connect *` group (use `tunnel`/`proxy`/`test-endpoint`),
`costs usage` (providers don't report billable usage to us), `logs`, and
`config show`. See `IMPLEMENTATION_STATUS.md` for the current capability map.
