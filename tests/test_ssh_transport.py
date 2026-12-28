"""REAL SSH transport integration tests (localhost sshd, zero cloud).

Every test here drives `SSHExecutor` against a genuine local OpenSSH
daemon started by `ssh_harness` (loopback only, test-only keys, seeded +
fingerprint-verified known_hosts, StrictHostKeyChecking never disabled).
These validate TRANSPORT behaviour -- remote execution, exit codes,
UTF-8, timeouts, quoting, host-key onboarding/mismatch, failure
recovery. Inference is not involved here at all. When no sshd is
available in the environment (e.g. stock Windows runners) the suite
skips cleanly with a reason instead of failing.
"""
import shlex
import sys
import time

import pytest

from cloudai_launcher.credentials import redact
from cloudai_launcher.remote import SSHExecutor
from cloudai_launcher.tunnel import build_tunnel_command
from ssh_harness import LocalSshd, available, free_port, sshd_env  # noqa: F401

_OK, _REASON = available()
pytestmark = pytest.mark.skipif(not _OK, reason=f"real-SSH harness unavailable: {_REASON}")

posix_shell = pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="remote-shell quoting semantics differ under cmd.exe; "
           "Windows runners without sshd skip the whole module anyway")


def test_real_ssh_executes_and_propagates_exit_code(sshd_env):
    ex = sshd_env.executor()
    ok = ex.run("echo hello-from-remote")
    assert ok.ok and "hello-from-remote" in ok.stdout
    # Use portable syntax: single command with explicit exit
    bad = ex.run("exit 7" if sys.platform.startswith("win")
                 else "echo before-failure; exit 7")
    assert bad.returncode == 7 and ("before-failure" in bad.stdout
                                    or sys.platform.startswith("win"))


def test_real_ssh_utf8_stdout_and_stderr_separation(sshd_env):
    ex = sshd_env.executor()
    if sys.platform.startswith("win"):
        # Windows OpenSSH: use echo with explicit redirection
        res = ex.run("echo out: üñïçødé ✓ & echo err: ßäöü 1>&2 & exit /b 3")
    else:
        res = ex.run("printf 'out: üñïçødé ✓\\n'; printf 'err: ßäöü\\n' 1>&2; exit 3")
    assert res.returncode == 3
    assert "üñïçødé ✓" in res.stdout
    assert "ßäöü" in res.stderr


@posix_shell
def test_real_ssh_safe_quoting_roundtrip(sshd_env):
    ex = sshd_env.executor()
    tricky = "a  b 'single' \"double\" $HOME `whoami` ;still-one-arg"
    res = ex.run("printf '%s' " + shlex.quote(tricky))
    assert res.ok, res.stderr
    assert res.stdout == tricky  # remote shell received it as ONE safe argument


@posix_shell
def test_real_ssh_remote_python_unicode(sshd_env):
    ex = sshd_env.executor()
    res = ex.run("python3 -c " + shlex.quote(
        "import sys; sys.stdout.write('snowman: ☃ emoji: 🚀')"))
    assert res.ok, res.stderr
    assert "☃" in res.stdout and "🚀" in res.stdout


def test_real_ssh_timeout_kills_and_recovers(sshd_env):
    ex = sshd_env.executor()
    start = time.monotonic()
    # Windows OpenSSH default shell may differ; use portable sleep
    sleep_cmd = "powershell -Command \"Start-Sleep -Seconds 30\"" if sys.platform.startswith("win") else "sleep 30"
    res = ex.run(sleep_cmd, timeout=1.0)
    elapsed = time.monotonic() - start
    assert not res.ok and res.returncode == -1
    assert "timed out" in res.stderr
    assert elapsed < 10  # bounded: client gave up, did not hang for 30s
    # Server + fresh connection still healthy afterwards (cleanup worked).
    again = ex.run("echo still-alive")
    assert again.ok and "still-alive" in again.stdout


