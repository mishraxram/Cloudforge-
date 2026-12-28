"""REAL SSH tunnel integration tests (transport real, inference simulated).

A genuine OpenSSH daemon (ssh_harness) provides the transport. Behind it,
on loopback, sits the local MOCK inference server -- so what is proven
here is: local port forwarding over authenticated, host-key-verified SSH,
HTTP(S)-shaped API traffic through the forwarded endpoint, token auth
enforcement by the inference stand-in, a fake agent process reaching the
endpoint through the tunnel, and clean tunnel termination with the port
closed afterwards.

Explicitly NOT proven: real model inference, real coding-agent
compatibility, or any cloud networking (the "remote" daemon and the
"remote" inference port are both on this machine, loopback-only).
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cloudai_launcher import health
from cloudai_launcher.config import AppConfig, save_config
from cloudai_launcher.launcher import launch_agent
from cloudai_launcher.mock_server import serve as serve_mock
from cloudai_launcher.tunnel import build_tunnel_command
from ssh_harness import available, free_port, sshd_env  # noqa: F401

_OK, _REASON = available()
pytestmark = pytest.mark.skipif(not _OK, reason=f"real-SSH harness unavailable: {_REASON}")

MODEL_TAG = "qwen2.5-coder:7b"
TOKEN = "tunnel-test-token"


def _wait_for_port(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _http(method: str, url: str, token: str | None = None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}


_FAKE_TUNNEL_AGENT = '''import json, os, sys, urllib.request
base = os.environ["CF_TUNNEL_BASE"].rstrip("/")
token = os.environ.get("CF_TUNNEL_TOKEN", "")
marker_path = os.environ.get("FAKE_AGENT_MARKER", "")
def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except Exception as exc:
        return -1, {"error": str(exc)}
m_status, m_body = call("GET", "/models")
c_status, c_body = call("POST", "/chat/completions",
                        {"model": os.environ.get("CF_TUNNEL_MODEL", ""),
                         "messages": [{"role": "user", "content": "ping"}],
                         "max_tokens": 8})
reply = ""
try:
    reply = c_body["choices"][0]["message"]["content"]
except Exception:
    pass
marker = {"models_status": m_status, "chat_status": c_status,
          "reply": reply, "argv": sys.argv[1:]}
if marker_path:
    with open(marker_path, "w", encoding="utf-8") as fh:
        json.dump(marker, fh)
print("fake tunnel agent done", file=sys.stderr)
sys.exit(0 if (m_status == 200 and c_status == 200) else 1)
'''


def _write_tunnel_fake_agent(bin_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    impl = bin_dir / "fake_tunnel_agent.py"
    impl.write_text(_FAKE_TUNNEL_AGENT, encoding="utf-8")
    if os.name == "posix":
        exe = bin_dir / "opencode"
        exe.write_text(f"#!{sys.executable}\n" + _FAKE_TUNNEL_AGENT,
                       encoding="utf-8")
        exe.chmod(0o755)
    else:
        (bin_dir / "opencode.cmd").write_text(
            f'@echo off\r\n"{sys.executable}" "{impl}" %*\r\n',
            encoding="utf-8")


@pytest.fixture()
def tunnel_env(sshd_env, tmp_path):
    """Real sshd + mock inference behind an SSH -L tunnel. Yields dict."""
    # "Remote" inference stand-in: loopback-only mock server with auth.
    server = serve_mock(MODEL_TAG, host="127.0.0.1", port=0, api_key=TOKEN)
    remote_port = server.server_address[1]
    assert server.server_address[0] == "127.0.0.1"  # never publicly bound
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    local_port = free_port()
    argv = build_tunnel_command(
        "127.0.0.1", ssh_user=sshd_env.user, ssh_port=sshd_env.port,
        remote_port=remote_port, local_port=local_port,
        identity_file=str(sshd_env.user_key),
        known_hosts_file=str(sshd_env.known_hosts),
        strict_host_key_checking="yes")
    # The remote end of the forward must be loopback -- no public exposure.
    assert f"{local_port}:127.0.0.1:{remote_port}" in argv
    log_path = tmp_path / "tunnel.log"
    proc = subprocess.Popen(argv, stdout=open(log_path, "ab"),
                            stderr=subprocess.STDOUT)
    try:
        if not _wait_for_port(local_port):
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            pytest.fail(f"ssh tunnel never opened local port {local_port}; "
                        f"rc={proc.poll()} log:\n{tail}")
        yield {"sshd": sshd_env, "server": server, "remote_port": remote_port,
               "local_port": local_port, "proc": proc,
               "endpoint": f"http://127.0.0.1:{local_port}/v1",
               "argv": argv, "tmp_path": tmp_path}
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        server.shutdown()
        server.server_close()


def test_real_tunnel_models_and_chat_with_auth(tunnel_env):
    base = tunnel_env["endpoint"]
    status, _ = _http("GET", f"{base}/models")  # no token
    assert status == 401                        # auth enforced by stand-in
    status, body = _http("GET", f"{base}/models", token=TOKEN)
    assert status == 200
    assert MODEL_TAG in [d["id"] for d in body.get("data", [])]
    status, body = _http("POST", f"{base}/chat/completions", token=TOKEN, body={
        "model": MODEL_TAG,
        "messages": [{"role": "user", "content": "Reply with: pong"}],
        "max_tokens": 16})
    assert status == 200
    content = body["choices"][0]["message"]["content"]
    assert "mock" in content.lower()


def test_real_tunnel_serving_report_through_forward(tunnel_env):
    report = health.serving_report(tunnel_env["endpoint"], MODEL_TAG,
                                   api_key=TOKEN, timeout=10.0)
    assert report["ok"] is True, report["checks"]
    assert report["checks"]["streaming"]["ok"] is True
    assert report["agent_compatibility"]["opencode"] is True


def test_fake_agent_reaches_inference_through_real_tunnel(tunnel_env, monkeypatch):
    tmp = tunnel_env["tmp_path"]
    cfg_dir = tmp / "agentcfg"
    save_config(AppConfig(provider="mock", instance_id="ssh-test",
                          engine="mock", model_id=MODEL_TAG,
                          endpoint=tunnel_env["endpoint"],
                          deployment_state="ready"), cfg_dir)
    bin_dir = tmp / "bin"
    _write_tunnel_fake_agent(bin_dir)
    marker = tmp / "tunnel-agent-marker.json"
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    rc = launch_agent(
        "opencode", ["-p", "tunnel smoke"],
        config_dir=cfg_dir,
        env_overrides={
            "CF_TUNNEL_BASE": tunnel_env["endpoint"],
            "CF_TUNNEL_TOKEN": TOKEN,
            "CF_TUNNEL_MODEL": MODEL_TAG,
            "FAKE_AGENT_MARKER": str(marker),
        },
        skip_probe=True)
    assert rc == 0
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["models_status"] == 200 and data["chat_status"] == 200
    assert "mock" in data["reply"].lower()
    assert data["argv"] == ["-p", "tunnel smoke"]
    # The token VALUE reached the child env but is not in the marker/report.
    assert TOKEN not in json.dumps(data)


def test_real_tunnel_termination_closes_local_port(tunnel_env):
    proc = tunnel_env["proc"]
    port = tunnel_env["local_port"]
    assert _wait_for_port(port, timeout=2)
    proc.terminate()
    rc = proc.wait(timeout=10)
    assert rc is not None  # exited (signal) -- cleanup path exercised
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                time.sleep(0.2)
                continue
        except OSError:
            return  # connection refused: local forward is gone
    pytest.fail(f"local tunnel port {port} still accepts connections after termination")
