"""Free-tier capability + eligibility model (brief: free-only discovery).

Every provider and free option is classified into exactly one honest
category:

- FREE              -- genuinely free, no expiry (mock simulator = FREE
                       but labelled simulated; it is not a real machine)
- FREE WITH LIMITS  -- permanently free within hard limits (Oracle
                       Always Free A1; HF ZeroGPU included quota)
- TRIAL / CREDIT    -- time- or credit-limited promotions (GCP $300/90d,
                       AWS 12-month free tier, OCI $300/30d trial GPUs)
- PAID              -- pay-as-you-go / prepaid only (RunPod, Vast)
- EXCLUDED          -- not usable for persistent SSH hosting (Colab)

Facts here were researched against official docs on 2026-12-28 (see
docs/FREE_TIER.md for sources). `assert_free_only` is the strict policy
gate behind `init --free-only`: it refuses PAID/TRIAL_CREDIT/EXCLUDED
providers, any known-positive hourly price (mock's simulated price
excepted and labelled), and storage requests the provider does not
entitle for free. Unknown category = refuse (strict means strict).
"""
from __future__ import annotations

from dataclasses import dataclass

from .errors import ProviderError

FREE = "FREE"
FREE_WITH_LIMITS = "FREE_WITH_LIMITS"
TRIAL_CREDIT = "TRIAL_CREDIT"
PAID = "PAID"
EXCLUDED = "EXCLUDED"

CATEGORY_LABELS = {
    FREE: "FREE",
    FREE_WITH_LIMITS: "FREE WITH LIMITS",
    TRIAL_CREDIT: "TRIAL / CREDIT",
    PAID: "PAID",
    EXCLUDED: "EXCLUDED",
}


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, category)


@dataclass(frozen=True)
class FreeTierInfo:
    name: str
    category: str
    summary: str
    kind: str = "vm"                      # vm | shared-inference | excluded
    provisionable_vm: bool = True         # False: not an SSH VM you can host on
    cpu_arch: str = ""                    # x86_64 | arm64 | mixed | ""
    ram_gb: float | None = None           # largest Always-Free RAM (VM kinds)
    storage_gb_free: float | None = None  # included free storage pool
    gpu_capable_free: bool = False        # can the FREE entitlement run a GPU?
    region_notes: str = ""
    capacity_notes: str = ""
    idle_reclamation: str = ""
    eligibility_notes: str = ""
    simulated: bool = False
    # Explicit signup/billing-exposure disclosure metadata (eligibility
    # correction). Defaults keep non-Oracle entries honest-by-omission;
    # Oracle opt-in below discloses that NEW signups require a payment
    # method (possibly with a temporary verification authorization), so
    # under the zero-payment-method policy they are NOT recommended --
    # only pre-existing tenancies confirmed free of paid resources and
    # billing exposure are usable.
    payment_method_required: bool = False
    verification_authorization: str = ""  # temporary-auth disclosure
    signup_restrictions: str = ""         # who must NOT sign up, and why
    resource_limits: str = ""             # entitlement limits, spelled out
    eligibility_verified_at: str = ""     # ISO date these facts were checked

    @property
    def label(self) -> str:
        return category_label(self.category)


