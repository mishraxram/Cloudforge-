"""Authenticated local reverse proxy (the secure endpoint pattern).

Topology:

    coding agent ──(local token)──▶ 127.0.0.1 proxy ──(SSH tunnel or TLS)──▶ remote engine

- The proxy binds 127.0.0.1 by default and REFUSES non-localhost binds
  unless the operator passes an explicit exposure acknowledgement (even
  then: use TLS termination in front; see SECURITY.md).
- Coding agents only ever hold the LOCAL proxy token. The real upstream
  key (e.g. vLLM --api-key) stays in the proxy process environment and is
  injected upstream, so it never lands in agent config files.
- Request/response bodies and Authorization headers are never logged.

Hardening (Phase 2):

- Token comparison is constant-time (`hmac.compare_digest`).
- Request bodies are capped (`max_body_bytes`); oversized or malformed
  `Content-Length` values are rejected (413/400) before any body is read.
- In-flight requests are bounded (`max_inflight`); excess load gets a
  503 with `Retry-After` instead of unbounded thread growth.
- Upstream socket timeout (`upstream_timeout`) is a per-operation idle
  timeout: connect, response headers, and each streamed chunk must make
  progress within it. A wedged upstream therefore fails fast (502)
  instead of pinning a thread forever.
- Streaming (SSE) responses are forwarded chunk-by-chunk; a client
  disconnect stops the upstream read immediately and is not treated as
  a server error.
- Serving threads are daemons, so `shutdown()`/`server_close()` (e.g.
  Ctrl-C in the CLI) returns promptly even with requests in flight.
"""
from __future__ import annotations

import hmac
import http.client
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate",
               "proxy-authorization", "te", "trailer", "transfer-encoding",
               "upgrade", "host", "content-length"}

DEFAULT_MAX_BODY_BYTES = 32 * 1024 * 1024
DEFAULT_UPSTREAM_TIMEOUT = 300.0
DEFAULT_MAX_INFLIGHT = 8
_CLIENT_SOCKET_TIMEOUT = 120.0


def _is_localhost(host: str) -> bool:
    return host in {"127.0.0.1", "localhost", "::1"}


