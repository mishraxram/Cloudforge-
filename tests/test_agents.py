import json

from cloudai_launcher.agents.aider import AiderAgent
from cloudai_launcher.agents.claude_code import ClaudeCodeAgent, anthropic_origin
from cloudai_launcher.agents.codex import CodexAgent
from cloudai_launcher.agents.opencode import OpenCodeAgent
from cloudai_launcher.agents.continue_adapter import ContinueAgent

BASE = "http://127.0.0.1:4000/v1"
MODEL = "qwen3-coder:30b"


def test_opencode_merges_preserves_and_never_writes_secret(tmp_path):
    path = tmp_path / "opencode.json"
    path.write_text(json.dumps({
        "provider": {"other": {"npm": "@ai-sdk/openai-compatible"}},
        "model": "other/some-model",
        "theme": "dark",
    }))
    agent = OpenCodeAgent(config_path=path)
    res = agent.configure(base_url=BASE, model_id=MODEL)
    assert res.changed and res.backup_path
    data = json.loads(path.read_text())
    assert data["theme"] == "dark"
    # Phase 4: V1 input migrated to V2 shape; foreign provider preserved.
    assert "provider" not in data
    assert data["providers"]["other"]["package"] == "@opencode/ai/providers/openai-compatible"
    block = data["providers"]["astra-cloud"]
    assert block["package"] == "@opencode/ai/providers/openai-compatible"
    assert block["settings"]["baseURL"] == BASE
    assert block["env"] == ["CLOUDFORGE_API_KEY"]  # new writes prefer the CloudForge name
    assert "options" not in block and "npm" not in block  # no V1 keys in our block
    assert "your-local-proxy" not in path.read_text()  # no literal secret
    assert data["model"] == "other/some-model"  # preserved without force
    res2 = agent.configure(base_url=BASE, model_id=MODEL, force_model=True)
    assert json.loads(path.read_text())["model"] == f"astra-cloud/{MODEL}"


def test_opencode_refuses_invalid_existing_json(tmp_path):
    path = tmp_path / "opencode.json"
    path.write_text("{not json")
    res = OpenCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    assert not res.changed
    assert path.read_text() == "{not json"


def test_aider_prefix_and_preservation(tmp_path):
    path = tmp_path / ".aider.conf.yml"
    path.write_text("model: gpt-4o\nread: README.md\n")
    res = AiderAgent(project_dir=tmp_path).configure(base_url=BASE, model_id=MODEL)
    text = path.read_text()
    assert res.backup_path
    assert "model: openai/qwen3-coder:30b" in text
    assert f"openai-api-base: {BASE}" in text
    assert "read: README.md" in text


def test_codex_block_and_provider_preservation(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('model_provider = "openai"\nmodel = "gpt-x"\n')
    res = CodexAgent(config_path=path).configure(base_url=BASE, model_id="some-model")
    text = path.read_text()
    assert res.backup_path
    assert "[model_providers.astra-cloud]" in text
    assert 'wire_api = "responses"' in text
    assert 'env_key = "CLOUDFORGE_API_KEY"' in text
    # existing default provider preserved unless forced
    assert 'model_provider = "openai"' in text
    assert any("prerequisite" in w or "Responses" in w for w in res.warnings)


def test_codex_creates_top_level_keys_before_tables(tmp_path):
    path = tmp_path / "config.toml"
    res = CodexAgent(config_path=path).configure(base_url=BASE, model_id="m1")
    text = path.read_text()
    assert text.index('model_provider = "astra-cloud"') < text.index("[model_providers")
    assert res.changed


def test_claude_code_default_writes_nothing_and_strips_v1(tmp_path):
    path = tmp_path / "settings.json"
    res = ClaudeCodeAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    assert not res.changed
    assert not path.exists()
    assert "ANTHROPIC_BASE_URL='http://127.0.0.1:4000'" in res.env_snippet
    assert anthropic_origin("https://host/v1") == "https://host"


def test_continue_snippet_mode_without_existing_config(tmp_path):
    path = tmp_path / ".continue" / "config.yaml"
    res = ContinueAgent(config_path=path).configure(base_url=BASE, model_id=MODEL)
    snippet = (tmp_path / ".continue" / "config.yaml.cloudai-snippet.yaml").read_text()
    assert "provider: openai" in snippet
    assert f"apiBase: {BASE}" in snippet
    assert "CLOUDFORGE_API_KEY" in snippet  # new writes use preferred name
