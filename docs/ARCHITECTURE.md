# Architecture

## Topology

```
┌─ USER'S COMPUTER ─────────────────────────────┐   ┌─ CLOUD MACHINE ─────────────────┐
│ cloudai CLI / wizard                          │   │ VM / GPU pod (RunPod·Vast·GCP…) │
│   ├─ providers/*  (auth, offers, lifecycle)   │   │   ├─ remote-setup.sh (generated)│
│   ├─ engines/*    (install/serve commands)    │   │   ├─ Ollama|vLLM|llama.cpp|…    │
│   ├─ models_registry + compatibility + cost   │   │   ├─ model files on cloud disk  │
│   ├─ agents/*     (merge user agent configs)  │   │   └─ binds 127.0.0.1 ONLY       │
│   └─ tunnel.py / proxy.py (secure transport)  │   └──────────────▲──────────────────┘
│ coding agents (opencode, aider, codex, …) ────┘   SSH tunnel /  │  authenticated proxy
└─────────────────────────────────────────────────┘   (key auth)   └───────────────────────
```

The model never runs locally. The agents never run remotely. The only thing
crossing the network is authenticated inference traffic (plus tool-call
results flowing back) — agent file/terminal access stays inside the agent’s
own local permission model, unchanged.

## Components (spec §7 mapping)

| Component | Code | Notes |
|---|---|---|
| Cross-platform CLI + wizard | `cli.py`, `wizard.py`, `setup_flow.py` | argparse; wizard is stdlib `input()` (no deps) |
| Cloud provider adapters | `providers/{mock,runpod,vast,hyperscalers}.py` | One ABC: auth / offers / provision / start / stop / delete |
| Provisioning manager | `setup_flow.py` (guarded `provision`) | Paid + budget guards in `providers/base.py::guard_paid` |
| Remote bootstrapper | `remote_bootstrap.py` | Generates reviewable bash; runs **only** on the remote |
| Inference engine adapters | `engines/adapters.py` | Per-engine install/serve/auth/API honesty |
| Model registry + downloader | `models_registry.py` (catalog + HF search) | Download = remote script (`ollama pull` / `huggingface-cli`) |
| Compatibility checker | `compatibility.py` | weights×1.15 + KV(ctx) + 1 GB vs VRAM/RAM; disk check |
| Endpoint manager | `tunnel.py`, `proxy.py` | SSH `-L` tunnel; localhost token-auth reverse proxy |
| Coding-agent adapters | `agents/*.py` | Backup→merge→env-ref secrets; protocol-gated |
| Credential manager | `credentials.py` | env → keyring → 0600 file (warned); redaction |
| Health checks | `health.py` | models / chat / streaming / tool-call + Responses/Anthropic probes |
| Cost + lifecycle | `cost.py`, `cli.py:{status,start,stop,delete}` | Live prices only; delete requires `--yes` |
| Config + diagnostics | `config.py`, `doctor.py` | Timestamped backups; `cloudai doctor` |

## The protocol matrix (why a plain “OpenAI-compatible” claim isn’t enough)

| Client | Speaks | You configure | It appends |
|---|---|---|---|
| OpenCode, Aider, Continue, Cline, Roo | Chat Completions | `https://host/v1` | `/chat/completions` |
| Codex CLI (≥0.122) | **Responses** | `base_url = https://host/v1`, `wire_api="responses"` | `/responses` |
| Claude Code | **Anthropic Messages** | `ANTHROPIC_BASE_URL=https://host` (**no `/v1`**) | `/v1/messages` |

Your engine may serve any subset (llama.cpp and recent Ollama/vLLM builds
serve more than Chat Completions; classic Ollama setups serve Chat only).
`cloudai test-endpoint --responses-probe --anthropic-probe` tells you which
agents your endpoint can actually drive *before* you configure them. If your
endpoint is Chat-only and you need Claude Code/Codex, put a translator
(e.g. LiteLLM) in front — that’s a deployment choice, not something this
launcher silently fakes. (The included mock server implements minimal versions
of all three surfaces purely so the probes/agents can be tested offline.)

## Security model (summary — see SECURITY.md)

- Transport: SSH tunnel (default) or localhost proxy injecting the upstream
  key. Engines bind loopback on the remote; cloud firewalls open SSH only.
- Secrets: provider keys live in env/keyring; agent configs hold env-var
  references; the proxy is the only process that knows both tokens.
- Guards: paid provisioning ⇒ explicit confirmation + budget cap; deletion
  ⇒ `--yes`; remote execution ⇒ explicit `--execute-remote`; proxy
  non-localhost bind ⇒ explicit acknowledgement (still needs TLS in front).
- Logs: bodies/keys never logged; provider errors passed through redacted.

## Data flow of a coding request

1. Agent (local) → `http://127.0.0.1:<proxy-or-tunnel-port>/v1/chat/completions`
   (or `/responses`, `/v1/messages` on the origin) with the local token.
2. Proxy validates the local token, injects the upstream key, forwards over
   the SSH tunnel (SSE streamed chunk-by-chunk).
3. Remote engine runs inference on the cloud GPU; streamed tokens/tool-calls
   return the same path.
4. Agent executes tools locally (files/terminal/browser) under its own
   permission prompts; tool results ride back as the next request.

## Extension points

New provider = implement `CloudProvider` (6 methods) + register in
`providers/__init__.py`. New engine = implement `InferenceEngine`
(install + serve commands) in `engines/adapters.py`. New agent = implement
`CodingAgent.configure` with backup+merge discipline. New models = append to
`CATALOG` in `models_registry.py` (with licence + quant sizes + KV/token).

## Known limitations (honest list)

- Hyperscaler provisioning is guided, not automated (quota/billing reality).
- RunPod lifecycle start/stop endpoints follow the v2 pods resource shape;
  errors are surfaced verbatim if a deployment’s API differs.
- Cline/Roo are guided (extension settings aren’t a stable public file API).
- LM Studio remote path is experimental (llmster daemon semantics).
- No multi-user serving, autoscaling, or billing dashboard — single-user
  laptop↔one-cloud-machine by design (vLLM/SGLang are the scale-out path).
