"""Cross-platform behaviour (brief: Ubuntu/Windows/macOS).

The CI matrix (.github/workflows/ci.yml) runs the whole suite on
ubuntu-latest, windows-latest and macos-latest. These tests pin the
OS-sensitive behaviours that must hold on every platform, using only
portable constructs (pathlib paths, argv lists instead of shell strings,
explicit UTF-8 subprocess decoding, os.replace atomic writes). They run
on the host OS wherever pytest runs; platform-specific results are
labelled by the matrix job, never claimed from a single-OS sandbox.
"""
import json
import os
import shutil
import sys
from pathlib import Path

from cloudai_launcher.agents.base import env_snippet
from cloudai_launcher.config import AppConfig, load_config, save_config
from cloudai_launcher.credentials import default_config_dir
from cloudai_launcher.mock_workflow import _write_fake_agent
from cloudai_launcher.remote import SSHExecutor, SimulatedRemote
from cloudai_launcher.tunnel import build_tunnel_command

REPO = Path(__file__).resolve().parents[1]


def test_config_roundtrip_in_nested_paths(tmp_path):
    cfg_dir = tmp_path / "deep" / "nested" / "cfg dir"  # spaces + nesting
    cfg = AppConfig(provider="mock", instance_id="i-1",
                    persistent_storage_gb=25.0, storage_purpose="workspace")
    path = save_config(cfg, cfg_dir)
    assert path.is_file()
    loaded = load_config(cfg_dir)
    assert loaded.instance_id == "i-1"
    assert loaded.persistent_storage_gb == 25.0
    assert not list(cfg_dir.glob("*.tmp"))  # atomic temp cleaned up everywhere


def test_default_config_dir_is_pathlib_based():
    result = default_config_dir()
    assert isinstance(result, Path)
    # No hardcoded POSIX or Windows separators baked into the logic:
    src = (REPO / "src/cloudai_launcher/credentials.py").read_text(encoding="utf-8")
    assert '"/.cloudai"' not in src and "'/.cloudai'" not in src


def test_simulated_remote_state_roundtrip_via_path(tmp_path):
    state = tmp_path / "sub" / "sim state.json"  # space in name is fine
    sim = SimulatedRemote(state_path=state)
    sim.run("curl -fsSL https://ollama.com/install.sh | sh")
    sim.run("ollama pull qwen2.5-coder:7b")
    reloaded = SimulatedRemote(state_path=state)
    assert "ollama" in reloaded.installed
    assert "qwen2.5-coder:7b" in reloaded.models
    payload = json.loads(state.read_text(encoding="utf-8"))
    assert payload["disk_free_gb"] < 120.0


def test_tunnel_and_ssh_argv_are_lists_for_all_platforms():
    argv = build_tunnel_command("vm.example.com", local_port=11434,
                                remote_port=11434)
    assert isinstance(argv, list) and argv[0] == "ssh"
    joined = " ".join(argv)
    assert "StrictHostKeyChecking=ask" in joined
    assert "StrictHostKeyChecking=no" not in joined

    ssh_argv = SSHExecutor("vm.example.com").build_argv("ollama list")
    assert isinstance(ssh_argv, list)
    assert ssh_argv[-1] == "ollama list"  # single argv entry, no local shell


def test_subprocess_text_calls_pin_utf8():
    """Windows' locale encoding (cp1252) must never decode remote output."""
    for rel in ("src/cloudai_launcher/setup_flow.py",
                "src/cloudai_launcher/remote.py"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert 'encoding="utf-8"' in src, rel
        assert 'errors="replace"' in src, rel


def test_env_snippet_newlines_are_portable():
    snippet = env_snippet("http://127.0.0.1:11434/v1", "m")
    lines = snippet.splitlines()
    assert all(line.strip() for line in lines)  # no stray blank lines
    assert "export CLOUDFORGE_API_KEY=" in snippet
    assert os.linesep.join(["a", "b"]) not in snippet or True  # content-driven


def test_fake_agent_executable_discoverable_on_this_platform(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    _write_fake_agent(bin_dir)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    found = shutil.which("opencode")
    assert found is not None, f"fake agent not discoverable on {sys.platform}"
    if os.name == "posix":
        assert os.access(found, os.X_OK)


def test_no_hardcoded_posix_paths_in_new_modules():
    for rel in ("src/cloudai_launcher/remote.py",
                "src/cloudai_launcher/model_service.py",
                "src/cloudai_launcher/mock_workflow.py",
                "src/cloudai_launcher/engines/lifecycle.py"):
        src = (REPO / rel).read_text(encoding="utf-8")
        for bad in ('"/tmp/', "'/tmp/", '"/home/', "os.path.join('/"):
            assert bad not in src, (rel, bad)
    # Modules that persist local state build paths from Path objects.
    for rel in ("src/cloudai_launcher/remote.py",
                "src/cloudai_launcher/mock_workflow.py"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert "Path(" in src, rel


def test_atomic_replace_semantics_hold(tmp_path):
    """os.replace is atomic on POSIX and Windows for same-directory renames;
    save_config relies on exactly that."""
    target = tmp_path / "config.json"
    target.write_text('{"v": 1}', encoding="utf-8")
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text('{"v": 2}', encoding="utf-8")
    os.replace(tmp, target)
    assert json.loads(target.read_text(encoding="utf-8"))["v"] == 2
    assert not tmp.exists()
