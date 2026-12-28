"""Regression tests for the five Phase 0-4 review findings (2026-12-28).

1. RunPod GPU ID URL encoding + identity validation (P1)
2. Unknown / non-finite pricing blocked (P1)
3. RunPod price revalidation on BOTH lookup paths (P1)
4. Proxy chunked-body rejection + mid-stream timeout/disconnect (P2)
5. Recovery: exact-offer reuse only, stopped-instance handling,
   previous-instance preservation (P1, no silent orphans)

All offline: fake transports / mock provider / loopback stub servers.
"""
import http.client
import json
import math
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cloudai_launcher import cost
from cloudai_launcher.config import load_config, save_config, AppConfig
from cloudai_launcher.errors import BudgetExceeded, ProviderError
from cloudai_launcher.providers.base import InstanceSpec, finite_price_or_zero
from cloudai_launcher.providers.mock import MockProvider
from cloudai_launcher.providers.runpod import RunPodProvider
from cloudai_launcher.proxy import serve_proxy
from cloudai_launcher.setup_flow import SetupRequest, run_setup
from cloudai_launcher.mock_server import serve as serve_mock

GPU_ID = "NVIDIA GeForce RTX 4090"  # spaces: must be URL-encoded in paths
MODEL = "qwen2.5-coder-7b-q4_k_m"


def _rp_spec(price=0.44, gpu_id=GPU_ID):
    return InstanceSpec(gpu_name="RTX 4090", hourly_usd=price,
                        offer_id=gpu_id, quoted_at=time.time())


class _FakeRunPod:
    """Stand-in for RunPodProvider._request recording every call."""

    def __init__(self, single=None, catalog=None, single_error=False):
        self.calls: list[tuple] = []
        self.single = single
        self.catalog = catalog or {"gpus": []}
        self.single_error = single_error

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/catalog/gpus/"):
            if self.single_error:
                raise ProviderError("HTTP 404 (fake)")
            return self.single if self.single is not None else {}
        if method == "GET" and path == "/catalog/gpus":
            return self.catalog
        if method == "POST" and path == "/pods":
            return {"id": "pod-1", "status": "RUNNING", "cost": 0.44,
                    "gpuTypeId": GPU_ID}
        raise AssertionError(f"unexpected fake call {method} {path}")

    @property
    def posts(self):
        return [c for c in self.calls if c[0] == "POST" and c[2] is not None]


def _provider_with_fake(fake):
    provider = RunPodProvider(api_key="test-key")
    provider._request = fake
    return provider


def _catalog(price=0.44, gpu_id=GPU_ID):
    return {"gpus": [{"id": gpu_id, "name": "RTX 4090", "memory": 24,
                      "price": {"secure": price}}]}


def _single(price=0.44, gpu_id=GPU_ID):
    return {"gpu": {"id": gpu_id, "name": "RTX 4090", "memory": 24,
                    "price": {"secure": price}}}


# ============================================================ 1. ? URL encoding
def test_runpod_gpu_id_is_url_encoded_in_path():
    fake = _FakeRunPod(single=_single())
    provider = _provider_with_fake(fake)
    inst = provider.provision(_rp_spec(), confirm_paid=True,
                              budget_cap_usd=500.0)
    assert inst.id == "pod-1"
    get_paths = [p for m, p, b in fake.calls if m == "GET"]
    assert get_paths, "single-get revalidation must happen"
    assert "%20" in get_paths[0] and " " not in get_paths[0]
    assert get_paths[0] == "/catalog/gpus/NVIDIA%20GeForce%20RTX%204090"
    assert RunPodProvider._quoted("a/b?c=d&e") == "a%2Fb%3Fc%3Dd%26e"


def test_runpod_identity_mismatch_never_substitutes():
    # Single-get returns a DIFFERENT gpu; catalog lacks the requested id.
    fake = _FakeRunPod(single=_single(gpu_id="NVIDIA A100 80GB"),
                       catalog=_catalog(gpu_id="NVIDIA A100 80GB"))
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError, match="no longer in the catalog"):
        provider.provision(_rp_spec(), confirm_paid=True, budget_cap_usd=500.0)
    assert not fake.posts  # nothing created


# ============================================================ 3. ? price revalidation
def test_runpod_price_drift_direct_path_rejected():
    fake = _FakeRunPod(single=_single(price=0.99))
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError, match="changed since review"):
        provider.provision(_rp_spec(price=0.44), confirm_paid=True,
                           budget_cap_usd=500.0)
    assert not fake.posts


def test_runpod_price_drift_fallback_path_rejected():
    # Single-get unavailable (404) -> catalog fallback must STILL check price.
    fake = _FakeRunPod(single_error=True, catalog=_catalog(price=0.99))
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError, match="changed since review"):
        provider.provision(_rp_spec(price=0.44), confirm_paid=True,
                           budget_cap_usd=500.0)
    assert not fake.posts


def test_runpod_missing_price_rejected_both_paths():
    fake = _FakeRunPod(single={"gpu": {"id": GPU_ID, "memory": 24,
                                       "price": {}}},
                       catalog={"gpus": [{"id": GPU_ID, "memory": 24}]})
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError, match="no usable price"):
        provider.provision(_rp_spec(price=0.44), confirm_paid=True,
                           budget_cap_usd=500.0)
    assert not fake.posts


