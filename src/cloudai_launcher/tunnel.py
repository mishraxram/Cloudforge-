"""SSH tunnel management.

Preferred transport for a single-user setup: inference binds 127.0.0.1 on
the remote, and `ssh -L` forwards a local port to it. No public port, no
TLS certificate to manage, key-based SSH auth reuses the provider's keys.
For multi-agent / always-on use, prefer `cloudai proxy` in front of the
tunnel (adds token auth + request logging controls).
"""
from __future__ import annotations

import re
import subprocess

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")


_STRICT_MODES = ("ask", "yes", "accept-new")


def build_tunnel_command(host: str, ssh_user: str = "ubuntu", ssh_port: int = 22,
                         remote_port: int = 11434, local_port: int = 11434,
                         identity_file: str | None = None,
                         known_hosts_file: str | None = None,
                         strict_host_key_checking: str = "ask") -> list[str]:
    """Argv list (never a shell string) for `ssh -N -L ...`.

    `strict_host_key_checking` accepts only ask/yes/accept-new -- `no` is
    rejected outright (host-key verification can never be disabled).
    `known_hosts_file` pins an explicit known_hosts path (used by the
    hermetic SSH transport tests; also handy for managed deployments).
    """
    if strict_host_key_checking not in _STRICT_MODES:
        raise ValueError(
            f"Refusing StrictHostKeyChecking={strict_host_key_checking!r}: "
            "host-key verification must stay enabled (ask/yes/accept-new)")
    if not _HOST_RE.match(host or ""):
        raise ValueError(f"Unsafe SSH host value: {host!r}")
    if not _HOST_RE.match(ssh_user or ""):
        raise ValueError(f"Unsafe SSH user value: {ssh_user!r}")
    for label, port in (("ssh_port", ssh_port), ("remote_port", remote_port),
                        ("local_port", local_port)):
        if not (1 <= int(port) <= 65535):
            raise ValueError(f"{label} out of range: {port}")
    argv = ["ssh", "-N", "-L", f"{local_port}:127.0.0.1:{remote_port}",
            "-o", "ExitOnForwardFailure=yes",
            # Host-key verification is NEVER disabled: `ask` (openssh
            # default) prompts on first connect and verifies thereafter;
            # `yes` requires the key to already be in known_hosts. There
            # is deliberately no `no` option in this codebase.
            "-o", f"StrictHostKeyChecking={strict_host_key_checking}",
            "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3"]
    if known_hosts_file:
        argv += ["-o", f"UserKnownHostsFile={known_hosts_file}"]
    if ssh_port != 22:
        argv += ["-p", str(ssh_port)]
    if identity_file:
        argv += ["-i", identity_file]
    argv.append(f"{ssh_user}@{host}")
    return argv


def start_tunnel(host: str, **kwargs) -> subprocess.Popen:
    argv = build_tunnel_command(host, **kwargs)
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                            stderr=subprocess.STDOUT)