def make_proxy_handler(upstream_base: str, local_token: str,
                       upstream_key: str | None = None, *,
                       max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
                       upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT,
                       max_inflight: int = DEFAULT_MAX_INFLIGHT):
    upstream = urllib.parse.urlparse(upstream_base)
    up_host = upstream.hostname or "127.0.0.1"
    up_port = upstream.port or (443 if upstream.scheme == "https" else 80)
    up_scheme = upstream.scheme or "http"
    up_prefix = upstream.path.rstrip("/")  # e.g. /v1
    semaphore = threading.BoundedSemaphore(max(1, int(max_inflight)))
    token_bytes = (local_token or "").encode("utf-8")

    class ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "CloudAIProxy/0.1"
        timeout = _CLIENT_SOCKET_TIMEOUT

        def log_message(self, fmt, *args):
            pass  # never log paths with keys; bodies are never logged

        def _client_ok(self) -> bool:
            presented = (
                self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                or self.headers.get("x-api-key", "").strip()
            )
            # Constant-time comparison: a wrong-length or wrong-value token
            # must not leak how many leading characters matched.
            return bool(token_bytes) and hmac.compare_digest(
                presented.encode("utf-8"), token_bytes)

        def _send_json(self, status: int, message: str, extra_headers=None):
            body = (b'{"error":{"message":"' + message.encode("utf-8", "ignore")
                    + b'","type":"proxy_error"}}')
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # client already gone; nothing useful to do

        def _forward(self, method: str):
            if not self._client_ok():
                self._send_json(401, "invalid local proxy token")
                return
            if not semaphore.acquire(blocking=False):
                self._send_json(503, "proxy busy: too many in-flight requests",
                                {"Retry-After": "1"})
                return
            try:
                self._forward_locked(method)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # Client disconnected mid-exchange (common with SSE when an
                # agent cancels a turn). Stop quietly; _forward_locked's
                # finally closes the upstream connection.
                self.close_connection = True
            finally:
                semaphore.release()

        def _forward_locked(self, method: str):
            # Review fix (request framing): chunked Transfer-Encoding is
            # rejected EXPLICITLY before any body handling. Without this,
            # a chunked request would be forwarded with an empty body and
            # its chunk bytes would poison the keep-alive connection
            # (request smuggling/desync). Duplicate Content-Length fields
            # are likewise rejected rather than guessed at.
            transfer_encoding = self.headers.get("Transfer-Encoding", "")
            if transfer_encoding.strip().lower() not in ("", "identity"):
                self.close_connection = True
                self._send_json(
                    400,
                    "unsupported Transfer-Encoding (chunked request bodies "
                    "are not accepted; send Content-Length)")
                return
            if len(self.headers.get_all("Content-Length", [])) > 1:
                self.close_connection = True
                self._send_json(400, "duplicate Content-Length headers")
                return
            raw_length = self.headers.get("Content-Length")
            try:
                length = int(raw_length) if raw_length is not None else 0
            except (TypeError, ValueError):
                self._send_json(400, "invalid Content-Length")
                return
            if length < 0:
                self._send_json(400, "invalid Content-Length")
                return
            if length > max_body_bytes:
                # Reject BEFORE reading the body. Closing the connection
                # prevents keep-alive desync from the unread body bytes.
                self.close_connection = True
                self._send_json(413, f"request body exceeds {max_body_bytes} bytes")
                return
            payload = self.rfile.read(length) if length else None
            if length and payload is not None and len(payload) != length:
                # Client vanished mid-upload; nothing to forward.
                self.close_connection = True
                return
            # self.path already starts with /v1/...; upstream prefix is the
            # configured base path. Avoid duplicating /v1 if the operator
            # included it in the base URL.
            path = self.path
            if up_prefix and up_prefix != "/v1" and not path.startswith(up_prefix):
                path = up_prefix + path
            headers = {}
            for key, value in self.headers.items():
                if key.lower() in _HOP_BY_HOP or key.lower() in (
                        "authorization", "x-api-key"):
                    continue
                headers[key] = value
            if upstream_key:
                headers["Authorization"] = f"Bearer {upstream_key}"
            conn_cls = (http.client.HTTPSConnection if up_scheme == "https"
                        else http.client.HTTPConnection)
            conn = conn_cls(up_host, up_port, timeout=upstream_timeout)
            try:
                try:
                    conn.request(method, path, body=payload, headers=headers)
                    resp = conn.getresponse()
                except (OSError, http.client.HTTPException) as exc:
                    self.close_connection = True
                    self._send_json(502, "upstream unreachable: %s" % str(exc)[:120])
                    return
                headers_sent = False
                try:
                    self.send_response(resp.status)
                    for key, value in resp.getheaders():
                        if key.lower() in _HOP_BY_HOP:
                            continue
                        self.send_header(key, value)
                    is_stream = "text/event-stream" in (resp.getheader("Content-Type") or "")
                    upstream_length = resp.getheader("Content-Length")
                    if is_stream:
                        # Close-delimited SSE: no Content-Length (hop-by-hop
                        # list already stripped it); client reads until EOF.
                        self.close_connection = True
                        self.end_headers()
                        headers_sent = True
                        while True:
                            chunk = resp.read1(8192) if hasattr(resp, "read1") else resp.read(8192)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    elif upstream_length is not None:
                        # Known length: stream instead of buffering the body.
                        # (Content-Length was stripped as hop-by-hop above;
                        # re-send it so keep-alive clients don't wait for EOF.)
                        self.send_header("Content-Length", upstream_length)
                        self.end_headers()
                        headers_sent = True
                        remaining = int(upstream_length)
                        while remaining > 0:
                            chunk = resp.read(min(8192, remaining))
                            if not chunk:
                                break
                            remaining -= len(chunk)
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    else:
                        data = resp.read()
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        headers_sent = True
                        self.wfile.write(data)
                except (OSError, http.client.HTTPException) as exc:
                    # Review fix: upstream timeout/disconnect DURING the
                    # body (not just before headers). If nothing was sent
                    # to the client yet we can still return a clean 502;
                    # mid-stream the status line is already gone, so the
                    # only safe move is to close both sides -- which the
                    # finally below (conn.close) + close_connection do.
                    # The per-operation socket timeout makes a wedged
                    # upstream fail within upstream_timeout instead of
                    # pinning this thread forever.
                    self.close_connection = True
                    if not headers_sent:
                        self._send_json(
                            502, "upstream failed mid-response: %s" % str(exc)[:120])
                    return
            finally:
                conn.close()

        def do_GET(self):
            self._forward("GET")

        def do_POST(self):
            self._forward("POST")

    return ProxyHandler


def serve_proxy(upstream_base: str, local_token: str, listen_host: str = "127.0.0.1",
                listen_port: int = 4000, upstream_key: str | None = None,
                allow_nonlocal_bind: bool = False, *,
                max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
                upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT,
                max_inflight: int = DEFAULT_MAX_INFLIGHT) -> ThreadingHTTPServer:
    if not _is_localhost(listen_host) and not allow_nonlocal_bind:
        raise ValueError(
            f"Refusing to bind proxy to non-localhost {listen_host!r}. "
            "Bind 127.0.0.1 and use an SSH tunnel, or pass "
            "allow_nonlocal_bind=True only behind TLS termination "
            "(see docs/SECURITY.md)."
        )
    if not local_token:
        raise ValueError("A local proxy token is required (generate one; "
                         "do not reuse the upstream engine key).")
    handler = make_proxy_handler(upstream_base, local_token, upstream_key,
                                 max_body_bytes=max_body_bytes,
                                 upstream_timeout=upstream_timeout,
                                 max_inflight=max_inflight)
    server = ThreadingHTTPServer((listen_host, listen_port), handler)
    server.daemon_threads = True  # shutdown() must not hang on stuck requests
    return server


def run(upstream_base: str, local_token: str, listen_host: str, listen_port: int,
        upstream_key: str | None = None, allow_nonlocal_bind: bool = False, *,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT,
        max_inflight: int = DEFAULT_MAX_INFLIGHT):
    server = serve_proxy(upstream_base, local_token, listen_host, listen_port,
                         upstream_key, allow_nonlocal_bind,
                         max_body_bytes=max_body_bytes,
                         upstream_timeout=upstream_timeout,
                         max_inflight=max_inflight)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
