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
from .config import AppConfig, load_config, save_config
from .cost import estimate as cost_estimate
from .credentials import default_config_dir, get_secret
from .engines.adapters import get_engine, recommend_engine
from .errors import CompatibilityError
from .health import probe_anthropic_messages, probe_responses
from .health import test_endpoint as _http_probe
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
    # Explicit advanced opt-in: provision without a finite budget cap.
    # Default False everywhere -- a positive cap is required for paid
    # provisioning. The CLI prints a conspicuous warning when this is set.
    allow_uncapped_budget: bool = False
    hours_per_day: float = 8.0
    confirm_paid: bool = False
    # Readiness probe: explicit URL + optional token. Defaults to the
    # local tunnel endpoint. The token is used only for the probe call
    # and is never persisted to config/dashboard files.
    probe_url: str = ""
    probe_api_key: str = ""
    probe_timeout: float = 10.0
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
    # Duplicate prevention: if a previous run already created an instance
    # for this provider+offer and it still exists, reuse it instead of
    # provisioning a second one. Set False (--new-instance) to force a
    # fresh instance.
    reuse_existing_instance: bool = True
    # Persistent storage (provider-neutral): 0 = ephemeral disk only.
    # Only providers declaring capability persistent_storage honour it;
    # others record the request in the plan and warn (never silently
    # pretend a volume exists).
    persistent_storage_gb: float = 0.0
    storage_purpose: str = "model_weights"
    # Strict free-only policy (brief: free-only discovery): refuse
    # PAID/TRIAL_CREDIT providers, priced offers, and paid storage
    # BEFORE provisioning anything. Mock (simulated) and Oracle Always
    # Free shapes are the intended paths.
    free_only: bool = False
    # Remote lifecycle executor (SSHExecutor for real runs,
    # SimulatedRemote for the labelled mock-first path). When set, the
    # engine install -> resource validate -> model download -> verify ->
    # start -> remote-health stages run through it after provisioning
    # and BEFORE the endpoint probe; any failure stops dependents
    # (state `failed`, agents never configured). None = legacy behaviour
    # (bootstrap script generated; execution only via execute_remote).
    remote_executor: object | None = None
    # Remote directory for model weights (e.g. a persistent-volume mount
    # such as /mnt/storage/models). "" = engine default store location.
    remote_dest_dir: str = ""
    config_dir: Path | None = None
    output_dir: Path | None = None  # where remote-setup.sh is written


DEPLOYMENT_STATES = (
    "planned", "provisioning", "instance_created", "waiting_for_ssh",
    "bootstrapping", "model_downloading", "engine_starting",
    "checking_endpoint", "ready", "failed", "stopping", "stopped",
    "deleting", "deleted", "unknown",
)


@dataclass
class SetupResult:
    steps: list[dict] = field(default_factory=list)
    config: AppConfig | None = None
    bootstrap_script: str = ""
    bootstrap_path: str = ""
    agent_results: list[dict] = field(default_factory=list)
    endpoint: str = ""
    plan: dict = field(default_factory=dict)
    # Truthful deployment state. `ready` is set ONLY after a real HTTP
    # probe of the endpoint passes (see run_setup); a constructed URL
    # never implies readiness.
    state: str = "planned"
    state_detail: str = ""

    def record(self, step: str, status: str, detail: str = ""):
        self.steps.append({"step": step, "status": status, "detail": detail})

    def set_state(self, state: str, detail: str = ""):
        if state not in DEPLOYMENT_STATES:
            state = "unknown"
        self.state = state
        if detail:
            self.state_detail = detail


