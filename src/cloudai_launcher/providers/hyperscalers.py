"""Guided adapters for Google Cloud, Oracle Cloud (OCI) and AWS.

Honesty constraints (verified 2026-12-28, see RESEARCH.md):
- GCP: the $300/90-day Free Trial CANNOT add GPUs to VMs, use Marketplace,
  or request quota increases. The always-free tier (1x e2-micro, select US
  regions) has no GPU. GPU quota starts at 0 for new projects.
- OCI: Always Free = 2 Arm OCPUs + 12 GB RAM (+ 2 tiny AMD micros), home
  region only, NO GPU shapes -- and it was halved from 4 OCPU/24 GB in
  June 2026. Idle instances may be reclaimed. The $300/30-day trial can pay
  for GPU shapes, then they are reclaimed unless upgraded.
- AWS: new accounts start with 0 vCPU quota for on-demand G/VT (NVIDIA GPU)
  instances; free plan covers select services only.

So these adapters do what is reliably automatable today: detect the
official CLI, run its official login/sso flow guidance, verify auth and
quota where the CLI exposes it, and generate the remote bootstrap script
for SSH. `provision()` refuses to pretend -- it explains the exact manual /
CLI steps and the quota/billing prerequisites. Automating hyperscaler GPU
provisioning properly means Terraform/CloudFormation per-account quota
work, tracked as future work in IMPLEMENTATION_STATUS.md.
"""
from __future__ import annotations

import shutil
import subprocess

from ..errors import ProviderError
from .base import CloudProvider, Instance, InstanceSpec, Offer, ProviderInfo

GUIDANCE_TAIL = (
    "Once the VM exists and you can SSH to it, run the generated remote "
    "bootstrap script (cloudai bootstrap-script) on the VM -- engine, "
    "model download and the secured endpoint are identical to the "
    "RunPod/Vast.ai path. Record the instance id here afterwards with "
    "`cloudai init --provider <name> --instance-id <id> --ssh-host <host>` "
    "so lifecycle commands can find it."
)


def _cli_version(binary: str, args: list[str]) -> tuple[bool, str]:
    path = shutil.which(binary)
    if not path:
        return False, f"'{binary}' CLI not found on PATH"
    try:
        out = subprocess.run([binary, *args], capture_output=True, text=True,
                             timeout=20)
        first = (out.stdout or out.stderr).strip().splitlines()
        return True, first[0] if first else path
    except Exception as exc:  # pragma: no cover - defensive
        return False, f"{binary} present but failed: {exc}"


class _GuidedProvider(CloudProvider):
    cli_binary = ""
    cli_version_args: list[str] = ["--version"]

    def auth_instructions(self) -> str:  # pragma: no cover - text
        raise NotImplementedError

    def is_authenticated(self) -> tuple[bool, str]:
        ok, detail = _cli_version(self.cli_binary, self.cli_version_args)
        if not ok:
            return False, f"{self.info.display_name}: {detail}. See auth steps."
        return False, (
            f"{self.info.display_name} CLI present ({detail}) but account "
            "auth/quota cannot be verified non-interactively here. Run the "
            "official login command, then re-run `cloudai doctor`."
        )

    def list_offers(self, min_vram_gb: float = 0.0,
                    max_hourly_usd: float | None = None) -> list[Offer]:
        return []  # No live catalog: prices/quotas are account-specific.

    def provision(self, spec: InstanceSpec, *, confirm_paid: bool = False,
                  budget_cap_usd: float = 0.0,
                  hours_per_day: float = 24.0,
                  allow_uncapped: bool = False) -> Instance:
        raise ProviderError(
            f"{self.info.display_name} automated provisioning is GUIDED, not "
            f"automatic, in this MVP.\n{self._provision_guidance(spec)}\n{GUIDANCE_TAIL}"
        )

    def _provision_guidance(self, spec: InstanceSpec) -> str:  # pragma: no cover
        raise NotImplementedError

    def get_instance(self, instance_id: str) -> Instance:
        return Instance(id=instance_id, provider=self.name, status="unknown",
                        hourly_usd=0.0)

    def start(self, instance_id: str) -> Instance:
        raise ProviderError(
            f"Use the {self.info.display_name} console/CLI to start {instance_id}; "
            "see `cloudai doctor` output for the exact command."
        )

    def stop(self, instance_id: str) -> Instance:
        raise ProviderError(
            f"Use the {self.info.display_name} console/CLI to stop {instance_id}; "
            "see `cloudai doctor` output for the exact command."
        )

    def delete(self, instance_id: str, *, confirm: bool = False) -> None:
        if not confirm:
            raise ProviderError("delete requires confirm=True")
        raise ProviderError(
            f"Delete {instance_id} in the {self.info.display_name} console/CLI "
            "after verifying backups -- this adapter will not destroy "
            "hyperscaler resources on a guessed API shape."
        )


