"""Phase 2 proxy hardening tests (offline, loopback only).

Covers: constant-time token comparison, request-size limits, malformed
Content-Length, concurrency cap (503), upstream timeout (502), SSE
streaming, client-disconnect handling, graceful shutdown, and the
non-localhost bind refusal. No non-loopback sockets are opened.
"""
import http.client
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cloudai_launcher.mock_server import serve as serve_mock
from cloudai_launcher.proxy import serve_proxy

MODEL = "qwen2.5-coder-7b-q4_k_m"
TOKEN = "local-token-for-tests"


def _start(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def _stop(server):
    server.shutdown()
    server.server_close()


def _request(port, path, token=TOKEN, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 method=method)
    if token is not None:
        req.add_header("Authorization", f"Bearer {token}")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


@pytest.fixture()
def mock_upstream():
    server = serve_mock(MODEL, "127.0.0.1", 0)
    port = _start(server)
    yield f"http://127.0.0.1:{port}/v1"
    _stop(server)


def _blocking_upstream():
    """POST blocks until released; GET answers immediately."""
    entered = threading.Event()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, payload):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._reply(b'{"data": []}')

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            entered.set()
            release.wait(timeout=15)
            self._reply(b'{"ok": true}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    _start(server)
    return server, entered, release


def _slow_stream_upstream():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = b'{"data": [{"id": "m"}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                self.wfile.write(b'data: {"chunk": 1}\n\n')
                self.wfile.flush()
                time.sleep(1.0)
                self.wfile.write(b'data: {"chunk": 2}\n\n')
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    _start(server)
    return server


# ---------------------------------------------------------------------------

def test_proxy_rejects_oversized_body_413(mock_upstream):
    proxy = serve_proxy(mock_upstream, TOKEN, listen_port=0, max_body_bytes=1024)
    port = _start(proxy)
    try:
        status, _ = _request(port, "/v1/chat/completions", method="POST",
                             body={"model": MODEL, "blob": "x" * 4096})
        assert status == 413
        # A within-limit request still flows normally afterwards.
        status, _ = _request(port, "/v1/models")
        assert status == 200
    finally:
        _stop(proxy)


def test_proxy_rejects_invalid_content_length_400(mock_upstream):
    proxy = serve_proxy(mock_upstream, TOKEN, listen_port=0)
    port = _start(proxy)
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(
                b"POST /v1/chat/completions HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Authorization: Bearer " + TOKEN.encode() + b"\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: not-a-number\r\n"
                b"Connection: close\r\n\r\n"
                b"{}"
            )
            response = sock.recv(4096).decode("utf-8", "ignore")
        assert " 400 " in response.splitlines()[0], response[:200]
    finally:
        _stop(proxy)


def test_proxy_token_compare_uses_constant_time_compare(mock_upstream, monkeypatch):
    import cloudai_launcher.proxy as proxy_mod

    calls = []
    real = proxy_mod.hmac.compare_digest

    def counting(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(proxy_mod.hmac, "compare_digest", counting)
    proxy = serve_proxy(mock_upstream, TOKEN, listen_port=0)
    port = _start(proxy)
    try:
        status, _ = _request(port, "/v1/models", token="wrong-token")
        assert status == 401
        assert calls, "compare_digest was not used for token validation"
        status, _ = _request(port, "/v1/models", token=TOKEN)
        assert status == 200
    finally:
        _stop(proxy)


def test_proxy_concurrency_limit_returns_503():
    upstream, entered, release = _blocking_upstream()
    up_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
    proxy = serve_proxy(up_url, TOKEN, listen_port=0, max_inflight=1)
    port = _start(proxy)
    result = {}

    def first_request():
        result["first"] = _request(port, "/v1/chat/completions",
                                   method="POST", body={"model": "m"})

    thread = threading.Thread(target=first_request, daemon=True)
    try:
        thread.start()
        assert entered.wait(timeout=5), "first request never reached upstream"
        status, body = _request(port, "/v1/chat/completions",
                                method="POST", body={"model": "m"})
        assert status == 503
        assert b"too many in-flight" in body
    finally:
        release.set()
        thread.join(timeout=10)
        _stop(proxy)
        _stop(upstream)
    assert result["first"][0] == 200


def test_proxy_upstream_timeout_returns_502_quickly():
    upstream, entered, release = _blocking_upstream()
    up_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
    proxy = serve_proxy(up_url, TOKEN, listen_port=0, upstream_timeout=0.5)
    port = _start(proxy)
    try:
        start = time.monotonic()
        status, body = _request(port, "/v1/chat/completions",
                                method="POST", body={"model": "m"})
        elapsed = time.monotonic() - start
        assert status == 502
        assert b"upstream unreachable" in body
        assert elapsed < 10  # did not hang for the 15s upstream block
    finally:
        release.set()
        _stop(proxy)
        _stop(upstream)


def test_proxy_sse_streaming_delivers_all_chunks(mock_upstream):
    proxy = serve_proxy(mock_upstream, TOKEN, listen_port=0)
    port = _start(proxy)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/v1/chat/completions",
                     body=json.dumps({"model": MODEL, "stream": True,
                                      "messages": [{"role": "user", "content": "hi"}]}),
                     headers={"Authorization": f"Bearer {TOKEN}",
                              "Content-Type": "application/json"})
        resp = conn.getresponse()
        assert resp.status == 200
        lines = []
        while True:
            line = resp.readline()
            if not line:
                break
            lines.append(line)
            if b"[DONE]" in line:
                break  # OpenAI-shaped SSE terminator; don't depend on EOF
        conn.close()
        assert any(line.startswith(b"data:") for line in lines)
        assert any(b"[DONE]" in line for line in lines), lines
    finally:
        _stop(proxy)


def test_proxy_client_disconnect_does_not_kill_server():
    upstream = _slow_stream_upstream()
    up_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
    proxy = serve_proxy(up_url, TOKEN, listen_port=0)
    port = _start(proxy)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/v1/chat/completions",
                     body=json.dumps({"model": "m", "stream": True}),
                     headers={"Authorization": f"Bearer {TOKEN}",
                              "Content-Type": "application/json"})
        resp = conn.getresponse()
        first = resp.read1(1024)
        assert b"chunk" in first
        conn.close()  # abrupt client disconnect mid-stream
        time.sleep(1.6)  # let the proxy notice on its next upstream chunk
        status, body = _request(port, "/v1/models")
        assert status == 200
        assert b'"m"' in body
    finally:
        _stop(proxy)
        _stop(upstream)