PROVIDER_FREE_TIERS: dict[str, FreeTierInfo] = {
    "mock": FreeTierInfo(
        name="mock", category=FREE, simulated=True, cpu_arch="any",
        summary="Simulated provider: nothing is created or billed. "
                "For offline demos/tests only -- not a real machine.",
        eligibility_notes="No account, no card, no network."),
    "oci": FreeTierInfo(
        name="oci", category=FREE_WITH_LIMITS, cpu_arch="arm64 (A1) + x86_64 (micro AMD)",
        ram_gb=12.0, storage_gb_free=200.0,
        summary="Oracle Always Free: VM.Standard.A1.Flex Arm 2 OCPU / 12 GB "
                "(1,500 OCPU-hours + 9,000 GB-hours/month) + 2x "
                "VM.Standard.E2.1.Micro (AMD, 1/8 OCPU, 1 GB). 200 GB total "
                "block-volume pool (boot+block) + 20 GB object storage.",
        region_notes="Home region ONLY. A1: any availability domain except "
                     "South Korea North (Chuncheon); E2.1.Micro: one AD.",
        capacity_notes="Creating A1 often fails with 'out of host capacity' "
                       "(temporary); retry other ADs/times. Never upgrade "
                       "to Pay-As-You-Go to chase capacity on a free budget.",
        idle_reclamation="Idle Always Free instances may be reclaimed: over "
                         "7 days, p95 CPU <20% AND network <20% AND (A1 "
                         "only) memory <20% deems an instance idle.",
        eligibility_notes="DISCLOSURE: new-account signup requires "
                            "payment-method verification (temporary "
                            "authorization may occur) -- NOT recommended "
                            "under the zero-payment-method policy. An "
                            "EXISTING Always Free tenancy may be used "
                            "after confirming it has no paid resources "
                            "and no outstanding billing exposure. "
                            "$300/30-day trial credits are a separate "
                            "TRIAL bucket, excluded by --free-only.",
        payment_method_required=True,
        verification_authorization="Oracle signup payment-method "
            "verification MAY place a temporary authorization on the "
            "card provided (later reversed). The Always Free resources "
            "themselves remain $0, but the signup verification step is "
            "not zero-payment.",
        signup_restrictions="NEW accounts: signup requires payment-"
            "method verification, so creating a new Oracle account is "
            "NOT recommended and is not an eligible option under the "
            "zero-payment-method policy. EXISTING tenancy: usable only "
            "if the user confirms it has no paid resources and no "
            "outstanding billing exposure (no Pay-As-You-Go upgrade). "
            "CloudForge never creates accounts or instances and never "
            "upgrades an account.",
        resource_limits="Always Free entitlement, HOME REGION ONLY: "
            "A1.Flex Arm 2 OCPU / 12 GB (first 1,500 OCPU-hours + "
            "9,000 GB-hours/month); 2x E2.1.Micro AMD (1/8 OCPU, "
            "1 GB RAM); 200 GB block-volume pool (boot+block combined) "
            "+ 5 backups; 20 GB object storage. Resources outside the "
            "home region -- or beyond these limits -- are BILLED.",
        eligibility_verified_at="2026-12-28"),
    "gcp": FreeTierInfo(
        name="gcp", category=TRIAL_CREDIT, cpu_arch="x86_64",
        summary="$300 free-trial credit (90 days) EXCLUDES GPUs: trial "
                "accounts cannot attach GPUs or raise quota. The "
                "always-free e2-micro CPU VM exists but has no GPU and "
                "is not inference-practical for coding models.",
        eligibility_notes="GPU use needs a billing account + per-region GPU "
                          "quota (new projects start at 0) = paid path."),
    "aws": FreeTierInfo(
        name="aws", category=TRIAL_CREDIT, cpu_arch="x86_64 (+ arm64 Graviton)",
        summary="12-month introductory free tier / credits cover select "
                "services; new accounts start with 0 quota for NVIDIA GPU "
                "instances until a quota increase is approved.",
        eligibility_notes="GPU instances require quota approval and are "
                          "billed once trial/credit allowances end."),
    "runpod": FreeTierInfo(
        name="runpod", category=PAID, cpu_arch="x86_64",
        summary="Pay-as-you-go per-second billing; no permanent free GPU "
                "tier. Network volumes bill hourly from creation "
                "($0.09/GB/mo STANDARD) until deleted.",
        eligibility_notes="Prepaid balance required; promotional credits "
                          "are TRIAL, not FREE."),
    "vast": FreeTierInfo(
        name="vast", category=PAID, cpu_arch="x86_64",
        summary="Prepaid marketplace credits; host-set hourly prices; "
                "no free GPU tier. Local volumes are host-offer priced.",
        eligibility_notes="Prepaid balance required before renting."),
}

# Non-VM free options: evaluated separately, never provisioned as SSH VMs.
SHARED_INFERENCE_OPTIONS: dict[str, FreeTierInfo] = {
    "zerogpu": FreeTierInfo(
        name="zerogpu", category=FREE_WITH_LIMITS, kind="shared-inference",
        provisionable_vm=False, cpu_arch="n/a (shared managed GPUs)",
        summary="Hugging Face ZeroGPU: shared RTX Pro 6000 Blackwell "
                "(large = half GPU / 48 GB VRAM, xlarge = full / 96 GB) "
                "behind Gradio Spaces. Included daily quota: 2 min "
                "unauthenticated, 5 min free account (40 min PRO); "
                "resets 24h after first use. Beyond quota, PRO credits "
                "bill $1/10 min (PAID -- excluded by --free-only).",
        eligibility_notes="Free HF account (verified email, >30 days old) "
                          "can also host up to 2 ZeroGPU Spaces. Calls "
                          "consume the CALLER's quota; X-IP-Token identity "
                          "path affects rate limits.",
        capacity_notes="Queueing + 60s default duration reservations make "
                       "it unsuitable as a persistent private coding-agent "
                       "endpoint. No SSH, no persistent server, no volume."),
}

EXCLUDED_OPTIONS: dict[str, FreeTierInfo] = {
    "colab": FreeTierInfo(
        name="colab", category=EXCLUDED, kind="excluded",
        provisionable_vm=False,
        summary="Google Colab managed notebooks are EXCLUDED from "
                "persistent SSH/proxy hosting: runtimes are ephemeral, "
                "managed, and not a server you control; keeping a "
                "runtime alive as a permanent inference host conflicts "
                "with the service terms and reliability model (idle "
                "disconnects, no inbound networking guarantees).",
        eligibility_notes="May be fine for interactive notebook experiments; "
                          "never a CloudForge deployment target."),
}


