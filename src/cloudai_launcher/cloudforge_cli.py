"""Branded `cloudforge` CLI (Typer), alongside the original `cloudai` CLI.

Phase 3 of docs/IMPLEMENTATION_PLAN.md. The `cloudai` entry point
(argparse, stdlib-only core — ADR-001) is unchanged; `cloudforge` is the
product-facing command name with richer help (Typer + Rich). Every
command here builds the same namespace the argparse parser builds and
delegates to the same `cmd_*` handlers in `cli.py`, so behavior, guards
(finite budget cap, paid confirmation, ready-only agent configuration)
and exit codes are identical across both entry points.

Typer lives in the optional `cloudforge` extra (`pip install
"cloudai-launcher[cloudforge]"`). Without it, `cloudforge` prints the
install hint and exits 2 instead of crashing with an import traceback.
"""
from __future__ import annotations

import sys
from enum import Enum
from types import SimpleNamespace

try:  # optional extra; cloudai core stays stdlib-only
    import typer
except ImportError:  # pragma: no cover - exercised via monkeypatch in tests
    typer = None  # type: ignore[assignment]

from . import __version__
from .agents import AGENT_NAMES
from .errors import CloudAILaunchError
from .providers import PROVIDER_NAMES

INSTALL_HINT = (
    "The `cloudforge` command needs the optional Typer extra:\n"
    '  pip install "cloudai-launcher[cloudforge]"\n'
    "The original `cloudai` command works without it (stdlib-only core)."
)


def _require_typer():
    if typer is None:
        print(INSTALL_HINT, file=sys.stderr)
        raise SystemExit(2)
    return typer


def _run(handler, namespace):
    """Call a shared cli.py handler with cloudai-identical error semantics."""
    try:
        rc = handler(namespace) or 0
    except CloudAILaunchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise typer.Exit(code=2) from exc
    except BrokenPipeError:
        rc = 0
    if rc:
        raise typer.Exit(code=rc)


class _ProviderName(str, Enum):
    mock = "mock"
    runpod = "runpod"
    vast = "vast"
    gcp = "gcp"
    oci = "oci"
    aws = "aws"


_AgentName = Enum(
    "AgentName",
    {name.upper().replace("-", "_"): name for name in AGENT_NAMES},
    type=str,
)


