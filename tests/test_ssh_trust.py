"""SSH host-key TRUST WORKFLOW tests (real loopback sshd, zero cloud).

Security-review contract under test:
- `accept-new` is trust-on-first-use (TOFU): OpenSSH records whatever
  key is presented with NO independent check. CloudForge must never
  report such a host as VERIFIED.
- A host counts as verified ONLY after the explicit fingerprint
  workflow: scan -> compare SHA256 fingerprint out-of-band -> pin.
- Verified mode (`StrictHostKeyChecking=yes` against the pin file)
  fails closed on a mismatched key.
- Re-pinning a different key is refused (possible MITM / rekey).
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from ssh_harness import _fingerprint, available, sshd_env  # noqa: F401

from cloudai_launcher.remote import SSHExecutor
from cloudai_launcher.tunnel import (
    TunnelsError,
    host_trust_status,
    is_host_pinned,
    is_host_verified,
    scan_and_fingerprint,
    trust_host,
)

_OK, _REASON = available()
pytestmark = pytest.mark.skipif(
    not _OK, reason=f"real-SSH harness unavailable: {_REASON}")

ROOT = Path(__file__).resolve().parents[1]


def _host_fp(env) -> str:
    return _fingerprint(env.host_key.with_suffix(".pub"))


def test_scan_fingerprint_matches_generated_host_key(sshd_env):
    info = scan_and_fingerprint("127.0.0.1", sshd_env.port)
    assert info["fingerprint"] == _host_fp(sshd_env)
    assert info["key_type"] in ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256")


def test_trust_requires_matching_fingerprint(sshd_env, tmp_path):
    pin = tmp_path / "kh.cloudforge"
    with pytest.raises(TunnelsError, match="mismatch"):
        trust_host("127.0.0.1", port=sshd_env.port, pin_path=pin,
                   expected_fingerprint="SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    assert not is_host_verified("127.0.0.1", pin, sshd_env.port)
    assert not is_host_pinned("127.0.0.1", pin, sshd_env.port)


def test_trust_pins_and_marks_verified(sshd_env, tmp_path):
    pin = tmp_path / "kh.cloudforge"
    result = trust_host("127.0.0.1", port=sshd_env.port, pin_path=pin,
                        expected_fingerprint=_host_fp(sshd_env))
    assert result["fingerprint"] == _host_fp(sshd_env)
    assert is_host_verified("127.0.0.1", pin, sshd_env.port)
    assert is_host_pinned("127.0.0.1", pin, sshd_env.port)
    assert host_trust_status("127.0.0.1", pin, sshd_env.port).startswith("verified")
    assert pin.read_text().split()[1] == result["key_type"]


def test_accept_new_is_tofu_never_verified(sshd_env, tmp_path):
    """THE security-review assertion: a host onboarded via accept-new
    (trust-on-first-use) is pinned by OpenSSH but must NOT count as
    verified -- no independent fingerprint check ever happened."""
    pin = tmp_path / "kh.cloudforge"
    ex = SSHExecutor("127.0.0.1", user=sshd_env.user, port=sshd_env.port,
                     identity_file=str(sshd_env.user_key),
                     known_hosts_file=str(pin),
                     strict_host_key_checking="accept-new", batch_mode=True)
    res = ex.run("echo tofu-onboarded")
    assert res.ok, res.stderr
    # OpenSSH recorded SOMETHING (plain entry, or hashed |1| entry on
    # distros with HashKnownHosts on -- unattributable by hostname).
    assert pin.exists() and pin.read_text().strip()
    # ...but it is NOT verified: no independent fingerprint check ran.
    assert not is_host_verified("127.0.0.1", pin, sshd_env.port)
    status = host_trust_status("127.0.0.1", pin, sshd_env.port)
    assert not status.startswith("verified")
    assert ("NOT independently verified" in status
            or "not verified" in status)


def test_verified_mode_enforced_against_pin(sshd_env, tmp_path):
    pin = tmp_path / "kh.cloudforge"
    trust_host("127.0.0.1", port=sshd_env.port, pin_path=pin,
               expected_fingerprint=_host_fp(sshd_env))
    good = SSHExecutor("127.0.0.1", user=sshd_env.user, port=sshd_env.port,
                       identity_file=str(sshd_env.user_key),
                       known_hosts_file=str(pin),
                       strict_host_key_checking="verified", batch_mode=True)
    res = good.run("echo verified-mode")
    assert res.ok and "verified-mode" in res.stdout

    wrong = tmp_path / "kh.wrong"
    wrong.write_text(sshd_env.wrong_host_key_line(), encoding="utf-8")
    bad = SSHExecutor("127.0.0.1", user=sshd_env.user, port=sshd_env.port,
                      identity_file=str(sshd_env.user_key),
                      known_hosts_file=str(wrong),
                      strict_host_key_checking="verified", batch_mode=True)
    res = bad.run("echo must-not-run")
    assert not res.ok  # mismatched pinned key: fail closed


def test_repin_different_key_refused(sshd_env, tmp_path):
    pin = tmp_path / "kh.cloudforge"
    trust_host("127.0.0.1", port=sshd_env.port, pin_path=pin,
               expected_fingerprint=_host_fp(sshd_env))
    fake = {"key_line": (f"[127.0.0.1]:{sshd_env.port} ssh-ed25519 "
                         "AAAAC3NzaC1lZDI1NTE5AAAAIFakeKeyFakeKeyFakeKey"),
            "fingerprint": "SHA256:fakefakefakefakefakefakefakefakefakefakefa",
            "key_type": "ssh-ed25519"}
    with pytest.raises(TunnelsError, match="different key"):
        trust_host("127.0.0.1", port=sshd_env.port, pin_path=pin,
                   expected_fingerprint=fake["fingerprint"], scanned=fake)
    # Original pin untouched; still verified with the real fingerprint.
    assert is_host_verified("127.0.0.1", pin, sshd_env.port)
    assert fake["fingerprint"] not in pin.read_text()


def _run_cli(*args, tmp_path):
    env = dict(os.environ)
    env.update({"PYTHONPATH": str(ROOT / "src"),
                "PYTHONIOENCODING": "utf-8",
                "CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg")})
    return subprocess.run(
        [sys.executable, "-m", "cloudai_launcher", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=ROOT, env=env, timeout=120)


def test_cli_ssh_fingerprint_trust_status_flow(sshd_env, tmp_path):
    pin = tmp_path / "kh.cloudforge"

    def cli(*args):
        # --known-hosts-file is per-subcommand; inject before it ends.
        return _run_cli(*args, "--known-hosts-file", str(pin), tmp_path=tmp_path)

    out = cli("ssh", "fingerprint", "--host", "127.0.0.1",
              "--ssh-port", str(sshd_env.port))
    assert out.returncode == 0, out.stderr
    assert _host_fp(sshd_env) in out.stdout

    out = cli("ssh", "status", "--host", "127.0.0.1",
              "--ssh-port", str(sshd_env.port))
    assert out.returncode == 0 and "unknown" in out.stdout

    out = cli("ssh", "trust", "--host", "127.0.0.1",
              "--ssh-port", str(sshd_env.port),
              "--fingerprint", "SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    assert out.returncode == 2  # mismatch refuses, nothing pinned

    out = cli("ssh", "trust", "--host", "127.0.0.1",
              "--ssh-port", str(sshd_env.port),
              "--fingerprint", _host_fp(sshd_env))
    assert out.returncode == 0, out.stderr
    assert "VERIFIED" in out.stdout

    out = cli("ssh", "status", "--host", "127.0.0.1",
              "--ssh-port", str(sshd_env.port))
    assert out.returncode == 0 and "verified" in out.stdout


def test_typer_ssh_status_unknown(tmp_path):
    pytest.importorskip("typer")
    from typer.testing import CliRunner

    from cloudai_launcher.cloudforge_cli import build_app

    pin = tmp_path / "kh"
    runner = CliRunner()
    result = runner.invoke(
        build_app(),
        ["ssh", "status", "--host", "127.0.0.1",
         "--known-hosts-file", str(pin)])
    assert result.exit_code == 0, result.output
    assert "unknown" in result.output
