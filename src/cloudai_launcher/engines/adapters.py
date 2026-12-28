"""Concrete inference engines.

Summary of the research (2026-12-28, RESEARCH.md):
- Ollama: simplest headless path; GGUF; OpenAI-compatible /v1 subset +
  Anthropic Messages route in recent versions. NO built-in authentication:
  bind to 127.0.0.1 and reach it only via SSH tunnel or our authenticated
  proxy. Never expose :11434 publicly (thousands of exposed instances were
  found in 2026 leak scans, some still on old CVEs).
- vLLM: production serving (PagedAttention, continuous batching); prefers
  FP16/FP8/AWQ/GPTQ (GGUF supported via --quantization in recent builds);
  --api-key built in; tool calling needs --enable-auto-tool-choice and the
  model-specific --tool-call-parser.
- llama.cpp (llama-server): broadest hardware incl. CPU-only; GGUF;
  OpenAI + Anthropic compatible routes; --jinja enables tool calling;
  --api-key supported.
- SGLang: RadixAttention/prefix caching, strong for agentic prefix-heavy
  workloads; FP8/AWQ/W4A8; --api-keys; tool parser flags per model family.
- LM Studio: as of 0.4.x there IS a supported headless mode -- the `llmster`
  daemon (`curl -fsSL https://lmstudio.ai/install.sh | bash`, then
  `lms daemon up`, `lms get <model>`, `lms server start`). It is still the
  least "server-native" option (JIT loading means /v1/models behaviour
  depends on a toggle; models auto-unload when idle), so we ship it as
  EXPERIMENTAL remote commands, not the default.
- LocalAI: OpenAI-compatible, multi-backend; not in the MVP default path.
"""
from __future__ import annotations

import re
import shlex

from ..errors import UnsafeRemoteInput
from ..models_registry import ModelInfo
from .base import EngineInfo, InferenceEngine

#: Remote destination paths keep `~` expansion working by rejecting shell
#: metacharacters outright instead of quoting (quoted `~` would no longer
#: expand on the remote). Segments must be metacharacter-free; `..` is
#: refused to keep the destination inside the chosen root (audit P2-2).
_REMOTE_PATH_RE = re.compile(r"^[~A-Za-z0-9/][A-Za-z0-9._+@:/-]*$")


def _safe_remote_path(path: str) -> str:
    if not _REMOTE_PATH_RE.fullmatch(path) or ".." in path.split("/"):
        raise UnsafeRemoteInput(
            f"unsafe remote path {path!r}: use '~'/'~/name' or an absolute "
            "path of letters, digits, '.', '_', '-', '+', '@', ':' or '/' "
            "(no spaces or shell metacharacters)")
    return path


class OllamaEngine(InferenceEngine):
    name = "ollama"
    info = EngineInfo(
        name="ollama", display_name="Ollama", headless_linux=True,
        default_port=11434, model_formats="GGUF (via ollama pull)",
        auth="NONE built in -- bind 127.0.0.1 + SSH tunnel / proxy only",
        apis="OpenAI-compatible /v1 (subset) + native /api; recent versions "
             "also serve Anthropic Messages",
        architectures=("x86_64", "arm64"),
        notes="MVP default: one-command install, automatic GPU placement, "
              "model downloads stay on the remote disk. INFO: Ollama also "
              "offers cloud models run by Ollama itself -- this launcher "
              "only ever pulls models onto YOUR remote machine.",
    )

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        tag = shlex.quote(model.ollama_tag or model.hf_id)
        return [
            "curl -fsSL https://ollama.com/install.sh | sh",
            f"ollama pull {tag}   # downloads to the REMOTE model store",
            "ollama list",
        ]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        # Ollama has no --api-key flag; the systemd unit in remote/ sets
        # OLLAMA_HOST=127.0.0.1:11434. Auth is enforced by the tunnel/proxy.
        return ("systemctl enable --now ollama  "
                "# unit sets OLLAMA_HOST=127.0.0.1:11434 (localhost only)")

    def version_command(self) -> str:
        return "ollama --version"

    def stop_command(self) -> str:
        return "systemctl stop ollama 2>/dev/null || pkill -f 'ollama serve' 2>/dev/null || true"

    def restart_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return "systemctl restart ollama 2>/dev/null || systemctl enable --now ollama"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return "ollama list"  # base_dir unused: ollama owns its store

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        return f"ollama rm {shlex.quote(model_key)}"

    def model_key(self, model: ModelInfo) -> str:
        return model.ollama_tag or model.hf_id

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        # OLLAMA_MODELS redirects the store (e.g. onto a persistent volume
        # mount) -- the weights still land on the REMOTE machine only.
        prefix = f"OLLAMA_MODELS={_safe_remote_path(dest_dir)} " if dest_dir else ""
        return f"{prefix}ollama pull {shlex.quote(self.model_key(model))}"

    def logs_command(self, lines: int = 100) -> str:
        return f"journalctl -u ollama --no-pager -n {lines} 2>/dev/null || journalctl --no-pager -n {lines}"