def build_app():
    """Build the Typer application (imported lazily by entry point/tests)."""
    _require_typer()
    from . import cli as _cli

    app = typer.Typer(
        name="cloudforge",
        help="CloudForge — launch open-weight models on cloud GPUs and "
             "connect your local coding agents. (The original `cloudai` "
             "command remains fully supported.)",
        no_args_is_help=True,
    )

    def _version_callback(value: bool):
        if value:
            typer.echo(f"cloudforge {__version__}")
            raise typer.Exit()

    @app.callback()
    def _root(
        version: bool = typer.Option(
            None, "--version", is_eager=True, callback=_version_callback,
            help="Show version and exit."),
    ):
        pass

    @app.command()
    def version():
        """Print version and exit."""
        typer.echo(f"cloudforge {__version__}")

    # -- simple delegating commands -------------------------------------
    @app.command()
    def doctor(config_dir: str = typer.Option(None, "--config-dir")):
        """Check local readiness + provider/agent visibility."""
        _run(_cli.cmd_doctor, SimpleNamespace(config_dir=config_dir))

    @app.command()
    def providers(config_dir: str = typer.Option(None, "--config-dir"),
                  free_only: bool = typer.Option(False, "--free-only")):
        """Compare cloud providers honestly."""
        _run(_cli.cmd_providers, SimpleNamespace(config_dir=config_dir,
                                                 free_only=free_only))

    @app.command()
    def engines():
        """Inference engine comparison."""
        _run(_cli.cmd_engines, SimpleNamespace())

    @app.command()
    def status(config_dir: str = typer.Option(None, "--config-dir")):
        """Dashboard for the saved setup (incl. deployment state)."""
        _run(_cli.cmd_status, SimpleNamespace(config_dir=config_dir))

    @app.command()
    def offers(
        provider: _ProviderName,
        min_vram: float = typer.Option(0.0, "--min-vram"),
    ):
        """Live offers + auth steps for one provider."""
        _run(_cli.cmd_offers,
             SimpleNamespace(provider=provider.value, min_vram=min_vram))

    @app.command()
    def wizard(
        config_dir: str = typer.Option(None, "--config-dir"),
        output_dir: str = typer.Option(None, "--output-dir"),
        plain: bool = typer.Option(False, "--plain",
                                   help="Plain numbered prompts instead of the rich TUI."),
    ):
        """Interactive step-by-step setup (steps 1-9)."""
        _run(_cli.cmd_wizard,
             SimpleNamespace(config_dir=config_dir, output_dir=output_dir, plain=plain))

    @app.command()
    def init(
        provider: _ProviderName = _ProviderName.mock,
        engine: str = typer.Option("", help="ollama|vllm|llama.cpp|sglang|lmstudio|mock"),
        model: str = typer.Option("qwen2.5-coder-7b-q4_k_m",
                                  help="Catalog id, HF id (owner/name), or custom id."),
        agent: list[str] = typer.Option(
            None, "--agent",
            help="Coding agent to configure (repeatable): " + ",".join(AGENT_NAMES)),
        gpu: str = typer.Option("", help="Substring filter for the GPU offer, e.g. 4090."),
        local_port: int = typer.Option(11434),
        context: int = typer.Option(32768),
        budget_cap: float = typer.Option(
            0.0, "--budget-cap",
            help="Max USD per 30 days (client-side estimate ceiling). REQUIRED "
                 "finite cap for paid provisioning; 0 is refused unless "
                 "--allow-uncapped-budget is passed."),
        allow_uncapped_budget: bool = typer.Option(
            False, "--allow-uncapped-budget",
            help="ADVANCED: accept provisioning WITHOUT a finite budget cap."),
        hours_per_day: float = typer.Option(8.0),
        yes_paid: bool = typer.Option(False, "--yes-paid",
                                      help="Explicitly confirm creating PAID resources."),
        free_only: bool = typer.Option(
            False, "--free-only",
            help="Strict policy: refuse PAID/TRIAL_CREDIT providers, priced "
                 "offers, and storage beyond the free entitlement."),
        dry_run: bool = typer.Option(False, "--dry-run",
                                     help="Plan only; no provisioning, no agent edits."),
        new_instance: bool = typer.Option(
            False, "--new-instance",
            help="Always provision fresh instead of reusing the recorded instance."),
        persistent_storage_gb: float = typer.Option(
            0.0, "--persistent-storage-gb",
            help="Also create+attach a persistent volume (only where supported)."),
        storage_purpose: str = typer.Option("model_weights", "--storage-purpose"),
        simulate_remote: bool = typer.Option(
            False, "--simulate-remote",
            help="Run engine/model lifecycle against the labelled simulator."),
        remote_dest: str = typer.Option("", "--remote-dest"),
        no_agents: bool = typer.Option(False, "--no-agents"),
        force_agent_model: bool = typer.Option(False, "--force-agent-model"),
        ssh_host: str = typer.Option(""),
        ssh_user: str = typer.Option("ubuntu"),
        ssh_port: int = typer.Option(22),
        execute_remote: bool = typer.Option(
            False, "--execute-remote",
            help="Run the bootstrap script over SSH (off by default)."),
        output_dir: str = typer.Option(None, "--output-dir"),
        json_output: bool = typer.Option(False, "--json"),
        config_dir: str = typer.Option(None, "--config-dir"),
    ):
        """Non-interactive setup (mock by default-safe flags)."""
        _run(_cli.cmd_init, SimpleNamespace(
            provider=provider.value, engine=engine, model=model,
            agent=list(agent or []), gpu=gpu, local_port=local_port,
            context=context, budget_cap=budget_cap,
            allow_uncapped_budget=allow_uncapped_budget,
            hours_per_day=hours_per_day, yes_paid=yes_paid, dry_run=dry_run,
            free_only=free_only,
            new_instance=new_instance, no_agents=no_agents,
            persistent_storage_gb=persistent_storage_gb,
            storage_purpose=storage_purpose,
            simulate_remote=simulate_remote, remote_dest=remote_dest,
            force_agent_model=force_agent_model, ssh_host=ssh_host,
            ssh_user=ssh_user, ssh_port=ssh_port,
            execute_remote=execute_remote, output_dir=output_dir,
            json=json_output, config_dir=config_dir,
        ))

    @app.command("bootstrap-script")
    def bootstrap_script(
        engine: str = typer.Option("ollama"),
        model: str = typer.Option("qwen3-coder-30b-a3b-q4_k_m"),
        output: str = typer.Option("remote-setup.sh"),
    ):
        """Generate the remote setup script only."""
        _run(_cli.cmd_bootstrap_script,
             SimpleNamespace(engine=engine, model=model, output=output))

    @app.command("test-endpoint")
    def test_endpoint(
        base_url: str = typer.Option(..., "--base-url"),
        model: str = typer.Option(...),
        api_key: str = typer.Option(None, "--api-key"),
        tool_probe: bool = typer.Option(False, "--tool-probe"),
        responses_probe: bool = typer.Option(False, "--responses-probe",
                                             help="Also probe POST /v1/responses (Codex)."),
        anthropic_probe: bool = typer.Option(False, "--anthropic-probe",
                                             help="Also probe POST /v1/messages (Claude Code)."),
    ):
        """Verify /models, chat, streaming (+protocol probes)."""
        _run(_cli.cmd_test_endpoint, SimpleNamespace(
            base_url=base_url, model=model, api_key=api_key,
            tool_probe=tool_probe, responses_probe=responses_probe,
            anthropic_probe=anthropic_probe))

    @app.command("serve-mock")
    def serve_mock(
        model: str = typer.Option("qwen2.5-coder-7b-q4_k_m"),
        host: str = typer.Option("127.0.0.1"),
        port: int = typer.Option(11435),
        api_key: str = typer.Option(None, "--api-key"),
    ):
        """Run the local mock inference server (tests/demo only)."""
        _run(_cli.cmd_serve_mock,
             SimpleNamespace(model=model, host=host, port=port, api_key=api_key))

    @app.command()
    def proxy(
        upstream: str = typer.Option(..., help="e.g. http://127.0.0.1:11434/v1 via SSH tunnel"),
        token: str = typer.Option(..., help="Local token agents must present."),
        host: str = typer.Option("127.0.0.1"),
        port: int = typer.Option(4000),
        upstream_key: str = typer.Option(None, "--upstream-key"),
        upstream_key_env: str = typer.Option(None, "--upstream-key-env"),
        i_understand_exposure: bool = typer.Option(
            False, "--i-understand-exposure",
            help="Allow non-localhost bind (only behind TLS; see SECURITY.md)."),
        max_body_mb: int = typer.Option(32, "--max-body-mb"),
        upstream_timeout: float = typer.Option(300.0, "--upstream-timeout"),
        max_inflight: int = typer.Option(8, "--max-inflight"),
    ):
        """Authenticated local proxy in front of a tunnel/endpoint."""
        _run(_cli.cmd_proxy, SimpleNamespace(
            upstream=upstream, token=token, host=host, port=port,
            upstream_key=upstream_key, upstream_key_env=upstream_key_env,
            i_understand_exposure=i_understand_exposure,
            max_body_mb=max_body_mb, upstream_timeout=upstream_timeout,
            max_inflight=max_inflight))

    @app.command()
    def tunnel(
        host: str = typer.Option(...),
        ssh_user: str = typer.Option("ubuntu", "--ssh-user"),
        ssh_port: int = typer.Option(22, "--ssh-port"),
        remote_port: int = typer.Option(11434, "--remote-port"),
        local_port: int = typer.Option(11434, "--local-port"),
        identity: str = typer.Option(None),
        strict_host_key_checking: str = typer.Option("ask", "--strict-host-key-checking"),
        known_hosts_file: str = typer.Option(None, "--known-hosts-file"),
        print_only: bool = typer.Option(False, "--print-only"),
    ):
        """SSH tunnel to the remote engine (localhost only)."""
        _run(_cli.cmd_tunnel, SimpleNamespace(
            host=host, ssh_user=ssh_user, ssh_port=ssh_port,
            remote_port=remote_port, local_port=local_port,
            identity=identity, print_only=print_only,
            strict_host_key_checking=strict_host_key_checking,
            known_hosts_file=known_hosts_file))

    @app.command(context_settings={"allow_extra_args": True,
                                   "ignore_unknown_options": True})
    def run(
        ctx: typer.Context,
        agent: _AgentName = typer.Argument(..., help="Coding agent to launch."),
        env: list[str] = typer.Option(
            None, "--env", help="KEY=VALUE override for the agent environment (repeatable)."),
        skip_probe: bool = typer.Option(False, "--skip-probe"),
        dry_run: bool = typer.Option(False, "--dry-run",
                                     help="Verify guards + probe, print plan, execute nothing."),
        print_env: bool = typer.Option(False, "--print-env",
                                       help="Like --dry-run, emphasising redacted env plan."),
        tunnel_host: str = typer.Option(None, "--tunnel-host"),
        ssh_user: str = typer.Option("ubuntu", "--ssh-user"),
        ssh_port: int = typer.Option(22, "--ssh-port"),
        remote_port: int = typer.Option(11434, "--remote-port"),
        local_port: int = typer.Option(11434, "--local-port"),
        identity: str = typer.Option(None),
        config_dir: str = typer.Option(None, "--config-dir"),
    ):
        """Launch an existing agent against the saved ready deployment.

        Everything after `--` is forwarded to the agent unchanged, e.g.
        `cloudforge run opencode -- --model astra-cloud/qwen`. Requires a
        `ready` deployment (probed); exit codes/signals propagate.
        """
        _run(_cli.cmd_run, SimpleNamespace(
            agent=agent.value,
            agent_args=list(ctx.args or []),
            env=list(env or []),
            skip_probe=skip_probe, dry_run=dry_run, print_env=print_env,
            tunnel_host=tunnel_host, ssh_user=ssh_user, ssh_port=ssh_port,
            remote_port=remote_port, local_port=local_port, identity=identity,
            config_dir=config_dir))

    # -- lifecycle --------------------------------------------------------
    def _lifecycle(cmd_name: str, yes: bool = False,
                   config_dir: str = None):
        _run(_cli.cmd_lifecycle, SimpleNamespace(
            lifecycle_cmd=cmd_name, yes=yes, config_dir=config_dir))

    @app.command()
    def start(config_dir: str = typer.Option(None, "--config-dir")):
        """Start the recorded instance."""
        _lifecycle("start", config_dir=config_dir)

    @app.command()
    def stop(config_dir: str = typer.Option(None, "--config-dir")):
        """Stop the recorded instance."""
        _lifecycle("stop", config_dir=config_dir)

    @app.command()
    def delete(
        yes: bool = typer.Option(False, "--yes"),
        config_dir: str = typer.Option(None, "--config-dir"),
    ):
        """Delete the recorded instance (requires --yes)."""
        _lifecycle("delete", yes=yes, config_dir=config_dir)

    # -- models sub-app ---------------------------------------------------
    models_app = typer.Typer(help="Model catalog, search, fit checks.")

    def _models_ns(**kw):
        base = dict(models_cmd=None, tag=None, query=None, model_id=None,
                    gpu="custom", vram=24.0, ram=32.0, disk=100.0,
                    quant=None, context=None, arch="")
        base.update(kw)
        return SimpleNamespace(**base)

    @models_app.command("list")
    def models_list(tag: str = typer.Option(None)):
        """List catalog models (optionally filtered by tag)."""
        _run(_cli.cmd_models, _models_ns(models_cmd="list", tag=tag))

    @models_app.command("search")
    def models_search(query: str):
        """Search the catalog."""
        _run(_cli.cmd_models, _models_ns(models_cmd="search", query=query))

    @models_app.command("check")
    def models_check(
        model_id: str,
        gpu: str = typer.Option("custom"),
        vram: float = typer.Option(24.0),
        ram: float = typer.Option(32.0),
        disk: float = typer.Option(100.0),
        quant: str = typer.Option(None),
        context: int = typer.Option(None),
    ):
        """Will this model fit this machine?"""
        _run(_cli.cmd_models, _models_ns(
            models_cmd="check", model_id=model_id, gpu=gpu, vram=vram,
            ram=ram, disk=disk, quant=quant, context=context))

    @models_app.command("inspect")
    def models_inspect(model_id: str):
        """Sourced metadata for a catalog or custom HF model."""
        _run(_cli.cmd_models, _models_ns(models_cmd="inspect", model_id=model_id))

    @models_app.command("recommend")
    def models_recommend(
        gpu: str = typer.Option("custom"),
        vram: float = typer.Option(24.0),
        ram: float = typer.Option(32.0),
        disk: float = typer.Option(100.0),
        tag: str = typer.Option("coding"),
        arch: str = typer.Option("", "--arch"),
    ):
        """Recommend models that fit this machine."""
        _run(_cli.cmd_models, _models_ns(
            models_cmd="recommend", gpu=gpu, vram=vram, ram=ram,
            disk=disk, tag=tag, arch=arch))

    app.add_typer(models_app, name="models")

    # -- ssh trust sub-app ------------------------------------------------
    ssh_app = typer.Typer(
        help="SSH host-key fingerprint trust workflow (explicit "
             "verification, not trust-on-first-use).")

    @ssh_app.command()
    def fingerprint(host: str = typer.Option(...),
                    ssh_port: int = typer.Option(22, "--ssh-port"),
                    known_hosts_file: str = typer.Option(None, "--known-hosts-file")):
        """Fetch host key + SHA256 fingerprint (compare out-of-band)."""
        _run(_cli.cmd_ssh, SimpleNamespace(
            ssh_cmd="fingerprint", host=host, ssh_port=ssh_port,
            known_hosts_file=known_hosts_file))

    @ssh_app.command()
    def trust(host: str = typer.Option(...),
              ssh_port: int = typer.Option(22, "--ssh-port"),
              fingerprint: str = typer.Option(None, "--fingerprint"),
              known_hosts_file: str = typer.Option(None, "--known-hosts-file")):
        """Pin a host key AFTER verifying its fingerprint out-of-band."""
        _run(_cli.cmd_ssh, SimpleNamespace(
            ssh_cmd="trust", host=host, ssh_port=ssh_port,
            fingerprint=fingerprint, known_hosts_file=known_hosts_file))

    @ssh_app.command()
    def status(host: str = typer.Option(...),
               ssh_port: int = typer.Option(22, "--ssh-port"),
               known_hosts_file: str = typer.Option(None, "--known-hosts-file")):
        """Trust status: verified / pinned-unverified / unknown."""
        _run(_cli.cmd_ssh, SimpleNamespace(
            ssh_cmd="status", host=host, ssh_port=ssh_port,
            known_hosts_file=known_hosts_file))

    app.add_typer(ssh_app, name="ssh")

    # -- agents sub-app ---------------------------------------------------
    agents_app = typer.Typer(help="Coding-agent adapters.")

    @agents_app.command("list")
    def agents_list():
        """List supported coding agents."""
        _run(_cli.cmd_agents, SimpleNamespace(agents_cmd="list"))

    @agents_app.command("configure")
    def agents_configure(
        agent: list[_AgentName] = typer.Argument(
            ..., help="Agent(s) to configure: " + ",".join(AGENT_NAMES)),
        base_url: str = typer.Option(None, "--base-url"),
        model: str = typer.Option(None),
        context: int = typer.Option(32768),
        force: bool = typer.Option(False, "--force",
                                   help="Also switch the agent's default model/provider."),
        write_secret: bool = typer.Option(
            False, "--write-secret",
            help="Claude Code only: write token into settings.json (discouraged)."),
        config_dir: str = typer.Option(None, "--config-dir"),
    ):
        """Configure agents for the saved/current endpoint."""
        _run(_cli.cmd_agents, SimpleNamespace(
            agents_cmd="configure", agent=[a.value for a in agent],
            base_url=base_url, model=model, context=context, force=force,
            write_secret=write_secret, config_dir=config_dir))

    app.add_typer(agents_app, name="agents")

    # -- instances / storage / connect / costs / config / logs ----------
    instances_app = typer.Typer(help="Recorded instances (current + preserved previous).")

    @instances_app.command("list")
    def instances_list(config_dir: str = typer.Option(None, "--config-dir")):
        """List recorded instances with provider-confirmed status."""
        _run(_cli.cmd_instances,
             SimpleNamespace(instances_cmd="list", config_dir=config_dir))

    @instances_app.command("show")
    def instances_show(instance_id: str,
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Show one recorded instance's provider-confirmed details."""
        _run(_cli.cmd_instances,
             SimpleNamespace(instances_cmd="show", instance_id=instance_id,
                             config_dir=config_dir))

    app.add_typer(instances_app, name="instances")

    storage_app = typer.Typer(help="Persistent volumes (capability-gated per provider).")

    @storage_app.command("list")
    def storage_list(provider: str = typer.Option(None),
                     config_dir: str = typer.Option(None, "--config-dir")):
        """List persistent volumes for a provider."""
        _run(_cli.cmd_storage,
             SimpleNamespace(storage_cmd="list", provider=provider,
                             config_dir=config_dir))

    @storage_app.command("create")
    def storage_create(size_gb: float = typer.Option(..., "--size-gb"),
                       purpose: str = typer.Option("model_weights"),
                       name: str = typer.Option(""),
                       attach_to: str = typer.Option(None, "--attach-to"),
                       provider: str = typer.Option(None),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Create a persistent volume."""
        _run(_cli.cmd_storage,
             SimpleNamespace(storage_cmd="create", provider=provider,
                             size_gb=size_gb, purpose=purpose, name=name,
                             attach_to=attach_to, config_dir=config_dir))

    @storage_app.command("delete")
    def storage_delete(volume_id: str,
                       yes: bool = typer.Option(False, "--yes"),
                       provider: str = typer.Option(None),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Delete a persistent volume (requires --yes; destroys its data)."""
        _run(_cli.cmd_storage,
             SimpleNamespace(storage_cmd="delete", provider=provider,
                             volume_id=volume_id, yes=yes, config_dir=config_dir))

    app.add_typer(storage_app, name="storage")

    connect_app = typer.Typer(help="Saved endpoint status / fresh probe.")

    @connect_app.command("status")
    def connect_status(config_dir: str = typer.Option(None, "--config-dir")):
        """Show saved endpoint + deployment state."""
        _run(_cli.cmd_connect,
             SimpleNamespace(connect_cmd="status", config_dir=config_dir))

    @connect_app.command("test")
    def connect_test(config_dir: str = typer.Option(None, "--config-dir")):
        """Fresh-probe the saved endpoint."""
        _run(_cli.cmd_connect,
             SimpleNamespace(connect_cmd="test", config_dir=config_dir))

    app.add_typer(connect_app, name="connect")

    costs_app = typer.Typer(help="Recorded-cost estimate / provider usage.")

    @costs_app.command("estimate")
    def costs_estimate(config_dir: str = typer.Option(None, "--config-dir")):
        """Estimate from the recorded hourly price (client-side only)."""
        _run(_cli.cmd_costs,
             SimpleNamespace(costs_cmd="estimate", config_dir=config_dir))

    @costs_app.command("usage")
    def costs_usage(config_dir: str = typer.Option(None, "--config-dir")):
        """Provider-reported usage (unsupported unless adapter reports it)."""
        _run(_cli.cmd_costs,
             SimpleNamespace(costs_cmd="usage", config_dir=config_dir))

    app.add_typer(costs_app, name="costs")

    @app.command()
    def config(config_dir: str = typer.Option(None, "--config-dir")):
        """Show saved config with secrets redacted."""
        _run(_cli.cmd_config_show,
             SimpleNamespace(config_cmd="show", config_dir=config_dir))

    @app.command()
    def logs(config_dir: str = typer.Option(None, "--config-dir")):
        """Show saved setup steps (redacted)."""
        _run(_cli.cmd_logs, SimpleNamespace(config_dir=config_dir))

    # -- remote engine / model lifecycle --------------------------------
    def _remote_ns(**kw):
        base = dict(model=None, engine=None, ssh_host=None, ssh_user="ubuntu",
                    ssh_port=22, identity_file=None, simulate=False,
                    state_dir=None, config_dir=None)
        base.update(kw)
        return SimpleNamespace(**base)

    engine_app = typer.Typer(help="Remote engine lifecycle (SSH or --simulate).")

    @engine_app.command("install")
    def engine_install(model: str = typer.Option(None), engine: str = typer.Option(None),
                       ssh_host: str = typer.Option(None, "--ssh-host"),
                       simulate: bool = typer.Option(False),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Install + version-verify an engine on the remote."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="install", model=model,
             engine=engine, ssh_host=ssh_host, simulate=simulate,
             config_dir=config_dir))

    @engine_app.command("start")
    def engine_start(model: str = typer.Option(None), engine: str = typer.Option(None),
                     ssh_host: str = typer.Option(None, "--ssh-host"),
                     simulate: bool = typer.Option(False),
                     config_dir: str = typer.Option(None, "--config-dir")):
        """Start (load + serve) an engine on the remote."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="start", model=model,
             engine=engine, ssh_host=ssh_host, simulate=simulate,
             config_dir=config_dir))

    @engine_app.command("stop")
    def engine_stop(engine: str = typer.Option(None),
                    ssh_host: str = typer.Option(None, "--ssh-host"),
                    simulate: bool = typer.Option(False),
                    config_dir: str = typer.Option(None, "--config-dir")):
        """Stop a remote engine."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="stop", engine=engine,
             ssh_host=ssh_host, simulate=simulate, config_dir=config_dir))

    @engine_app.command("restart")
    def engine_restart(model: str = typer.Option(None), engine: str = typer.Option(None),
                       ssh_host: str = typer.Option(None, "--ssh-host"),
                       simulate: bool = typer.Option(False),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Restart a remote engine."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="restart", model=model,
             engine=engine, ssh_host=ssh_host, simulate=simulate,
             config_dir=config_dir))

    @engine_app.command("health")
    def engine_health(engine: str = typer.Option(None),
                      ssh_host: str = typer.Option(None, "--ssh-host"),
                      simulate: bool = typer.Option(False),
                      config_dir: str = typer.Option(None, "--config-dir")):
        """Remote-side health check of an engine."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="health", engine=engine,
             ssh_host=ssh_host, simulate=simulate, config_dir=config_dir))

    @engine_app.command("version")
    def engine_version(engine: str = typer.Option(None),
                       ssh_host: str = typer.Option(None, "--ssh-host"),
                       simulate: bool = typer.Option(False),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Verified remote engine version probe."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="version", engine=engine,
             ssh_host=ssh_host, simulate=simulate, config_dir=config_dir))

    @engine_app.command("models")
    def engine_models(engine: str = typer.Option(None),
                      ssh_host: str = typer.Option(None, "--ssh-host"),
                      simulate: bool = typer.Option(False),
                      config_dir: str = typer.Option(None, "--config-dir")):
        """List models installed on the remote for an engine."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="models", engine=engine,
             ssh_host=ssh_host, simulate=simulate, config_dir=config_dir))

    @engine_app.command("logs")
    def engine_logs(lines: int = typer.Option(100), engine: str = typer.Option(None),
                    ssh_host: str = typer.Option(None, "--ssh-host"),
                    simulate: bool = typer.Option(False),
                    config_dir: str = typer.Option(None, "--config-dir")):
        """Tail remote engine logs."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="logs", engine=engine,
             lines=lines, ssh_host=ssh_host, simulate=simulate,
             config_dir=config_dir))

    @engine_app.command("diagnose")
    def engine_diagnose(engine: str = typer.Option(None),
                        ssh_host: str = typer.Option(None, "--ssh-host"),
                        simulate: bool = typer.Option(False),
                        config_dir: str = typer.Option(None, "--config-dir")):
        """Version + models + health + log tail in one verified bundle."""
        _run(_cli.cmd_engine, _remote_ns(engine_cmd="diagnose", engine=engine,
             ssh_host=ssh_host, simulate=simulate, config_dir=config_dir))

    app.add_typer(engine_app, name="engine")

    remote_model_app = typer.Typer(help="Remote model lifecycle on the target machine.")

    @remote_model_app.command("list")
    def remote_model_list(engine: str = typer.Option(None),
                          model: str = typer.Option(None),
                          dest: str = typer.Option(None),
                          ssh_host: str = typer.Option(None, "--ssh-host"),
                          simulate: bool = typer.Option(False),
                          config_dir: str = typer.Option(None, "--config-dir")):
        """List models installed on the remote."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="list", engine=engine, model=model,
                        dest=dest, ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    @remote_model_app.command("download")
    def remote_model_download(model: str = typer.Option(None),
                              engine: str = typer.Option(None),
                              dest: str = typer.Option(None),
                              ssh_host: str = typer.Option(None, "--ssh-host"),
                              simulate: bool = typer.Option(False),
                              config_dir: str = typer.Option(None, "--config-dir")):
        """Download weights ON the remote (disk-gated)."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="download", engine=engine, model=model,
                        dest=dest, ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    @remote_model_app.command("verify")
    def remote_model_verify(model: str = typer.Option(None),
                            engine: str = typer.Option(None),
                            dest: str = typer.Option(None),
                            expected_sha: str = typer.Option(None, "--expected-sha"),
                            ssh_host: str = typer.Option(None, "--ssh-host"),
                            simulate: bool = typer.Option(False),
                            config_dir: str = typer.Option(None, "--config-dir")):
        """Verify a remote artifact (presence + checksum evidence)."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="verify", engine=engine, model=model,
                        dest=dest, expected_sha=expected_sha,
                        ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    @remote_model_app.command("inspect")
    def remote_model_inspect(model: str = typer.Option(None),
                             engine: str = typer.Option(None),
                             dest: str = typer.Option(None),
                             expected_sha: str = typer.Option(None, "--expected-sha"),
                             ssh_host: str = typer.Option(None, "--ssh-host"),
                             simulate: bool = typer.Option(False),
                             config_dir: str = typer.Option(None, "--config-dir")):
        """Inspect an installed remote model."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="inspect", engine=engine, model=model,
                        dest=dest, expected_sha=expected_sha,
                        ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    @remote_model_app.command("remove")
    def remote_model_remove(model: str = typer.Option(None),
                            engine: str = typer.Option(None),
                            dest: str = typer.Option(None),
                            ssh_host: str = typer.Option(None, "--ssh-host"),
                            simulate: bool = typer.Option(False),
                            config_dir: str = typer.Option(None, "--config-dir")):
        """Remove a model from the remote machine."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="remove", engine=engine, model=model,
                        dest=dest, ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    @remote_model_app.command("reload")
    def remote_model_reload(model: str = typer.Option(None),
                            engine: str = typer.Option(None),
                            ssh_host: str = typer.Option(None, "--ssh-host"),
                            simulate: bool = typer.Option(False),
                            config_dir: str = typer.Option(None, "--config-dir")):
        """Reload a remote model (engine restart)."""
        _run(_cli.cmd_remote_model,
             _remote_ns(remote_model_cmd="reload", engine=engine, model=model,
                        ssh_host=ssh_host, simulate=simulate,
                        config_dir=config_dir))

    app.add_typer(remote_model_app, name="remote-model")

    @app.command("mock-lifecycle")
    def mock_lifecycle(model: str = typer.Option(None),
                       engine: str = typer.Option(None),
                       agent: str = typer.Option("opencode"),
                       fail_at: str = typer.Option(None, "--fail-at"),
                       json_out: bool = typer.Option(False, "--json"),
                       config_dir: str = typer.Option(None, "--config-dir")):
        """Full 13-stage MOCK lifecycle E2E (no real cloud)."""
        _run(_cli.cmd_mock_lifecycle,
             SimpleNamespace(model=model, engine=engine, agent=agent,
                             fail_at=fail_at, json=json_out,
                             config_dir=config_dir))

    return app