def test_runpod_vanished_gpu_rejected():
    fake = _FakeRunPod(single_error=True, catalog=_catalog(gpu_id="OTHER"))
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError, match="no longer in the catalog"):
        provider.provision(_rp_spec(), confirm_paid=True, budget_cap_usd=500.0)
    assert not fake.posts


def test_runpod_happy_path_creates_exact_gpu():
    fake = _FakeRunPod(single=_single(price=0.45))  # tiny drift within 5%
    provider = _provider_with_fake(fake)
    inst = provider.provision(_rp_spec(price=0.44), confirm_paid=True,
                              budget_cap_usd=500.0)
    assert inst.id == "pod-1"
    assert len(fake.posts) == 1
    assert fake.posts[0][2]["gpu"]["id"] == GPU_ID


# ============================================================ 2. ? unknown / non-finite pricing
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"),
                                 -1.0, None])
def test_estimate_rejects_invalid_hourly(bad):
    with pytest.raises(BudgetExceeded):
        cost.estimate(bad)


@pytest.mark.parametrize("bad_cap", [float("nan"), float("inf"),
                                     float("-inf"), -5.0])
def test_check_budget_rejects_nonfinite_or_negative_cap(bad_cap):
    with pytest.raises(BudgetExceeded):
        cost.check_budget(0.44, bad_cap)
    # Even the explicit uncapped opt-in cannot legitimise inf/NaN caps.
    with pytest.raises(BudgetExceeded):
        cost.check_budget(0.44, bad_cap, allow_uncapped=True)


def test_check_budget_zero_cap_still_refused_without_optin():
    with pytest.raises(BudgetExceeded, match="No finite budget cap"):
        cost.check_budget(0.44, 0.0)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.5, None])
def test_guard_paid_blocks_unknown_or_invalid_price(bad):
    provider = RunPodProvider(api_key="test-key")
    with pytest.raises(ProviderError):
        provider.guard_paid(_rp_spec(price=bad), confirm_paid=True,
                            budget_cap_usd=500.0)


def test_guard_paid_blocks_zero_price_for_paid_provider():
    provider = RunPodProvider(api_key="test-key")
    with pytest.raises(ProviderError, match="unknown"):
        provider.guard_paid(_rp_spec(price=0.0), confirm_paid=True,
                            budget_cap_usd=500.0)


def test_guard_paid_allows_zero_for_mock_simulation(tmp_path):
    provider = MockProvider(tmp_path)
    est = provider.guard_paid(_rp_spec(price=0.0), confirm_paid=False,
                              budget_cap_usd=500.0)
    assert est["hourly_usd"] == 0.0  # mock self-fills its illustrative price


@pytest.mark.parametrize("raw,expected", [
    (float("nan"), 0.0), (float("inf"), 0.0), (-3.0, 0.0), (None, 0.0),
    ("junk", 0.0), (0.5, 0.5), (2, 2.0)])
def test_finite_price_or_zero(raw, expected):
    assert finite_price_or_zero(raw) == expected
    assert math.isfinite(finite_price_or_zero(raw))


def test_runpod_provision_blocked_when_price_nan():
    fake = _FakeRunPod(single=_single())
    provider = _provider_with_fake(fake)
    with pytest.raises(ProviderError):
        provider.provision(_rp_spec(price=float("nan")), confirm_paid=True,
                           budget_cap_usd=500.0)
    assert not fake.calls  # refused before ANY API call


# ============================================================ 4. ? proxy framing/streaming
class _StubUpstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.endswith("/stall"):
            body = b"data: partial\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            time.sleep(3)  # wedged mid-stream: proxy must time out ~0.5s
            return
        payload = b'{"object":"list","data":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def proxy_stack():
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _StubUpstream)
    upstream.daemon_threads = True
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    up_port = upstream.server_address[1]
    proxy = serve_proxy(f"http://127.0.0.1:{up_port}/v1", "tok",
                        listen_port=0, upstream_timeout=0.5)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    yield proxy.server_address[1]
    proxy.shutdown()
    upstream.shutdown()


def _raw_request(port, request_bytes, read_timeout=3.0):
    with socket.create_connection(("127.0.0.1", port), timeout=read_timeout) as s:
        s.settimeout(read_timeout)
        s.sendall(request_bytes)
        chunks = []
        try:
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        except (socket.timeout, TimeoutError):
            pass
    return b"".join(chunks)


def test_proxy_rejects_chunked_transfer_encoding(proxy_stack):
    resp = _raw_request(proxy_stack, (
        b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\n"
        b"Authorization: Bearer tok\r\nTransfer-Encoding: chunked\r\n\r\n"
        b"5\r\nhello\r\n0\r\n\r\n"))
    assert resp.startswith(b"HTTP/1.1 400"), resp[:80]
    assert b"Transfer-Encoding" in resp


