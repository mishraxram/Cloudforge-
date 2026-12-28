"""OpenCode adapter (version-aware: writes V2, migrates V1 reversibly).

Config: ~/.config/opencode/opencode.json (global) or ./opencode.json
(project). Current OpenCode (2.x) custom-provider schema, verified against
https://opencode.ai/docs/providers/ on 2026-12-28:

    {"$schema": "https://opencode.ai/config.json",
     "providers": {"astra-cloud": {
        "name": "CloudAI Launcher",
        "env": ["ASTRA_CLOUD_API_KEY"],
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": "https://host/v1"},
        "models": {"<model-id>": {"name": "...",
                    "limit": {"context": N, "output": M}}}}}}

Legacy 1.x configs use `provider` with `npm`/`options.{baseURL,apiKey}`.
OpenCode itself still reads supported V1 providers (normalized), and this
adapter migrates what it safely can:

- Our own `astra-cloud` block is always rewritten in V2 shape under
  `providers` (the old V1 entry, if any, is removed).
- Foreign V1 providers with the simple known shape
  (npm/name/options.baseURL/options.apiKey-as-{env:VAR}/models) are
  translated field-by-field (`npm`→`package` with the openai-compatible
  rename, `options.baseURL`→`settings.baseURL`, `{env:VAR}`→`env:[VAR]`).
- Foreign entries we cannot translate safely (unknown fields, literal or
  templated apiKey values) are LEFT in the legacy `provider` block
  untouched, with a warning — OpenCode still reads them, and we never
  guess at another tool's configuration.
- The existing file is always backed up first (timestamped copy next to
  it), so migration is reversible: restore the backup to roll back.

Rules kept from the original adapter: never write a literal secret (env
var NAME only), preserve unrelated providers/models/settings, only touch
the default `model` key with force_model or when absent.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .base import PROVIDER_ID, ENV_VAR, AgentResult, CodingAgent, backup, env_snippet

V2_OPENAI_COMPATIBLE = "@opencode/ai/providers/openai-compatible"
V1_OPENAI_COMPATIBLE = "@ai-sdk/openai-compatible"
_ENV_REF = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def default_opencode_config() -> Path:
    override = os.environ.get("OPENCODE_CONFIG")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    if os.name == "nt":
        # OpenCode honours XDG-style paths via its installers; fall back to
        # %USERPROFILE%\.config\opencode as documented for Windows installs.
        base = Path.home() / ".config"
    return base / "opencode" / "opencode.json"


def _migrate_v1_entry(entry) -> dict | None:
    """Translate one legacy V1 provider entry to V2, or None if unsafe.

    "Unsafe" = anything beyond the simple known shape; callers leave such
    entries in the legacy block rather than guessing.
    """
    if not isinstance(entry, dict):
        return None
    if set(entry) - {"npm", "name", "options", "models"}:
        return None
    options = entry.get("options") or {}
    if not isinstance(options, dict) or set(options) - {"baseURL", "apiKey"}:
        return None
    v2: dict = {}
    if entry.get("name"):
        v2["name"] = entry["name"]
    npm = entry.get("npm")
    if npm:
        v2["package"] = (V2_OPENAI_COMPATIBLE if npm == V1_OPENAI_COMPATIBLE
                         else npm)
    api_key = options.get("apiKey")
    if api_key:
        match = _ENV_REF.fullmatch(str(api_key))
        if not match:
            return None  # literal/templated secret: never guess, never move
        v2["env"] = [match.group(1)]
    if options.get("baseURL"):
        v2["settings"] = {"baseURL": options["baseURL"]}
    if entry.get("models"):
        v2["models"] = entry["models"]
    return v2


class OpenCodeAgent(CodingAgent):
    name = "opencode"
    display_name = "OpenCode"
    protocol = "openai"
    binary = "opencode"

    def __init__(self, config_path: Path | None = None):
        self._config_path = config_path

    def config_path(self) -> Path:
        return self._config_path or default_opencode_config()

    def configure(self, *, base_url: str, model_id: str, context_tokens: int = 32768,
                  force_model: bool = False) -> AgentResult:
        path = self.config_path()
        result = AgentResult(agent=self.name, config_path=str(path),
                             detected_binary=self.detect(),
                             env_snippet=env_snippet(base_url, model_id))
        data: dict = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                result.warnings.append(
                    f"Existing {path} is not valid JSON ({exc}); refusing to "
                    "rewrite it. Fix or move it, then re-run."
                )
                return result
            result.backup_path = backup(path)

        providers = data.get("providers")
        if providers is not None and not isinstance(providers, dict):
            result.warnings.append('"providers" in existing config is not an object; refusing.')
            return result
        legacy = data.get("provider")
        if legacy is not None and not isinstance(legacy, dict):
            result.warnings.append('"provider" (legacy) in existing config is not an object; refusing.')
            return result
        providers = data.setdefault("providers", {})

        # --- reversible V1 -> V2 migration of foreign providers --------
        migrated: list[str] = []
        left_behind: list[str] = []
        if legacy:
            legacy.pop(PROVIDER_ID, None)  # ours is rewritten below in V2
            for pid, entry in list(legacy.items()):
                translated = _migrate_v1_entry(entry)
                if translated is None:
                    left_behind.append(pid)
                    continue
                providers.setdefault(pid, translated)
                del legacy[pid]
                migrated.append(pid)
            if not legacy:
                del data["provider"]  # fully migrated: drop the V1 block
        if migrated:
            result.warnings.append(
                "Migrated legacy V1 provider(s) to the V2 'providers' schema: "
                + ", ".join(sorted(migrated))
                + f" (original backed up at {result.backup_path}; restore it to roll back)."
            )
        if left_behind:
            result.warnings.append(
                "Left legacy V1 provider(s) untouched in the 'provider' block "
                "(shape not safely migratable; OpenCode still reads V1): "
                + ", ".join(sorted(left_behind)) + "."
            )

        # --- our provider, always in current V2 shape -------------------
        providers[PROVIDER_ID] = {
            "name": "CloudAI Launcher",
            "env": [ENV_VAR],
            "package": V2_OPENAI_COMPATIBLE,
            "settings": {"baseURL": base_url.rstrip("/")},
            "models": {
                model_id: {
                    "name": model_id,
                    "limit": {"context": int(context_tokens), "output": 16384},
                }
            },
        }
        if force_model or "model" not in data:
            data["model"] = f"{PROVIDER_ID}/{model_id}"
        data.setdefault("$schema", "https://opencode.ai/config.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        result.changed = True
        result.instructions = [
            f"Export {ENV_VAR} in the shell that launches OpenCode "
            "(see env snippet; the variable NAME is in the config, the token is NOT stored in this file).",
            "Restart OpenCode completely, then run /models and select "
            f"{PROVIDER_ID}/{model_id}.",
        ]
        if not result.detected_binary:
            result.warnings.append(
                "opencode binary not found on PATH. Install it, then run "
                "`cloudai test-endpoint --base-url <endpoint> --model <id>`."
            )
        return result