class VllmEngine(InferenceEngine):
    name = "vllm"
    info = EngineInfo(
        name="vllm", display_name="vLLM", headless_linux=True,
        default_port=8000, model_formats="FP16/BF16, FP8, AWQ, GPTQ, INT8 "
                                          "(GGUF in recent builds)",
        auth="--api-key supported",
        apis="OpenAI-compatible + Anthropic Messages + Responses in recent "
             "versions",
        architectures=("x86_64", "arm64"),
        notes="ARM64: official aarch64 wheels/images since v0.10.2 "
              "(CPU wheels exist); ARM GPU serving is newer/less "
              "battle-tested than x86_64. "
              "Best throughput under concurrency (PagedAttention). Tool "
              "calls need --enable-auto-tool-choice --tool-call-parser "
              "<family> (e.g. qwen3_coder for Qwen3-Coder).",
    )

    TOOL_PARSERS = {"qwen3-coder": "qwen3_coder", "qwen2.5-coder": "hermes",
                    "devstral": "mistral", "gpt-oss": "openai"}

    def _parser(self, model: ModelInfo) -> str:
        for key, parser in self.TOOL_PARSERS.items():
            if key in model.model_id:
                return parser
        return "hermes"

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        return [
            "python3 -m venv /opt/vllm 2>/dev/null || true",
            "/opt/vllm/bin/pip install --upgrade pip vllm",
            f"# model download (remote only): snapshot_download('{model.hf_id}') via huggingface-cli",
            f"huggingface-cli download {shlex.quote(model.hf_id)}",
        ]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return (
            f"vllm serve {shlex.quote(model.hf_id)} --host 127.0.0.1 --port 8000 "
            f"--api-key ${api_key_env} "
            "--enable-auto-tool-choice "
            f"--tool-call-parser {self._parser(model)} "
            "--max-model-len 32768"
        )

    def version_command(self) -> str:
        return "vllm --version"

    def stop_command(self) -> str:
        return "pkill -f 'vllm serve' 2>/dev/null || true"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return (f"ls -1 {_safe_remote_path(base_dir or '~/cloudforge-models')} "
                "2>/dev/null || true")

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        dest = _safe_remote_path(dest_dir or "~/cloudforge-models")
        return f"rm -rf {dest}/{shlex.quote(model_key)}"

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return f"huggingface-cli download {shlex.quote(model.hf_id)} --local-dir {dest}"

    def checksum_command(self, model: ModelInfo, dest_dir: str | None = None) -> str | None:
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return f"find {dest} -name '*.safetensors' -print -quit | xargs -r sha256sum"


