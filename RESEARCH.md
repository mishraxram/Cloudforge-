# Research findings — CloudAI Launcher

**Checked: 2026-12-28.** Sources are official docs/provider pages where
available; secondary sources are labelled. Prices and free-tier terms move
constantly (OCI halved its free Arm allowance in June 2026 with no
announcement) — the launcher therefore fetches prices live and never
hardcodes “free GPU” claims. This file records what was true at check time
and which decision it drove.

---

## A. Cloud providers

### The “free GPU” reality (drives the whole cost model)

- **No hyperscaler free tier includes a GPU.** Google’s docs state GPUs/TPUs
  are not in the Free Tier, and a GCP Free Trial account **cannot add GPUs
  to VMs, use Marketplace, or request quota increases** — so the $300/90-day
  credit cannot rent a GPU VM during trial. GCP’s always-free tier is one
  e2-micro (select US regions) + 30 GB disk. ([1](https://datastorage.com/articles/the-2026-guide-to-cloud-free-tiers-and-credits-compute-storage-and-gpu/), [3](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm))
- **OCI Always Free (never expires, home region only):** 2 Arm OCPUs +
  12 GB RAM total (VM.Standard.A1.Flex, 1,500 OCPU-hrs + 9,000 GB-hrs/mo —
  **halved from 4 OCPU/24 GB on 2026-06-15**), 2× AMD micro VMs, 200 GB
  block storage, 10 TB/mo egress. Idle instances can be reclaimed (~7 days
  under 20% CPU/network/memory). Plus a $300/**30-day** trial that can pay
  for GPU shapes, after which trial resources are reclaimed unless upgraded.
  ([3](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [4](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm?Highlight=always+free), [2](https://cloudnews.tech/oracle-cloud-free-tier-2026-aws-google-azure-comparison/))
- **AWS:** free plan/credits cover *select services only*; new accounts
  start with **0 vCPU quota** for “Running On-Demand G and VT instances”
  (the NVIDIA GPU families) and must request an increase. Same pattern on
  GCP post-trial. ([5](https://blog.gpuflow.app/en/what-you-need-to-rent-a-gpu/))
- Genuine free GPU *time* in 2026 is mostly Colab free tier (≤12 h sessions,
  unnamed/older GPU, no SSH/remote-desktop without paid balance), Kaggle
  notebooks (weekly quota, ~30 h commonly reported), HF ZeroGPU (short
  demos), and small serverless credits (e.g. Modal). None is a stable
  always-on inference host, so the launcher treats them as out-of-scope for
  the MVP and says so. ([1](https://gpuperhour.com/blog/free-cloud-gpus-and-credits))

### RunPod — first real provider integration

- REST **v2** (v1 deprecated). Auth: `Authorization: Bearer <key>`, keys are
  scope-limited (`pods:write` needed to create).
- Create pod: `POST https://api.runpod.io/v2/pods` with exactly one of
  `gpu`/`cpu`; GPU body carries `id`, `count`, CUDA constraints
  (`allowedCudaVersions`/`minCudaVersion`), RAM/vCPU minimums; optional
  `dataCenterIds`, `disk`, mounts (persistent vs network/global are mutually
  exclusive), templates (explicit fields override template, `env` merges).
- Live catalog: `GET /v2/catalog/gpus` returns per-GPU `memory` (VRAM) and
  `price: {secure, community, serverless}` $/hr. Dated example from docs:
  RTX 4090 secure $0.44/hr, community $0.31/hr. **The adapter fetches this
  live; the doc number is illustrative only.**
  ([1](https://docs.runpod.io/api-reference-v2/pods/create-a-pod), [2](https://docs.runpod.io/api-reference-v2/overview), [4](https://docs.runpod.io/api-reference-v2/catalog/list-gpu-types), [3](https://docs.runpod.io/get-started))

### Vast.ai — cheapest GPUs, marketplace caveats

- Two-step: search offers `POST /api/v0/bundles/` (filters: `gpu_name`,
  `num_gpus`, `reliability`, `verified`, `rentable`, `type: ondemand|bid`),
  then accept with `PUT /api/v0/asks/{offer_id}/` (needs at least `image`;
  `disk`, `runtype: ssh_direct`, `env`, `label`; interruptible requires bid
  `price`). Returns `{"success": true, "new_contract": <id>}`.
- Pricing is host-set (compute per-second + **storage billed continuously,
  including while stopped**) + bandwidth per GB. Delete the instance to
  stop storage billing; expired instances are deleted ~48 h later.
- Auth: Bearer API key + SSH **public** key uploaded in the console (applied
  at container creation).
  ([1](https://docs.vast.ai/api-reference/creating-instances-with-api), [2](https://docs.vast.ai/api-reference/instances/create-instance), [3](https://docs.vast.ai/guides/pricing), [5](https://cloud.vast.ai/create/))

### Recommendation encoded in the launcher

1. **Genuinely free smoke test:** OCI Always Free Arm VM + 7B Q4 model on
   CPU (slow), or the built-in mock flow (instant, no model at all).
2. **Cheapest real GPU:** Vast.ai on-demand (shop reliability ≥0.98) or
   RunPod community/secure — decided by the *live* catalog at run time.
3. **Hyperscalers (GCP/OCI/AWS):** only worth it with a billing account +
   GPU quota already approved; hence *guided* adapters (official CLI login,
   quota guidance, generated remote script) instead of pretending to
   auto-provision. GCP example list prices (dated, us-central1): T4
   $0.35/GPU-hr, L4 g2-standard-4 $0.71/hr, a2-highgpu-1g (A100 40GB)
   $3.67/hr — always re-check the pricing page.
   ([2](https://cloud.google.com/products/compute/pricing/accelerator-optimized), [4](https://finopsdaily.com/gcp-cost-calculator/))

---

## B. Inference engines (headless Linux + OpenAI-compatible?)

| Engine | Headless Linux | Port | Auth | Formats | Verdict |
|---|---|---|---|---|---|
| **Ollama** | ✅ first-class | 11434 | **none built-in** | GGUF | **MVP default.** Simplest install/pull/serve; OpenAI-compat `/v1` subset (+ Anthropic route in recent builds). Localhost + tunnel/proxy is mandatory. ⚠️ 12,269 exposed unauthenticated instances counted Feb 2026 (LeakIX), ~1k on a 2024 RCE CVE. |
| **vLLM** | ✅ | 8000 | `--api-key` ✅ | FP16/FP8/AWQ/GPTQ (GGUF recent) | Production throughput (PagedAttention, continuous batching). Tool calls need `--enable-auto-tool-choice --tool-call-parser <family>` (Qwen3-Coder: `qwen3_coder`, vLLM ≥0.15). |
| **llama.cpp `llama-server`** | ✅ | 8080 | `--api-key` ✅ | GGUF | Broadest HW incl. CPU/ARM free tiers; `--jinja` for tool calls; OpenAI + Anthropic routes. |
| **SGLang** | ✅ | 30000 | `--api-keys` ✅ | FP8/AWQ/W4A8 | RadixAttention prefix caching suits agentic loops; smaller ecosystem. |
| **LM Studio** | ⚠️ now supported headless | 1234 | permission keys | GGUF/MLX | `llmster` daemon (0.4.x): `curl -fsSL https://lmstudio.ai/install.sh \| bash`, `lms daemon up`, `lms get`, `lms server start`. **Not** the old GUI-only story — but JIT-load toggle changes `/v1/models` semantics and idle models auto-unload. Ships as experimental. |
| LocalAI | ✅ | 8080 | varies | multi-backend | Not in MVP default path (adapter slot reserved). |

Sources: engine comparison reporting Oct–Dec 2026 releases (vLLM v0.30/v0.34,
SGLang v0.5.21+, llama.cpp, Ollama v0.35–v0.40), Ollama OpenAI-compat docs,
LM Studio official headless/llmster docs.
([1](https://vdf.ai/blog/vllm-vs-ollama-vs-llama-cpp/), [2](https://agentpedia.codes/blog/ollama-vs-lm-studio-vs-llama-cpp-vs-vllm-sglang-2026), [4](https://www.qovery.com/blog/self-host-open-source-llm-setups), [5](https://lmstudio.ai/docs/developer), [3](https://lmstudio.ai/docs/app/basics/lmstudio-vs-llmster-vs-lms))
Quant formats are **not interchangeable**: vLLM prefers FP8/AWQ/GPTQ over
GGUF; FP8 needs Hopper-class+. The catalog therefore records per-model
preferred engines. ([4](https://www.qovery.com/blog/self-host-open-source-llm-setups))

API-surface caveat that shapes the proxy/agents design: “OpenAI-compatible”
in 2026 usually means *Chat Completions only*. Codex needs **Responses**,
Claude Code needs **Anthropic Messages** — see §D. ([2](https://continuumcode.ai/guides/openai-compatible-api/), [5](https://github.com/Helldez/BigMoeOnEdge/issues/382))

---

## C. Models (catalog decisions)

- **Qwen3-Coder-30B-A3B** (Apache-2.0, 30.5B total / 3.3B active MoE, 262K
  native ctx): the single-24GB-GPU flagship. Q4_K_M GGUF ≈ 17.3 GB on disk
  (~19 GB as an Ollama tag). ⚠️ KV cache at 32K ctx ≈ 3.2 GB + runtime
  overhead ⇒ ~24 GB total — **borderline on a 24 GB card at 32K, comfortable
  ≤16K** (or Q3_K_M). Non-thinking only; card sampling temp 0.7/top-p 0.8.
  ([1](https://huggingface.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF), [4](https://localmodel.run/model/qwen3-coder-30b-a3b), [2](https://vdf.ai/blog/best-local-llm-for-coding/))
- **Qwen2.5-Coder 32B/14B/7B** (Apache-2.0, dense): predictable ladder from
  “needs a real GPU” (32B) to “runs on a free-tier ARM CPU, slowly” (7B) —
  the latter is the free-path smoke test.
- **Devstral Small (24B):** built for agents; several variants (2505, Small 2)
  under differing/modified terms — catalog flags “verify exact repo +
  license”. ([3](https://intelligibberish.com/articles/best-local-coding-models-by-vram/))
- **DeepSeek-R1-Distill-Qwen-32B** (MIT-ish): reasoning-first, verbose/slow
  first-token — poor fit for tight agent loops despite coding ability.
- **gpt-oss-20b** (Apache-2.0 MoE): strong tool calling; native MXFP4,
  GGUF quants are community conversions.
- GLM-4.7-Flash etc. were left **out** of the curated catalog: research
  showed Ollama tags retired/not pushed in 2026 and vLLM/SGLang paths needing
  nightly wheels — exactly the kind of unverifiable recommendation the spec
  forbids. Users can still pass any HF id (`--model owner/name`); sizes are
  then labelled estimates. ([3](https://intelligibberish.com/articles/best-local-coding-models-by-vram/))
- “Uncensored” models: not curated. Marketing ≠ capability or licence; the
  catalog ranks by coding/tool-call evidence, licence clarity, and fit math
  (weights×1.15 + KV(ctx) + 1 GB), and anything custom is flagged unverified.

---

## D. Coding agents (the protocol matrix is the product insight)

| Agent | Wire protocol needed | Base URL you set | Key config |
|---|---|---|---|
| OpenCode | Chat Completions | `…/v1` (+ `/chat/completions` appended) | `opencode.json` `provider.<id>.options.{baseURL,apiKey:"{env:…"}` |
| Aider | Chat Completions (via LiteLLM) | `openai-api-base: …/v1`, model `openai/<id>` | `OPENAI_API_KEY` env (⚠️ shadows real OpenAI key in that shell) |
| Continue | Chat Completions | `apiBase: …/v1` in `config.yaml` | `apiKey: ${ENV}` |
| Cline / Roo Code | Chat Completions | extension form `…/v1` | extension-stored (guided adapter) |
| **Codex CLI** | **Responses** (`POST /v1/responses`; `wire_api="chat"` removed in 0.122) | `base_url = …/v1` in `~/.codex/config.toml` | `env_key` (never mix with `requires_openai_auth`) |
| **Claude Code** | **Anthropic Messages** (`POST /v1/messages`) | `ANTHROPIC_BASE_URL` = **bare origin, no `/v1`** | `ANTHROPIC_AUTH_TOKEN` (Bearer) or `ANTHROPIC_API_KEY` (`x-api-key`) — try the one your gateway accepts |

The #1 failure mode is `/v1` duplication: OpenAI-shaped clients want `…/v1`
(they append paths); Claude Code wants the origin (it appends `/v1/messages`)
— set `/v1` there and you get `/v1/v1/messages` 404s that look like “model
not found”. The launcher encodes these rules per-adapter and ships
`--responses-probe` / `--anthropic-probe` so agents are only configured
against endpoints that actually speak their protocol.
([1](https://haimaker.ai/blog/opencode-custom-provider-setup/), [3](https://github.com/levantri10/agent-provider-configs), [1](https://dev.to/hopbase/setting-up-custom-anthropicbaseurl-openaibaseurl-for-teams-in-claude-code-codex-cli-and-4jbe), [2](https://continuumcode.ai/guides/openai-compatible-api/), [3](https://dev.to/llmcoder/claude-code-with-your-own-gateway-five-places-it-breaks-1n93), [4](https://dev.to/piano505/pointing-claude-code-and-codex-at-a-custom-api-endpoint-the-v1-rule-behind-most-404s-3bch))

OpenCode 1.x (`provider`/`npm`/`options`) vs 2.x (`providers`/`package`/`settings`)
config shapes differ; 2.x still reads the older shape per research, so the
adapter writes the widely-compatible 1.x shape and tells users to restart +
`/models`. ([4](https://dev.to/super_lewis/opencode-custom-provider-the-config-that-works-on-1x-and-2x-plus-image-and-video-over-mcp-4icc))

---

## E. Architecture decisions taken from this research

1. **Stdlib-only Python CLI** (one codebase for Windows/macOS/Linux; no
   per-OS shell-script logic). → ADR-001.
2. **Mock provider + mock engine first**: the entire laptop workflow is
   provable offline; real providers slot into the same interfaces. → ADR-002.
3. **SSH-tunnel-first transport**, authenticated local proxy as the
   multi-agent option; engines never bind publicly. → ADR-003.
4. **Ollama-first remote, vLLM for scale**; LM Studio experimental (llmster).
5. **Protocol probes gate agent configuration** (Codex/Claude Code).
6. **Guided hyperscalers**: automate auth guidance + remote bootstrap;
   don’t fake quota/billing automation that needs per-account approval.
