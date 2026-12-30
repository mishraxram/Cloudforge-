"""Interactive setup wizard (spec section 3, steps 1-9).

Every step renders as its own themed screen through the UI layer in
``ui.py``: Rich panels/tables/spinners on a real terminal, plain numbered
prompts when piped or Rich is absent (see ADR-004). The flow itself —
defaults, `b` goes back, explicit paid confirmation, config backups — is
identical in both presentations. Ctrl-C exits safely; nothing is
provisioned mid-prompt.
"""
from __future__ import annotations

from pathlib import Path

from .compatibility import MachineSpec
from .compatibility import check as compat_check
from .cost import estimate as cost_estimate
from .doctor import run_doctor
from .models_registry import get_model, list_models, resolve_custom
from .providers import all_providers, get_provider
from .setup_flow import SetupRequest, run_setup
from .ui import BACK, TerminalUI, create_ui

ENGINE_CHOICES = [
    ("ollama", "Recommended — simplest headless install, auto GPU placement"),
    ("vllm", "Maximum throughput / concurrent serving (PagedAttention)"),
    ("llama.cpp", "Lightweight llama-server; also runs CPU-only"),
    ("sglang", "Prefix caching shines for agentic loops"),
    ("lmstudio", "Experimental headless mode (llmster daemon)"),
]


