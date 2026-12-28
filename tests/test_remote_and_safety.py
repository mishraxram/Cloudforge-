import pytest

from cloudai_launcher.engines.adapters import get_engine
from cloudai_launcher.models_registry import get_model
from cloudai_launcher.proxy import serve_proxy
from cloudai_launcher.remote_bootstrap import generate_remote_setup
from cloudai_launcher.tunnel import build_tunnel_command


@pytest.mark.parametrize("engine_name", ["ollama", "vllm", "llama.cpp", "sglang", "lmstudio"])
def test_remote_script_is_localhost_only_and_secret_free(engine_name):
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    script = generate_remote_setup(get_engine(engine_name), model)
    assert "127.0.0.1" in script
    # Never bind the engine publicly, never open its port in the firewall.
    assert "--host 0.0.0.0" not in script
    assert "OLLAMA_HOST=0.0.0.0" not in script
    assert "ufw allow 11434" not in script
    assert "ufw allow 8000" not in script
    # Real secrets are never embedded.
    assert "hf_xxx" not in script and "sk-" not in script
    assert "CLOUDAI_API_KEY" in script
    # Model downloads happen on the remote (in the script), with health check.
    assert "HEALTH" in script


def test_ollama_script_pulls_on_remote():
    model = get_model("qwen3-coder-30b-a3b-q4_k_m")
    script = generate_remote_setup(get_engine("ollama"), model)
    assert "ollama pull qwen3-coder:30b" in script
    assert "OLLAMA_HOST=127.0.0.1:11434" in script


def test_proxy_refuses_nonlocal_bind_without_ack():
    with pytest.raises(ValueError):
        serve_proxy("http://127.0.0.1:9999/v1", "tok", listen_host="0.0.0.0")


def test_proxy_requires_token():
    with pytest.raises(ValueError):
        serve_proxy("http://127.0.0.1:9999/v1", "")


def test_tunnel_command_is_argv_and_validated():
    argv = build_tunnel_command("example.com", ssh_user="ubuntu", remote_port=11434)
    assert argv[0] == "ssh"
    assert "11434:127.0.0.1:11434" in argv
    assert "ubuntu@example.com" in argv
    with pytest.raises(ValueError):
        build_tunnel_command("host; rm -rf /")
    with pytest.raises(ValueError):
        build_tunnel_command("ok-host", local_port=70000)
