import pytest

from cloudai_launcher.errors import BudgetExceeded, PaidConfirmationRequired, ProviderError
from cloudai_launcher.providers.base import InstanceSpec
from cloudai_launcher.providers.mock import MockProvider


@pytest.fixture()
def mock(tmp_path):
    return MockProvider(tmp_path)


def test_mock_offers_include_gpu_and_cpu(mock):
    offers = mock.list_offers()
    assert any(o.spec.gpu_vram_gb >= 24 for o in offers)
    assert any(o.spec.gpu_vram_gb == 0 for o in offers)


def test_mock_provision_requires_paid_confirmation(mock):
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", gpu_vram_gb=24.0,
                        hourly_usd=0.44)
    with pytest.raises(PaidConfirmationRequired):
        mock.provision(spec, confirm_paid=False)


def test_mock_provision_respects_budget(mock):
    spec = InstanceSpec(gpu_name="NVIDIA A100 80GB", gpu_vram_gb=80.0,
                        hourly_usd=1.49)
    with pytest.raises(BudgetExceeded):
        mock.provision(spec, confirm_paid=True, budget_cap_usd=5.0)


def test_mock_lifecycle_persists(mock):
    spec = InstanceSpec(gpu_name="NVIDIA GeForce RTX 4090", gpu_vram_gb=24.0,
                        hourly_usd=0.44)
    inst = mock.provision(spec, confirm_paid=True, budget_cap_usd=1000.0)
    assert inst.status == "running"
    # A fresh adapter instance (new CLI invocation) sees the same state.
    again = MockProvider(mock.config_dir)
    assert again.get_instance(inst.id).id == inst.id
    assert again.stop(inst.id).status == "stopped"
    assert again.start(inst.id).status == "running"
    with pytest.raises(ProviderError):
        again.delete(inst.id, confirm=False)
    again.delete(inst.id, confirm=True)
    with pytest.raises(ProviderError):
        again.get_instance(inst.id)
