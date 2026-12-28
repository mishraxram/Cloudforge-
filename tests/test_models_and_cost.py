import pytest

from cloudai_launcher.compatibility import MachineSpec, check, recommend
from cloudai_launcher.cost import check_budget, estimate
from cloudai_launcher.errors import BudgetExceeded
from cloudai_launcher.models_registry import get_model, resolve_custom


def test_qwen3_coder_fits_24gb_at_16k_but_borderline_at_32k():
    # Honest KV-cache math: weights*1.15 + KV + 1GB overhead.
    # 17.28*1.15 + 98304*16384/1e9 + 1 ~= 22.5GB (fits 24GB)
    # 17.28*1.15 + 98304*32768/1e9 + 1 ~= 24.1GB (just over a 24GB card)
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    machine = MachineSpec(gpu_vram_gb=24.0, disk_gb=100.0)
    at_16k = check(model, machine, context_tokens=16384)
    assert at_16k.ok, at_16k.summary()
    at_32k = check(model, machine, context_tokens=32768)
    assert not at_32k.ok  # borderline: reduce context/quant or bigger GPU
    at_48 = check(model, MachineSpec(gpu_vram_gb=48.0, disk_gb=100.0),
                  context_tokens=32768)
    assert at_48.ok


def test_qwen3_coder_does_not_fit_16gb_at_32k_context():
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    result = check(model, MachineSpec(gpu_vram_gb=16.0, disk_gb=100.0))
    assert not result.ok
    assert result.reasons


def test_kv_cache_grows_with_context():
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    machine = MachineSpec(gpu_vram_gb=80.0, disk_gb=200.0)
    small = check(model, machine, context_tokens=4096)
    large = check(model, machine, context_tokens=131072)
    assert large.required_memory_gb > small.required_memory_gb + 5


def test_cpu_only_starter_model_fits_ram():
    model = get_model("qwen2.5-coder-7b-q4_k_m")
    result = check(model, MachineSpec(gpu_vram_gb=0.0, ram_gb=12.0, disk_gb=50.0))
    assert result.ok, result.summary()
    assert any("CPU-only" in w for w in result.warnings)


def test_disk_too_small_is_caught_before_download():
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    result = check(model, MachineSpec(gpu_vram_gb=48.0, disk_gb=10.0))
    assert not result.ok
    assert any("disk" in r for r in result.reasons)


def test_recommend_only_returns_fitting_models():
    machine = MachineSpec(gpu_vram_gb=16.0, ram_gb=32.0, disk_gb=100.0)
    fits = recommend(machine, tag="coding")
    ids = {m.model_id for m, _ in fits}
    assert "qwen2.5-coder-7b-q4_k_m" in ids
    assert "qwen3-coder-30b-a3b-q4_k_m" not in ids


def test_custom_model_estimate_is_flagged():
    model = resolve_custom("someone/Some-Coder-14B-GGUF")
    assert model.params_b == 14.0
    result = check(model, MachineSpec(gpu_vram_gb=24.0, disk_gb=100.0))
    assert any("Custom model" in w for w in result.warnings)


def test_budget_cap_blocks_overspend():
    with pytest.raises(BudgetExceeded):
        check_budget(2.0, budget_cap_usd=10.0, hours_per_day=24, days=30)
    est = estimate(0.44, hours_per_day=8)
    assert est["per_day_usd"] == pytest.approx(3.52, abs=0.01)