def run_wizard(config_dir: Path | None = None, output_dir: Path | None = None,
               ui: TerminalUI | None = None, plain: bool = False) -> dict:
    ui = ui or create_ui(plain=plain)
    ui.banner()
    state: dict = {"step": 1, "provider_name": "mock", "engine_name": "",
                   "model_id": "qwen2.5-coder-7b-q4_k_m", "agents": [],
                   "budget_cap_usd": 50.0, "hours_per_day": 8.0,
                   "confirm_paid": False, "ssh_host": "", "gpu_pick": "",
                   "gpu_vram_gb": 24.0, "persistent_storage_gb": 0.0,
                   "storage_purpose": "model_weights"}
    try:
        while state["step"] <= 9:
            step = state["step"]

            if step == 1:
                ui.step_header(1, "Welcome + compatibility check",
                               "We check this machine first — nothing is installed or downloaded yet.")
                with ui.spinner("Running local readiness checks…"):
                    report = run_doctor(config_dir)
                rows = [[c["name"], "✓ ok" if c["ok"] else "⚠ !!", c["detail"]]
                        for c in report["checks"]]
                ui.kv("System check", [(r[0], f"{r[1]} — {r[2]}") for r in rows])
                ui.code_block("Prefer non-interactive?",
                              "cloudai init --provider runpod --model <id> --agent opencode --yes-paid\n"
                              "cloudai init --provider mock ...   # offline demo, no cloud")
                state["step"] = 2

            elif step == 2:
                ui.step_header(2, "Choose a cloud provider",
                               "Pick where your GPU machine will live. Prices are fetched live — never guessed.")
                providers = all_providers(config_dir)
                rows = [[str(i), p.info.display_name, p.info.free_summary,
                         p.info.gpu_summary, p.info.automation]
                        for i, p in enumerate(providers, 1)]
                idx = ui.choose_table("Cloud providers",
                                      ["#", "Provider", "Free tier", "GPU", "Automation"],
                                      rows, "Provider number (b = back)", default_index=1)
                if idx == BACK:
                    state["step"] = 1
                    continue
                state["provider_name"] = providers[idx].name
                state["step"] = 3

            elif step == 3:
                ui.step_header(3, "Authentication (official method only)",
                               "We never ask for passwords — keys stay in your environment.")
                provider = get_provider(state["provider_name"], config_dir)
                with ui.spinner(f"Checking {provider.info.display_name} authentication…"):
                    ok, detail = provider.is_authenticated()
                ui.kv("Authentication", [(provider.info.display_name, detail),
                                         ("status", "✓ authenticated" if ok else "⚠ action needed")])
                if not ok:
                    ui.code_block("How to authenticate", provider.auth_instructions())
                    if ui.ask("Press Enter after authenticating (or type 'skip')", "") == "skip":
                        ui.info("Continuing in guided/dry-run mode; provisioning stays gated.")
                state["step"] = 4

            elif step == 4:
                ui.step_header(4, "Cloud machine + cost",
                               "Nothing is created yet — you'll see the price before any confirmation.")
                provider = get_provider(state["provider_name"], config_dir)
                offers, chosen = [], None
                try:
                    with ui.spinner("Fetching live offers and prices…"):
                        offers = provider.list_offers()
                except Exception as exc:
                    ui.warn(f"offers unavailable: {exc}")
                if offers:
                    rows = [[str(i), o.spec.gpu_name, f"{o.spec.gpu_vram_gb:.0f} GB",
                             f"{o.spec.ram_gb:.0f} GB", f"${o.spec.hourly_usd:.2f}/hr"]
                            for i, o in enumerate(offers, 1)]
                    idx = ui.choose_table("Available machines",
                                          ["#", "Machine", "VRAM", "RAM", "Price"],
                                          rows, "Machine number (b = back)", default_index=0)
                    if idx == BACK:
                        state["step"] = 3
                        continue
                    chosen = offers[idx]
                    state["gpu_pick"] = chosen.spec.gpu_name
                    state["gpu_vram_gb"] = chosen.spec.gpu_vram_gb
                    est = cost_estimate(chosen.spec.hourly_usd,
                                        hours_per_day=float(state["hours_per_day"]))
                    ui.kv("Cost estimate", [
                        ("machine", chosen.spec.gpu_name),
                        ("running", f"${chosen.spec.hourly_usd:.2f}/hour"),
                        ("per day", f"${est['per_day_usd']:.2f} ({state['hours_per_day']:g} h/day)"),
                        ("per 30 days", f"${est['per_30_days_usd']:.2f}"),
                        ("basis", est["assumptions"]),
                        ("note", est["disclaimer"]),
                    ])
                # A finite budget cap is REQUIRED (client-side estimate
                # ceiling, not a provider invoice limit). Zero/negative
                # re-prompts instead of silently meaning "no cap".
                while True:
                    state["budget_cap_usd"] = ui.ask_float(
                        "Monthly budget cap USD (finite cap required)",
                        float(state["budget_cap_usd"]))
                    if state["budget_cap_usd"] > 0:
                        break
                    ui.warn("a finite positive budget cap is required before "
                            "any paid provisioning (0 = refused; use the CLI "
                            "--allow-uncapped-budget opt-in only if you fully "
                            "accept unbounded spend).")
                state["hours_per_day"] = ui.ask_float(
                    "Expected hours/day running", float(state["hours_per_day"]))
                if chosen is not None and state["budget_cap_usd"] > 0:
                    est = cost_estimate(chosen.spec.hourly_usd,
                                        hours_per_day=float(state["hours_per_day"]))
                    if est["per_30_days_usd"] > state["budget_cap_usd"]:
                        ui.warn(f"this machine costs ~${est['per_30_days_usd']:.2f}/30 days at "
                                f"{state['hours_per_day']:g} h/day — above your "
                                f"${state['budget_cap_usd']:.0f} cap. Raise the cap, use fewer "
                                f"hours/day, or pick a cheaper machine (b).")
                if state["provider_name"] != "mock" and chosen is not None \
                        and chosen.spec.hourly_usd > 0:
                    state["confirm_paid"] = ui.confirm(
                        f"Allow creating PAID resources at ${chosen.spec.hourly_usd:.2f}/hr?")
                    if not state["confirm_paid"]:
                        ui.info("Paid provisioning stays OFF (dry-run/guided path).")
                state["step"] = 5

            elif step == 5:
                ui.step_header(5, "Remote environment",
                               "Installed on the CLOUD machine — never downloaded to this laptop.")
                ui.kv("Remote setup script", [
                    ("writes", "remote-setup.sh (generated at review time)"),
                    ("does", "installs engine · downloads model THERE · binds localhost · health-checks"),
                    ("runs automatically?", "only if you give an SSH host below + confirm at the end"),
                ])
                rows = [[str(i), name, desc] for i, (name, desc) in enumerate(ENGINE_CHOICES, 1)]
                idx = ui.choose_table("Inference engine",
                                      ["#", "Engine", "Best for"],
                                      rows, "Engine number (b = back)", default_index=0)
                if idx == BACK:
                    state["step"] = 4
                    continue
                state["engine_name"] = ENGINE_CHOICES[idx][0]
                # Persistent storage: models/checkpoints live on a volume
                # that survives compute deletion (where the provider
                # adapter supports it; recorded honestly otherwise).
                from .providers.base import STORAGE_PURPOSES
                state["persistent_storage_gb"] = ui.ask_float(
                    "Persistent storage GB (0 = ephemeral disk only)",
                    float(state.get("persistent_storage_gb") or 0.0))
                if state["persistent_storage_gb"] and state["persistent_storage_gb"] > 0:
                    purpose = ui.ask(
                        "Storage purpose (model_weights|model_cache|workspace|checkpoints|logs)",
                        "model_weights")
                    if purpose in STORAGE_PURPOSES:
                        state["storage_purpose"] = purpose
                    else:
                        ui.warn(f"unknown purpose {purpose!r}; using model_weights")
                        state["storage_purpose"] = "model_weights"
                state["ssh_host"] = ui.ask(
                    "SSH host of an existing VM (blank = skip remote execution)", "")
                state["step"] = 6

            elif step == 6:
                ui.step_header(6, "Model (cloud storage only)",
                               "Sizes include the KV cache at a realistic session length — the card maximum is not free.")
                models = list_models("coding")
                rows = [[str(i), m.name, m.license, f"~{m.weights_gb():.1f} GB",
                         f"{m.context_tokens / 1024:.0f}K"]
                        for i, m in enumerate(models, 1)]
                rows.append([str(len(models) + 1), "Custom Hugging Face model ID…", "", "", ""])
                idx = ui.choose_table("Coding models",
                                      ["#", "Model", "License", "Q4 size", "Context"],
                                      rows, "Model number (b = back)", default_index=0)
                if idx == BACK:
                    state["step"] = 5
                    continue
                if idx == len(models):
                    state["model_id"] = ui.ask("Hugging Face model ID (owner/name)", "")
                else:
                    state["model_id"] = models[idx].model_id
                model = get_model(state["model_id"]) or resolve_custom(state["model_id"])
                vram = ui.ask_float("Selected machine VRAM GB (0 = CPU/RAM)",
                                    float(state.get("gpu_vram_gb") or 24.0))
                machine = MachineSpec(gpu_name=state.get("gpu_pick", ""), gpu_vram_gb=vram,
                                      ram_gb=32.0, disk_gb=100.0)
                result = compat_check(model, machine)
                if result.ok:
                    ui.ok(result.summary().splitlines()[0])
                else:
                    ui.error(result.summary().splitlines()[0])
                ui.code_block("Compatibility detail", result.summary())
                state["step"] = 7

            elif step == 7:
                ui.step_header(7, "Model server",
                               "The engine serves an OpenAI-compatible API on the remote machine's localhost only.")
                ui.code_block("Connect from this laptop",
                              "cloudai tunnel --host <ssh-host>        # SSH tunnel (recommended)\n"
                              "cloudai proxy --upstream http://127.0.0.1:<engine-port>/v1\n"
                              "cloudai test-endpoint --base-url http://127.0.0.1:<port>/v1 --model <id>\n"
                              "cloudai engine health --ssh-host <host>   # remote engine lifecycle\n"
                              "cloudai mock-lifecycle                    # full offline simulation")
                ui.info("Your coding agents talk to the local end of the tunnel — the raw engine port is never exposed to the internet.")
                state["step"] = 8

            elif step == 8:
                ui.step_header(8, "Coding agents",
                               "Existing agent configs are backed up before anything is merged. Secrets stay in env vars.")
                from .agents import AGENT_NAMES, all_agents
                agents = all_agents()
                rows = [[a.name, a.protocol, "✓" if a.detect() else "—", a.display_name]
                        for a in agents]
                ui.kv("Local coding agents",
                      [(f"{r[0]} ({r[1]})", f"installed: {r[2]} · {r[3]}") for r in rows])
                raw = ui.ask("Comma-separated agents to configure (blank = none)", "opencode")
                picked = [x.strip().lower() for x in raw.split(",") if x.strip()] if raw else []
                state["agents"] = []
                for name in picked:
                    if name in AGENT_NAMES:
                        state["agents"].append(name)
                    else:
                        ui.warn(f"unknown agent {name!r} skipped (known: {', '.join(AGENT_NAMES)})")
                state["step"] = 9

            elif step == 9:
                ui.step_header(9, "Review + run", "Last check before anything happens.")
                ui.kv("Your setup", [
                    ("provider", state["provider_name"]),
                    ("engine", state["engine_name"] or "(recommended for model)"),
                    ("model", state["model_id"]),
                    ("machine", state.get("gpu_pick") or "(cheapest fitting)"),
                    ("agents", ", ".join(state["agents"]) or "(none)"),
                    ("budget cap", f"${state['budget_cap_usd']:.0f}" if state["budget_cap_usd"] else "(unset)"),
                    ("paid resources", "confirmed (mock simulation)" if state["provider_name"] == "mock"
                     else "confirmed" if state["confirm_paid"] else "not confirmed (safe)"),
                    ("remote execute", state["ssh_host"] or "no (script generated only)"),
                    ("persistent storage",
                     f"{state['persistent_storage_gb']:g} GB ({state['storage_purpose']})"
                     if state.get("persistent_storage_gb") else "none (ephemeral only)"),
                ])
                if not ui.confirm("Run setup now?", default=True):
                    ui.info("Cancelled before any changes.")
                    return {"cancelled": True}
                req = SetupRequest(
                    provider_name=state["provider_name"], engine_name=state["engine_name"],
                    model_id=state["model_id"], agents=state["agents"],
                    budget_cap_usd=state["budget_cap_usd"],
                    hours_per_day=float(state["hours_per_day"]),
                    # The mock provider only simulates charges (no real money
                    # can move), so the wizard treats it as pre-confirmed;
                    # the CLI `init` path still requires an explicit flag.
                    confirm_paid=bool(state["confirm_paid"]) or state["provider_name"] == "mock",
                    mock=state["provider_name"] == "mock",
                    ssh_host=state["ssh_host"],
                    execute_remote=bool(state["ssh_host"]),
                    persistent_storage_gb=float(state.get("persistent_storage_gb") or 0.0),
                    storage_purpose=state.get("storage_purpose") or "model_weights",
                    gpu_name_contains=state.get("gpu_pick", ""),
                    config_dir=config_dir, output_dir=output_dir,
                )
                try:
                    with ui.spinner("Running setup — provisioning, scripts, agent configs…"):
                        result = run_setup(req)
                except Exception as exc:  # styled error screen, never a traceback
                    ui.error(f"Setup stopped: {exc}")
                    ui.code_block("What to try next",
                                  "cloudai doctor          # check local + provider readiness\n"
                                  "cloudai providers       # compare providers / free tiers\n"
                                  "Fix the issue, then re-run: cloudai wizard")
                    return {"cancelled": True, "error": str(exc)}
                ui.kv("Setup steps", [(f"[{s['status']}] {s['step']}", s["detail"])
                                     for s in result.steps])
                if result.state == "ready":
                    ui.ok(f"Setup complete. Agent endpoint: {result.endpoint}")
                else:
                    # Truthful completion: a constructed URL is not a
                    # deployment. Agents were NOT configured.
                    ui.warn(f"Deployment is '{result.state}', not ready"
                            + (f": {result.state_detail}" if result.state_detail else ""))
                    ui.info("Start the engine/tunnel, verify with "
                            "`cloudai test-endpoint`, then re-run "
                            "`cloudai init` to configure agents.")
                ui.code_block("Next steps",
                              f"cloudai tunnel --host <ssh-host>   # if remote\n"
                              f"cloudai test-endpoint --base-url {result.endpoint} --model {result.config.model_id if result.config else state['model_id']}\n"
                              f"cloudai status")
                ui.info(f"Remote setup script: {result.bootstrap_path}")
                for a in result.agent_results:
                    ui.info(f"--- agent: {a['agent']} ---")
                    for line in a["instructions"]:
                        ui.info(line)
                    if a["env_snippet"]:
                        ui.code_block(f"{a['agent']} env", a["env_snippet"])
                    for w in a["warnings"]:
                        ui.warn(w)
                return {"cancelled": False, "result": result}
    except KeyboardInterrupt:
        ui.warn("Wizard cancelled. No further changes made.")
        return {"cancelled": True}
    return {"cancelled": False}
