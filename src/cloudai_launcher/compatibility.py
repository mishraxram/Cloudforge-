"""Hardware compatibility checker.

Answers, before anything is downloaded: will this model + quant + context
actually fit this machine's VRAM (or RAM, CPU-only), RAM and disk?
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models_registry import CATALOG, ModelInfo


@dataclass
class MachineSpec:
    gpu_name: str = "none (CPU only)"
    gpu_vram_gb: float = 0.0
    ram_gb: float = 16.0
    disk_gb: float = 50.0
    # InstanceSpec.provenance carried over (field -> provider_reported |
    # estimated | unknown). Empty = not tracked (legacy call sites).
    provenance: dict = field(default_factory=dict)


@dataclass
class CompatibilityResult:
    ok: bool
    model_id: str
    quant: str
    context_tokens: int
    required_memory_gb: float
    available_memory_gb: float
    required_disk_gb: float
    available_disk_gb: float
    reasons: list[str]
    warnings: list[str]

    def summary(self) -> str:
        status = "OK" if self.ok else "DOES NOT FIT"
        lines = [
            f"{status}: {self.model_id} ({self.quant}, ctx={self.context_tokens})",
            f"  memory: needs ~{self.required_memory_gb:.1f} GB of "
            f"{self.available_memory_gb:.1f} GB available",
            f"  disk:   needs ~{self.required_disk_gb:.1f} GB of "
            f"{self.available_disk_gb:.1f} GB available",
        ]
        lines += [f"  ! {r}" for r in self.reasons]
        lines += [f"  warning: {w}" for w in self.warnings]
        return "\n".join(lines)


def check(model: ModelInfo, machine: MachineSpec, quant: str | None = None,
          context_tokens: int | None = None) -> CompatibilityResult:
    quant = quant or model.default_quant
    ctx = context_tokens or 32_768
    ctx = min(ctx, model.context_tokens)
    required_mem = model.required_vram_gb(quant, ctx)
    required_disk = model.required_disk_gb(quant)
    on_gpu = machine.gpu_vram_gb > 0
    available_mem = machine.gpu_vram_gb if on_gpu else machine.ram_gb

    reasons: list[str] = []
    warnings: list[str] = []
    if required_mem > available_mem:
        reasons.append(
            f"Needs ~{required_mem:.1f} GB {'VRAM' if on_gpu else 'RAM'} but "
            f"only {available_mem:.1f} GB available at {quant}/ctx={ctx}. "
            "Try a smaller quant, shorter context, or a bigger GPU."
        )
    if required_disk > machine.disk_gb:
        reasons.append(
            f"Needs ~{required_disk:.1f} GB disk but only {machine.disk_gb:.1f} GB "
            "provisioned. Increase the disk before downloading."
        )
    # Provenance honesty: a disk/RAM figure the provider never reported
    # must not be presented as a verified capacity.
    for field_name, label in (("disk_gb", "disk size"), ("ram_gb", "RAM size")):
        src = (machine.provenance or {}).get(field_name)
        if src == "estimated":
            warnings.append(
                f"{label} is estimated, not provider-reported; verify the "
                "actual machine spec before downloading."
            )
        elif src == "unknown":
            warnings.append(
                f"{label} provenance is unknown (provider did not report "
                "it); treat the fit check as provisional."
            )
    if not on_gpu:
        warnings.append(
            "CPU-only inference will be slow (often <10 tok/s for 30B-class "
            "models). Fine for smoke tests; painful for agentic coding."
        )
    if ctx > 32_768:
        warnings.append(
            "KV cache grows linearly with context; the check above already "
            "includes it at the requested context length."
        )
    if model.family == "custom":
        warnings.append(
            "Custom model: sizes are estimates. Verify the repo config, "
            "license and exact file sizes before downloading."
        )
    if model.gated:
        warnings.append(
            "This repo is gated: the REMOTE machine needs an HF_TOKEN with "
            "access. Never paste tokens into chat or agent configs."
        )
    if "unknown" in model.license.lower():
        warnings.append(f"License is {model.license!r} -- verify before use.")
    return CompatibilityResult(
        ok=not reasons,
        model_id=model.model_id,
        quant=quant,
        context_tokens=ctx,
        required_memory_gb=round(required_mem, 2),
        available_memory_gb=available_mem,
        required_disk_gb=round(required_disk, 2),
        available_disk_gb=machine.disk_gb,
        reasons=reasons,
        warnings=warnings,
    )


def recommend(machine: MachineSpec, tag: str = "coding",
              quant: str | None = None) -> list[tuple[ModelInfo, CompatibilityResult]]:
    """Catalog models that fit this machine, best (largest) first."""
    fits = []
    for model in CATALOG:
        if tag not in model.tags:
            continue
        result = check(model, machine, quant=quant)
        if result.ok:
            fits.append((model, result))
    fits.sort(key=lambda pair: pair[0].params_b, reverse=True)
    return fits
