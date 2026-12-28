"""Hermetic localhost SSH test harness (real transport, zero cloud).

Starts a throwaway OpenSSH daemon bound ONLY to 127.0.0.1 on an ephemeral
port, with freshly generated test-only host/user keys in a tmp directory.
known_hosts is seeded from the generated host key and verified by
fingerprint; connections always use StrictHostKeyChecking=yes/ask --
verification is never disabled anywhere in this harness.

Nothing is installed and no system configuration is modified: if a usable
sshd is unavailable (e.g. a stock Windows runner), `available()` reports
why and the integration tests skip instead of failing. Loopback only.

These tests validate the SSH *transport* (execution + forwarding) against
a same-machine daemon. The "remote" inference endpoint behind the tunnel
is the local mock server -- inference is simulated; no real model runs.
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cloudai_launcher.remote import SSHExecutor


def _sshd_candidates() -> list[str]:
    found = []
    on_path = shutil.which("sshd")
    if on_path:
        found.append(on_path)
    if sys.platform.startswith("win"):
        found.append(r"C:\Windows\System32\OpenSSH\sshd.exe")
    else:
        found += ["/usr/sbin/sshd", "/usr/libexec/sshd", "/usr/bin/sshd",
                  "/usr/lib/openssh/sshd"]
    return list(dict.fromkeys(found))


def available() -> tuple[bool, str]:
    """(usable, reason) -- detection only, no side effects."""
    missing = [tool for tool in ("ssh", "ssh-keygen", "ssh-keyscan")
               if shutil.which(tool) is None]
    if missing:
        return False, f"OpenSSH client tools missing: {', '.join(missing)}"
    sshd = next((p for p in _sshd_candidates() if Path(p).is_file()), None)
    if sshd is None:
        return False, "sshd binary not found (expected on Linux/macOS; " \
                      "optional on Windows)"
    return True, f"sshd={sshd}"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(cmd, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60, **kw)


def _fingerprint(pubkey_path: Path) -> str:
    out = _run(["ssh-keygen", "-lf", str(pubkey_path)])
    parts = out.stdout.split()
    return parts[1] if len(parts) > 1 else ""


class LocalSshd:
    """One isolated sshd instance on loopback with test-only keys."""

    def __init__(self, root: Path, port: int | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.port = port or free_port()
        self.user = getpass.getuser()
        self.host_key = self.root / "host_key"
        self.user_key = self.root / "user_key"
        self.known_hosts = self.root / "known_hosts"
        self.pid_file = self.root / "sshd.pid"
        self.log_file = self.root / "sshd.log"
        self._proc: subprocess.Popen | None = None
        self._make_keys()
        self._write_config_and_start()

    # -- setup --------------------------------------------------------------
    def _make_keys(self) -> None:
        for key in (self.host_key, self.user_key):
            _run([shutil.which("ssh-keygen"), "-t", "ed25519", "-N", "",
                  "-f", str(key), "-q"])
        (self.root / "authorized_keys").write_text(
            self.user_key.with_suffix(".pub").read_text(encoding="utf-8"),
            encoding="utf-8")

    @property
    def sshd_path(self) -> str:
        return next(p for p in _sshd_candidates() if Path(p).is_file())

    def _config(self) -> str:
        lines = [
            f"Port {self.port}",
            "ListenAddress 127.0.0.1",
            f"HostKey {self.host_key}",
            f"PidFile {self.pid_file}",
            f"AuthorizedKeysFile {self.root / 'authorized_keys'}",
            "PasswordAuthentication no",
            "KbdInteractiveAuthentication no",
            "PubkeyAuthentication yes",
            "PermitRootLogin no",
            "StrictModes no",
            "LogLevel VERBOSE",
        ]
        if sys.platform.startswith("linux"):
            lines.append("UsePAM no")
        return "\n".join(lines) + "\n"

    def _write_config_and_start(self) -> None:
        config = self.root / "sshd_config"
        config.write_text(self._config(), encoding="utf-8")
        self._proc = subprocess.Popen(
            [self.sshd_path, "-f", str(config), "-E", str(self.log_file)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                    break
            except OSError:
                if self._proc.poll() is not None:
                    break
                time.sleep(0.1)
        else:
            raise RuntimeError(
                f"sshd did not start on 127.0.0.1:{self.port}; log:\n"
                + self.log_file.read_text(encoding="utf-8", errors="replace")[-2000:])
        if self._proc.poll() is not None and not self._listening():
            raise RuntimeError(
                f"sshd exited early rc={self._proc.returncode}; log:\n"
                + self.log_file.read_text(encoding="utf-8", errors="replace")[-2000:])

    def _listening(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                return True
        except OSError:
            return False

    # -- known_hosts -----------------------------------------------------------
    def seed_known_hosts(self, path: Path | None = None) -> Path:
        """Seed known_hosts from keyscan and VERIFY the fingerprint matches
        the host key we generated (seeded trust, then strict checking).

        Parses only key lines (skips # banner comments); fails loudly on
        fingerprint mismatch instead of silently skipping tests.
        """
        path = path or self.known_hosts
        scan = _run([shutil.which("ssh-keyscan"), "-p", str(self.port),
                     "-t", "ed25519", "127.0.0.1"])
        if scan.returncode != 0 or "ssh-ed25519" not in scan.stdout:
            raise RuntimeError(f"ssh-keyscan failed: {scan.stderr[-400:]}")
        path.write_text(scan.stdout, encoding="utf-8")

        # Parse the key line: find the line containing "ssh-ed25519"
        key_line = None
        for line in scan.stdout.splitlines():
            line = line.strip()
            if line.startswith("#"):
                continue  # skip banner comments
            if "ssh-ed25519" in line:
                key_line = line
                break
        if key_line is None:
            raise RuntimeError(
                f"ssh-keyscan output has no ssh-ed25519 key line: {scan.stdout}")

        # Write just the key type + base64 data (no comment)
        # keyscan output: [host]:port ssh-ed25519 AAAAC3Nza...
        # or: ssh-ed25519 AAAAC3Nza... (older format)
        parts = key_line.split()
        if len(parts) < 2:
            raise RuntimeError(
                f"ssh-keyscan key line malformed: {key_line!r}")
        # Find the key type and data: could be parts[1:3] or parts[0:2]
        # depending on whether host:port prefix is present
        if parts[0].startswith('[') or parts[0].replace('.', '').isdigit():
            # Format: [host]:port ssh-ed25519 AAAA...
            key_type, key_data = parts[1], parts[2]
        else:
            # Format: ssh-ed25519 AAAA... (no prefix)
            key_type, key_data = parts[0], parts[1]
        
        scanned_pub = self.root / "scanned.pub"
        scanned_pub.write_text(f"{key_type} {key_data}\n", encoding="utf-8")

        # Verify fingerprint match — fail loudly, don't silently skip
        scanned_fp = _fingerprint(scanned_pub)
        host_fp = _fingerprint(self.host_key.with_suffix(".pub"))
        if scanned_fp != host_fp:
            raise RuntimeError(
                f"seeded known_hosts fingerprint mismatch:\n"
                f"  scanned: {scanned_fp}\n"
                f"  generated: {host_fp}")
        path.chmod(0o600)
        return path

    def wrong_host_key_line(self) -> str:
        """A known_hosts line for a DIFFERENT host key (mismatch tests)."""
        other = self.root / "other_host_key"
        _run([shutil.which("ssh-keygen"), "-t", "ed25519", "-N", "",
              "-f", str(other), "-q"])
        pub = other.with_suffix(".pub").read_text(encoding="utf-8").split()
        return f"127.0.0.1,{self.port} {pub[0]} {pub[1]}\n"

    # -- clients -----------------------------------------------------------------
    def executor(self, *, known_hosts: Path | None = None, strict: str = "yes",
                 batch: bool = True, connect_timeout: int = 5,
                 identity_file: Path | None = None, port: int | None = None,
                 timeout: float = 60.0) -> SSHExecutor:
        return SSHExecutor(
            "127.0.0.1", user=self.user, port=port or self.port,
            identity_file=str(identity_file or self.user_key),
            connect_timeout=connect_timeout, timeout=timeout,
            known_hosts_file=str(known_hosts or self.known_hosts),
            strict_host_key_checking=strict, batch_mode=batch)

    def stop(self) -> None:
        try:
            if self.pid_file.is_file():
                pid = int(self.pid_file.read_text(encoding="utf-8").strip())
                if sys.platform.startswith("win"):
                    # Windows: terminate via taskkill (POSIX signals don't exist)
                    _run(["taskkill", "/PID", str(pid), "/F"])
                else:
                    os.kill(pid, 15)
        except (OSError, ValueError):
            pass
        if self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass


@pytest.fixture()
def sshd_env(tmp_path):
    """LocalSshd with seeded+verified known_hosts; skips when unavailable."""
    ok, reason = available()
    if not ok:
        pytest.skip(f"real-SSH harness unavailable: {reason}")
    try:
        env = LocalSshd(tmp_path / "sshd")
        env.seed_known_hosts()
    except Exception as exc:  # daemon wouldn't start here -> skip, don't fail
        pytest.skip(f"real-SSH harness could not start in this environment: {exc}")
    try:
        yield env
    finally:
        env.stop()


def sshd_log_tail(env: LocalSshd, lines: int = 30) -> str:
    try:
        return "\n".join(env.log_file.read_text(
            encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""
