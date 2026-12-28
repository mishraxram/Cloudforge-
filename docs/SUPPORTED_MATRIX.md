# Supported matrix

Status key: **Implemented** = code + tests in this repo · **Live-API** =
implemented against the documented REST API, needs *your* key/budget to run ·
**Guided** = official-CLI/console steps + generated script (no fake automation) ·
**Experimental** = commands generated, semantics differ/behaviour varies ·
**Mock** = offline test double.

## Providers

| Provider | Auth | Offers/pricing | Provision | Start/stop/delete | Free/GPU truth |
|---|---|---|---|---|---|
| Mock | — | ✅ simulated | ✅ simulated (guard-tested) | ✅ simulated | Free, creates nothing |
| RunPod | ✅ `RUNPOD_API_KEY` Bearer (scoped keys) | ✅ live `GET /v2/catalog/gpus` | ✅ live `POST /v2/pods` | ⚠️ live-API (v2 pods shape; errors surfaced) | No permanent free GPU; credits may exist — check account |
| Vast.ai | ✅ `VAST_API_KEY` + console SSH pubkey | ✅ live `POST /bundles/` search | ✅ live `PUT /asks/{id}/` | ✅ live-API (`/instances/`) | Prepaid marketplace; storage bills while stopped |
| Google Cloud | Guided: `gcloud auth login` | ❌ account-specific (quota=0 initially) | Guided (console/CLI + bootstrap script) | Manual (console/CLI) | **Trial cannot add GPUs**; free tier = e2-micro, no GPU |
| Oracle OCI | Guided: `oci session authenticate` | ❌ home-region/Arm limits | Guided | Manual | Always Free: 2 Arm OCPU + 12 GB, **no GPU**; GPU = trial/paid only. ⚠️ **New signup requires payment-method verification (temporary authorization may occur) — not recommended under zero-payment-method policy; existing tenancy only after confirming no paid resources/billing exposure** (docs/FREE_TIER.md) |
| AWS | Guided: `aws configure` / SSO | ❌ quota-gated (starts 0) | Guided | Manual | Free plan = select services; GPU needs quota increase |

## Inference engines (on the remote Linux machine)

| Engine | Install + model download (remote) | Serve (localhost) | Auth | OpenAI-compat | Notes |
|---|---|---|---|---|---|
| Ollama | ✅ `install.sh` + `ollama pull` | ✅ systemd, `OLLAMA_HOST=127.0.0.1` | ❌ none → tunnel/proxy mandatory | ✅ `/v1` subset | MVP default; arm64 ✅ |
| vLLM | ✅ pip + `huggingface-cli download` | ✅ `vllm serve --host 127.0.0.1 --api-key …` | ✅ | ✅ (+Responses/Anthropic in recent builds) | Tool parser per model family; arm64 ✅ since v0.10.2 (newer/less battle-tested) |
| llama.cpp | ✅ build + GGUF download path | ✅ `llama-server --api-key … --jinja` | ✅ | ✅ (+Responses/Anthropic) | Best CPU/ARM option |
| SGLang | ✅ pip + HF download | ✅ `launch_server --api-keys …` | ✅ | ✅ | Prefix-cache/agent workloads; arm64 ❌ experimental upstream — x86_64 only |
| LM Studio (llmster) | ⚠️ Experimental (`lms daemon up/get`) | ⚠️ `lms server start` (127.0.0.1 default) | permission keys | ✅ | JIT-load/`/v1/models` semantics vary; idle auto-unload; arm64 ❌ **unverified** (tested builds x86_64/AVX2) |
| Mock | n/a (local test double) | ✅ `cloudai serve-mock` | optional bearer | ✅ + Responses + Messages (minimal) | Tests/demo only — **not a model** |

## Coding agents (on your laptop)

| Agent | Protocol | Adapter | Secret handling | Caveat |
|---|---|---|---|---|
| OpenCode | Chat Completions | ✅ V2 `providers` schema written; simple V1 entries migrated reversibly (backup first), unsafe entries left in legacy block; restart + `/models` to verify | `env: ["ASTRA_CLOUD_API_KEY"]` (name only) | Verified against OpenCode docs 2026-12-28; not yet run through a real OpenCode 2.x binary |
| Aider | Chat Completions | ✅ merge `.aider.conf.yml` | env snippet (`OPENAI_API_KEY` shadows real key in that shell) | Needs `openai/` model prefix (handled) |
| Continue | Chat Completions | ✅ merge when PyYAML present, else snippet file | `${ASTRA_CLOUD_API_KEY}` ref | Autocomplete slot needs its own model |
| Codex CLI | **Responses** | ✅ merge `~/.codex/config.toml` | `env_key` (no literal) | Endpoint **must** serve `/v1/responses` — probe first |
| Claude Code | **Anthropic Messages** | ⚠️ protocol-gated: env snippet by default; `settings.json` only with `--write-secret` | shell env preferred (file = literal secret) | Endpoint must serve `/v1/messages`; `ANTHROPIC_BASE_URL` = origin w/o `/v1` |
| Cline | Chat Completions | Guided (copy-paste values for extension form) | token supplied in extension UI | No stable public settings-file API |
| Roo Code | Chat Completions | Guided (same) | same | same |

## Models (curated catalog — see `cloudai models list`)

Qwen3-Coder-Next 80B/3B · Qwen3-Coder-30B-A3B · Qwen2.5-Coder 32B/14B/7B ·
Devstral Small 2 24B · DeepSeek-R1-Distill-Qwen-32B · gpt-oss-20b ·
Qwen3-30B-A3B —
plus **any** Hugging Face id via `--model owner/name` (sizes then estimated +
flagged). Licences, quant sizes and VRAM math are in `models_registry.py`;
pin revisions for anything you depend on.
