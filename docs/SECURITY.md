# Security model

## Assets and adversaries

Assets: provider API keys (can spend money), engine/proxy tokens (can spend
compute), cloud SSH keys, your source code/prompts (transit every inference
request), agent config files (often git-synced, always tempting to overshare).
Adversaries: internet scanners (ruinous for unauthenticated inference ports),
leaked-token abuse, supply-chain/copy-paste mistakes, and your own future
self committing a config file. This is a single-user tool; it is not a
multi-tenant platform.

## Transport choices (in preference order)

1. **SSH tunnel (`cloudai tunnel`)** — default. Engine binds `127.0.0.1` on
   the remote; `ssh -L` with key auth carries traffic. No public inference
   port, no certificates to manage. Best for one laptop ↔ one VM.
2. **Authenticated localhost proxy (`cloudai proxy`)** — put it in front of
   the tunnel when several agents run at once. Agents hold only a *local*
   token; the proxy process (env/keyring-sourced) injects the real upstream
   key, so the powerful key never reaches agent configs or IDEs. The proxy
   refuses non-localhost binds unless you pass `--i-understand-exposure`.
3. **Public HTTPS endpoint** — only with TLS termination (reverse proxy /
   cloud load balancer with a real cert), strong token auth, rate limiting,
   and ideally IP allowlisting. Not implemented as a one-flag path on
   purpose: a raw `--host 0.0.0.0` engine port is never generated.

## Why localhost binding is non-negotiable here

Ollama (the MVP default engine) has **no authentication at all**. In Feb 2026,
12,269 internet-exposed Ollama instances were counted, ~a thousand still on a
patched-2024 RCE. vLLM/SGLang/llama.cpp have `--api-key`, but defence in
depth still wins: firewall allows SSH only, engine on loopback, tunnel/proxy
in front. The generated `remote-setup.sh` enforces exactly this and tests
assert no `0.0.0.0` engine bind is produced.

## SSH host-key trust (fingerprint verification, not TOFU)

`StrictHostKeyChecking=accept-new` is trust-on-first-use: OpenSSH records
whatever key is presented with no independent check. CloudForge therefore
never reports an `accept-new`-onboarded host as verified. The verified
path is explicit (`cloudforge ssh fingerprint` -> compare the SHA256
fingerprint with the provider console out-of-band -> `cloudforge ssh trust
--fingerprint SHA256:...`), which pins the key into CloudForge's own pin
file (0600) plus a verified registry; later SSH/tunnel use then enforces
the pin with `StrictHostKeyChecking=yes` and fails closed on any change.
Re-pinning a different key is refused (possible MITM/rekey). Details:
`docs/FREE_TIER.md`. `StrictHostKeyChecking=no` is rejected by construction
in both the executor and the tunnel builder.

## Secrets handling

- Resolution order: environment → OS keyring (optional `keyring` pkg) →
  `secrets.json` in the app config dir (0600, with a loud plaintext warning).
  The config dir lives outside the repo (XDG/`%APPDATA%`). Set
  `CLOUDAI_CONFIG_DIR` deliberately if you relocate it.
- Agent configs reference env vars (`{env:ASTRA_CLOUD_API_KEY}`, Codex
  `env_key`, Continue `${…}`), never literals. Exception path: Claude Code
  `settings.json` holds literals, so the default adapter writes nothing and
  emits a shell snippet; `--write-secret` requires an explicit opt-in, mode
  0600, and a rotation warning.
- The remote script contains no secrets: the operator creates
  `CLOUDAI_API_KEY` on the VM (`openssl rand -hex 32`) into a 0600 env file.
- Logs/bodies/Authorization headers are never printed; error paths redact
  known secret values. Provider errors are otherwise surfaced verbatim
  (they’re your fastest debugging signal).

## Operational guardrails

- Paid provisioning: explicit confirmation + budget cap checked against the
  *live* hourly price before any create call.
- Deletion: `--yes` at the CLI and `confirm=True` in the adapter API.
- Remote execution: off unless `--execute-remote --ssh-host …`; the script
  is generated for review (`bash -n`, read it) and shown to you first.
- Agent configs: timestamped backup before every edit; merge semantics;
  invalid existing JSON ⇒ refuse rather than rewrite. Existing
  providers/models/keys are preserved unless you pass `--force`.
- SSH tunnel command is built as an argv list with validated host/user/port
  (no shell-string interpolation).

## What this tool deliberately does NOT do

- It does not grant the coding agent broader local/cloud permissions; the
  agent keeps its own permission prompts. Changing the *model provider* is
  not the same as changing *computer-control capabilities*.
- It does not rotate/revoke provider keys for you (provider consoles do).
- It does not make a Chat-Completions endpoint “work” with Codex/Claude Code
  by magic — protocol probes gate those adapters.
- It does not store anything in the project repository by default; generated
  scripts land in the app config dir unless you pass `--output-dir`.

## If you suspect compromise

Rotate the provider key in its console first (money), then the engine/proxy
tokens, then check the VM for unexpected processes/listeners
(`ss -tlnp`), close any public inference port, and review agent configs for
foreign base URLs. Treat any token that ever sat in a committed file as burned.
