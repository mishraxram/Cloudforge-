"""SSH tunnel management.

Preferred transport for a single-user setup: inference binds 127.0.0.1 on
the remote, and `ssh -L` forwards a local port to it. No public port, no
TLS certificate to manage, key-based SSH auth reuses the provider's keys.
For multi-agent / always-on use, prefer `cloudai proxy` in front of the
tunnel (adds token auth + request logging controls).
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")


_STRICT_MODES = ("ask", "yes", "accept-new")

#: CloudForge host-key modes -> OpenSSH StrictHostKeyChecking values.
#: "verified" is the recommended mode after the fingerprint trust
#: workflow (`cloudforge ssh trust`): OpenSSH then enforces the pinned
#: key ("yes"). "accept-new" is trust-on-first-use ONLY -- OpenSSH
#: records whatever key is presented with no independent check -- and
#: must never be reported as verification. "no" is deliberately absent.
STRICT_HOST_KEY_MODES = {"verified": "yes", "yes": "yes", "ask": "ask",
                         "accept-new": "accept-new"}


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
    _mode = STRICT_HOST_KEY_MODES.get(strict_host_key_checking or "")
    if _mode is None:
        raise ValueError(
            f"Refusing StrictHostKeyChecking={strict_host_key_checking!r}: "
            "host-key verification must stay enabled (verified/yes/ask/"
            "accept-new); 'no' is forbidden and accept-new is TOFU, "
            "not verification")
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
            # `verified`/`yes` require the key to already be pinned.
            # `accept-new` is trust-on-first-use only (see ssh trust).
            # There is deliberately no `no` option in this codebase.
            "-o", f"StrictHostKeyChecking={_mode}",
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


# ============================================================ trust workflow
#
# SECURITY (free-only milestone review): `StrictHostKeyChecking=accept-new`
# is trust-on-first-use -- OpenSSH records whatever key is presented with
# NO independent verification. CloudForge must never call such a host
# "verified". The verified path is the fingerprint workflow below: scan
# the host key, compare its SHA256 fingerprint with an out-of-band copy
# (provider console / VM details page), then pin it. Only hosts pinned
# that way are recorded in the verified registry, and only they may use
# StrictHostKeyChecking=yes ("verified" mode) enforced against the pin.


class TunnelsError(RuntimeError):
    """SSH trust/tunnel helper failure (scan, pin, fingerprint mismatch)."""


def default_pin_path() -> Path:
    """CloudForge's own known_hosts pin file (separate from ~/.ssh)."""
    from .credentials import default_config_dir
    return default_config_dir() / "known_hosts.cloudforge"


def _verified_registry_path(pin_path: Path) -> Path:
    return pin_path.parent / (pin_path.name + ".verified.json")


def _host_field(host: str, port: int) -> str:
    return host if int(port) == 22 else f"[{host}]:{int(port)}"


