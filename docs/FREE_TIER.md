# Free-tier capability & eligibility model

CloudForge classifies every provider and free option into exactly one
honest category (`src/cloudai_launcher/free_tier.py`, mirrored on each
provider's `ProviderInfo.free_category` — a test keeps them consistent):

| Category | Meaning | Examples |
|---|---|---|
| **FREE** | Genuinely free, no expiry | mock simulator (labelled simulated; not a real machine) |
| **FREE WITH LIMITS** | Permanently free inside hard limits | Oracle Always Free A1; HF ZeroGPU included quota |
| **TRIAL / CREDIT** | Time- or credit-limited promotion | GCP $300/90-day; AWS 12-month intro credits; OCI $300/30-day GPU trial |
| **PAID** | Pay-as-you-go / prepaid only | RunPod, Vast |
| **EXCLUDED** | Not usable for persistent SSH hosting | Google Colab managed runtimes |

Facts below were researched against official docs on 2026-12-28
(offline fixtures: `tests/fixtures/oracle_free_tier.json`,
`tests/fixtures/zerogpu.json`). No paid APIs were called, no accounts
were created, no cloud resources were provisioned for this research.

## Provider comparison (free-relevant truth)

| Provider | Category | Free CPU/RAM/storage reality | Arch | Region/capacity notes |
|---|---|---|---|---|
| mock | FREE (simulated) | Simulated offers; nothing created or billed | any | n/a — local simulator only |
| oci (Oracle Always Free) | FREE WITH LIMITS ⚠️ | A1.Flex Arm 2 OCPU / 12 GB (1,500 OCPU-h + 9,000 GB-h/mo); E2.1.Micro AMD 1/8 OCPU / 1 GB ×2; 200 GB block-volume pool (boot+block) + 20 GB object storage; **no GPU**. **⚠️ New-account signup requires payment-method verification (temporary authorization may occur) — NOT an eligible option under the zero-payment-method policy; existing tenancy only, after confirming no paid resources / no billing exposure** | arm64 + x86_64 | **Home region only**; A1 any AD except South Korea North (Chuncheon); "out of host capacity" is temporary — retry ADs/times, never upgrade to PAYG to chase it. **Idle reclamation**: 7-day p95 CPU <20% AND network <20% AND (A1) memory <20% → may be reclaimed |
| gcp | TRIAL / CREDIT | $300/90-day trial **excludes GPUs** (no attach, no quota raises); always-free e2-micro has no GPU | x86_64 | GPU needs billing account + per-region quota (starts 0) = paid path |
| aws | TRIAL / CREDIT | 12-month intro credits cover select services; GPU instances start at 0 quota pending approved increase | x86_64 (+ Graviton) | Billed once trial/credit allowances end |
| runpod | PAID | Per-second billing; no free GPU tier; volumes $0.09/GB/mo from creation | x86_64 | Prepaid balance required |
| vast | PAID | Prepaid credits; host-set hourly prices; no free tier | x86_64 | Prepaid balance required |

### Oracle Always Free — eligibility disclosure (read first)

Oracle stays **FREE WITH LIMITS** as a *resource* category — but that
category describes the resources, not the signup. Explicit metadata on
the registry entry (`free_tier.FreeTierInfo`, surfaced by
`providers`, `init --free-only` step records, and
`assert_free_only` evidence):

- `payment_method_required = True` — Oracle signup requires
  payment-method verification.
- `verification_authorization` — the verification **may place a
  temporary authorization on the card (later reversed)**. Always Free
  resources remain $0, but the signup step is not zero-payment.
- `signup_restrictions` — under CloudForge's **zero-payment-method
  policy, creating a new Oracle account is NOT recommended and is not
  an eligible free-only option**. An **existing** Always Free tenancy
  may be used only after the user confirms it has **no paid resources
  and no outstanding billing exposure** (no Pay-As-You-Go upgrade).
- `resource_limits` — the full entitlement, spelled out (home region
  only; beyond limits = billed).
- `eligibility_verified_at = 2026-12-28` — when these facts were last
  checked against official docs.

CloudForge **never automatically upgrades** an Oracle account and
never creates accounts or instances.

### Guided onboarding (existing tenancy; honest automation boundary)

CloudForge **never creates** the Oracle instance, account, or billing
profile — and never upgrades one. With an existing, confirmed-free
tenancy you create the instance yourself in the OCI console;
CloudForge then guides and connects:

1. Console → Compute → Create instance in your **home region**:
   `VM.Standard.A1.Flex` (Arm, 2 OCPU / 12 GB), an AD other than
   Chuncheon, image labelled *Always Free-eligible*, boot volume inside
   the shared 200 GB pool, your SSH public key attached.
3. "Out of host capacity" → retry other ADs or later. Do **not** upgrade
   to Pay-As-You-Go to chase capacity on a zero budget.
4. Remember idle reclamation (above) — an unused Always Free VM may be
   reclaimed by Oracle.
5. Verify the SSH host key before connecting (see trust workflow
   below), then run the generated bootstrap over SSH and open the
   localhost tunnel. Inference binds loopback on the VM; nothing is
   exposed publicly.

Full step text: `cloudai providers` / `init --provider oci` guidance
(`providers/hyperscalers.py`).

## ARM64-aware engine compatibility

Free ARM machines (Oracle A1) make architecture honesty load-bearing.
Each engine declares `EngineInfo.architectures`; only declared builds
are recommended for an architecture (`engines.supporting(arch)`):

| Engine | x86_64 | arm64 | Notes |
|---|---|---|---|
| Ollama | ✅ | ✅ | Official ARM64 Linux builds — the default choice for A1 |
| llama.cpp | ✅ | ✅ | Builds for ARM64 (incl. Ampere) |
| vLLM | ✅ | ✅ (caveated) | Official aarch64 wheels/images since v0.10.2; ARM serving is newer/less battle-tested than x86_64 |
| SGLang | ✅ | ❌ | ARM64 experimental/limited upstream — treat as x86_64-only |
| LM Studio (llmster) | ✅ | ❌ unverified | Tested builds are x86_64/AVX2; ARM64 Linux explicitly untested upstream — do not plan an ARM deployment around it |
| mock | any | any | Local simulator only |

## Model-fit for limited free machines

`recommend_models_for_limited_machine()` (and
`cloudai models recommend --arch arm64`) uses the same compatibility
arithmetic as planning (weights ×1.15 + KV cache + 1 GB vs RAM/VRAM,
plus disk) and filters by engine architecture support.

Reality check for Oracle A1 (12 GB RAM, CPU-only): at 8K context only
the 7B-Q4 class fits comfortably (`qwen2.5-coder-7b-q4_k_m`, ~4.7 GB
weights, ~6.9 GB required). That is a **smoke-test class** box:
CPU-only generation is slow and painful for agentic coding loops —
fitting in RAM is not the same as usable speed. Keep context small.

## Non-VM free options (evaluated separately, never SSH hosts)

### Hugging Face ZeroGPU — FREE WITH LIMITS, shared inference

ZeroGPU is **not a VM**: shared RTX Pro 6000 Blackwell GPUs (large =
half GPU/48 GB VRAM, xlarge = full/96 GB) behind Gradio Spaces, with
queueing and 60-second default duration reservations. Included daily
quota (resets 24 h after first use): unauthenticated 2 min, free
account 5 min, PRO/Team 40 min, Enterprise 60 min; beyond quota, PRO
credits bill $1/10 min (PAID). There is no SSH, no persistent server,
no volume — it cannot host a private always-on coding-agent endpoint
within free quotas. CloudForge classifies it `FREE WITH LIMITS` /
`shared-inference` / `provisionable_vm=False` and `--free-only`
refuses it as a deployment target.

### Google Colab — EXCLUDED

Colab managed notebooks are explicitly **excluded** from persistent
SSH/proxy hosting: runtimes are ephemeral and managed, are not a
server you control, and keeping one alive as a permanent inference
host conflicts with the service model/terms (idle disconnects, no
inbound networking guarantees). Fine for interactive experiments;
never a CloudForge deployment target.

## Strict `--free-only` policy

`init --free-only` (both CLIs) and `providers --free-only` enforce the
policy in `free_tier.assert_free_only()` (also
`Provider.guard_free_only()`):

- **Refuses** PAID, TRIAL/CREDIT, and EXCLUDED categories.
- **Refuses** unknown/unclassified providers (strict means strict).
- **Refuses** any known-positive hourly price on the reviewed offer
  (the mock simulator's fictional price is the single labelled
  exception).
- **Refuses** persistent storage beyond the provider's free
  entitlement (Oracle: 200 GB pool).
- Refusal happens **before** provisioning; nothing is created.

`providers --free-only` lists only FREE / FREE WITH LIMITS VM
providers, plus the labelled non-VM options section (ZeroGPU/Colab)
for information.

## SSH host-key trust workflow (security review)

> `StrictHostKeyChecking=accept-new` is **trust-on-first-use (TOFU)**:
> OpenSSH silently records whatever key is presented, with **no
> independent verification**. It is a transport convenience, never
> proof of identity. CloudForge must never — and now does not — report
> an `accept-new`-onboarded host as "verified".

A host counts as **verified** only through the explicit fingerprint
workflow (`cloudforge ssh …` / `cloudai ssh …`, helpers in
`tunnel.py`):

1. `ssh fingerprint --host <ip>` — fetches the host key with
   `ssh-keyscan` and prints its SHA256 fingerprint.
2. Compare that fingerprint **out-of-band** with the provider console
   (e.g. the fingerprint shown on the OCI instance details page).
3. `ssh trust --host <ip> --fingerprint SHA256:...` — pins the key
   into CloudForge's pin file (`<config-dir>/known_hosts.cloudforge`,
   mode 0600) and records the host in the verified registry
   (`known_hosts.cloudforge.verified.json`). A mismatched fingerprint
   pins nothing; a different key for an already-pinned host is refused
   (possible MITM/rekey — investigate out-of-band first).
