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

Streaming (SSE) responses are forwarded chunk-by-chunk.
"""
from __future__ import annotations

import http.client
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate",
               "proxy-authorization", "te", "trailer", "transfer-encoding",
               "upgrade", "host", "content-length"}


def _is_localhost(host: str) -> bool:
    return host in {"127.0.0.1", "localhost", "::1"}


def make_proxy_handler(upstream_base: str, local_token: str,
                       upstream_key: str | None = None):
    upstream = urllib.parse.urlparse(upstream_base)
    up_host = upstream.hostname or "127.0.0.1"
    up_port = upstream.port or (443 if upstream.scheme == "https" else 80)
    up_scheme = upstream.scheme or "http"
    up_prefix = upstream.path.rstrip("/")  # e.g. /v1

    class ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "CloudAIProxy/0.1"

        def log_message(self, fmt, *args):
            pass  # never log paths with keys; bodies are never logged

        def _client_ok(self) -> bool:
            presented = (
                self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                or self.headers.get("x-api-key", "").strip()
            )
            return bool(local_token) and presented == local_token

        def _forward(self, method: str):
            if not self._client_ok():
                body = b'{"error":{"message":"invalid local proxy token","type":"invalid_request_error"}}'
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            length = int(self.headers.get("Content-Length") or 0)
            payload = self.rfile.read(length) if length else None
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
            conn = conn_cls(up_host, up_port, timeout=600)
            try:
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
            except OSError as exc:
                body = ('{"error":{"message":"upstream unreachable: %s",'
                        '"type":"proxy_error"}}' % str(exc)[:120]).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(resp.status)
            for key, value in resp.getheaders():
                if key.lower() in _HOP_BY_HOP:
                    continue
                self.send_header(key, value)
            is_stream = "text/event-stream" in (resp.getheader("Content-Type") or "")
            if not is_stream:
                data = resp.read()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.end_headers()
                while True:
                    chunk = resp.read1(8192) if hasattr(resp, "read1") else resp.read(8192)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            conn.close()

        def do_GET(self):
            self._forward("GET")

        def do_POST(self):
            self._forward("POST")

    return ProxyHandler


def serve_proxy(upstream_base: str, local_token: str, listen_host: str = "127.0.0.1",
                listen_port: int = 4000, upstream_key: str | None = None,
                allow_nonlocal_bind: bool = False) -> ThreadingHTTPServer:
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
    handler = make_proxy_handler(upstream_base, local_token, upstream_key)
    return ThreadingHTTPServer((listen_host, listen_port), handler)


def run(upstream_base: str, local_token: str, listen_host: str, listen_port: int,
        upstream_key: str | None = None, allow_nonlocal_bind: bool = False):
    server = serve_proxy(upstream_base, local_token, listen_host, listen_port,
                         upstream_key, allow_nonlocal_bind)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