def free_tier_for(provider_name: str) -> FreeTierInfo | None:
    return PROVIDER_FREE_TIERS.get((provider_name or "").lower())


def assert_free_only(provider_name: str, *, hourly_usd: float | None = None,
                     storage_gb: float = 0.0) -> dict:
    """Strict `--free-only` gate. Returns evidence dict or raises ProviderError.

    Refuses: PAID / TRIAL_CREDIT / EXCLUDED categories, unknown
    categories, any known-positive hourly price (except the mock
    simulator's labelled fictional price), and storage the provider
    does not entitle for free.
    """
    name = (provider_name or "").lower()
    rec = free_tier_for(name)
    if rec is None:
        raise ProviderError(
            f"--free-only refused: provider {provider_name!r} has no "
            "verified free entitlement (unknown category). Strict policy "
            "allows only explicitly FREE / FREE WITH LIMITS providers.")
    if rec.category in (PAID, TRIAL_CREDIT, EXCLUDED):
        raise ProviderError(
            f"--free-only refused: {name} is {rec.label}, not free. "
            f"{rec.summary} Nothing was provisioned.")
    if not rec.provisionable_vm:
        raise ProviderError(
            f"--free-only refused: {name} is not a provisionable VM "
            f"({rec.kind}); it cannot host a persistent SSH endpoint.")
    if hourly_usd is not None and hourly_usd > 0 and not rec.simulated:
        raise ProviderError(
            f"--free-only refused: {name} offer is priced at "
            f"${hourly_usd:.4f}/h. Free-only allows only $0 resources. "
            "Nothing was provisioned.")
    if storage_gb and float(storage_gb) > 0:
        entitled = rec.simulated or (
            rec.storage_gb_free is not None
            and float(storage_gb) <= rec.storage_gb_free)
        if not entitled:
            raise ProviderError(
                f"--free-only refused: {name} does not include "
                f"{float(storage_gb):g} GB of free persistent storage "
                f"(free entitlement: {rec.storage_gb_free} GB). "
                "Paid storage is refused under --free-only.")
    return {"provider": name, "category": rec.category,
            "label": rec.label, "simulated": rec.simulated,
            "storage_gb": float(storage_gb or 0.0),
            "payment_method_required": rec.payment_method_required,
            "verification_authorization": rec.verification_authorization,
            "signup_restrictions": rec.signup_restrictions,
            "resource_limits": rec.resource_limits,
            "eligibility_verified_at": rec.eligibility_verified_at}


def recommend_models_for_limited_machine(*, ram_gb: float, vram_gb: float = 0.0,
                                         disk_gb: float = 100.0, arch: str = "",
                                         context_tokens: int = 8192,
                                         quant: str | None = None,
                                         limit: int = 8) -> list[dict]:
    """Catalog models that (estimated) fit a small/free machine.

    Uses the same compatibility arithmetic as planning (weights x1.15 +
    KV(cache) at the requested context + 1 GB vs VRAM-or-RAM, plus disk).
    When `arch` is given, only models with an engine that supports that
    architecture are recommended. CPU-only fits carry an explicit
    slowness warning -- fitting in RAM is not the same as usable speed.
    """
    from .compatibility import MachineSpec
    from .compatibility import check as compat_check
    from .engines.adapters import engines_supporting
    from .models_registry import list_models

    engine_ok = engines_supporting(arch) if arch else None
    machine = MachineSpec(gpu_name="free/limited machine (no GPU)" if vram_gb == 0
                          else "free/limited machine",
                          gpu_vram_gb=vram_gb, ram_gb=ram_gb, disk_gb=disk_gb)
    results: list[dict] = []
    for model in list_models():
        res = compat_check(model, machine, quant=quant,
                           context_tokens=context_tokens)
        if not res.ok:
            continue
        engines = [e for e in model.preferred_engines
                   if engine_ok is None or e in engine_ok]
        if arch and not engines:
            continue
        notes = []
        if vram_gb == 0:
            notes.append("CPU-only: fits in RAM but generation will be "
                         "slow (smoke-test class, painful for agentic coding); "
                         "keep context small.")
        if arch:
            notes.append(f"engine(s) with {arch} builds: {', '.join(engines)}")
        results.append({
            "model_id": model.model_id, "name": model.name,
            "license": model.license,
            "weights_gb": round(model.weights_gb(quant), 2),
            "required_memory_gb": res.required_memory_gb,
            "required_disk_gb": res.required_disk_gb,
            "context_tokens": res.context_tokens,
            "engines": engines,
            "notes": " ".join(notes),
        })
    # Smallest comfortable fits first: on a 12 GB box the 4-5 GB class
    # leaves headroom for KV cache at larger contexts than the check ran.
    results.sort(key=lambda r: (r["weights_gb"], r["required_memory_gb"]))
    return results[:max(1, int(limit))]