4. From then on, SSH/tunnel commands for that host automatically use
   the pin file with `StrictHostKeyChecking=yes` (CloudForge mode
   `verified`), which fails closed on any key change.

`ssh status --host <ip>` reports honestly: `verified …` only for
step-3 pins; `pinned but NOT independently verified …` for plain
TOFU entries; `not verified (… hashed entries …)` when OpenSSH hashed
its auto-recorded entries (many distros default `HashKnownHosts yes`,
making TOFU entries unattributable by hostname); otherwise `unknown`.

`StrictHostKeyChecking=no` remains rejected by construction in both
`SSHExecutor` and `build_tunnel_command`. Modes: `verified`/`yes`,
`ask`, `accept-new` (TOFU — CLI prints a warning pointing at
`ssh trust`). Inference is never exposed publicly by default: engines
bind loopback on the remote, the tunnel forwards to a localhost port,
and the proxy binds non-localhost only behind the explicit
`--i-understand-exposure` flag (see `docs/SECURITY.md`).

## End-to-end deployment checklist (existing free Linux VM)

For an **existing** Always Free VM (see disclosure above — existing
tenancy confirmed free of paid resources/billing exposure). Every step
is explicit and verified; nothing is silently created or exposed.

**0. Precondition — tenancy confirmation.** In the OCI console confirm:
account is Always Free (no PAYG upgrade), no paid resources, no
outstanding charges. CloudForge never creates/upgrades accounts.

