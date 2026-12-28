"""Launch an EXISTING coding agent against a ready CloudForge deployment.

CloudForge is a control plane, not an agent: this module never interprets
agent arguments and never runs its own agent loop. It verifies the saved
deployment is `ready` (state recorded by a passed probe) AND currently
reachable (fresh probe), optionally opens an SSH tunnel for the session,
then execs the user's agent binary with the user's argv forwarded
unchanged (platform-aware argv list, never a shell string), propagates
its exit code and signals, and always cleans the tunnel up.

Guards (deliberate):
- Refuses unless config.deployment_state == "ready".
- Refuses unless a fresh endpoint probe passes (unless --skip-probe).
- Refuses when the agent binary is not on PATH (with install guidance).
- Never injects secrets: environment passed to the agent is the user's
  own environment plus explicitly requested KEY=VALUE overrides.
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from .agents import get_agent
from .config import load_config
from .errors import CloudAILaunchError
from .health import test_endpoint as _health_probe
from .tunnel import start_tunnel as _start_tunnel


def _normalize_rc(rc: int) -> int:
    """Shell convention: death by signal N -> 128 + N."""
    return rc if rc >= 0 else 128 + (-rc)


def _wait_for_probe(probe_fn, url: str, model: str, timeout: float,
                    deadline_seconds: float, interval: float = 0.5) -> bool:
    deadline = time.monotonic() + deadline_seconds
    while True:
        try:
            if probe_fn(url, model, timeout=timeout).get("ok"):
                return True
        except Exception:
            pass  # probe_fn implementations return dicts; belt & braces
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def _preflight(agent_name: str, config_dir):
    """Shared launch guards: ready state + endpoint/model + binary present."""
    cfg = load_config(config_dir)
    if cfg.deployment_state != "ready":
        raise CloudAILaunchError(
            f"Saved deployment state is {cfg.deployment_state!r}, not 'ready'. "
            "Run `cloudforge wizard`/`cloudforge init` and start the engine "
            "or tunnel first; agents are launched only against a probed, "
            "ready endpoint."
        )
    if not cfg.endpoint or not cfg.model_id:
        raise CloudAILaunchError(
            "Saved config has no endpoint/model. Re-run setup first."
        )
    try:
        agent = get_agent(agent_name)
    except ValueError as exc:
        raise CloudAILaunchError(str(exc)) from exc
    binary = agent.detect()
    if not binary:
        raise CloudAILaunchError(
            f"{agent.display_name} binary {agent.binary!r} not found on PATH. "
            "Install it first (see its official docs), then re-run."
        )
    return cfg, agent, binary


def plan_launch(agent_name: str, agent_args: list[str] | None = None, *,
                config_dir=None, env_overrides: dict | None = None,
                skip_probe: bool = False, probe_timeout: float = 10.0,
                probe_fn=None) -> dict:
    """Dry-run/print-env planning: same guards as launch, executes nothing.

    Returns the exact argv that WOULD run plus a REDACTED env summary
    (override values are never shown; the child inherits the user's shell
    environment unchanged apart from explicit KEY=VALUE overrides).
    """
    probe_fn = probe_fn or _health_probe
    cfg, agent, binary = _preflight(agent_name, config_dir)
    if not skip_probe and not _wait_for_probe(
            probe_fn, cfg.endpoint, cfg.model_id, probe_timeout, probe_timeout):
        raise CloudAILaunchError(
            f"Endpoint {cfg.endpoint} is not reachable (model "
            f"{cfg.model_id!r}). Start the engine/tunnel, verify with "
            "`cloudforge test-endpoint`, then re-run."
        )
    overrides = dict(env_overrides or {})
    return {
        "agent": agent_name,
        "display_name": agent.display_name,
        "binary": binary,
        "argv": [binary, *list(agent_args or [])],
        "endpoint": cfg.endpoint,
        "model": cfg.model_id,
        "deployment_state": cfg.deployment_state,
        "env_overrides_redacted": {k: "***" for k in sorted(overrides)},
        "note": ("dry-run: nothing was executed; a real launch inherits "
                 "your shell environment unchanged plus the overrides above"),
    }


def launch_agent(
    agent_name: str,
    agent_args: list[str] | None = None,
    *,
    config_dir: Path | None = None,
    env_overrides: dict[str, str] | None = None,
    tunnel: dict | None = None,
    skip_probe: bool = False,
    probe_timeout: float = 10.0,
    tunnel_timeout: float = 20.0,
    probe_fn=None,
    popen_factory=None,
    start_tunnel_fn=None,
) -> int:
    """Run `agent_name` against the saved ready deployment. Returns its exit code.

    Raises CloudAILaunchError (user-actionable) for every refusal; never
    falls back, never guesses a binary, never leaves a tunnel behind.
    """
    agent_args = list(agent_args or [])
    probe_fn = probe_fn or _health_probe
    popen_factory = popen_factory or subprocess.Popen
    start_tunnel_fn = start_tunnel_fn or _start_tunnel

    cfg, agent, binary = _preflight(agent_name, config_dir)

    env = dict(os.environ)
    env.update(env_overrides or {})

    tunnel_proc = None
    child = None
    previous_handlers: dict = {}
    try:
        if tunnel:
            tunnel_proc = start_tunnel_fn(**tunnel)
        if not skip_probe:
            wait_seconds = tunnel_timeout if tunnel else probe_timeout
            if not _wait_for_probe(probe_fn, cfg.endpoint, cfg.model_id,
                                   probe_timeout, wait_seconds):
                raise CloudAILaunchError(
                    f"Endpoint {cfg.endpoint} is not reachable (model "
                    f"{cfg.model_id!r}). Start the engine/tunnel, verify "
                    "with `cloudforge test-endpoint`, then re-run. "
                    "(Use --skip-probe only if you know it is up.)"
                )

        argv = [binary, *agent_args]  # forwarded unchanged; never a shell string
        child = popen_factory(argv, env=env)

        # Forward termination signals to the agent (Ctrl-C in the terminal
        # already reaches the foreground process group; this covers the
        # case where the user signals only cloudforge).
        if threading.current_thread() is threading.main_thread():
            def _forward(signum, frame):  # noqa: ANN001 - signal signature
                if child.poll() is None:
                    try:
                        child.send_signal(signum)
                    except Exception:
                        pass

            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    previous_handlers[sig] = signal.signal(sig, _forward)
                except (ValueError, OSError):
                    pass
        try:
            rc = child.wait()
        except KeyboardInterrupt:
            try:
                child.send_signal(signal.SIGINT)
            except Exception:
                pass
            rc = child.wait()
        return _normalize_rc(rc)
    finally:
        for sig, handler in previous_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass
        if tunnel_proc is not None:
            try:
                tunnel_proc.terminate()
                tunnel_proc.wait(timeout=5)
            except Exception:
                try:
                    tunnel_proc.kill()
                except Exception:
                    pass