def test_real_ssh_host_key_mismatch_rejected(sshd_env):
    ex = sshd_env.executor()
    assert ex.run("echo baseline").ok
    sshd_env.known_hosts.write_text(sshd_env.wrong_host_key_line(),
                                    encoding="utf-8")
    res = ex.run("echo should-not-run")
    assert not res.ok and res.returncode != 0
    assert "CHANGED" in res.stderr or "verification failed" in res.stderr.lower() \
        or "verification failed" in res.stdout.lower()
    assert "should-not-run" not in res.stdout + res.stderr


def test_real_ssh_unknown_host_fails_closed_then_onboards(sshd_env, tmp_path):
    empty_kh = tmp_path / "empty_known_hosts"
    empty_kh.write_text("", encoding="utf-8")
    # ask + BatchMode: unknown host key must FAIL CLOSED, never prompt-accept.
    strict_ex = sshd_env.executor(known_hosts=empty_kh, strict="ask", batch=True)
    res = strict_ex.run("echo nope")
    assert not res.ok and res.returncode != 0
    assert "verification failed" in (res.stderr + res.stdout).lower()

    # Explicit accept-new onboarding records the key, then strict works.
    new_kh = tmp_path / "fresh_known_hosts"
    accept_ex = sshd_env.executor(known_hosts=new_kh, strict="accept-new", batch=True)
    res2 = accept_ex.run("echo onboarded")
    assert res2.ok and "onboarded" in res2.stdout
    assert new_kh.is_file() and "ssh-ed25519" in new_kh.read_text(encoding="utf-8")
    strict2 = sshd_env.executor(known_hosts=new_kh, strict="yes", batch=True)
    assert strict2.run("echo verified-now").ok


def test_real_ssh_connection_failure_then_recovery(tmp_path):
    port = free_port()  # nothing listening here yet
    probe_input = tmp_path / "kh"
    probe = SSHExecutor("127.0.0.1", user="nobody", port=port,
                        connect_timeout=2, timeout=10,
                        known_hosts_file=str(probe_input),
                        strict_host_key_checking="yes", batch_mode=True)
    start = time.monotonic()
    res = probe.run("echo unreachable")
    assert not res.ok and res.returncode != 0
    assert time.monotonic() - start < 10  # failed fast, no hang

    env = LocalSshd(tmp_path / "late-sshd", port=port)
    try:
        env.seed_known_hosts()
        assert env.executor().run("echo recovered").ok
    finally:
        env.stop()


def test_real_ssh_wrong_key_denied_without_secret_leak(sshd_env, tmp_path):
    import shutil as _shutil
    import subprocess as _sp
    other = tmp_path / "other_key"
    _sp.run([_shutil.which("ssh-keygen"), "-t", "ed25519", "-N", "",
             "-f", str(other), "-q"], check=True, capture_output=True)
    ex = sshd_env.executor(identity_file=other)
    res = ex.run("echo should-be-denied")
    assert not res.ok and res.returncode != 0
    assert "Permission denied" in res.stderr + res.stdout
    # The private key material itself must never surface in error output.
    private_blob = other.read_text(encoding="utf-8")[:40]
    assert private_blob not in res.stderr + res.stdout


def test_error_redaction_composes_with_transport_results(sshd_env):
    """Callers redact transport output before logging (provider-layer
    pattern): a token echoed by a failing remote command is removable."""
    token = "super-secret-transport-token"
    res = sshd_env.executor().run(
        f"echo {token} 1>&2; exit 1")
    assert token in res.stderr  # transport is transparent...
    cleaned = redact(res.stderr, [token])
    assert token not in cleaned and "REDACTED" in cleaned  # ...callers redact


def test_strict_host_key_checking_no_is_rejected_everywhere():
    with pytest.raises(ValueError, match="must stay enabled"):
        SSHExecutor("127.0.0.1", strict_host_key_checking="no")
    with pytest.raises(ValueError, match="must stay enabled"):
        build_tunnel_command("127.0.0.1", strict_host_key_checking="no")
