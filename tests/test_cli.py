import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args, cwd=None):
    import os

    env = dict(os.environ)
    env.update({"PYTHONPATH": str(ROOT / "src"), "HOME": str(ROOT),
                "PYTHONIOENCODING": "utf-8"})
    # Windows Path.home() reads USERPROFILE, not HOME.
    env.setdefault("USERPROFILE", str(ROOT))
    env["USERPROFILE"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "cloudai_launcher", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=cwd or ROOT, env=env, timeout=60,
    )


def test_cli_providers_and_models():
    out = run_cli("providers")
    assert out.returncode == 0
    assert "RunPod" in out.stdout and "Oracle" in out.stdout
    out = run_cli("models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "48")
    assert out.returncode == 0, out.stdout + out.stderr
    out = run_cli("models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "8")
    assert out.returncode == 2


def test_cli_wizard_has_plain_flag():
    out = run_cli("wizard", "--help")
    assert out.returncode == 0
    assert "--plain" in out.stdout


def test_cli_doctor_and_engines():
    out = run_cli("doctor")
    assert out.returncode == 0
    assert "provider:mock" in out.stdout
    out = run_cli("engines")
    assert "LM Studio" in out.stdout and "Ollama" in out.stdout


def test_cli_agents_configure_does_not_crash(tmp_path):
    """Regression: `agents configure` used args the parser never defined
    (config_dir / local_port) and passed local_port to adapters that do not
    accept it -- AttributeError/TypeError on first real use."""
    import os

    # OPENCODE_CONFIG is honoured before any HOME/XDG resolution, which makes
    # the target path identical on Linux/macOS/Windows (Path.home() differs).
    cfg = tmp_path / "opencode.json"
    env = dict(os.environ)
    env.update({"PYTHONPATH": str(ROOT / "src"),
                "HOME": str(tmp_path),
                "USERPROFILE": str(tmp_path),
                "OPENCODE_CONFIG": str(cfg),
                "CLOUDAI_CONFIG_DIR": str(tmp_path / "cfg"),
                "PYTHONIOENCODING": "utf-8"})
    out = subprocess.run(
        [sys.executable, "-m", "cloudai_launcher", "agents", "configure", "opencode",
         "--base-url", "http://127.0.0.1:11434/v1",
         "--model", "qwen3-coder-30b-a3b-q4_k_m"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=tmp_path, env=env, timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "changed=True" in out.stdout
    assert cfg.is_file()
    text = cfg.read_text(encoding="utf-8")
    # Phase 4 (V2): credential is the env-var NAME in `env: [...]`, never a literal secret.
    data = json.loads(text)
    assert data["providers"]["astra-cloud"]["env"] == ["ASTRA_CLOUD_API_KEY"]
    assert "your-local-proxy" not in text


def test_cli_init_mock_dry_run(tmp_path):
    out = run_cli("init", "--provider", "mock", "--dry-run",
                  "--config-dir", str(tmp_path / "cfg"),
                  "--output-dir", str(tmp_path / "gen"))
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "gen" / "remote-setup.sh").is_file()