def test_proxy_graceful_shutdown_with_inflight_request():
    upstream, entered, release = _blocking_upstream()
    up_url = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
    proxy = serve_proxy(up_url, TOKEN, listen_port=0)
    port = _start(proxy)
    thread = threading.Thread(
        target=lambda: _request(port, "/v1/chat/completions",
                                method="POST", body={"model": "m"}),
        daemon=True)
    thread.start()
    assert entered.wait(timeout=5)
    shutdown_thread = threading.Thread(target=proxy.shutdown, daemon=True)
    start = time.monotonic()
    shutdown_thread.start()
    shutdown_thread.join(timeout=10)
    elapsed = time.monotonic() - start
    release.set()
    thread.join(timeout=10)
    proxy.server_close()
    _stop(upstream)
    assert not shutdown_thread.is_alive(), "shutdown() hung on in-flight request"
    assert elapsed < 10


def test_proxy_nonlocal_bind_requires_explicit_ack():
    with pytest.raises(ValueError, match="Refusing to bind"):
        serve_proxy("http://127.0.0.1:9999/v1", "tok", listen_host="0.0.0.0")
    server = serve_proxy("http://127.0.0.1:9999/v1", "tok",
                         listen_host="0.0.0.0", listen_port=0,
                         allow_nonlocal_bind=True)
    server.server_close()
