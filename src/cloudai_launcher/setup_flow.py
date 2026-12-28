"""The end-to-end setup flow, shared by the wizard and non-interactive CLI.

Stages mirror spec section 3 (steps 1-9). Every stage records what it did;
nothing here provisions paid resources, executes remote commands, or edits
agent configs unless the caller explicitly opted in via flags:

- confirm_paid / budget_cap_usd   -> provider.provision() guards
- execute_remote + ssh_host       -> runs the generated bootstrap over SSH
- configure_agents                -> backs up + merges agent configs
- dry_run                         -> computes everything, writes only the
                                     bootstrap script + a plan summary
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .agents import get_agent
from .compatibility import MachineSpec, check as compat_check
from .config import AppConfig, save_config
from .cost import estimate as cost_estimate
from .credentials import default_config_dir, get_secret
from .engines.adapters import get_engine, recommend_engine
from .errors import CompatibilityError
from .models_registry import get_model, resolve_custom
from .providers import get_provider
from .providers.base import InstanceSpec
from .remote_bootstrap import generate_remote_setup


@dataclass
class SetupRequest:
    provider_name: str = "mock"
    engine_name: str = ""           # "" -> recommended for the model
    model_id: str = "qwen2.5-coder-7b-q4_k_m"
    quant: str | None = None
    context_tokens: int = 32_768
    agents: list[str] = field(default_factory=list)
    budget_cap_usd: float = 0.0
    hours_per_day: float = 8.0
    confirm_paid: bool = False
    mock: bool = False
    dry_run: bool = False
    configure_agents: bool = True
    execute_remote: bool = False
    ssh_host: str = ""
    ssh_user: str = "ubuntu"
    ssh_port: int = 22
    local_port: int = 11434
    force_agent_model: bool = False
    gpu_vram_override: float | None = None  # hyperscaler-guided path
    gpu_name_contains: str = ""  # e.g. "4090" to pick a specific GPU offer
    config_dir: Path | None = None
    output_dir: Path | None = None  # where remote-setup.sh is written


@dataclass
class SetupResult:
    steps: list[dict] = field(default_factory=list)
    config: AppConfig | None = None
    bootstrap_script: str = ""
    bootstrap_path: str = ""
    agent_results: list[dict] = field(default_factory=list)
    endpoint: str = ""
    plan: dict = field(default_factory=dict)

    def record(self, step: str, status: str, detail: str = ""):
        self.steps.append({"step": step, "status": status, "detail": detail})


def _machine_for_spec(spec: InstanceSpec) -> MachineSpec:
    return MachineSpec(gpu_name=spec.gpu_name, gpu_vram_gb=spec.gpu_vram_gb,
                       ram_gb=spec.ram_gb, disk_gb=spec.disk_gb)


def run_setup(req: SetupRequest) -> SetupResult:
    config_dir = req.config_dir or default_config_dir()
    output_dir = req.output_dir or (config_dir / "generated")
    result = SetupResult()
    provider = get_provider(req.provider_name, config_dir)

    # STEP 2/3 -- provider + auth (never asks for passwords)
    ok, detail = provider.is_authenticated()
    if req.provider_name == "mock":
        ok = True
    result.record("provider_auth", "ok" if ok else "manual-step-required",
                  f"{provider.info.display_name}: {detail}")
    if not ok and not req.dry_run and req.provider_name not in ("gcp", "oci", "aws"):
        result.record("provider_auth", "blocked",
                      "Authenticate first:\n" + provider.auth_instructions())
        result.plan["auth_instructions"] = provider.auth_instructions()
        return result

    # STEP 4 -- offers, compatibility, cost (explicit confirmation required)
    model = get_model(req.model_id) or resolve_custom(req.model_id)
    engine_name = req.engine_name or recommend_engine(model)
    engine = get_engine(engine_name)
    if (req.mock or req.provider_name == "mock") and engine_name == "":
        engine_name = "mock"

    offers = []
    try:
        offers = provider.list_offers()
        result.record("provider_offers", "ok", f"{len(offers)} offer(s) discovered")
    except Exception as exc:
        result.record("provider_offers", "warning", str(exc))

    chosen_spec: InstanceSpec | None = None
    compat = None
    chosen_offer = None
    if offers:
        # Cheapest offer that fits the model at the requested context.
        pool = offers
        if req.gpu_name_contains:
            filtered = [o for o in offers
                        if req.gpu_name_contains.lower() in o.spec.gpu_name.lower()]
            if filtered:
                pool = filtered
        for offer in sorted(pool, key=lambda o: o.spec.hourly_usd):
            candidate = compat_check(model, _machine_for_spec(offer.spec),
                                     quant=req.quant, context_tokens=req.context_tokens)
            if candidate.ok:
                chosen_offer, chosen_spec, compat = offer, offer.spec, candidate
                break
        if chosen_spec is None:
            # Nothing fits at the requested context. Before failing, try the
            # largest offer at progressively smaller contexts -- a 24 GB card
            # running a 30B-class model at 16K beats an error page. Recorded
            # loudly so the user always knows what context they are getting.
            reduced_ctx = None
            for offer in sorted(pool, key=lambda o: o.spec.gpu_vram_gb, reverse=True):
                for ctx in (16_384, 8_192, 4_096):
                    if ctx >= req.context_tokens:
                        continue
                    candidate = compat_check(
                        model, _machine_for_spec(offer.spec),
                        quant=req.quant, context_tokens=ctx)
                    if candidate.ok:
                        chosen_offer, chosen_spec, compat = offer, offer.spec, candidate
                        reduced_ctx = ctx
                        break
                if chosen_spec is not None:
                    break
            if reduced_ctx is not None:
                result.record(
                    "compatibility", "context-reduced",
                    f"model does not fit {chosen_spec.gpu_name} at "
                    f"ctx={req.context_tokens}; using ctx={reduced_ctx} instead "
                    f"(pass --context {req.context_tokens} with a bigger GPU, "
                    f"or a smaller quant, for the full window)")
                req.context_tokens = reduced_ctx
        if chosen_spec is None:
            best = pool[0]
            compat = compat_check(model, _machine_for_spec(best.spec),
                                  quant=req.quant, context_tokens=req.context_tokens)
    elif req.gpu_vram_override is not None:
        chosen_spec = InstanceSpec(gpu_vram_gb=req.gpu_vram_override,
                                   disk_gb=100.0, ram_gb=32.0)
        compat = compat_check(model, _machine_for_spec(chosen_spec),
                              quant=req.quant, context_tokens=req.context_tokens)
        if not compat.ok:
            for ctx in (16_384, 8_192, 4_096):
                if ctx >= req.context_tokens:
                    continue
                candidate = compat_check(model, _machine_for_spec(chosen_spec),
                                         quant=req.quant, context_tokens=ctx)
                if candidate.ok:
                    compat = candidate
                    result.record(
                        "compatibility", "context-reduced",
                        f"model does not fit at ctx={req.context_tokens}; "
                        f"using ctx={ctx} instead")
                    req.context_tokens = ctx
                    break

    if compat is not None and not compat.ok:
        result.record("compatibility", "failed", compat.summary())
        raise CompatibilityError(compat.summary())
    if compat is not None:
        result.record("compatibility", "ok", compat.summary().splitlines()[0])

    est = {"hourly_usd": 0.0}
    if chosen_spec is not None:
        est = cost_estimate(chosen_spec.hourly_usd, hours_per_day=req.hours_per_day)
    result.plan = {
        "provider": provider.info.__dict__,
        "model": model.model_id,
        "hf_id": model.hf_id,
        "engine": engine_name,
        "cost_estimate": est,
        "budget_cap_usd": req.budget_cap_usd,
        "compatibility": compat.__dict__ if compat else None,
        "dry_run": req.dry_run,
    }

    # Mock provider: engine defaults to the mock server unless user picked one.
    if req.provider_name == "mock" and not req.engine_name:
        engine_name = "mock"
        engine = get_engine("mock")
        result.plan["engine"] = "mock"

    # STEP 5 -- provision (guarded) ; STEP 6/7 script always generated
    instance_host = ""
    instance_id = ""
    hourly = chosen_spec.hourly_usd if chosen_spec else 0.0
    if chosen_spec is not None and not req.dry_run:
        if provider.name in ("gcp", "oci", "aws"):
            result.record(
                "provision", "manual-step-required",
                provider.provision(chosen_spec)  # type: ignore[arg-type]
                if False else
                "Guided provider: create the VM in the console/CLI, then "
                "re-run with --ssh-host. " + provider.auth_instructions())
        else:
            instance = provider.provision(
                chosen_spec, confirm_paid=req.confirm_paid,
                budget_cap_usd=req.budget_cap_usd,
                hours_per_day=req.hours_per_day)
            instance_id, instance_host, hourly = instance.id, instance.host, instance.hourly_usd
            result.record("provision", "ok",
                          f"instance {instance_id} on {instance_host or '(remote)'} "
                          f"status={instance.status}")
    elif chosen_spec is not None:
        result.record("provision", "dry-run",
                      f"would provision {chosen_spec.gpu_name} "
                      f"(${chosen_spec.hourly_usd:.2f}/h) after paid confirmation")

    script = generate_remote_setup(engine, model)
    result.bootstrap_script = script
    output_dir.mkdir(parents=True, exist_ok=True)
    script_path = output_dir / "remote-setup.sh"
    script_path.write_text(script, encoding="utf-8")
    result.bootstrap_path = str(script_path)
    result.record("remote_bootstrap_script", "ok", f"wrote {script_path} (runs on the REMOTE machine)")

    if req.execute_remote:
        if not req.ssh_host:
            raise CompatibilityError("execute_remote requires ssh_host")
        result.record("remote_execute", "running", f"ssh {req.ssh_user}@{req.ssh_host}")
        proc = subprocess.run(
            ["ssh", "-p", str(req.ssh_port), f"{req.ssh_user}@{req.ssh_host}", "bash -s"],
            input=script, text=True, capture_output=True, timeout=1800,
        )
        result.record("remote_execute",
                      "ok" if proc.returncode == 0 else "failed",
                      (proc.stdout or "")[-500:] + (proc.stderr or "")[-500:])
        if proc.returncode != 0:
            result.steps[-1]["detail"] = result.steps[-1]["detail"] or proc.stderr[-500:]

    # STEP 7 -- endpoint (agent-facing base URL incl. /v1)
    if engine_name == "mock":
        endpoint = f"http://127.0.0.1:{req.local_port}/v1"
    elif req.ssh_host or instance_host:
        endpoint = f"http://127.0.0.1:{req.local_port}/v1"
    elif chosen_spec is not None and chosen_spec.gpu_vram_gb == 0 and provider.name == "mock":
        endpoint = f"http://127.0.0.1:{req.local_port}/v1"
    else:
        # Remote engine behind tunnel/proxy: agents use the local port.
        endpoint = f"http://127.0.0.1:{req.local_port}/v1"
    result.endpoint = endpoint
    result.record("endpoint", "ok",
                  f"agent base URL {endpoint} (via SSH tunnel/proxy; engine stays on remote localhost)")

    # STEP 8 -- coding agents (backup + merge, no literal secrets)
    agent_model_id = model.hf_id if engine_name in ("vllm", "sglang") else (
        model.ollama_tag if engine_name == "ollama" and model.ollama_tag else model.hf_id)
    if engine_name == "mock":
        agent_model_id = model.model_id
    if req.configure_agents and req.agents and not req.dry_run:
        for agent_name in req.agents:
            agent = get_agent(agent_name, project_dir=Path.cwd())
            res = agent.configure(base_url=endpoint, model_id=agent_model_id,
                                  context_tokens=min(req.context_tokens, model.context_tokens),
                                  force_model=req.force_agent_model)
            entry = {
                "agent": res.agent, "config_path": res.config_path,
                "backup_path": res.backup_path, "changed": res.changed,
                "detected_binary": res.detected_binary,
                "instructions": res.instructions,
                "env_snippet": res.env_snippet,
                "warnings": res.warnings,
                "protocol": agent.protocol,
            }
            result.agent_results.append(entry)
            result.record(f"agent:{agent_name}", "ok" if not res.warnings else "with-warnings",
                          "; ".join(res.warnings) or f"configured {res.config_path}")
    elif req.agents:
        result.record("agents", "skipped", "dry-run or configure_agents disabled")

    # STEP 9 -- persist dashboard state
    cfg = AppConfig(
        provider=req.provider_name, instance_id=instance_id,
        instance_host=instance_host or req.ssh_host,
        gpu_name=chosen_spec.gpu_name if chosen_spec else "",
        gpu_vram_gb=chosen_spec.gpu_vram_gb if chosen_spec else 0.0,
        engine=engine_name, model_id=agent_model_id, endpoint=endpoint,
        agents=list(req.agents), budget_cap_usd=req.budget_cap_usd,
        hourly_usd=hourly, mock=(provider.name == "mock" or engine_name == "mock"),
    )
    if not req.dry_run:
        save_config(cfg, config_dir)
        (output_dir / "dashboard.json").write_text(
            json.dumps({"config": cfg.to_dict(), "steps": result.steps,
                        "plan": result.plan, "agents": result.agent_results}, indent=2) + "\n",
            encoding="utf-8")
    result.config = cfg
    result.record("dashboard", "ok", f"saved to {config_dir}")
    return result
