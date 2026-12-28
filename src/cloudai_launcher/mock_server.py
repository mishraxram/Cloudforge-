"""Deterministic mock inference server -- a TEST DOUBLE, not a model.

Speaks just enough of three wire formats so the full laptop-side workflow
(provider mock -> endpoint -> proxy -> coding-agent config -> probes) can
be tested offline with no GPU, no cloud account and no multi-GB download:

- GET  /v1/models
- POST /v1/chat/completions      (OpenAI Chat Completions, incl. SSE streaming + tool calls)
- POST /v1/responses             (minimal OpenAI Responses, for Codex-shaped clients)
- POST /v1/messages              (minimal Anthropic Messages, for Claude-Code-shaped clients)
- GET  /health

If a bearer token is configured (`--api-key` / CLOUDAI_MOCK_API_KEY), every
/v1 route requires it (Authorization: Bearer ... or x-api-key: ...), which
lets tests prove the proxy injects the upstream key correctly.

Never deploy this as a real inference backend; it echoes canned text.
Responses are labelled `"mock": true` where the format allows it.
"""
from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _content_from_messages(messages: list) -> str:
    parts = []
    for msg in messages or []:
        content = msg.get("content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(block.get("text", ""))
    return "\n".join(parts)


def make_handler(model_id: str, api_key: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "CloudAIMock/0.1"

        # -- helpers ------------------------------------------------------
        def log_message(self, fmt, *args):  # keep test output clean; never log bodies/keys
            pass

        def _authorized(self) -> bool:
            if not api_key:
                return True
            presented = (
                self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                or self.headers.get("x-api-key", "").strip()
            )
            return presented == api_key

        def _send_json(self, status: int, payload: dict):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_sse(self, chunks: list[dict]):
            # Close-delimited stream: HTTP/1.1 without Content-Length or
            # chunked encoding requires closing after [DONE], otherwise
            # clients reading to EOF hang on the keep-alive connection.
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for chunk in chunks:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                return json.loads(raw.decode())
            except Exception:
                return {}

        def _tool_call(self, tools: list) -> dict | None:
            if not tools:
                return None
            first = tools[0]
            fn = first.get("function", first) if isinstance(first, dict) else {}
            return {
                "id": "call_mock_1",
                "type": "function",
                "function": {
                    "name": fn.get("name", "mock_tool"),
                    "arguments": json.dumps({"mock": True}),
                },
            }

        # -- routes ---------------------------------------------------------
        def do_GET(self):
            if self.path == "/health":
                return self._send_json(200, {"status": "ok", "mock": True, "model": model_id})
            if self.path.startswith("/v1/models"):
                if not self._authorized():
                    return self._send_json(401, {"error": {"message": "invalid api key", "type": "invalid_request_error"}})
                return self._send_json(200, {
                    "object": "list",
                    "data": [{"id": model_id, "object": "model", "owned_by": "cloudai-mock"}],
                })
            return self._send_json(404, {"error": {"message": "not found (mock)", "type": "invalid_request_error"}})

        def do_POST(self):
            if not self._authorized():
                return self._send_json(401, {"error": {"message": "invalid api key", "type": "invalid_request_error"}})
            body = self._read_json()
            requested_model = body.get("model") or model_id
            if requested_model != model_id:
                return self._send_json(404, {"error": {"message": f"model {requested_model!r} not found (mock serves {model_id!r})", "type": "invalid_request_error", "code": "model_not_found"}})

            if self.path.startswith("/v1/chat/completions"):
                return self._chat(body)
            if self.path.startswith("/v1/responses"):
                return self._responses(body)
            if self.path.startswith("/v1/messages"):
                return self._anthropic(body)
            return self._send_json(404, {"error": {"message": f"unknown mock route {self.path}", "type": "invalid_request_error"}})

        # -- protocol implementations --------------------------------------
        def _chat(self, body: dict):
            prompt = _content_from_messages(body.get("messages", []))
            tool_call = self._tool_call(body.get("tools") or [])
            text = f"[mock] echo: {prompt[:200]}"
            created = int(time.time())
            if body.get("stream"):
                chunks = []
                base = {"id": "chatcmpl-mock", "object": "chat.completion.chunk",
                        "created": created, "model": model_id}
                chunks.append({**base, "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})
                if tool_call:
                    chunks.append({**base, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, **tool_call}]}, "finish_reason": None}]})
                else:
                    chunks.append({**base, "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]})
                chunks.append({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tool_call else "stop"}]})
                return self._send_sse(chunks)
            message: dict = {"role": "assistant", "content": None if tool_call else text}
            if tool_call:
                message["tool_calls"] = [tool_call]
            return self._send_json(200, {
                "id": "chatcmpl-mock", "object": "chat.completion", "created": created,
                "model": model_id, "mock": True,
                "choices": [{"index": 0, "message": message,
                             "finish_reason": "tool_calls" if tool_call else "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        def _responses(self, body: dict):
            prompt = body.get("input", "")
            if not isinstance(prompt, str):
                prompt = _content_from_messages(body.get("messages", [])) or str(prompt)
            tools = body.get("tools") or []
            tool_call = self._tool_call(tools)
            if tool_call:
                output = [{"type": "function_call", "id": "fc_mock_1", "call_id": tool_call["id"],
                           "name": tool_call["function"]["name"],
                           "arguments": tool_call["function"]["arguments"], "status": "completed"}]
                text = ""
            else:
                text = f"[mock] echo: {str(prompt)[:200]}"
                output = [{"type": "message", "id": "msg_mock_1", "role": "assistant",
                           "content": [{"type": "output_text", "text": text}]}]
            return self._send_json(200, {
                "id": "resp_mock_1", "object": "response", "model": model_id,
                "status": "completed", "mock": True,
                "output": output,
                "output_text": text,
            })

        def _anthropic(self, body: dict):
            prompt = _content_from_messages(body.get("messages", []))
            system = body.get("system")
            if isinstance(system, str):
                prompt = f"{system}\n{prompt}"
            return self._send_json(200, {
                "id": "msg_mock_1", "type": "message", "role": "assistant",
                "model": model_id, "mock": True,
                "content": [{"type": "text", "text": f"[mock] echo: {prompt[:200]}"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            })

    return Handler


def serve(model_id: str, host: str = "127.0.0.1", port: int = 11435,
          api_key: str | None = None) -> ThreadingHTTPServer:
    key = api_key or os.environ.get("CLOUDAI_MOCK_API_KEY") or None
    server = ThreadingHTTPServer((host, port), make_handler(model_id, key))
    return server


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="cloudai-mock", description="Mock inference server (test double)")
    parser.add_argument("--model", default="mock-model")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11435)
    parser.add_argument("--api-key", default=None, help="if set, require this bearer token")
    args = parser.parse_args(argv)
    server = serve(args.model, args.host, args.port, args.api_key)
    print(f"mock inference server (TEST DOUBLE) on http://{args.host}:{args.port}/v1 model={args.model}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