def _run_remote_lifecycle(req: SetupRequest, engine, model, result: SetupResult) -> bool:
    """Engine+model lifecycle through req.remote_executor.

    Returns True when a stage failed (deployment state `failed`;
    dependents must not run). Every stage records verified evidence;
    simulated runs are labelled in both steps and plan.
    """
    from .engines.lifecycle import (engine_health, install_engine,
                                    start_engine)
    from .model_service import download_model, validate_resources, verify_model
    from .remote import SimulatedRemote

    executor = req.remote_executor
    kind = "simulated-remote (MOCK)" if isinstance(executor, SimulatedRemote) else "ssh"
    result.set_state("bootstrapping", f"remote lifecycle via {kind}")
    result.plan["remote_lifecycle"] = {"executor": kind,
                                       "dest_dir": req.remote_dest_dir or "(engine default)"}
    label = " [SIMULATED]" if isinstance(executor, SimulatedRemote) else ""

    def _fail(step: str, detail: str) -> bool:
        result.set_state("failed", f"{step} failed: {detail}")
        result.record(step, "failed", detail + label)
        result.plan["remote_lifecycle"]["failed_stage"] = step
        return True

    inst = install_engine(engine, model, executor)
    if not inst["ok"]:
        return _fail("engine_install", inst["detail"])
    result.record("engine_install", "ok",
                  f"{engine.name} installed; verified version: "
                  f"{inst['verified_version']}" + label)

    resources = validate_resources(model, executor)
    if resources["ok"] is False:
        return _fail("model_resources", resources["checks"][0]["detail"])
    result.record("model_resources",
                  "ok" if resources["ok"] else "unknown",
                  resources["checks"][0]["detail"]
                  + f"; RAM={resources['resources']['ram_gb']} GB "
                    f"GPU={resources['resources']['gpu_name']}" + label)

    result.set_state("model_downloading", f"downloading {model.model_id} on remote")
    dl = download_model(engine, model, executor,
                        dest_dir=req.remote_dest_dir or None)
    if not dl["ok"]:
        return _fail("model_download", dl["detail"])
    result.record("model_download", "ok",
                  f"{dl['model_key']} downloaded ON REMOTE"
                  + (f" (progress {dl['progress_percent']}%)"
                     if dl["progress_percent"] is not None else "")
                  + (f" dest={dl['dest']}" if dl.get("dest") else "") + label)

    ver = verify_model(engine, model, executor,
                       dest_dir=req.remote_dest_dir or None)
    if not ver["ok"]:
        return _fail("model_verify", ver["detail"])
    result.record("model_verify", "ok", ver["detail"] + label)

    result.set_state("engine_starting", f"starting {engine.name} on remote")
    started = start_engine(engine, model, executor)
    if not started["ok"]:
        return _fail("engine_start", started["detail"])
    result.record("engine_start", "ok", started["detail"] + label)

    health = engine_health(engine, executor)
    if not health["ok"]:
        return _fail("engine_health", health["detail"])
    result.record("engine_health", "ok", health["detail"] + label)
    result.plan["remote_lifecycle"]["engine_version"] = inst["verified_version"]
    result.plan["remote_lifecycle"]["model_checksum"] = ver["checksum"]
    return False