**1. SSH fingerprint verification** (never `accept-new` as a shortcut):

```bash
cloudai ssh fingerprint --host <vm-ip>
# compare SHA256 fingerprint with the instance details page in the console
cloudai ssh trust --host <vm-ip> --fingerprint SHA256:<console-value>
cloudai ssh status --host <vm-ip>        # expect: verified ...
```

Verified hosts are then enforced automatically (pin file +
`StrictHostKeyChecking=yes`) by the executor and tunnel.

**2. Engine bootstrap** (remote install; engine binds loopback only):

```bash
cloudai engine install --engine ollama --ssh-host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519
cloudai engine start   --engine ollama --ssh-host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519
cloudai engine health  --engine ollama --ssh-host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519
```

**3. Remote model download** (to the VM's persistent storage — never
downloaded to your laptop in this flow; 7B-Q4 class suits 12 GB):

```bash
cloudai remote-model download --model qwen2.5-coder-7b-q4_k_m --engine ollama --ssh-host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519
cloudai remote-model verify   --model qwen2.5-coder-7b-q4_k_m --engine ollama --ssh-host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519
```

**4. Inference test** (remote loopback health, then through the tunnel
in step 5): `engine health` above proves the remote engine answers on
`127.0.0.1`; after tunnelling:

```bash
cloudai test-endpoint --base-url http://127.0.0.1:11434/v1 --model qwen2.5-coder-7b-q4_k_m
```

**5. Secure tunnel** (localhost only; verified host-key mode):

```bash
cloudai tunnel --host <vm-ip> --ssh-user ubuntu --identity-file ~/.ssh/id_ed25519 --strict-host-key-checking verified --known-hosts-file <pin path printed by ssh trust>
```

Agents now reach inference at `http://127.0.0.1:11434/v1`. Nothing is
bound publicly on either side.

**6. Local OpenCode connection:**

```bash
cloudai agents configure opencode --base-url http://127.0.0.1:11434/v1 --model qwen2.5-coder-7b-q4_k_m
# launch OpenCode in your project; send a smoke-test prompt and confirm
# replies come through the tunnel (exit the tunnel and it must stop)
```

Honesty note: this checklist was assembled from the verified command
surface and exercised in simulation/loopback tests; a live run against
a real Always Free VM has **not** been performed (would need the
user's own existing tenancy). Steps fail loudly rather than faking
success — e.g. capacity errors, fingerprint mismatches, and engine
health failures all stop the flow.

## Evidence labels

- Free-tier facts: researched from official docs 2026-12-28, frozen as
  offline fixtures with source URLs (`tests/fixtures/`).
- ARM64 engine claims: upstream release/docs evidence recorded in
  adapter notes; LM Studio ARM64 deliberately **unverified**.
- No real cloud was contacted, no account created, no resource
  provisioned, no inference run on real free hardware in this
  milestone. Oracle/ZeroGPU behaviour at runtime remains **unverified
  live** — the model encodes documented entitlements, and says so.