def _is_interactive() -> bool:
    """True only on a real terminal (never in pipes/CI/agent harnesses)."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False


def _home() -> None:
    """Bare `cloudforge` on a TTY: welcome + system checks, then wizard.

    Non-TTY invocations print help instead (scripts/CI must never block on
    interactive prompts). Both paths reuse the same handlers as
    `cloudforge doctor` / `cloudforge wizard`.
    """
    from . import cli as _cli

    app = build_app()
    if not _is_interactive():
        # Help via the command object's public API only. Never import
        # `click` directly: recent typer vendors click internally and no
        # standalone `click` module is installed, which crashed bare
        # non-TTY `cloudforge` (audit P1-1). `--help` + resilient_parsing
        # satisfy the group's no-args check without exiting.
        from typer.main import get_command

        cmd = get_command(app)
        ctx = cmd.make_context(info_name="cloudforge", args=["--help"],
                               resilient_parsing=True)
        typer.echo(cmd.get_help(ctx))
        return
    typer.echo("CloudForge — cloud inference control plane")
    typer.echo("Running system checks (doctor), then the setup wizard...\n")
    _run(_cli.cmd_doctor, SimpleNamespace(config_dir=None))
    typer.echo("")
    _run(_cli.cmd_wizard,
         SimpleNamespace(config_dir=None, output_dir=None, plain=False))


def main() -> None:
    """Console entry point for `cloudforge`."""
    _require_typer()
    if len(sys.argv) <= 1:
        _home()
        return
    build_app()()


if __name__ == "__main__":
    main()