def _machine_for_spec(spec: InstanceSpec) -> MachineSpec:
    return MachineSpec(gpu_name=spec.gpu_name, gpu_vram_gb=spec.gpu_vram_gb,
                       ram_gb=spec.ram_gb, disk_gb=spec.disk_gb,
                       provenance=dict(spec.provenance or {}))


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

    # FREE-ONLY POLICY (category gate): refuse before any offer work
    # when the provider itself is PAID/TRIAL. Offer-level price and
    # storage entitlement are re-checked after selection below.
    if req.free_only:
        evidence = provider.guard_free_only(
            storage_gb=float(req.persistent_storage_gb or 0.0))
        detail = (f"{provider.info.display_name} is {evidence['label']}"
                  + (" (simulated)" if evidence["simulated"] else ""))
        if evidence.get("payment_method_required"):
            # Eligibility correction: a free category does NOT make new
            # signups recommendable when signup demands a payment
            # method. Disclose in the recorded step, every time.
            detail += ("; SIGNUP DISCLOSURE: payment-method verification "
                       "required (temporary authorization may occur) -- "
                       "new accounts NOT recommended under the "
                       "zero-payment-method policy; use only an existing "
                       "tenancy after confirming no paid resources or "
                       "outstanding billing exposure")
        result.record("free_only", "ok", detail)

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

    # Carry the EXACT reviewed offer identity into provisioning. Adapters
    # revalidate this id immediately before create and stop on drift --
    # they never re-search and silently substitute a different offer.
    if chosen_spec is not None and chosen_offer is not None:
        if not chosen_spec.offer_id:
            chosen_spec.offer_id = chosen_offer.offer_id
        if not chosen_spec.quoted_at and chosen_offer.quoted_at:
            chosen_spec.quoted_at = chosen_offer.quoted_at
        estimated_fields = [k for k, v in (chosen_spec.provenance or {}).items()
                            if v == "estimated"]
        prov_note = (f" [estimated, not provider-reported: "
                     f"{', '.join(sorted(estimated_fields))}]" if estimated_fields else "")
        result.record("offer_selected", "ok",
                      f"{chosen_spec.gpu_name} @ ${chosen_spec.hourly_usd:.2f}/h "
                      f"offer_id={chosen_spec.offer_id or '(none)'}{prov_note}")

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
        "offer_id": chosen_spec.offer_id if chosen_spec else "",
        "offer_quoted_at": chosen_spec.quoted_at if chosen_spec else 0.0,
        "offer_provenance": dict(chosen_spec.provenance or {}) if chosen_spec else {},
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
    storage_id = ""
    previous_ids: list[str] = []  # superseded instances kept tracked (review fix)
    hourly = chosen_spec.hourly_usd if chosen_spec else 0.0
    # Persistent storage request (brief Phase 2): carry it into the spec so
    # supporting providers create+attach a volume; others get an honest
    # "unsupported, recorded in plan only" step -- never a fake volume.
    if req.persistent_storage_gb and req.persistent_storage_gb > 0:
        if chosen_spec is not None:
            chosen_spec.persistent_storage_gb = float(req.persistent_storage_gb)
            chosen_spec.storage_purpose = req.storage_purpose
        result.plan["persistent_storage_gb"] = float(req.persistent_storage_gb)
        result.plan["storage_purpose"] = req.storage_purpose
        if provider.info.capability("persistent_storage") is not True:
            result.record(
                "storage", "unsupported",
                f"{provider.info.display_name} does not support persistent "
                "storage via this adapter yet (capability "
                "persistent_storage=False); request recorded in plan only, "
                "NOT created")
    # FREE-ONLY POLICY (offer/storage gate): the reviewed offer must be
    # actually free (mock's simulated price excepted) and any requested
    # persistent storage must come from the free entitlement.
    if req.free_only and chosen_spec is not None and not req.dry_run:
        provider.guard_free_only(
            hourly_usd=chosen_spec.hourly_usd,
            storage_gb=float(req.persistent_storage_gb or 0.0))
        result.record("free_only", "ok",
                      "selected offer is $0 and storage is within the "
                      "free entitlement")

    if chosen_spec is not None and not req.dry_run:
        if provider.name in ("gcp", "oci", "aws"):
            result.record(
                "provision", "manual-step-required",
                "Guided provider: create the VM in the console/CLI, then "
                "re-run with --ssh-host. " + provider.auth_instructions())
        else:
            # Review fix (recovery): reuse ONLY on an exact provider+offer
            # identity match. A missing legacy offer id is NOT a match --
            # we cannot prove the old instance is the reviewed offer. And
            # whenever we do NOT reuse a still-tracked previous instance
            # (--new-instance, mismatch, legacy config, unconfirmable),
            # its id is preserved in config.previous_instance_ids so a
            # potentially billable instance is never silently orphaned.
            existing = load_config(config_dir)
            previous_ids = list(existing.previous_instance_ids or [])
            preserved_previous = False

            def _preserve_previous(reason: str) -> None:
                nonlocal preserved_previous
                pid = existing.instance_id
                if pid and pid not in previous_ids:
                    previous_ids.append(pid)
                    preserved_previous = True
                    result.record(
                        "provision", "previous-instance-preserved",
                        f"previous instance {pid} ({reason}) is preserved in "
                        "config.previous_instance_ids; it may still bill -- "
                        "stop/delete it in the provider console if unintended")

            reused = None
            same_provider = bool(existing.instance_id
                                 and existing.provider == req.provider_name)
            exact_match = bool(existing.offer_id and chosen_spec.offer_id
                               and existing.offer_id == chosen_spec.offer_id)
            _TERMINAL = ("deleted", "terminated", "error")
            _STOPPED = ("stopped", "exited", "shutdown", "suspended", "off")
            if same_provider and existing.deployment_state != "deleted":
                if req.reuse_existing_instance and exact_match:
                    try:
                        candidate = provider.get_instance(existing.instance_id)
                    except Exception:
                        candidate = None
                    if candidate is not None:
                        status = (candidate.status or "").lower()
                        if status in _STOPPED:
                            # Explicitly start + verify, or refuse reuse.
                            try:
                                provider.start(candidate.id)
                                candidate = provider.get_instance(candidate.id)
                                status = (candidate.status or "").lower()
                            except Exception:
                                candidate = None
                        if candidate is not None and status not in _TERMINAL \
                                and status not in _STOPPED:
                            reused = candidate
                        elif candidate is not None:
                            result.record(
                                "provision", "reuse-refused",
                                f"existing instance {candidate.id} status="
                                f"{candidate.status!r} could not be verified "
                                "running; not reusing it")
                if reused is None:
                    # Not reusing: preserve tracking unless the previous
                    # instance is confirmably gone (candidate was fetched
                    # and terminal) -- a gone instance cannot bill.
                    confirmably_gone = False
                    if req.reuse_existing_instance and exact_match:
                        try:
                            probe = provider.get_instance(existing.instance_id)
                            confirmably_gone = \
                                (probe.status or "").lower() in _TERMINAL
                        except Exception:
                            confirmably_gone = False
                    if not confirmably_gone:
                        if not req.reuse_existing_instance:
                            reason = "--new-instance requested"
                        elif not existing.offer_id or not chosen_spec.offer_id:
                            reason = "legacy config without exact offer id"
                        elif not exact_match:
                            reason = "offer changed since previous run"
                        else:
                            reason = "previous instance not confirmable as running"
                        _preserve_previous(reason)
            if reused is not None:
                instance_id = reused.id
                storage_id = reused.storage_id
                instance_host = reused.host
                hourly = reused.hourly_usd or hourly
                result.set_state(
                    "instance_created",
                    f"reusing instance {instance_id} "
                    f"(prior state={existing.deployment_state!r}); "
                    "duplicate provisioning skipped")
                result.record("provision", "reused",
                              f"instance {instance_id} on {instance_host or '(remote)'} "
                              f"status={reused.status} (existing; no new "
                              "instance created)")
            else:
                result.set_state("provisioning",
                                 f"creating {chosen_spec.gpu_name} "
                                 f"(offer {chosen_spec.offer_id or 'n/a'})")
                # Guard errors (PaidConfirmationRequired / BudgetExceeded)
                # propagate to the CLI -- they are operator-actionable and
                # must be loud, not swallowed into a step record.
                instance = provider.provision(
                    chosen_spec, confirm_paid=req.confirm_paid,
                    budget_cap_usd=req.budget_cap_usd,
                    hours_per_day=req.hours_per_day,
                    allow_uncapped=req.allow_uncapped_budget)
                instance_id, instance_host, hourly = instance.id, instance.host, instance.hourly_usd
                storage_id = instance.storage_id
                if storage_id:
                    result.record(
                        "storage", "ok",
                        f"persistent volume {storage_id} "
                        f"({chosen_spec.persistent_storage_gb:.0f} GB, "
                        f"{chosen_spec.storage_purpose}) attached; it survives "
                        "compute deletion (separate explicit delete required)")
                result.set_state("instance_created",
                                 f"instance {instance_id} status={instance.status}")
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

    bootstrap_failed = False
    if req.remote_executor is not None and not req.dry_run:
        # Service-level lifecycle (install/download/verify/start/health)
        # supersedes the raw bootstrap-script execution path.
        bootstrap_failed = _run_remote_lifecycle(req, engine, model, result)
    elif req.execute_remote:
        if not req.ssh_host:
            raise CompatibilityError("execute_remote requires ssh_host")
        result.set_state("bootstrapping", f"ssh {req.ssh_user}@{req.ssh_host}")
        result.record("remote_execute", "running", f"ssh {req.ssh_user}@{req.ssh_host}")
        # Host-key checking is never disabled (`ask` prompts on first
        # connect, verifies thereafter); bounded connect timeout +
        # keepalives so a dead host fails in seconds, not hangs.
        ssh_argv = [
            "ssh", "-p", str(req.ssh_port),
            "-o", "StrictHostKeyChecking=ask",
            "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3",
            f"{req.ssh_user}@{req.ssh_host}", "bash -s",
        ]
        try:
            proc = subprocess.run(
                ssh_argv, input=script, text=True, capture_output=True,
                encoding="utf-8", errors="replace",
                timeout=1800,
            )
            rc, out_tail = proc.returncode, ((proc.stdout or "") + (proc.stderr or ""))[-500:]
        except (subprocess.TimeoutExpired, OSError) as exc:
            rc, out_tail = -1, f"{type(exc).__name__}: {exc}"
        if rc != 0:
            # Failure stops dependents: no endpoint claim, no agent
            # configuration, persisted `failed` state (recoverable via
            # dashboard.json). The create step is never blindly retried.
            bootstrap_failed = True
            result.set_state("failed",
                             f"remote bootstrap failed (ssh rc={rc}); "
                             "fix the remote/SSH problem and re-run")
            result.record("remote_execute", "failed", out_tail)
        else:
            result.record("remote_execute", "ok", out_tail)

    # Model id agents/probes will address (engine-dependent naming).
    agent_model_id = model.hf_id if engine_name in ("vllm", "sglang") else (
        model.ollama_tag if engine_name == "ollama" and model.ollama_tag else model.hf_id)
    if engine_name == "mock":
        agent_model_id = model.model_id

    # STEP 7 -- endpoint (agent-facing base URL incl. /v1).
    # Truthfulness rule: a constructed URL is NEVER `ok`. `ready` requires
    # a real HTTP probe (models + chat completion) against the endpoint.
    endpoint = f"http://127.0.0.1:{req.local_port}/v1"
    result.endpoint = endpoint
    if bootstrap_failed:
        result.record("endpoint", "skipped",
                      "remote bootstrap failed; endpoint not checked")
    elif req.dry_run:
        result.record("endpoint", "planned",
                      f"would use {endpoint} (dry-run; nothing probed, "
                      "provisioned, or executed)")
    elif instance_id or req.ssh_host or provider.name == "mock":
        probe_target = req.probe_url or endpoint
        result.set_state("checking_endpoint", f"probing {probe_target}")
        probe = _http_probe(probe_target, agent_model_id,
                            api_key=req.probe_api_key or None,
                            timeout=req.probe_timeout)
        if probe["ok"]:
            # Phase 4: per-agent protocol gating BEFORE declaring ready.
            # Chat-Completions `ok` does not imply Codex (Responses) or
            # Claude Code (Anthropic Messages) will work; probe the exact
            # protocol each requested agent speaks. A gated-out agent is
            # skipped with an explicit reason; the deployment itself stays
            # ready for the agents it CAN serve.
            gated_out: list[str] = []
            if req.configure_agents and req.agents and not req.dry_run:
                for agent_name in req.agents:
                    try:
                        protocol = get_agent(
                            agent_name, project_dir=Path.cwd()).protocol
                    except ValueError:
                        continue
                    if protocol == "responses":
                        pres = probe_responses(probe_target, agent_model_id,
                                               api_key=req.probe_api_key or None,
                                               timeout=req.probe_timeout)
                        if not pres.get("ok"):
                            gated_out.append(
                                f"{agent_name}: endpoint does not serve "
                                f"POST /v1/responses ({pres.get('detail', 'probe failed')}); "
                                "use a Responses-capable engine (vLLM recent / "
                                "llama.cpp / SGLang) or test-endpoint --responses-probe")
                    elif protocol == "anthropic":
                        pres = probe_anthropic_messages(
                            probe_target, agent_model_id,
                            api_key=req.probe_api_key or None,
                            timeout=req.probe_timeout)
                        if not pres.get("ok"):
                            gated_out.append(
                                f"{agent_name}: endpoint does not serve "
                                f"POST /v1/messages ({pres.get('detail', 'probe failed')}); "
                                "use an Anthropic-compatible engine/proxy or "
                                "test-endpoint --anthropic-probe")
            for reason in gated_out:
                result.record("agent-protocol", "skipped", reason)
                name_only = reason.split(":", 1)[0]
                if name_only in req.agents:
                    req.agents = [a for a in req.agents if a != name_only]
            result.set_state("ready", f"live probe passed at {probe_target}")
            result.record("endpoint", "ok",
                          f"agent base URL {endpoint} verified by live probe "
                          f"(models+chat) at {probe_target}; engine stays on "
                          "remote loopback behind tunnel/proxy")
        else:
            fallback = ("instance_created" if instance_id else
                        "waiting_for_ssh" if req.ssh_host else "planned")
            result.set_state(fallback,
                             "endpoint probe failed; deployment is NOT ready")
            failed = "; ".join(
                f"{c['name']}: {c['detail']}" for c in probe["checks"] if not c["ok"])
            result.record("endpoint", "probe-failed",
                          f"{failed} -- start the engine/tunnel "
                          f"(e.g. `cloudai serve-mock`, or `ssh -L {req.local_port}:"
                          "127.0.0.1:<engine-port> ...`) and re-run; agents "
                          "are NOT configured against a dead endpoint")
    else:
        result.record("endpoint", "not-checked",
                      "no instance and no --ssh-host; nothing to probe. "
                      "Create the VM, start the engine behind an SSH "
                      "tunnel/proxy, then re-run.")

    # STEP 8 -- coding agents (backup + merge, no literal secrets).
    # Agents are configured ONLY against a `ready` (probed) deployment.
    if req.configure_agents and req.agents and not req.dry_run and result.state == "ready":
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
        if req.dry_run:
            reason = "dry-run"
        elif not req.configure_agents:
            reason = "configure_agents disabled"
        else:
            reason = (f"deployment state is {result.state!r}, not 'ready'; "
                      "agents are configured only against a probed endpoint")
        result.record("agents", "skipped", reason)

    # STEP 9 -- persist dashboard state (also on failure: recoverable)
    cfg = AppConfig(
        provider=req.provider_name, instance_id=instance_id,
        instance_host=instance_host or req.ssh_host,
        gpu_name=chosen_spec.gpu_name if chosen_spec else "",
        gpu_vram_gb=chosen_spec.gpu_vram_gb if chosen_spec else 0.0,
        engine=engine_name, model_id=agent_model_id, endpoint=endpoint,
        agents=list(req.agents), budget_cap_usd=req.budget_cap_usd,
        hourly_usd=hourly, mock=(provider.name == "mock" or engine_name == "mock"),
        deployment_state=result.state, deployment_detail=result.state_detail,
        offer_id=chosen_spec.offer_id if chosen_spec else "",
        offer_quoted_at=chosen_spec.quoted_at if chosen_spec else 0.0,
        previous_instance_ids=list(previous_ids),
        storage_id=storage_id,
        storage_purpose=(req.storage_purpose
                         if req.persistent_storage_gb and req.persistent_storage_gb > 0 else ""),
        persistent_storage_gb=float(req.persistent_storage_gb or 0.0),
    )
    if not req.dry_run:
        save_config(cfg, config_dir)
        (output_dir / "dashboard.json").write_text(
            json.dumps({"config": cfg.to_dict(), "steps": result.steps,
                        "plan": result.plan, "agents": result.agent_results,
                        "state": result.state}, indent=2) + "\n",
            encoding="utf-8")
    result.config = cfg
    result.record("dashboard", "ok", f"saved to {config_dir}")
    return result
