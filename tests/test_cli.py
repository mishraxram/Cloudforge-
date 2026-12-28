import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "cloudai_launcher", *args],
        capture_output=True, text=True, cwd=cwd or ROOT,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONPATH": str(ROOT / "src"),
             "HOME": str(ROOT)},
        timeout=60,
    )


def test_cli_providers_and_models():
    out = run_cli("providers")
    assert out.returncode == 0
    assert "RunPod" in out.stdout and "Oracle" in out.stdout
    out = run_cli("models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "48")
    assert out.returncode == 0, out.stdout + out.stderr
    out = run_cli("models", "check", "qwen3-coder-30b-a3b-q4_k_m", "--vram", "8")
    assert out.returncode == 2


def test_cli_doctor_and_engines():
    out = run_cli("doctor")
    assert out.returncode == 0
    assert "provider:mock" in out.stdout
    out = run_cli("engines")
    assert "LM Studio" in out.stdout and "Ollama" in out.stdout


def test_cli_init_mock_dry_run(tmp_path):
    out = run_cli("init", "--provider", "mock", "--dry-run",
                  "--config-dir", str(tmp_path / "cfg"),
                  "--output-dir", str(tmp_path / "gen"))
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "gen" / "remote-setup.sh").is_file()