class LlamaCppEngine(InferenceEngine):
    name = "llama.cpp (llama-server)"
    info = EngineInfo(
        name="llama.cpp", display_name="llama.cpp / llama-server",
        headless_linux=True, default_port=8080,
        model_formats="GGUF",
        auth="--api-key supported",
        apis="OpenAI-compatible (/v1/chat/completions, /v1/responses) + "
             "Anthropic Messages (/v1/messages)",
        architectures=("x86_64", "arm64"),
        notes="Lightweight (~tens of MB), runs CPU-only too. Tool calling "
              "needs --jinja. Great for free-tier ARM CPUs and odd GPUs.",
    )

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        repo = shlex.quote(model.gguf_hf_id or model.hf_id)
        return [
            "sudo apt-get update && sudo apt-get install -y git build-essential curl",
            "git clone https://github.com/ggml-org/llama.cpp ~/llama.cpp",
            "cmake -B ~/llama.cpp/build -DGGUF_METAL=OFF -DCMAKE_BUILD_TYPE=Release ~/llama.cpp "
            "&& cmake --build ~/llama.cpp/build --config Release -j",
            f"huggingface-cli download {repo} --local-dir ~/models "
            "# then set LLAMA_MODEL_PATH to the exact .gguf file for the chosen quant",
        ]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return (
            "~/llama.cpp/build/bin/llama-server -m \"$LLAMA_MODEL_PATH\" "
            "--host 127.0.0.1 --port 8080 --api-key $%s --jinja "
            "-c 32768" % api_key_env
        )

    def version_command(self) -> str:
        return "~/llama.cpp/build/bin/llama-server --version"

    def stop_command(self) -> str:
        return "pkill -f llama-server 2>/dev/null || true"

    def _gguf_pattern(self, model: ModelInfo) -> str:
        return f"*{model.default_quant}*.gguf"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return (f"ls -1 {_safe_remote_path(base_dir or '~/cloudforge-models')} "
                "2>/dev/null || true")

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        dest = _safe_remote_path(dest_dir or "~/cloudforge-models")
        return f"rm -rf {dest}/{shlex.quote(model_key)}"

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        repo = shlex.quote(model.gguf_hf_id or model.hf_id)
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return (f"huggingface-cli download {repo} --local-dir {dest} "
                f'--include "{self._gguf_pattern(model)}"')

    def checksum_command(self, model: ModelInfo, dest_dir: str | None = None) -> str | None:
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return f'sha256sum {dest}/{self._gguf_pattern(model)} 2>/dev/null | head -n 1'


class SglangEngine(InferenceEngine):
    name = "sglang"
    info = EngineInfo(
        name="sglang", display_name="SGLang", headless_linux=True,
        default_port=30000, model_formats="FP8, FP16/BF16, AWQ, W4A8",
        auth="--api-keys supported",
        apis="OpenAI-compatible /v1/*",
        notes="ARM64: experimental/upstream-limited -- treat as x86_64 "
              "only unless you verify an ARM build. "
              "RadixAttention prefix caching shines for agentic loops that "
              "replay long prefixes. Smaller ecosystem/docs than vLLM.",
    )

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        return [
            "pip install --user 'sglang[all]'",
            f"huggingface-cli download {shlex.quote(model.hf_id)}",
        ]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return (
            f"python3 -m sglang.launch_server --model-path {shlex.quote(model.hf_id)} "
            "--host 127.0.0.1 --port 30000 "
            f"--api-keys ${api_key_env} "
            "--tool-call-parser qwen25"  # adjust per model family card
        )

    def version_command(self) -> str:
        return 'python3 -c "import sglang; print(sglang.__version__)"'

    def stop_command(self) -> str:
        return "pkill -f sglang.launch_server 2>/dev/null || true"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return (f"ls -1 {_safe_remote_path(base_dir or '~/cloudforge-models')} "
                "2>/dev/null || true")

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        dest = _safe_remote_path(dest_dir or "~/cloudforge-models")
        return f"rm -rf {dest}/{shlex.quote(model_key)}"

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return f"huggingface-cli download {shlex.quote(model.hf_id)} --local-dir {dest}"

    def checksum_command(self, model: ModelInfo, dest_dir: str | None = None) -> str | None:
        dest = _safe_remote_path(dest_dir or f"~/cloudforge-models/{model.model_id}")
        return f"find {dest} -name '*.safetensors' -print -quit | xargs -r sha256sum"