class GcpProvider(_GuidedProvider):
    name = "gcp"
    cli_binary = "gcloud"
    info = ProviderInfo(
        name="gcp", display_name="Google Cloud (guided)",
        auth_summary="gcloud auth login (official OAuth).",
        free_summary="$300/90-day trial EXCLUDES GPUs (cannot add GPUs, "
                     "Marketplace or quota increases during trial); "
                     "always-free e2-micro has no GPU.",
        gpu_summary="T4/L4/A2/A3 shapes exist, but need a billing account "
                    "+ per-region GPU quota (new projects start at 0).",
        automation="guided (CLI auth + generated bootstrap)",
        capabilities={"offers": False, "provisioning": False,
                      "ssh_details": False, "lifecycle": False,
                      "persistent_storage": False, "billing_usage": False,
                      "snapshots": False, "idempotent_create": False},
    )

    def auth_instructions(self) -> str:
        return (
            "1. Install the Google Cloud CLI, then run: gcloud auth login\n"
            "2. Create/select a project WITH billing upgraded (trial "
            "accounts cannot attach GPUs).\n"
            "3. Request GPU quota for your region in Console -> IAM & "
            "Admin -> Quotas (new projects start at 0).\n"
            "4. Verify with: gcloud auth list && gcloud config get-value project"
        )

    def _provision_guidance(self, spec: InstanceSpec) -> str:
        return (
            f"Create a GPU VM in your quota-approved region, e.g. "
            f"g2-standard-4 (1x NVIDIA L4 24GB) or a T4-attached VM, "
            f"Ubuntu 24.04, {spec.disk_gb:.0f} GB boot disk, your SSH key. "
            "Check current prices at "
            "https://cloud.google.com/products/compute/pricing/accelerator-optimized "
            "-- do NOT expect the $300 trial credit to pay for the GPU."
        )


class OciProvider(_GuidedProvider):
    name = "oci"
    cli_binary = "oci"
    info = ProviderInfo(
        name="oci", display_name="Oracle Cloud / OCI (guided)",
        auth_summary="oci session authenticate (official browser/OAuth flow).",
        free_summary="Always Free (never expires): 2 Arm OCPUs + 12 GB RAM, "
                     "home region only, NO GPU -- halved from 4/24 GB in "
                     "June 2026. $300/30-day trial can rent GPU shapes briefly.",
        gpu_summary="GPU shapes (A10, L4, A100, H100...) are paid/trial only; "
                    "Always Free shapes host only small CPU models.",
        automation="guided (CLI auth + generated bootstrap)",
        capabilities={"offers": False, "provisioning": False,
                      "ssh_details": False, "lifecycle": False,
                      "persistent_storage": False, "billing_usage": False,
                      "snapshots": False, "idempotent_create": False},
    )

    def auth_instructions(self) -> str:
        return (
            "1. Install the OCI CLI, then run: oci session authenticate\n"
            "2. Pick your home region carefully -- Always Free compute "
            "exists ONLY there.\n"
            "3. Verify with: oci iam region-subscription list"
        )

    def _provision_guidance(self, spec: InstanceSpec) -> str:
        return (
            "Free path: create VM.Standard.A1.Flex (2 OCPU / 12 GB) in your "
            "home region and run a 7B-class Q4 model CPU-only (slow smoke "
            "test), OR use trial credits on a GPU shape and plan to stop/"
            "delete before day 30. Arm64 only: confirm your engine image "
            "ships arm64 builds."
        )


class AwsProvider(_GuidedProvider):
    name = "aws"
    cli_binary = "aws"
    info = ProviderInfo(
        name="aws", display_name="Amazon Web Services (guided)",
        auth_summary="aws configure / aws sso login (official).",
        free_summary="Free plan/credits cover select services only; new "
                     "accounts start with 0 quota for NVIDIA GPU instances.",
        gpu_summary="g5/g6 (L4/A10G...), p4/p5 etc. after a Service Quotas "
                    "increase for 'Running On-Demand G and VT instances'.",
        automation="guided (CLI auth + generated bootstrap)",
        capabilities={"offers": False, "provisioning": False,
                      "ssh_details": False, "lifecycle": False,
                      "persistent_storage": False, "billing_usage": False,
                      "snapshots": False, "idempotent_create": False},
    )

    def auth_instructions(self) -> str:
        return (
            "1. Run: aws configure  (or `aws sso login` for IAM Identity "
            "Center) -- never paste keys into this app.\n"
            "2. Request a quota increase for 'Running On-Demand G and VT "
            "instances' in the Service Quotas console (starts at 0).\n"
            "3. Verify with: aws sts get-caller-identity"
        )

    def _provision_guidance(self, spec: InstanceSpec) -> str:
        return (
            "Launch a g5.xlarge/g6.xlarge-class instance (e.g. 1x NVIDIA L4/"
            "A10G) in a region where your quota was approved, Ubuntu image, "
            "encrypted gp3 volume sized for the model. Check current prices "
            "in the EC2 pricing page for your region before confirming."
        )


def get_guided_provider(name: str) -> CloudProvider:
    return {"gcp": GcpProvider, "oci": OciProvider,
            "aws": AwsProvider}[name]()
