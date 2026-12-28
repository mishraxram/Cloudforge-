"""Interactive setup wizard (spec section 3, steps 1-9).

Deliberately dependency-free (stdlib input()) so the one-command bootstrap
works on a bare Windows/macOS/Linux install. Type `b` at any prompt to go
back a step; Ctrl-C exits safely (nothing is provisioned mid-prompt).
"""
from __future__ import annotations

from pathlib import Path

from .compatibility import MachineSpec, check as compat_check
from .cost import estimate as cost_estimate
from .doctor import run_doctor
from .models_registry import get_model, list_models, resolve_custom
from .providers import all_providers, get_provider
from .setup_flow import SetupRequest, run_setup

BANNER = """
██████╗██╗      ██████╗ ██╗   ██╗██████╗     █-center
CloudAI Launcher -- open-weight AI in the cloud, coding agents on your laptop.
Models run on remote cloud machines. Nothing multi-GB downloads to this computer.
"""


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{prompt}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt) as exc:
        raise KeyboardInterrupt("wizard cancelled by user") from exc
    return value or default


def _choose(prompt: str, options: list[str], default_index: int = 0) -> str:
    for i, opt in enumerate(options, 1):
        print(f"  {i}. {opt}")
    raw = _ask(prompt, str(default_index + 1))
    if raw.lower() == "b":
        return "__back__"
    try:
        idx = int(raw) - 1
        if 0 <= idx < len(options):
            return options[idx]
    except ValueError:
        pass
    print("  (using default)")
    return options[default_index]