def test_proxy_rejects_duplicate_content_length(proxy_stack):
    resp = _raw_request(proxy_stack, (
        b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\n"
        b"Authorization: Bearer tok\r\nContent-Length: 5\r\n"
        b"Content-Length: 5\r\n\r\nhello"))
    assert resp.startswith(b"HTTP/1.1 400"), resp[:80]


def test_proxy_midstream_upstream_timeout_closes_and_survives(proxy_stack):
    conn = http.client.HTTPConnection("127.0.0.1", proxy_stack, timeout=5)
    start = time.monotonic()
    conn.request("GET", "/v1/stall",
                 headers={"Authorization": "Bearer tok"})
    resp = conn.getresponse()
    received = b""
    try:
        while True:
            chunk = resp.read1(4096)
            if not chunk:
                break
            received += chunk
    except (http.client.HTTPException, OSError):
        pass  # truncated stream: connection closed by proxy on timeout
    elapsed = time.monotonic() - start
    conn.close()
    assert received.startswith(b"data: partial"), received
    assert elapsed < 2.5, f"proxy did not time out the wedged stream ({elapsed:.1f}s)"
    # Server survived: a normal request still works.
    conn = http.client.HTTPConnection("127.0.0.1", proxy_stack, timeout=5)
    conn.request("GET", "/v1/models", headers={"Authorization": "Bearer tok"})
    assert conn.getresponse().status == 200
    conn.close()


# ============================================================ 5. ? recovery / duplicates
PORT = 11996


def _req(tmp_path, **overrides):
    kwargs = dict(provider_name="mock", model_id=MODEL,
                  budget_cap_usd=1000.0, confirm_paid=True, local_port=PORT,
                  config_dir=tmp_path / "cfg", output_dir=tmp_path / "gen")
    kwargs.update(overrides)
    return SetupRequest(**kwargs)


def _mock_instances(tmp_path):
    state = json.loads((tmp_path / "cfg" / "mock-state.json").read_text())
    return state.get("instances", {})


@pytest.fixture()
def live_engine2():
    server = serve_mock(MODEL, "127.0.0.1", 0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/v1"
    server.shutdown()


def _tamper_config(tmp_path, **changes):
    cfg = load_config(tmp_path / "cfg")
    for key, value in changes.items():
        setattr(cfg, key, value)
    save_config(cfg, tmp_path / "cfg")
    return cfg


def test_legacy_config_without_offer_id_not_reused_and_preserved(
        tmp_path, live_engine2):
    r1 = run_setup(_req(tmp_path))
    first_id = r1.config.instance_id
    assert first_id
    _tamper_config(tmp_path, offer_id="")  # simulate pre-proofing config
    r2 = run_setup(_req(tmp_path, probe_url=live_engine2))
    assert r2.config.instance_id != first_id  # NOT reused on a guess
    assert first_id in r2.config.previous_instance_ids  # never orphaned
    assert len(_mock_instances(tmp_path)) == 2
    assert any(s["step"] == "provision"
               and s["status"] == "previous-instance-preserved"
               for s in r2.steps)


def test_new_instance_preserves_previous_tracking(tmp_path, live_engine2):
    r1 = run_setup(_req(tmp_path))
    first_id = r1.config.instance_id
    r2 = run_setup(_req(tmp_path, reuse_existing_instance=False,
                        probe_url=live_engine2))
    assert r2.config.instance_id != first_id
    assert first_id in load_config(tmp_path / "cfg").previous_instance_ids
    assert len(_mock_instances(tmp_path)) == 2


def test_mismatched_offer_not_reused_and_preserved(tmp_path, live_engine2):
    r1 = run_setup(_req(tmp_path))
    first_id = r1.config.instance_id
    _tamper_config(tmp_path, offer_id="mock-offer-NVIDIA L4")
    r2 = run_setup(_req(tmp_path, probe_url=live_engine2))
    assert r2.config.instance_id != first_id
    assert first_id in r2.config.previous_instance_ids


def test_stopped_instance_started_verified_and_reused(tmp_path, live_engine2):
    r1 = run_setup(_req(tmp_path))
    first_id = r1.config.instance_id
    MockProvider(tmp_path / "cfg").stop(first_id)
    assert _mock_instances(tmp_path)[first_id]["status"] == "stopped"
    r2 = run_setup(_req(tmp_path, probe_url=live_engine2))
    assert r2.config.instance_id == first_id  # started + reused
    assert _mock_instances(tmp_path)[first_id]["status"] == "running"
    assert len(_mock_instances(tmp_path)) == 1
    assert r2.config.previous_instance_ids == []


def test_stopped_instance_start_failure_refuses_reuse_safely(
        tmp_path, live_engine2, monkeypatch):
    r1 = run_setup(_req(tmp_path))
    first_id = r1.config.instance_id
    MockProvider(tmp_path / "cfg").stop(first_id)

    def _boom(self, instance_id):
        raise ProviderError("fake start failure")

    monkeypatch.setattr(MockProvider, "start", _boom)
    r2 = run_setup(_req(tmp_path, probe_url=live_engine2))
    assert r2.config.instance_id != first_id  # refused reuse, provisioned fresh
    assert first_id in r2.config.previous_instance_ids  # still tracked
    assert len(_mock_instances(tmp_path)) == 2
