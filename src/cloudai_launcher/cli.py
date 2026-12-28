"""CloudAI Launcher CLI.

One entry point for everything (`cloudai ...`). See README.md for the
quickstarts. Safety model in one paragraph: paid provisioning requires
--yes-paid (wizard asks explicitly) and respects --budget-cap; remote
execution requires --ssh-host + --execute-remote; agent config writes back
up existing files and never embed literal secrets; the local proxy refuses
non-localhost binds without an explicit exposure acknowledgement.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .agents import AGENT_NAMES, get_agent
from .compatibility import MachineSpec, check as compat_check, recommend
from .config import load_config, save_config
from .cost import estimate as cost_estimate
from .credentials import default_config_dir, get_inference_token, get_secret
from .doctor import run_doctor
from .engines.adapters import ENGINES, get_engine
from .errors import CloudAILaunchError
from .health import probe_anthropic_messages, probe_responses, test_endpoint
from .mock_server import serve as serve_mock_server
from .models_registry import (get_model, inspect_huggingface, list_models,
                              resolve_custom, search_huggingface)
from .providers import PROVIDER_NAMES, get_provider
from .providers.base import InstanceSpec
from .proxy import serve_proxy
from .remote_bootstrap import generate_remote_setup
from .setup_flow import SetupRequest, run_setup
from .tunnel import build_tunnel_command


def _fmt_steps(result) -> str:
    return "\n".join(f"[{s['status']}] {s['step']}: {s['detail']}" for s in result.steps)


# --------------------------------------------------------------------------
def cmd_version(args) -> int:
    print(f"cloudai {__version__}")
    return 0


def cmd_doctor(args) -> int:
    report = run_doctor(Path(args.config_dir) if args.config_dir else None)
    for c in report["checks"]:
        print(f"[{'ok' if c['ok'] else '!!'}] {c['name']}: {c['detail']}")
    print("\nNote: 'manual-step-required' for GCP/OCI/AWS is expected in the MVP "
          "(guided adapters -- see docs/SUPPORTED_MATRIX.md).")
    return 0


def cmd_providers(args) -> int:
    for name in PROVIDER_NAMES:
        p = get_provider(name, Path(args.config_dir) if args.config_dir else None)
        print(f"{p.info.name:8s} {p.info.display_name}")
        print(f"         free:      {p.info.free_summary}")
        print(f"         gpu:       {p.info.gpu_summary}")
        print(f"         auth:      {p.info.auth_summary}")
        print(f"         automation:{p.info.automation}")
        print(f"         caps:      {p.info.capability_summary()}\n")
    return 0


def cmd_models(args) -> int:
    if args.models_cmd == "list":
        for m in list_models(args.tag):
            print(f"{m.model_id:38s} {m.name} [{m.license}] "
                  f"Q4={m.weights_gb():.1f}GB ctx={m.context_tokens//1024}K tags={','.join(m.tags)}")
    elif args.models_cmd == "search":
        hits = search_huggingface(args.query)
        if not hits:
            print("No results (offline, rate-limited, or no match). The curated "
                  "`cloudai models list` works offline.")
        for h in hits:
            print(f"{h['id']:55s} downloads={h['downloads']} likes={h['likes']} "
                  f"license={h['license']} gated={h['gated']}")
    elif args.models_cmd == "check":
        model = get_model(args.model_id) or resolve_custom(args.model_id)
        machine = MachineSpec(gpu_name=args.gpu, gpu_vram_gb=args.vram,
                              ram_gb=args.ram, disk_gb=args.disk)
        result = compat_check(model, machine, quant=args.quant, context_tokens=args.context)
        print(result.summary())
        return 0 if result.ok else 2
    elif args.models_cmd == "inspect":
        model = get_model(args.model_id)
        custom = model is None
        if custom:
            model = resolve_custom(args.model_id)
        print(f"{model.name}  [{model.model_id}]")
        print(f"  hf_id:        {model.hf_id}")
        print(f"  family:       {model.family}  params={model.params_b}B"
              + (f" active={model.active_params_b}B" if model.active_params_b else ""))
        print(f"  context:      {model.context_tokens} tokens")
        print(f"  license:      {model.license}  gated={model.gated}")
        for quant, size in sorted(model.quant_sizes_gb.items()):
            print(f"  quant:        {quant:8s} {size:.1f} GB")
        print(f"  default_quant:{model.default_quant}  kv_bytes/token={model.kv_bytes_per_token}")
        print(f"  gguf_hf_id:   {model.gguf_hf_id or '(none)'}")
        print(f"  ollama_tag:   {model.ollama_tag or '(none)'}")
        print(f"  engines:      {', '.join(model.preferred_engines)}")
        print(f"  tool_calling: {'catalog-claimed (not live-verified)' if model.tool_calling else 'no'}")
        if model.notes:
            print(f"  notes:        {model.notes}")
        if custom:
            print("  UNVERIFIED custom model: sizes above are ESTIMATED from the")
            print("  repo name, not measured. Fetching sourced HF metadata...")
            meta = inspect_huggingface(model.hf_id)
            if meta:
                print(f"  hf_revision:  {meta['revision'] or 'unknown'}")
                print(f"  hf_license:   {meta['license'] or 'unknown'}")
                print(f"  hf_gated:     {meta['gated']}")
                print(f"  hf_arch:      {meta['architecture'] or 'unknown'}")
                print(f"  hf_safetensors_total_gb: "
                      f"{meta['safetensors_total_gb'] if meta['safetensors_total_gb'] is not None else 'unknown'}")
                print(f"  hf_files:     {len(meta['files'])} files; "
                      f"gguf={'yes' if meta['has_gguf'] else 'no'} "
                      f"safetensors={'yes' if meta['has_safetensors'] else 'no'}")
            else:
                print("  hf_metadata:  unavailable (offline or repo not found);")
                print("                treat ALL sizes above as unverified estimates.")
        return 0
    elif args.models_cmd == "recommend":
        machine = MachineSpec(gpu_name=args.gpu, gpu_vram_gb=args.vram,
                              ram_gb=args.ram, disk_gb=args.disk)
        fits = recommend(machine, tag=args.tag)
        if not fits:
            print("No catalog model fits at the default 32K context. Try a "
                  "smaller quant/context or a bigger machine.")
        for model, res in fits:
            print(f"{model.model_id:38s} needs ~{res.required_memory_gb:.1f}GB [{model.license}]")
    return 0


def cmd_engines(args) -> int:
    for e in ENGINES.values():
        i = e.info
        print(f"{i.display_name:34s} headless_linux={i.headless_linux} port={i.default_port}")
        print(f"           formats: {i.model_formats}\n           auth: {i.auth}"
              f"\n           apis: {i.apis}\n           notes: {i.notes}\n")
    return 0


def cmd_agents(args) -> int:
    if args.agents_cmd == "list":
        for name in AGENT_NAMES:
            a = get_agent(name)
            print(f"{a.name:12s} {a.display_name:24s} protocol={a.protocol:10s} "
                  f"binary={a.detect() or 'not found'}")
    elif args.agents_cmd == "configure":
        cfg = load_config(Path(args.config_dir) if args.config_dir else None)
        base = args.base_url or cfg.endpoint
        model_id = args.model or cfg.model_id
        if not base or not model_id:
            print("No endpoint/model configured. Run `cloudai init ...` first "
                  "or pass --base-url and --model.")
            return 2
        for name in args.agent:
            agent = get_agent(name, write_secret=args.write_secret)
            if agent.protocol == "responses":
                probe = probe_responses(base, model_id, get_inference_token())
                print(f"[{ 'ok' if probe['ok'] else '!!'}] {name} prerequisite: {probe['detail']}")
            if agent.protocol == "anthropic":
                probe = probe_anthropic_messages(base, model_id, get_inference_token())
                print(f"[{'ok' if probe['ok'] else '!!'}] {name} prerequisite: {probe['detail']}")
            res = agent.configure(base_url=base, model_id=model_id,
                                  context_tokens=args.context,
                                  force_model=args.force)
            print(f"\n{name}: {res.config_path} changed={res.changed} backup={res.backup_path}")
            for w in res.warnings:
                print(f"  warning: {w}")
            for line in res.instructions:
                print(f"  {line}")
            if res.env_snippet:
                print(res.env_snippet)
    return 0


def _setup_request_from_args(args, **overrides) -> SetupRequest:
    kwargs = dict(
        provider_name=args.provider,
        engine_name=args.engine or "",
        model_id=args.model,
        agents=[a.strip() for a in args.agent] if args.agent else [],
        budget_cap_usd=args.budget_cap,
        allow_uncapped_budget=getattr(args, "allow_uncapped_budget", False),
        reuse_existing_instance=not getattr(args, "new_instance", False),
        persistent_storage_gb=getattr(args, "persistent_storage_gb", 0.0) or 0.0,
        storage_purpose=getattr(args, "storage_purpose", "model_weights") or "model_weights",
        hours_per_day=args.hours_per_day,
        confirm_paid=args.yes_paid,
        mock=args.provider == "mock" or args.engine == "mock",
        dry_run=args.dry_run,
        configure_agents=not args.no_agents,
        execute_remote=args.execute_remote,
        ssh_host=args.ssh_host or "",
        ssh_user=args.ssh_user,
        ssh_port=args.ssh_port,
        force_agent_model=args.force_agent_model,
        gpu_name_contains=args.gpu or "",
        context_tokens=args.context,
        local_port=args.local_port,
        config_dir=Path(args.config_dir) if args.config_dir else None,
        output_dir=Path(args.output_dir) if getattr(args, "output_dir", None) else None,
    )
    kwargs.update(overrides)
    return SetupRequest(**kwargs)


def cmd_init(args) -> int:
    if getattr(args, "allow_uncapped_budget", False):
        print("WARNING: --allow-uncapped-budget set: paid provisioning will "
              "proceed WITHOUT a finite budget cap. Marketplace prices can "
              "drift and storage/network may bill separately; you accept "
              "unbounded spend. Prefer a finite --budget-cap.", file=sys.stderr)
    result = run_setup(_setup_request_from_args(args))
    print(_fmt_steps(result))
    print(f"\nendpoint (agents): {result.endpoint}")
    print(f"remote setup script: {result.bootstrap_path}")
    for a in result.agent_results:
        print(f"\n--- agent {a['agent']} ---")
        for line in a["instructions"]:
            print(f"  {line}")
        if a["env_snippet"]:
            print(a["env_snippet"])
        for w in a["warnings"]:
            print(f"  warning: {w}")
    if args.json:
        print("\n" + json.dumps({"steps": result.steps, "plan": result.plan,
                                  "agents": result.agent_results,
                                  "endpoint": result.endpoint,
                                  "state": result.state}, indent=2))
    # A failed deployment is a failed command (state persisted for recovery).
    return 1 if result.state == "failed" else 0


def cmd_wizard(args) -> int:
    from .wizard import run_wizard

    outcome = run_wizard(Path(args.config_dir) if args.config_dir else None,
                         Path(args.output_dir) if args.output_dir else None,
                         plain=getattr(args, "plain", False))
    return 0 if not outcome.get("cancelled") else 130


def cmd_bootstrap_script(args) -> int:
    model = get_model(args.model) or resolve_custom(args.model)
    engine = get_engine(args.engine)
    script = generate_remote_setup(engine, model)
    out = Path(args.output)
    out.write_text(script, encoding="utf-8")
    print(f"wrote {out} for engine={engine.name} model={model.model_id}")
    print("Review it, copy to the remote machine, then: bash remote-setup.sh")
    return 0


def cmd_test_endpoint(args) -> int:
    result = test_endpoint(args.base_url, args.model, args.api_key or get_inference_token(),
                           tool_probe=args.tool_probe)
    for c in result["checks"]:
        print(f"[{'ok' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}")
    if args.responses_probe:
        p = probe_responses(args.base_url, args.model, args.api_key or get_inference_token())
        print(f"[{'ok' if p['ok'] else 'FAIL'}] {p['name']}: {p['detail']}  (needed by Codex CLI)")
    if args.anthropic_probe:
        p = probe_anthropic_messages(args.base_url, args.model, args.api_key or get_inference_token())
        print(f"[{'ok' if p['ok'] else 'FAIL'}] {p['name']}: {p['detail']}  (needed by Claude Code)")
    return 0 if result["ok"] else 2


def cmd_serve_mock(args) -> int:
    server = serve_mock_server(args.model, args.host, args.port, args.api_key)
    print(f"mock inference server (TEST DOUBLE, not a real model) on "
          f"http://{args.host}:{args.port}/v1 model={args.model}")
    print("Press Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_proxy(args) -> int:
    upstream_key = args.upstream_key or (
        get_secret(args.upstream_key_env) if args.upstream_key_env else None)
    server = serve_proxy(
        args.upstream, args.token, listen_host=args.host, listen_port=args.port,
        upstream_key=upstream_key, allow_nonlocal_bind=args.i_understand_exposure,
        max_body_bytes=int(getattr(args, "max_body_mb", 32) * 1024 * 1024),
        upstream_timeout=float(getattr(args, "upstream_timeout", 300.0)),
        max_inflight=int(getattr(args, "max_inflight", 8)))
    print(f"proxy on http://{args.host}:{args.port} -> {args.upstream}")
    print("Agents use this local URL + the local token; the upstream key is "
          "injected by the proxy and never reaches agent configs.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # Graceful shutdown: stop accepting new connections; serving
        # threads are daemons so shutdown() returns promptly on Ctrl-C.
        server.shutdown()
        server.server_close()
    return 0


def cmd_tunnel(args) -> int:
    argv = build_tunnel_command(args.host, ssh_user=args.ssh_user,
                                ssh_port=args.ssh_port, remote_port=args.remote_port,
                                local_port=args.local_port, identity_file=args.identity)
    print(" ".join(argv))
    print(f"After connecting, agents use http://127.0.0.1:{args.local_port}/v1")
    if args.print_only:
        return 0
    import subprocess

    return subprocess.run(argv).returncode


def cmd_status(args) -> int:
    cfg = load_config(Path(args.config_dir) if args.config_dir else None)
    if not cfg.provider:
        print("No setup recorded yet. Run `cloudai wizard` or `cloudai init --provider mock`.")
        return 0
    est = cost_estimate(cfg.hourly_usd, hours_per_day=8)
    print("CloudAI Launcher dashboard")
    print(f"  provider:  {cfg.provider}{' (MOCK)' if cfg.mock else ''}")
    print(f"  instance:  {cfg.instance_id or '(guided/manual)'} @ {cfg.instance_host or '-'}")
    print(f"  gpu:       {cfg.gpu_name} ({cfg.gpu_vram_gb} GB VRAM)")
    print(f"  engine:    {cfg.engine}")
    print(f"  model:     {cfg.model_id}")
    print(f"  endpoint:  {cfg.endpoint}")
    print(f"  state:     {cfg.deployment_state or 'unknown'}"
          + (f" -- {cfg.deployment_detail}" if cfg.deployment_detail else ""))
    print(f"  agents:    {', '.join(cfg.agents) or '(none)'}")
    cap = (f"${cfg.budget_cap_usd:.0f}" if cfg.budget_cap_usd
           else "none (uncapped opt-in; client-side estimate ceiling only)")
    print(f"  cost:      ${cfg.hourly_usd:.2f}/hr running "
          f"(~${est['per_day_usd']:.2f} at 8h/day) budget cap {cap}")
    print(f"  updated:   {cfg.updated_at}")
    if cfg.instance_id and not cfg.mock:
        try:
            provider = get_provider(cfg.provider)
            inst = provider.get_instance(cfg.instance_id)
            print(f"  live status: {inst.status}")
        except Exception as exc:
            print(f"  live status: unavailable ({exc})")
    return 0


def cmd_run(args) -> int:
    """Launch an existing agent against the saved ready deployment.

    CloudForge only verifies readiness (fresh probe), optionally manages
    the SSH tunnel, and forwards the user's argv after `--` unchanged to
    the agent binary. Exit codes/signals propagate. Refuses unless the
    saved deployment state is `ready` and the endpoint probes OK.
    """
    from .launcher import launch_agent, plan_launch
    if getattr(args, "dry_run", False) or getattr(args, "print_env", False):
        plan = plan_launch(
            args.agent, list(args.agent_args or []),
            config_dir=Path(args.config_dir) if args.config_dir else None,
            env_overrides=_parse_env_overrides(args.env),
            skip_probe=args.skip_probe)
        print(f"agent:     {plan['display_name']} ({plan['binary']})")
        print(f"argv:      {' '.join(plan['argv'])}")
        print(f"endpoint:  {plan['endpoint']}  model: {plan['model']}")
        print(f"state:     {plan['deployment_state']}")
        print("env overrides (redacted):")
        if plan["env_overrides_redacted"]:
            for key in plan["env_overrides_redacted"]:
                print(f"  {key}=***")
        else:
            print("  (none -- child inherits your shell environment unchanged)")
        print(plan["note"])
        return 0
    tunnel = None
    if args.tunnel_host:
        tunnel = dict(
            host=args.tunnel_host, user=args.ssh_user, port=args.ssh_port,
            remote_port=args.remote_port, local_port=args.local_port,
            identity=args.identity,
        )
    return launch_agent(
        args.agent,
        list(args.agent_args or []),
        config_dir=Path(args.config_dir) if args.config_dir else None,
        env_overrides=_parse_env_overrides(args.env),
        tunnel=tunnel,
        skip_probe=args.skip_probe,
    )


def _parse_env_overrides(items) -> dict:
    out = {}
    for item in items or []:
        if "=" not in item:
            print(f"warning: ignoring --env {item!r} (expected KEY=VALUE)",
                  file=sys.stderr)
            continue
        key, value = item.split("=", 1)
        out[key] = value
    return out


def cmd_lifecycle(args) -> int:
    config_dir = Path(args.config_dir) if args.config_dir else None
    cfg = load_config(config_dir)
    if not cfg.instance_id:
        print("No recorded instance. For guided providers (gcp/oci/aws), "
              "start/stop/delete in the provider console/CLI.")
        return 2
    provider = get_provider(cfg.provider, config_dir)
    if args.lifecycle_cmd == "start":
        inst = provider.start(cfg.instance_id)
        print(f"instance {inst.id}: {inst.status}")
    elif args.lifecycle_cmd == "stop":
        inst = provider.stop(cfg.instance_id)
        print(f"instance {inst.id}: {inst.status} (storage may still bill -- "
              "check your provider; delete to stop all charges)")
    elif args.lifecycle_cmd == "delete":
        if not args.yes:
            print("Refusing to delete without --yes (this destroys the instance and disks).")
            return 2
        provider.delete(cfg.instance_id, confirm=True)
        cfg.instance_id = ""
        save_config(cfg, config_dir)
        print(f"instance deleted: {cfg.instance_id or '(cleared from config)'}")
    return 0


def _cfg_dir(args) -> Path | None:
    return Path(args.config_dir) if getattr(args, "config_dir", None) else None


def cmd_storage(args) -> int:
    """Provider-neutral storage: list/create/delete (mock-functional today).

    Providers without adapter support say so plainly (exit 2) instead of
    faking a volume. Delete is destructive and requires --yes; deleting
    compute never deletes volumes (and vice versa).
    """
    from .providers.base import STORAGE_PURPOSES

    cfg = load_config(_cfg_dir(args))
    provider_name = getattr(args, "provider", None) or cfg.provider or "mock"
    provider = get_provider(provider_name, _cfg_dir(args))
    if args.storage_cmd == "list":
        volumes = provider.list_storage()  # ProviderError if unsupported
        if not volumes:
            print(f"No persistent volumes recorded for {provider_name}.")
            return 0
        for v in volumes:
            print(f"{v.id:18s} {v.size_gb:6.0f}GB {v.purpose:14s} "
                  f"status={v.status} attached_to={v.attached_instance_id or '-'} "
                  f"monthly={v.monthly_usd if v.monthly_usd is not None else 'unknown'}")
        return 0
    if args.storage_cmd == "create":
        size = float(args.size_gb)
        if not (size > 0) or size != size or size in (float("inf"),):
            print("error: --size-gb must be a finite positive number", file=sys.stderr)
            return 2
        vol = provider.create_storage(name=args.name or "", size_gb=size,
                                      purpose=args.purpose,
                                      attach_to_instance_id=args.attach_to or "")
        print(f"created volume {vol.id} ({vol.size_gb:.0f} GB, {vol.purpose}, "
              f"status={vol.status})")
        return 0
    if args.storage_cmd == "delete":
        if not args.yes:
            print("Refusing to delete a persistent volume without --yes: "
                  "this destroys the volume and ALL data on it (model "
                  "weights/workspace). Compute deletion never does this.")
            return 2
        provider.delete_storage(args.volume_id, confirm=True)
        print(f"deleted volume {args.volume_id}")
        return 0
    return 2


def cmd_instances(args) -> int:
    """Recorded instances (current + preserved previous), provider-confirmed."""
    cfg = load_config(_cfg_dir(args))
    if args.instances_cmd == "show":
        if not cfg.provider:
            print("No setup recorded yet.")
            return 2
        provider = get_provider(cfg.provider, _cfg_dir(args))
        inst = provider.get_instance(args.instance_id)  # ProviderError -> exit 2 in main
        print(f"instance: {inst.id}")
        print(f"  provider: {inst.provider}  status: {inst.status}")
        print(f"  gpu:      {inst.gpu_name}  host: {inst.host or '-'}:{inst.ssh_port}")
        print(f"  hourly:   ${inst.hourly_usd:.4f}  region: {inst.region or '-'}")
        print(f"  storage:  {inst.storage_id or '(ephemeral only)'}")
        return 0
    # list
    ids = ([cfg.instance_id] if cfg.instance_id else []) + \
          [i for i in (cfg.previous_instance_ids or []) if i != cfg.instance_id]
    if not ids:
        print("No recorded instances. Run `cloudforge init`/`wizard` first.")
        return 0
    provider = get_provider(cfg.provider, _cfg_dir(args)) if cfg.provider else None
    for iid in ids:
        marker = "current" if iid == cfg.instance_id else "previous (preserved)"
        status = "unknown"
        if provider is not None:
            try:
                status = provider.get_instance(iid).status
            except Exception:
                status = "unconfirmable"
        print(f"{iid:24s} [{marker}] status={status}")
    return 0


def cmd_connect(args) -> int:
    """Saved endpoint status/test against the recorded deployment."""
    cfg = load_config(_cfg_dir(args))
    if not cfg.endpoint or not cfg.model_id:
        print("No saved endpoint/model. Run setup first (`cloudforge wizard`).")
        return 2
    if args.connect_cmd == "status":
        print(f"endpoint: {cfg.endpoint}")
        print(f"model:    {cfg.model_id}")
        print(f"state:    {cfg.deployment_state or 'unknown'}"
              + (f" -- {cfg.deployment_detail}" if cfg.deployment_detail else ""))
        return 0
    # test: fresh probe (same checks as test-endpoint)
    result = test_endpoint(cfg.endpoint, cfg.model_id,
                           api_key=get_inference_token())
    for c in result["checks"]:
        print(f"[{'ok' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}")
    print(f"deployment state is {cfg.deployment_state!r}; "
          f"probe {'passed' if result['ok'] else 'FAILED'}")
    return 0 if result["ok"] else 2


def cmd_costs(args) -> int:
    cfg = load_config(_cfg_dir(args))
    if args.costs_cmd == "usage":
        print("Provider-reported usage is not available: no adapter exposes "
              "billing usage (capability billing_usage=no). Estimates below "
              "are client-side only, NOT a provider invoice ceiling.")
        return 2
    if not cfg.provider:
        print("No setup recorded yet; nothing to estimate.")
        return 2
    est = cost_estimate(cfg.hourly_usd, hours_per_day=8)
    print(f"hourly (compute, recorded): ${cfg.hourly_usd:.4f}")
    print(f"per day at 8h: ${est['per_day_usd']:.2f}   per 30 days: "
          f"${est['per_30_days_usd']:.2f}")
    bd = est["breakdown_per_30_days_usd"]
    for key in ("compute", "storage_ephemeral", "storage_persistent", "network"):
        value = bd.get(key)
        print(f"  {key:22s} ${value:.2f}/30d" if value is not None
              else f"  {key:22s} unknown (may bill separately)")
    print(f"  unknown: {'; '.join(bd['unknown'])}")
    print(f"budget cap recorded: {cfg.budget_cap_usd or 'none (uncapped opt-in)'}")
    print(est["disclaimer"])
    return 0


def cmd_config_show(args) -> int:
    cfg = load_config(_cfg_dir(args))
    data = cfg.to_dict()
    for key in list(data):
        if any(s in key.lower() for s in ("token", "secret", "password", "api_key")):
            data[key] = "***REDACTED***"
    print(json.dumps(data, indent=2))
    return 0


def cmd_logs(args) -> int:
    """Saved setup steps (redacted) from dashboard.json, if present."""
    from .credentials import redact

    cfg_dir = _cfg_dir(args) or default_config_dir()
    for candidate in (cfg_dir / "dashboard.json",
                      Path.cwd() / "generated" / "dashboard.json"):
        if candidate.is_file():
            try:
                dash = json.loads(candidate.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            secrets = []
            for env_name in ("CLOUDFORGE_API_KEY", "ASTRA_CLOUD_API_KEY",
                             "RUNPOD_API_KEY", "VAST_API_KEY"):
                value = get_secret(env_name, cfg_dir)
                if value:
                    secrets.append(value)
            for step in dash.get("steps", []):
                line = redact(f"[{step.get('status')}] {step.get('step')}: "
                              f"{step.get('detail', '')}", secrets)
                print(line)
            return 0
    print("No dashboard log recorded yet (setup writes dashboard.json next "
          "to the generated remote script). Run `cloudforge init`/`wizard`.")
    return 2


def cmd_offers(args) -> int:
    provider = get_provider(args.provider)
    print(provider.auth_instructions())
    print()
    ok, detail = provider.is_authenticated()
    print(f"authenticated: {ok} -- {detail}\n")
    for offer in provider.list_offers(min_vram_gb=args.min_vram):
        s = offer.spec
        print(f"{s.gpu_name:28s} VRAM={s.gpu_vram_gb:.0f}GB RAM={s.ram_gb:.0f}GB "
              f"${s.hourly_usd:.2f}/hr  {offer.notes}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cloudai",
        description="CloudAI Launcher: run open-weight models on cloud GPUs, "
                    "drive them from local coding agents.")
    p.add_argument("--version", action="version", version=f"cloudai {__version__}")
    sub = p.add_subparsers(dest="command")

    def add_common(sp):
        sp.add_argument("--config-dir", default=None,
                        help="app config/state dir (default: OS config dir)")

    sp = sub.add_parser("version", help="print version and exit")
    sp.set_defaults(func=cmd_version)

    sp = sub.add_parser("doctor", help="check local readiness + provider/agent visibility")
    add_common(sp)
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("providers", help="compare cloud providers honestly")
    add_common(sp)
    sp.set_defaults(func=cmd_providers)

    sp = sub.add_parser("offers", help="live offers + auth steps for one provider")
    sp.add_argument("provider", choices=PROVIDER_NAMES)
    sp.add_argument("--min-vram", type=float, default=0.0)
    sp.set_defaults(func=cmd_offers)

    sp = sub.add_parser("models", help="model catalog, search, fit checks")
    msub = sp.add_subparsers(dest="models_cmd", required=True)
    x = msub.add_parser("list")
    x.add_argument("--tag", default=None, help="coding|reasoning|general|agentic")
    x = msub.add_parser("search")
    x.add_argument("query")
    x = msub.add_parser("check", help="will this model fit this machine?")
    x.add_argument("model_id")
    x.add_argument("--gpu", default="custom")
    x.add_argument("--vram", type=float, default=24.0)
    x.add_argument("--ram", type=float, default=32.0)
    x.add_argument("--disk", type=float, default=100.0)
    x.add_argument("--quant", default=None)
    x.add_argument("--context", type=int, default=None)
    x = msub.add_parser("inspect", help="sourced metadata for a catalog or custom HF model")
    x.add_argument("model_id")
    x = msub.add_parser("recommend")
    x.add_argument("--gpu", default="custom")
    x.add_argument("--vram", type=float, default=24.0)
    x.add_argument("--ram", type=float, default=32.0)
    x.add_argument("--disk", type=float, default=100.0)
    x.add_argument("--tag", default="coding")
    sp.set_defaults(func=cmd_models)

    sp = sub.add_parser("engines", help="inference engine comparison")
    sp.set_defaults(func=cmd_engines)

    sp = sub.add_parser("agents", help="coding-agent adapters")
    asub = sp.add_subparsers(dest="agents_cmd", required=True)
    asub.add_parser("list")
    x = asub.add_parser("configure", help="configure agents for the saved/current endpoint")
    x.add_argument("agent", nargs="+", choices=AGENT_NAMES)
    x.add_argument("--base-url", default=None)
    x.add_argument("--model", default=None)
    x.add_argument("--context", type=int, default=32768)
    x.add_argument("--force", action="store_true", help="also switch the agent's default model/provider")
    x.add_argument("--write-secret", action="store_true",
                   help="Claude Code only: write token into settings.json (discouraged)")
    x.add_argument("--config-dir", default=None,
                   help="app config/state dir (default: OS config dir)")
    sp.set_defaults(func=cmd_agents)

    sp = sub.add_parser("wizard", help="interactive step-by-step setup (steps 1-9)")
    add_common(sp)
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--plain", action="store_true",
                    help="plain numbered prompts instead of the rich TUI "
                         "(also auto-used when piped, or CLOUDAI_PLAIN=1)")
    sp.set_defaults(func=cmd_wizard)

    sp = sub.add_parser("init", help="non-interactive setup (mock by default-safe flags)")
    sp.add_argument("--provider", default="mock", choices=PROVIDER_NAMES)
    sp.add_argument("--engine", default="", help="ollama|vllm|llama.cpp|sglang|lmstudio|mock")
    sp.add_argument("--model", default="qwen2.5-coder-7b-q4_k_m",
                    help="catalog id, HF id (owner/name), or custom id")
    sp.add_argument("--agent", action="append", default=[],
                    help="coding agent to configure (repeatable): " + ",".join(AGENT_NAMES))
    sp.add_argument("--gpu", default="", help="substring filter for the GPU offer, e.g. 4090")
    sp.add_argument("--local-port", type=int, default=11434,
                    help="local tunnel/proxy port agents will use (default 11434; mock demo uses 11435)")
    sp.add_argument("--context", type=int, default=32768,
                    help="assumed context tokens for the VRAM/KV-cache fit check (default 32768)")
    sp.add_argument("--budget-cap", type=float, default=0.0,
                    help="max USD per 30 days (client-side estimate ceiling, "
                         "not a provider invoice limit). REQUIRED finite cap "
                         "for paid provisioning; 0 is refused unless "
                         "--allow-uncapped-budget is passed")
    sp.add_argument("--allow-uncapped-budget", action="store_true",
                    help="ADVANCED: explicitly accept provisioning WITHOUT a "
                         "finite budget cap (a warning is printed). Prefer "
                         "a finite --budget-cap.")
    sp.add_argument("--hours-per-day", type=float, default=8.0)
    sp.add_argument("--yes-paid", action="store_true",
                    help="explicitly confirm creating PAID resources")
    sp.add_argument("--dry-run", action="store_true",
                    help="plan + generate remote script only; no provisioning, no agent edits")
    sp.add_argument("--new-instance", action="store_true",
                    help="always provision a fresh instance instead of reusing "
                         "the one recorded in this config dir (default: reuse "
                         "an existing instance for the same offer, if the "
                         "provider confirms it still exists)")
    sp.add_argument("--persistent-storage-gb", type=float, default=0.0,
                    help="also create+attach a persistent volume of this size "
                         "(only where the provider adapter supports it; recorded "
                         "in the plan otherwise -- never faked)")
    sp.add_argument("--storage-purpose", default="model_weights",
                    choices=("model_weights", "model_cache", "workspace",
                             "checkpoints", "logs"))
    sp.add_argument("--no-agents", action="store_true", help="skip coding-agent configuration")
    sp.add_argument("--force-agent-model", action="store_true")
    sp.add_argument("--ssh-host", default="", help="existing VM host for remote execution")
    sp.add_argument("--ssh-user", default="ubuntu")
    sp.add_argument("--ssh-port", type=int, default=22)
    sp.add_argument("--execute-remote", action="store_true",
                    help="actually run the bootstrap script over SSH (off by default)")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--json", action="store_true")
    add_common(sp)
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("bootstrap-script", help="generate the remote setup script only")
    sp.add_argument("--engine", default="ollama")
    sp.add_argument("--model", default="qwen3-coder-30b-a3b-q4_k_m")
    sp.add_argument("--output", default="remote-setup.sh")
    sp.set_defaults(func=cmd_bootstrap_script)

    sp = sub.add_parser("test-endpoint", help="verify /models, chat, streaming (+protocol probes)")
    sp.add_argument("--base-url", required=True)
    sp.add_argument("--model", required=True)
    sp.add_argument("--api-key", default=None)
    sp.add_argument("--tool-probe", action="store_true")
    sp.add_argument("--responses-probe", action="store_true", help="also probe POST /v1/responses (Codex)")
    sp.add_argument("--anthropic-probe", action="store_true", help="also probe POST /v1/messages (Claude Code)")
    sp.set_defaults(func=cmd_test_endpoint)

    sp = sub.add_parser("serve-mock", help="run the local mock inference server (tests/demo only)")
    sp.add_argument("--model", default="qwen2.5-coder-7b-q4_k_m")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=11435)
    sp.add_argument("--api-key", default=None)
    sp.set_defaults(func=cmd_serve_mock)

    sp = sub.add_parser("proxy", help="authenticated local proxy in front of a tunnel/endpoint")
    sp.add_argument("--upstream", required=True, help="e.g. http://127.0.0.1:11434/v1 via SSH tunnel")
    sp.add_argument("--token", required=True, help="local token agents must present")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=4000)
    sp.add_argument("--upstream-key", default=None, help="key injected upstream (prefer --upstream-key-env)")
    sp.add_argument("--upstream-key-env", default=None, help="env var holding the upstream key")
    sp.add_argument("--i-understand-exposure", action="store_true",
                    help="allow non-localhost bind (only behind TLS; see SECURITY.md)")
    sp.add_argument("--max-body-mb", type=int, default=32,
                    help="reject request bodies larger than this (MiB, default 32)")
    sp.add_argument("--upstream-timeout", type=float, default=300.0,
                    help="upstream per-operation idle timeout in seconds (default 300; "
                         "streaming chunks reset it)")
    sp.add_argument("--max-inflight", type=int, default=8,
                    help="max concurrent in-flight requests; excess gets 503 (default 8)")
    sp.set_defaults(func=cmd_proxy)

    sp = sub.add_parser("tunnel", help="SSH tunnel to the remote engine (localhost only)")
    sp.add_argument("--host", required=True)
    sp.add_argument("--ssh-user", default="ubuntu")
    sp.add_argument("--ssh-port", type=int, default=22)
    sp.add_argument("--remote-port", type=int, default=11434)
    sp.add_argument("--local-port", type=int, default=11434)
    sp.add_argument("--identity", default=None)
    sp.add_argument("--print-only", action="store_true")
    sp.set_defaults(func=cmd_tunnel)

    sp = sub.add_parser("status", help="dashboard for the saved setup")
    add_common(sp)
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("instances", help="recorded instances (current + preserved previous)")
    isub = sp.add_subparsers(dest="instances_cmd", required=True)
    _x = isub.add_parser("list"); add_common(_x)
    _x = isub.add_parser("show")
    _x.add_argument("instance_id"); add_common(_x)
    sp.set_defaults(func=cmd_instances)

    sp = sub.add_parser("storage", help="persistent volumes (provider capability-gated)")
    ssub = sp.add_subparsers(dest="storage_cmd", required=True)
    _x = ssub.add_parser("list")
    _x.add_argument("--provider", default=None); add_common(_x)
    _x = ssub.add_parser("create")
    _x.add_argument("--provider", default=None)
    _x.add_argument("--size-gb", type=float, required=True)
    _x.add_argument("--purpose", default="model_weights",
                    choices=("model_weights", "model_cache", "workspace",
                             "checkpoints", "logs"))
    _x.add_argument("--name", default="")
    _x.add_argument("--attach-to", default=None)
    add_common(_x)
    _x = ssub.add_parser("delete")
    _x.add_argument("--provider", default=None)
    _x.add_argument("volume_id")
    _x.add_argument("--yes", action="store_true",
                    help="confirm destroying the volume and all its data")
    add_common(_x)
    sp.set_defaults(func=cmd_storage)

    sp = sub.add_parser("connect", help="saved endpoint status / fresh probe")
    csub = sp.add_subparsers(dest="connect_cmd", required=True)
    _x = csub.add_parser("status"); add_common(_x)
    _x = csub.add_parser("test"); add_common(_x)
    sp.set_defaults(func=cmd_connect)

    sp = sub.add_parser("costs", help="recorded-cost estimate / provider usage")
    ksub = sp.add_subparsers(dest="costs_cmd", required=True)
    _x = ksub.add_parser("estimate"); add_common(_x)
    _x = ksub.add_parser("usage"); add_common(_x)
    sp.set_defaults(func=cmd_costs)

    sp = sub.add_parser("config", help="saved config (secrets redacted)")
    ksub = sp.add_subparsers(dest="config_cmd", required=True)
    _x = ksub.add_parser("show"); add_common(_x)
    sp.set_defaults(func=cmd_config_show)

    sp = sub.add_parser("logs", help="saved setup steps (redacted)")
    add_common(sp)
    sp.set_defaults(func=cmd_logs)

    sp = sub.add_parser(
        "run",
        help="launch an existing agent (argv after -- forwarded unchanged) "
             "against the saved ready deployment")
    sp.add_argument("agent", choices=AGENT_NAMES)
    sp.add_argument("agent_args", nargs="*", help="args forwarded to the agent")
    sp.add_argument("--env", action="append", default=[],
                    help="KEY=VALUE override for the agent environment (repeatable)")
    sp.add_argument("--skip-probe", action="store_true",
                    help="skip the fresh endpoint probe (deployment must still be ready)")
    sp.add_argument("--dry-run", action="store_true",
                    help="verify guards + probe, print the exact launch plan, execute nothing")
    sp.add_argument("--print-env", action="store_true",
                    help="like --dry-run, emphasising the (redacted) environment plan")
    sp.add_argument("--tunnel-host", default=None,
                    help="open an SSH tunnel to this host for the session")
    sp.add_argument("--ssh-user", default="ubuntu")
    sp.add_argument("--ssh-port", type=int, default=22)
    sp.add_argument("--remote-port", type=int, default=11434)
    sp.add_argument("--local-port", type=int, default=11434)
    sp.add_argument("--identity", default=None)
    add_common(sp)
    sp.set_defaults(func=cmd_run)

    for name, help_text in (("start", "start the recorded instance"),
                            ("stop", "stop the recorded instance"),
                            ("delete", "delete the recorded instance (requires --yes)")):
        sp = sub.add_parser(name, help=help_text)
        if name == "delete":
            sp.add_argument("--yes", action="store_true")
        add_common(sp)
        sp.set_defaults(func=cmd_lifecycle, lifecycle_cmd=name)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    # `run <agent> -- <agent-args...>`: argparse cannot forward a bare `--`
    # tail through a nargs="*" positional, so split it off before parsing
    # and append it verbatim to agent_args afterwards.
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    forwarded: list[str] = []
    if len(argv) >= 2 and argv[0] == "run" and "--" in argv:
        cut = argv.index("--")
        forwarded = argv[cut + 1:]
        argv = argv[:cut]
    args = parser.parse_args(argv)
    if getattr(args, "command", None) == "run":
        args.agent_args = list(args.agent_args or []) + forwarded
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except CloudAILaunchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
