"""Curated model catalog + Hugging Face search + VRAM estimation.

VRAM math (documented so users can sanity-check it):
  weights_gb      = on-disk size of the chosen quantization
  kv_cache_gb     = kv_bytes_per_token * context_tokens / 1e9
  required_vram   = weights_gb * 1.15 (runtime/fragmentation headroom)
                    + kv_cache_gb + 1.0 GB runtime overhead
KV cache is the usual surprise: a 256K context window on the model card is a
ceiling, not a free lunch -- at 64K context Qwen3-Coder-30B's KV cache alone
is ~6.4 GB. The catalog therefore checks at a *stated* context length
(default 32K, a realistic coding-agent session), not the marketing maximum.

Catalog facts checked 2026-12-28 (see RESEARCH.md). Quant sizes are the
published GGUF/Q4 sizes; always re-check the exact repo/revision you pull,
and pin a revision for anything important.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .errors import InvalidModelId

GB = 1e9

#: Conservative model-id grammar: Hugging Face `owner/name`, an optional
#: ollama-style `:tag`, letters/digits/`.`/`_`/`-`/`/`/`:` only. Anything a
#: remote shell could interpret (`; | $ & quotes spaces ..`) is rejected
#: before any command is built (audit P2-2).
_MODEL_ID_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}"           # name (or owner)
    r"(/[A-Za-z0-9][A-Za-z0-9._-]{0,80})?"       # optional /name
    r"(:[A-Za-z0-9][A-Za-z0-9._-]{0,80})?")      # optional :tag


@dataclass
class ModelInfo:
    model_id: str                 # id used in API requests to the engine
    hf_id: str                    # Hugging Face repo id (may be gated)
    name: str
    family: str
    params_b: float
    active_params_b: float | None
    context_tokens: int
    license: str
    tags: list[str]               # coding / reasoning / general / agentic
    # quantization -> on-disk weights size in GB
    quant_sizes_gb: dict[str, float]
    default_quant: str = "Q4_K_M"
    ollama_tag: str | None = None
    gguf_hf_id: str | None = None  # repo to download GGUF from for llama.cpp
    preferred_engines: tuple[str, ...] = ("ollama",)
    tool_calling: bool = True
    kv_bytes_per_token: int = 98_304  # Qwen3-Coder-30B class default; per-model below
    notes: str = ""
    gated: bool = False

    def weights_gb(self, quant: str | None = None) -> float:
        quant = quant or self.default_quant
        if quant in self.quant_sizes_gb:
            return self.quant_sizes_gb[quant]
        # Rough fallback: scale from the default quant by bits-per-weight.
        bits = {"Q2_K": 2.6, "Q3_K_M": 3.9, "Q4_K_M": 4.8, "Q5_K_M": 5.7,
                "Q6_K": 6.6, "Q8_0": 8.5, "FP16": 16.0, "BF16": 16.0,
                "AWQ": 4.5, "FP8": 8.5}
        default_bits = 4.8
        base = self.quant_sizes_gb[self.default_quant]
        return base * bits.get(quant, default_bits) / default_bits

    def required_vram_gb(self, quant: str | None = None,
                         context_tokens: int | None = None) -> float:
        ctx = context_tokens or 32_768
        weights = self.weights_gb(quant)
        kv = self.kv_bytes_per_token * ctx / GB
        return weights * 1.15 + kv + 1.0

    def required_disk_gb(self, quant: str | None = None) -> float:
        # Weights + a little room for partial downloads / cache.
        return self.weights_gb(quant) * 1.15 + 1.0


# --- Curated catalog ---------------------------------------------------------
# kv_bytes/token = 2 * layers * kv_heads * head_dim * 2 bytes (fp16 KV).
CATALOG: list[ModelInfo] = [
    ModelInfo(
        model_id="qwen3-coder-30b-a3b-q4_k_m",
        hf_id="Qwen/Qwen3-Coder-30B-A3B-Instruct",
        gguf_hf_id="unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF",
        name="Qwen3-Coder 30B-A3B Instruct",
        family="Qwen3-Coder", params_b=30.5, active_params_b=3.3,
        context_tokens=262_144, license="Apache-2.0",
        tags=["coding", "agentic"],
        quant_sizes_gb={"Q4_K_M": 17.28, "Q5_K_M": 21.7, "Q8_0": 30.25, "FP16": 61.1},
        ollama_tag="qwen3-coder:30b",
        preferred_engines=("ollama", "vllm", "llama.cpp", "sglang"),
        kv_bytes_per_token=98_304,
        notes="MoE flagship for a single 24 GB GPU at Q4_K_M with <=16K "
              "context (at 32K it needs ~24 GB incl. KV cache -- borderline: "
              "drop context or use Q3_K_M). Non-thinking "
              "mode only. Card recommends temp 0.7/top_p 0.8/top_k 20, rep-pen "
              "1.05. For vLLM/SGLang use a tool-call parser build "
              "(vLLM>=0.15 / SGLang>=0.5.8 with qwen3_coder parser).",
    ),
    ModelInfo(
        model_id="qwen2.5-coder-32b-q4_k_m",
        hf_id="Qwen/Qwen2.5-Coder-32B-Instruct",
        gguf_hf_id="Qwen/Qwen2.5-Coder-32B-Instruct-GGUF",
        name="Qwen2.5-Coder 32B Instruct (dense)",
        family="Qwen2.5-Coder", params_b=32.0, active_params_b=None,
        context_tokens=131_072, license="Apache-2.0",
        tags=["coding"],
        quant_sizes_gb={"Q4_K_M": 19.0, "Q8_0": 34.0},
        ollama_tag="qwen2.5-coder:32b",
        preferred_engines=("ollama", "llama.cpp"),
        kv_bytes_per_token=163_840,
        notes="Dense alternative to the MoE above; steadier on small "
              "contexts, heavier KV cache per token.",
    ),
    ModelInfo(
        model_id="qwen2.5-coder-14b-q4_k_m",
        hf_id="Qwen/Qwen2.5-Coder-14B-Instruct",
        gguf_hf_id="Qwen/Qwen2.5-Coder-14B-Instruct-GGUF",
        name="Qwen2.5-Coder 14B Instruct",
        family="Qwen2.5-Coder", params_b=14.0, active_params_b=None,
        context_tokens=131_072, license="Apache-2.0",
        tags=["coding", "general"],
        quant_sizes_gb={"Q4_K_M": 9.0, "Q8_0": 15.0},
        ollama_tag="qwen2.5-coder:14b",
        preferred_engines=("ollama", "llama.cpp", "vllm"),
        kv_bytes_per_token=126_976,
        notes="Fits 16 GB GPUs (e.g. T4/L4 at short context) and CPU RAM "
              "on free-tier ARM machines at reduced speed.",
    ),
    ModelInfo(
        model_id="qwen2.5-coder-7b-q4_k_m",
        hf_id="Qwen/Qwen2.5-Coder-7B-Instruct",
        gguf_hf_id="Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
        name="Qwen2.5-Coder 7B Instruct",
        family="Qwen2.5-Coder", params_b=7.0, active_params_b=None,
        context_tokens=131_072, license="Apache-2.0",
        tags=["coding", "general"],
        quant_sizes_gb={"Q4_K_M": 4.7, "Q8_0": 8.1},
        ollama_tag="qwen2.5-coder:7b",
        preferred_engines=("ollama", "llama.cpp"),
        kv_bytes_per_token=57_344,
        notes="Starter model: runs CPU-only on a 12 GB free-tier ARM VM "
              "(slow) or any small GPU. Good for smoke-testing the pipeline.",
    ),
    ModelInfo(
        model_id="devstral-small-2-24b-q4_k_m",
        hf_id="mistralai/Devstral-Small-2-24B-Instruct-2512",
        gguf_hf_id="unsloth/Devstral-Small-2-24B-Instruct-2512-GGUF",
        name="Devstral Small 2 (24B)",
        family="Mistral/Devstral", params_b=24.0, active_params_b=None,
        context_tokens=262_144, license="Apache-2.0",
        tags=["coding", "agentic"],
        quant_sizes_gb={"Q4_K_M": 14.0, "Q8_0": 24.5},
        ollama_tag="devstral-small-2",
        preferred_engines=("ollama", "vllm", "llama.cpp"),
        kv_bytes_per_token=163_840,
        notes="Mistral's agentic-coding specialist (Dec 2025): 24B dense, "
              "256K context, SWE-bench Verified 68.0% per its card, Apache "
              "2.0. Fits a single 24 GB GPU at Q4 (card says 'one RTX 4090 "
              "or a 32 GB Mac'). No FIM in this release. Older "
              "'Devstral-Small-2505' (modified license) is a different "
              "artifact -- the catalog id below still resolves here only via "
              "the exact new id.",
    ),
    ModelInfo(
        model_id="qwen3-coder-next-q4_k_m",
        hf_id="Qwen/Qwen3-Coder-Next",
        gguf_hf_id="unsloth/Qwen3-Coder-Next-GGUF",
        name="Qwen3-Coder-Next (80B/3B MoE)",
        family="Qwen3-Coder", params_b=80.0, active_params_b=3.0,
        context_tokens=262_144, license="Apache-2.0",
        tags=["coding", "agentic"],
        quant_sizes_gb={"Q4_K_M": 44.0, "Q8_0": 80.0},
        ollama_tag="qwen3-coder-next",
        preferred_engines=("ollama", "vllm", "sglang", "llama.cpp"),
        kv_bytes_per_token=24_576,
        notes="Feb 2026 follow-up to the 30B-A3B: 80B total / 3B active, "
              "SWE-bench Verified 70.6% (card-stated), Apache 2.0. Needs a "
              "48 GB-class GPU (L40S/A40/RTX 6000 Ada) at Q4_K_M. Tiny KV "
              "cache per token (GQA) means long contexts are cheap -- the "
              "weights, not the cache, are the constraint here.",
    ),
    ModelInfo(
        model_id="deepseek-r1-distill-qwen-32b-q4_k_m",
        hf_id="deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
        gguf_hf_id="unsloth/DeepSeek-R1-Distill-Qwen-32B-GGUF",
        name="DeepSeek-R1-Distill-Qwen 32B",
        family="DeepSeek-R1-Distill", params_b=32.0, active_params_b=None,
        context_tokens=131_072, license="MIT (DeepSeek) / Qwen base terms -- check repo",
        tags=["reasoning", "coding"],
        quant_sizes_gb={"Q4_K_M": 19.0, "Q8_0": 34.0},
        ollama_tag="deepseek-r1:32b",
        preferred_engines=("ollama", "llama.cpp"),
        kv_bytes_per_token=163_840,
        notes="Reasoning (chain-of-thought) model; slower time-to-first-token "
              "and verbose by design. Not the fastest pick for interactive "
              "agentic coding loops.",
    ),
    ModelInfo(
        model_id="gpt-oss-20b-q4_k_m",
        hf_id="openai/gpt-oss-20b",
        gguf_hf_id="unsloth/gpt-oss-20b-GGUF",
        name="OpenAI gpt-oss 20B (MoE)",
        family="gpt-oss", params_b=21.0, active_params_b=3.6,
        context_tokens=131_072, license="Apache-2.0",
        tags=["general", "reasoning", "agentic"],
        quant_sizes_gb={"Q4_K_M": 12.0, "Q8_0": 21.0},
        ollama_tag="gpt-oss:20b",
        preferred_engines=("ollama", "vllm", "llama.cpp"),
        kv_bytes_per_token=98_304,
        notes="Open-weight MoE with strong tool calling. Native format is "
              "MXFP4; GGUF quants above are community conversions.",
    ),
    ModelInfo(
        model_id="qwen3-30b-a3b-q4_k_m",
        hf_id="Qwen/Qwen3-30B-A3B",
        gguf_hf_id="unsloth/Qwen3-30B-A3B-GGUF",
        name="Qwen3 30B-A3B (general)",
        family="Qwen3", params_b=30.5, active_params_b=3.3,
        context_tokens=262_144, license="Apache-2.0",
        tags=["general", "reasoning"],
        quant_sizes_gb={"Q4_K_M": 17.0, "Q8_0": 30.0},
        ollama_tag="qwen3:30b",
        preferred_engines=("ollama", "vllm", "llama.cpp"),
        kv_bytes_per_token=98_304,
        notes="General/reasoning sibling of the Coder model; prefer the "
              "Coder variant inside coding agents.",
    ),
]

_BY_ID = {m.model_id: m for m in CATALOG}
_BY_HF = {m.hf_id: m for m in CATALOG}


def get_model(model_id: str) -> ModelInfo | None:
    return _BY_ID.get(model_id) or _BY_HF.get(model_id)


def list_models(tag: str | None = None) -> list[ModelInfo]:
    if not tag:
        return list(CATALOG)
    return [m for m in CATALOG if tag in m.tags]


def resolve_custom(hf_id: str) -> ModelInfo:
    """Build a ModelInfo for a user-supplied Hugging Face id.

    VRAM cannot be verified without the repo's config, so sizes are
    estimated from the parameter count parsed from the repo name when
    possible; callers must surface the resulting uncertainty.
    """
    if not _MODEL_ID_RE.fullmatch(hf_id):
        raise InvalidModelId(
            f"invalid model id {hf_id!r}: use a Hugging Face id like "
            "'owner/name' (letters, digits, '.', '_' and '-'), optionally "
            "with a ':tag'; shell metacharacters are never allowed")
    known = get_model(hf_id)
    if known:
        return known
    match = re.search(r"(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", hf_id)
    params_b = float(match.group(1)) if match else 7.0
    estimated = params_b * 0.57  # ~Q4_K_M bytes/param in GB
    return ModelInfo(
        model_id=hf_id,
        hf_id=hf_id,
        name=hf_id,
        family="custom",
        params_b=params_b,
        active_params_b=None,
        context_tokens=131_072,
        license="UNKNOWN -- check the repo license before use",
        tags=["custom"],
        quant_sizes_gb={"Q4_K_M": round(estimated, 2)},
        preferred_engines=("ollama", "llama.cpp", "vllm"),
        kv_bytes_per_token=98_304,
        notes="CUSTOM model id supplied by user. Sizes are ESTIMATES from "
              "the id string; verify params, license, gating and files on "
              "Hugging Face before downloading several GB.",
    )


def _hf_get_json(url: str, timeout: float):
    request = urllib.request.Request(
        url, headers={"User-Agent": "cloudai-launcher/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def inspect_huggingface(hf_id: str, timeout: float = 15.0,
                        _fetch=None) -> dict | None:
    """Fetch sourced metadata for one HF repo via the official model API.

    `GET https://huggingface.co/api/models/{id}` returns the revision
    commit (`sha`), license tags, gated status, pipeline/library, the
    safetensors parameter totals, and the file list. Anything the API
    does not report stays ``None`` ("unknown") -- never guessed. Returns
    None on any network/API failure so callers can degrade offline.
    `_fetch(url, timeout) -> dict` is injectable for tests.
    """
    fetch = _fetch or _hf_get_json
    url = f"https://huggingface.co/api/models/{urllib.parse.quote(hf_id, safe='/')}"
    try:
        data = fetch(url, timeout)
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("id"):
        return None
    import time as _time

    tags = data.get("tags") or []
    license_tag = next(
        (t.split(":", 1)[-1] for t in tags if t.startswith("license:")),
        None)
    card = data.get("cardData") or {}
    safetensors = data.get("safetensors") or {}
    total_params = None
    params = safetensors.get("parameters") or {}
    if isinstance(params, dict) and params:
        try:
            total_params = sum(float(v) for v in params.values())
        except (TypeError, ValueError):
            total_params = None
    siblings = [s.get("rfilename") for s in (data.get("siblings") or [])
                if isinstance(s, dict) and s.get("rfilename")]
    config = data.get("config") or {}
    architectures = config.get("architectures") or []
    return {
        "source": "huggingface-api",
        "checked_at": _time.time(),
        "id": data.get("id"),
        "revision": data.get("sha"),  # immutable commit when present
        "license": card.get("license") or license_tag,
        "gated": data.get("gated", False),
        "pipeline_tag": data.get("pipeline_tag"),
        "library_name": data.get("library_name"),
        "architecture": architectures[0] if architectures else None,
        "safetensors_total_params": total_params,
        "safetensors_total_gb": (
            safetensors.get("total") / GB
            if isinstance(safetensors.get("total"), (int, float)) else None),
        "files": siblings,
        "has_gguf": any(f.lower().endswith(".gguf") for f in siblings),
        "has_safetensors": any(f.lower().endswith(".safetensors") for f in siblings),
        "downloads": data.get("downloads"),
        "likes": data.get("likes"),
    }


def search_huggingface(query: str, limit: int = 10, timeout: float = 15.0) -> list[dict]:
    """Public HF model search (no token needed for public models).

    Returns [] on any network/API failure -- callers must handle offline
    mode instead of crashing. Gated/private repos need an HF_TOKEN env var
    on the *remote* machine, never pasted into this app's config files.
    """
    params = urllib.parse.urlencode(
        {"search": query, "pipeline_tag": "text-generation",
         "sort": "downloads", "direction": -1, "limit": limit}
    )
    url = f"https://huggingface.co/api/models?{params}"
    request = urllib.request.Request(url, headers={"User-Agent": "cloudai-launcher/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return []
    return [
        {
            "id": item.get("id", ""),
            "downloads": item.get("downloads", 0),
            "likes": item.get("likes", 0),
            "license": next(
                (t.split(":")[-1] for t in item.get("tags", []) if t.startswith("license:")),
                "unknown",
            ),
            "gated": item.get("gated", False),
        }
        for item in data
        if isinstance(item, dict) and item.get("id")
    ]