class LmStudioEngine(InferenceEngine):
    name = "lmstudio"
    info = EngineInfo(
        name="lmstudio", display_name="LM Studio (llmster headless)",
        headless_linux=True, default_port=1234,
        model_formats="GGUF (and MLX on Apple silicon)",
        auth="Permission keys / API token in server settings",
        apis="OpenAI-compatible + Anthropic-compatible + native REST",
        notes="ARM64 Linux llmster builds are NOT verified (tested "
              "builds are x86_64/AVX2) -- do not plan an ARM deployment "
              "around it. "
              "EXPERIMENTAL for servers. llmster daemon: lms daemon up; "
              "lms get <model>; lms server start. JIT loading ON makes "
              "/v1/models list all downloaded models and auto-unload idle "
              "models; OFF lists only loaded models. Do not --bind 0.0.0.0 "
              "without enabling auth.",
    )

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        return [
            "curl -fsSL https://lmstudio.ai/install.sh | bash",
            "lms daemon up",
            f"lms get {shlex.quote(model.hf_id)}   # downloads to the REMOTE machine",
        ]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return "lms server start --port 1234  # binds 127.0.0.1 by default"

    def version_command(self) -> str:
        return "lms --version"

    def stop_command(self) -> str:
        return "lms server stop 2>/dev/null || true"

    def list_models_command(self, base_dir: str | None = None) -> str:
        return "lms ls"  # base_dir unused: llmster owns its store

    def remove_model_command(self, model_key: str, dest_dir: str | None = None) -> str:
        # llmster manages the files itself; `lms unload` removes the model
        # from memory/registry. Any on-disk cleanup is LM Studio's own.
        return f"lms unload {shlex.quote(model_key)} 2>/dev/null || true"

    def download_command(self, model: ModelInfo, dest_dir: str | None = None) -> str:
        # dest_dir is ignored: llmster owns its model store on the remote.
        return f"lms get {shlex.quote(model.hf_id)}   # downloads to the REMOTE machine"


class MockEngine(InferenceEngine):
    name = "mock"
    info = EngineInfo(
        name="mock", display_name="Mock inference server (local test double)",
        headless_linux=False, default_port=11435, model_formats="n/a",
        auth="optional bearer token (for tests)",
        apis="/v1/models, /v1/chat/completions, /v1/responses , /v1/messages (minimal)",
        architectures=("any",),
        notes="Deterministic local fake used ONLY for offline tests/demos. "
              "It is not a model. See cloudai_launcher/mock_server.py.",
    )

    def remote_install_commands(self, model: ModelInfo) -> list[str]:
        return ["# mock engine: nothing to install; run `cloudai serve-mock` locally"]

    def serve_command(self, model: ModelInfo, api_key_env: str = "CLOUDAI_API_KEY") -> str:
        return "cloudai serve-mock --port 11435"


ENGINES: dict[str, InferenceEngine] = {
    "ollama": OllamaEngine(),
    "vllm": VllmEngine(),
    "llama.cpp": LlamaCppEngine(),
    "sglang": SglangEngine(),
    "lmstudio": LmStudioEngine(),
    "mock": MockEngine(),
}


def get_engine(name: str) -> InferenceEngine:
    key = name.lower()
    if key not in ENGINES:
        raise ValueError(
            f"Unknown engine {name!r}. Choose one of: {', '.join(ENGINES)}"
        )
    return ENGINES[key]


def recommend_engine(model: ModelInfo, has_gpu: bool = True) -> str:
    for preferred in model.preferred_engines:
        if preferred in ENGINES:
            return preferred
    return "ollama"


def engines_supporting(arch: str) -> list[str]:
    """Engine names whose declared architectures include `arch` (or any)."""
    if not arch:
        return list(ENGINES)
    return [name for name, engine in ENGINES.items()
            if engine.supports_arch(arch)]