def run_wizard(config_dir: Path | None = None, output_dir: Path | None = None) -> dict:
    print(BANNER.replace("█-center", ""))
    state: dict = {"step": 1, "provider_name": "mock", "engine_name": "",
                   "model_id": "qwen2.5-coder-7b-q4_k_m", "agents": [],
                   "budget_cap_usd": 50.0, "hours_per_day": 8.0,
                   "confirm_paid": False, "ssh_host": "", "gpu_pick": ""}
    try:
        while state["step"] <= 9:
            step = state["step"]
            if step == 1:
                print("STEP 1/9 -- Welcome + compatibility check")
                report = run_doctor(config_dir)
                for c in report["checks"]:
                    print(f"  [{'ok' if c['ok'] else '!!'}] {c['name']}: {c['detail']}")
                print("\nOptions: full wizard (this), or non-interactive:")
                print("  cloudai init --provider runpod --model <id> --agent opencode --yes-paid")
                print("  cloudai init --provider mock ...   # offline demo, no cloud")
                state["step"] = 2
            elif step == 2:
                print("\nSTEP 2/9 -- Choose a cloud provider")
                providers = all_providers(config_dir)
                options = [
                    f"{p.info.display_name}\n     free: {p.info.free_summary}"
                    f"\n     gpu: {p.info.gpu_summary}\n     automation: {p.info.automation}"
                    for p in providers
                ]
                choice = _choose("Provider number", options, default_index=1)
                if choice == "__back__":
                    state["step"] = 1
                    continue
                state["provider_name"] = providers[options.index(choice)].name
                state["step"] = 3
            elif step == 3:
                print("\nSTEP 3/9 -- Authentication (official method only)")
                provider = get_provider(state["provider_name"], config_dir)
                ok, detail = provider.is_authenticated()
                print(f"  status: {detail}")
                if not ok:
                    print(provider.auth_instructions())
                    if _ask("Press Enter after authenticating (or type 'skip')", "") == "skip":
                        print("  Continuing in guided/dry-run mode; provisioning stays gated.")
                state["step"] = 4
            elif step == 4:
                print("\nSTEP 4/9 -- Cloud machine + cost (nothing created yet)")
                provider = get_provider(state["provider_name"], config_dir)
                try:
                    offers = provider.list_offers()
                except Exception as exc:
                    offers = []
                    print(f"  (offers unavailable: {exc})")
                if offers:
                    labels = [f"{o.spec.gpu_name} - {o.spec.gpu_vram_gb:.0f}GB VRAM, "
                              f"{o.spec.ram_gb:.0f}GB RAM, ${o.spec.hourly_usd:.2f}/hr"
                              for o in offers]
                    choice = _choose("Machine number", labels, default_index=0)
                    if choice == "__back__":
                        state["step"] = 3
                        continue
                    chosen = offers[labels.index(choice)]
                    state["gpu_pick"] = chosen.spec.gpu_name
                    est = cost_estimate(chosen.spec.hourly_usd,
                                        hours_per_day=float(state["hours_per_day"]))
                    print(f"  estimate: ${est['per_day_usd']:.2f}/day, "
                          f"${est['per_30_days_usd']:.2f}/30 days ({est['assumptions']})")
                state["budget_cap_usd"] = float(_ask("Monthly budget cap USD (0 = no cap)", str(state["budget_cap_usd"])))
                state["hours_per_day"] = float(_ask("Expected hours/day running", str(state["hours_per_day"])))
                if state["provider_name"] != "mock" and offers and chosen.spec.hourly_usd > 0:
                    ans = _ask("Allow creating PAID resources at this price? (yes/no)", "no")
                    state["confirm_paid"] = ans.lower() == "yes"
                    if not state["confirm_paid"]:
                        print("  Paid provisioning stays OFF (dry-run/guided path).")
                state["step"] = 5
            elif step == 5:
                print("\nSTEP 5/9 -- Remote environment")
                print("  A setup script will be generated for the REMOTE machine:")
                print("  installs the engine, downloads the model THERE, binds")
                print("  localhost only, and health-checks itself. It is NOT run")
                print("  automatically unless you provide an SSH host + confirm.")
                engines = ["ollama (recommended)", "vllm", "llama.cpp", "sglang", "lmstudio (experimental)"]
                choice = _choose("Engine number (blank = recommended for model)", engines, default_index=0)
                if choice == "__back__":
                    state["step"] = 4
                    continue
                state["engine_name"] = choice.split(" ")[0]
                state["ssh_host"] = _ask("SSH host of an existing VM (blank = skip remote execution)", "")
                state["step"] = 6
            elif step == 6:
                print("\nSTEP 6/9 -- Model (downloads to cloud storage only)")
                models = list_models("coding")
                options = [
                    f"{m.name} [{m.license}] ~{m.weights_gb():.1f}GB {m.default_quant}, "
                    f"ctx {m.context_tokens/1024:.0f}K"
                    for m in models
                ] + ["Custom Hugging Face model ID..."]
                choice = _choose("Model number", options, default_index=0)
                if choice == "__back__":
                    state["step"] = 5
                    continue
                if choice.startswith("Custom"):
                    state["model_id"] = _ask("Hugging Face model ID (owner/name)", "")
                else:
                    state["model_id"] = models[options.index(choice)].model_id
                model = get_model(state["model_id"]) or resolve_custom(state["model_id"])
                vram = float(_ask("Selected machine VRAM GB (0 = CPU/RAM)", "24"))
                machine = MachineSpec(gpu_vram_gb=vram, ram_gb=32.0, disk_gb=100.0)
                print(compat_check(model, machine).summary())
                state["step"] = 7
            elif step == 7:
                print("\nSTEP 7/9 -- Model server")
                print("  The engine will serve an OpenAI-compatible API on the")
                print("  remote machine's localhost. Your laptop reaches it via")
                print("  SSH tunnel and/or the authenticated local proxy:")
                print("    cloudai tunnel --host <ssh-host>")
                print("    cloudai proxy --upstream http://127.0.0.1:<local-port>/v1")
                state["step"] = 8
            elif step == 8:
                print("\nSTEP 8/9 -- Coding agents (existing configs are backed up)")
                from .agents import AGENT_NAMES, all_agents
                agents = all_agents()
                for a in agents:
                    print(f"  {a.name:12s} protocol={a.protocol:10s} binary={a.detect() or 'not found'} - {a.display_name}")
                raw = _ask("Comma-separated agents to configure (blank = none)", "opencode")
                state["agents"] = [x.strip() for x in raw.split(",") if x.strip()] if raw else []
                state["step"] = 9
            elif step == 9:
                print("\nSTEP 9/9 -- Review + run")
                print(f"  provider={state['provider_name']} engine={state['engine_name'] or '(recommended)'}"
                      f" model={state['model_id']} agents={state['agents']}"
                      f" budget=${state['budget_cap_usd']:.0f} paid_confirmed={state['confirm_paid']}")
                if _ask("Run setup now? (yes/no)", "yes").lower() != "yes":
                    print("  Cancelled before any changes.")
                    return {"cancelled": True}
                req = SetupRequest(
                    provider_name=state["provider_name"], engine_name=state["engine_name"],
                    model_id=state["model_id"], agents=state["agents"],
                    budget_cap_usd=state["budget_cap_usd"],
                    hours_per_day=float(state["hours_per_day"]),
                    confirm_paid=bool(state["confirm_paid"]),
                    mock=state["provider_name"] == "mock",
                    ssh_host=state["ssh_host"],
                    execute_remote=bool(state["ssh_host"]),
                    gpu_name_contains=state.get("gpu_pick", ""),
                    config_dir=config_dir, output_dir=output_dir,
                )
                result = run_setup(req)
                for s in result.steps:
                    print(f"  [{s['status']}] {s['step']}: {s['detail']}")
                print(f"\nDashboard endpoint: {result.endpoint}")
                print(f"Remote setup script: {result.bootstrap_path}")
                for a in result.agent_results:
                    print(f"\n--- {a['agent']} ---")
                    for line in a["instructions"]:
                        print(f"  {line}")
                    if a["env_snippet"]:
                        print(a["env_snippet"])
                    for w in a["warnings"]:
                        print(f"  warning: {w}")
                return {"cancelled": False, "result": result}
    except KeyboardInterrupt:
        print("\nWizard cancelled. No further changes made.")
        return {"cancelled": True}
    return {"cancelled": False}
