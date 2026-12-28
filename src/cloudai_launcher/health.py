"""Endpoint verification probes.

`test_endpoint` proves (or disproves) the four things coding agents need:
model discovery, a chat completion, streaming, and -- optionally -- a tool
call round-trip. Separate protocol probes check the Responses API (Codex)
and Anthropic Messages API (Claude Code) surfaces, because an
OpenAI-Chat-Completions-only endpoint will NOT drive those agents.

All probes return structured results; failures include the HTTP status and
a truncated, secret-free body snippet so the user can act on them.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .credentials import redact


def _request(url: str, api_key: str | None, method: str = "GET",
             body: dict | None = None, timeout: float = 30.0,
             stream: bool = False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if stream:
            first = response.readline()
            return response.status, first
        raw = response.read().decode("utf-8", "ignore")
        return response.status, json.loads(raw) if raw else {}


def _probe(name: str, fn, secrets: list[str]) -> dict:
    try:
        detail = fn()
        return {"name": name, "ok": True, "detail": detail}
    except urllib.error.HTTPError as exc:
        snippet = exc.read().decode("utf-8", "ignore")[:300] if exc.fp else ""
        return {"name": name, "ok": False,
                "detail": f"HTTP {exc.code}: {redact(snippet, secrets)}"}
    except Exception as exc:  # URLError, timeout, JSON errors, ...
        return {"name": name, "ok": False,
                "detail": redact(f"{type(exc).__name__}: {exc}", secrets)[:300]}


def normalize_base(base_url: str) -> str:
    """Agents want .../v1; humans often paste including the endpoint path."""
    base = base_url.rstrip("/")
    for suffix in ("/chat/completions", "/responses", "/messages", "/completions"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base


def test_endpoint(base_url: str, model: str, api_key: str | None = None,
                  tool_probe: bool = False, timeout: float = 30.0) -> dict:
    base = normalize_base(base_url)
    secrets = [api_key] if api_key else []

    def models():
        _, payload = _request(f"{base}/models", api_key, timeout=timeout)
        ids = [d.get("id") for d in payload.get("data", []) if isinstance(d, dict)]
        if model not in ids:
            raise ValueError(f"GET /models ok but {model!r} not in {ids!r}")
        return f"/models lists {model!r}"

    def chat():
        _, payload = _request(f"{base}/chat/completions", api_key, "POST", {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with: pong"}],
            "max_tokens": 16, "temperature": 0,
        }, timeout=timeout)
        choice = (payload.get("choices") or [{}])[0]
        content = ((choice.get("message") or {}).get("content") or "")
        return f"chat completion returned {len(content)} chars"

    def streaming():
        _, first = _request(f"{base}/chat/completions", api_key, "POST", {
            "model": model,
            "messages": [{"role": "user", "content": "Count to three"}],
            "max_tokens": 32, "stream": True,
        }, timeout=timeout, stream=True)
        if not first:
            raise ValueError("streaming request returned no bytes")
        return "streaming SSE first chunk received"

    checks = [_probe("models", models, secrets),
              _probe("chat_completion", chat, secrets),
              _probe("streaming", streaming, secrets)]

    if tool_probe:
        def tool_call():
            _, payload = _request(f"{base}/chat/completions", api_key, "POST", {
                "model": model,
                "messages": [{"role": "user", "content": "What is the weather in Lucknow? Use the tool."}],
                "tools": [{"type": "function", "function": {
                    "name": "get_weather",
                    "description": "Get weather",
                    "parameters": {"type": "object",
                                   "properties": {"city": {"type": "string"}},
                                   "required": ["city"]}}}],
                "tool_choice": "required", "max_tokens": 64,
            }, timeout=timeout)
            message = ((payload.get("choices") or [{}])[0].get("message") or {})
            calls = message.get("tool_calls") or []
            if not calls:
                raise ValueError("model returned no tool_calls for a tool_choice=required request")
            return f"tool call: {calls[0].get('function', {}).get('name')}"
        checks.append(_probe("tool_calling", tool_call, secrets))

    return {"base_url": base, "model": model, "checks": checks,
            "ok": all(c["ok"] for c in checks)}


def probe_responses(base_url: str, model: str, api_key: str | None = None,
                    timeout: float = 30.0) -> dict:
    base = normalize_base(base_url)
    secrets = [api_key] if api_key else []

    def call():
        _, payload = _request(f"{base}/responses", api_key, "POST", {
            "model": model, "input": "Reply with: pong", "stream": False,
        }, timeout=timeout)
        if payload.get("status") not in (None, "completed"):
            raise ValueError(f"responses status={payload.get('status')!r}")
        return "POST /responses accepted"
    return _probe("responses_api", call, secrets)


# agent name -> the wire protocol it needs (kept separate on purpose:
# chat-completions success says nothing about Responses/Anthropic)
AGENT_PROTOCOLS = {
    "opencode": "chat_completions", "aider": "chat_completions",
    "continue": "chat_completions", "cline": "chat_completions",
    "roo-code": "chat_completions", "codex": "responses",
    "claude-code": "anthropic_messages",
}


def serving_report(base_url: str, model: str, api_key: str | None = None,
                   tool_probe: bool = True, timeout: float = 30.0) -> dict:
    """Full serving compatibility report with results KEPT SEPARATE.

    - `checks`: models / chat / streaming / tool-calling (OpenAI Chat)
    - `protocols`: responses_api / anthropic_messages_api, probed apart
    - `agent_compatibility`: per-agent verdict derived from ITS protocol
      only -- an endpoint that passes chat but fails Responses is
      reported compatible with OpenCode and NOT with Codex. Nothing here
      ever claims "every agent works".
    `ok` means the core (discovery + chat) works; protocol results never
    inflate it (and never silently shrink it either -- they are separate).
    """
    core = test_endpoint(base_url, model, api_key, tool_probe=tool_probe,
                         timeout=timeout)
    by_name = {c["name"]: c for c in core["checks"]}
    secrets = [api_key] if api_key else []
    protocols = {
        "responses": probe_responses(base_url, model, api_key, timeout=timeout),
        "anthropic_messages": probe_anthropic_messages(
            base_url, model, api_key, timeout=timeout),
    }

    def _agent_ok(protocol: str) -> bool | None:
        if protocol == "chat_completions":
            chat = by_name.get("chat_completion")
            return None if chat is None else bool(chat["ok"])
        res = protocols["responses" if protocol == "responses"
                        else "anthropic_messages"]
        return bool(res["ok"])

    return {
        "base_url": normalize_base(base_url),
        "model": model,
        "ok": bool(by_name.get("models", {}).get("ok")
                   and by_name.get("chat_completion", {}).get("ok")),
        "checks": by_name,
        "protocols": protocols,
        "agent_compatibility": {name: _agent_ok(proto)
                                for name, proto in AGENT_PROTOCOLS.items()},
        "note": ("protocol results are separate: chat-completions success "
                 "does not imply Responses/Anthropic support (or vice versa)"),
    }


def probe_anthropic_messages(base_url: str, model: str, api_key: str | None = None,
                             timeout: float = 30.0) -> dict:
    """Claude Code speaks Anthropic Messages to the bare ORIGIN (no /v1 in
    ANTHROPIC_BASE_URL; the client appends /v1/messages)."""
    origin = normalize_base(base_url)
    if origin.endswith("/v1"):
        origin = origin[: -len("/v1")]
    secrets = [api_key] if api_key else []

    def call():
        _, payload = _request(f"{origin}/v1/messages", api_key, "POST", {
            "model": model, "max_tokens": 16,
            "messages": [{"role": "user", "content": "Reply with: pong"}],
        }, timeout=timeout)
        if payload.get("type") != "message":
            raise ValueError(f"unexpected payload type {payload.get('type')!r}")
        return "POST /v1/messages (Anthropic) accepted"
    return _probe("anthropic_messages_api", call, secrets)