def _pin_lines(pin_path: Path) -> list[str]:
    if not pin_path.exists():
        return []
    out = []
    for line in pin_path.read_text(errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def _pinned_key_line(host: str, port: int, pin_path: Path) -> str | None:
    # Note: hashed known_hosts entries (|1|...) cannot be matched by
    # name here; CloudForge pins plain entries so status stays honest.
    field = _host_field(host, port)
    for line in _pin_lines(pin_path):
        parts = line.split()
        if len(parts) >= 3 and parts[0] == field:
            return line
    return None


def scan_and_fingerprint(host: str, port: int = 22) -> dict:
    """Fetch the host key via ssh-keyscan; return {key_line, fingerprint,
    key_type}. The fingerprint is the SHA256 value the user compares
    with an out-of-band copy before trusting (see trust_host)."""
    if not _HOST_RE.match(host or ""):
        raise TunnelsError(f"invalid host for scan: {host!r}")
    if not (1 <= int(port) <= 65535):
        raise TunnelsError(f"ssh port out of range: {port}")
    try:
        proc = subprocess.run(
            ["ssh-keyscan", "-T", "15", "-p", str(port),
             "-t", "ed25519,rsa,ecdsa", host],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TunnelsError(f"ssh-keyscan failed for {host}:{port}: {exc}") from exc
    candidates = [ln for ln in proc.stdout.splitlines()
                  if ln.strip() and not ln.startswith("#")]
    if not candidates:
        raise TunnelsError(
            f"no host key offered by {host}:{port} "
            f"(ssh-keyscan rc={proc.returncode}); check host/port "
            "reachability and that sshd is running")
    line = candidates[0].strip()
    parts = line.split()
    if len(parts) < 3:
        raise TunnelsError(f"malformed ssh-keyscan output: {line!r}")
    try:
        blob = base64.b64decode(parts[2])
    except ValueError as exc:
        raise TunnelsError(f"host key blob is not valid base64: {exc}") from exc
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    return {"key_line": line, "fingerprint": f"SHA256:{digest}",
            "key_type": parts[1]}


def _normalize_fingerprint(fp: str) -> str:
    fp = (fp or "").strip()
    if fp and not fp.upper().startswith("SHA256:"):
        fp = "SHA256:" + fp
    return fp


def trust_host(host: str, port: int = 22, pin_path: Path | None = None,
               expected_fingerprint: str | None = None,
               scanned: dict | None = None) -> dict:
    """Pin a host key AFTER out-of-band fingerprint verification.

    `expected_fingerprint` is the value the user confirmed against the
    provider console; on mismatch nothing is pinned. Refuses to
    overwrite an existing different pin (possible MITM or host rekey).
    On success the host is recorded in the verified registry -- the
    ONLY path that marks a host verified (accept-new/TOFU never does).
    """
    pin = Path(pin_path) if pin_path else default_pin_path()
    info = scanned or scan_and_fingerprint(host, port)
    if expected_fingerprint is not None:
        if _normalize_fingerprint(expected_fingerprint) != info["fingerprint"]:
            raise TunnelsError(
                f"fingerprint mismatch for {host}:{port}: scanned "
                f"{info['fingerprint']} != confirmed "
                f"{_normalize_fingerprint(expected_fingerprint)}. "
                "Refusing to pin -- do NOT trust this host until the "
                "out-of-band copy matches.")
    field = _host_field(host, port)
    key_line = info["key_line"]
    parts = key_line.split()
    if len(parts) >= 3 and parts[0] != field:
        key_line = " ".join([field] + parts[1:])
    existing = _pinned_key_line(host, port, pin)
    if existing is not None and existing != key_line:
        raise TunnelsError(
            f"{host}:{port} is already pinned with a different key. "
            "This can mean a MITM attempt or a host rekey. Investigate "
            "out-of-band; refusing to overwrite the pin.")
    if existing is None:
        pin.parent.mkdir(parents=True, exist_ok=True)
        with pin.open("a", encoding="utf-8") as fh:
            fh.write(key_line + "\n")
        try:
            pin.chmod(0o600)
        except OSError:
            pass
    registry = _verified_registry_path(pin)
    data: dict = {}
    if registry.exists():
        try:
            data = json.loads(registry.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    data[field] = info["fingerprint"]
    registry.write_text(json.dumps(data, indent=2, sort_keys=True),
                        encoding="utf-8")
    try:
        registry.chmod(0o600)
    except OSError:
        pass
    return {"host": host, "port": int(port),
            "fingerprint": info["fingerprint"],
            "key_type": info["key_type"], "pin_path": str(pin)}


def is_host_verified(host: str, pin_path: Path | None = None,
                     port: int = 22) -> bool:
    """True only if pinned via trust_host (explicit fingerprint proof)."""
    pin = Path(pin_path) if pin_path else default_pin_path()
    registry = _verified_registry_path(pin)
    if not registry.exists():
        return False
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return _host_field(host, port) in data


def is_host_pinned(host: str, pin_path: Path | None = None,
                   port: int = 22) -> bool:
    pin = Path(pin_path) if pin_path else default_pin_path()
    return _pinned_key_line(host, port, pin) is not None


def host_trust_status(host: str, pin_path: Path | None = None,
                      port: int = 22) -> str:
    """Honest trust status. A bare pin-file entry may be mere
    trust-on-first-use (accept-new) and is reported as such, never as
    'verified'."""
    if is_host_verified(host, pin_path, port):
        return "verified (fingerprint confirmed out-of-band and pinned)"
    if is_host_pinned(host, pin_path, port):
        return ("pinned but NOT independently verified (entry may come "
                "from trust-on-first-use; verify with `ssh trust`)")
    pin = Path(pin_path) if pin_path else default_pin_path()
    if any(line.startswith("|1|") for line in _pin_lines(pin)):
        # OpenSSH hashes auto-recorded (accept-new/TOFU) entries on many
        # distros; they cannot be attributed to a hostname by inspection.
        # Honest status: present-but-unverifiable, NEVER "verified".
        return ("not verified (pin file contains hashed entries, e.g. "
                "from trust-on-first-use, which cannot be attributed by "
                "hostname; verify explicitly with `ssh trust`)")
    return "unknown (not pinned; run `ssh fingerprint` then `ssh trust`)"
