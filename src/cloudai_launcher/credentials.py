"""Credential storage.

Priority order (safest first):
1. Environment variables (never written to disk by this tool).
2. OS keyring, if the optional `keyring` package is installed.
3. A JSON file inside the app config dir with 0600 permissions -- plaintext
   at rest, so we warn loudly and recommend (1) or (2). The file is never
   committed to a repo because the config dir lives outside the project
   (e.g. ~/.config/cloudai-launcher/).

Secrets are never logged. `redact()` scrubs them from any text we print.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path


def default_config_dir() -> Path:
    override = os.environ.get("CLOUDAI_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "cloudai-launcher"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "cloudai-launcher"


def secrets_path(config_dir: Path | None = None) -> Path:
    return (config_dir or default_config_dir()) / "secrets.json"


def _load_file(config_dir: Path | None = None) -> dict:
    path = secrets_path(config_dir)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _keyring_module():
    """The optional `keyring` dependency, or None when not installed."""
    try:
        import keyring
        return keyring
    except ModuleNotFoundError:
        return None


def get_secret(name: str, config_dir: Path | None = None) -> str | None:
    """Environment wins, then keyring, then the 0600 file (with warning)."""
    if os.environ.get(name):
        return os.environ[name]
    keyring = _keyring_module()
    if keyring is not None:
        try:
            value = keyring.get_password("cloudai-launcher", name)
            if value:
                return value
        except Exception as exc:
            # Audit P2-3: a missing optional dependency stays silent, but a
            # backend FAILURE must surface -- silently falling back to the
            # plaintext file used to hide real breakage.
            print(f"warning: OS keyring backend failed for {name!r} "
                  f"({exc.__class__.__name__}: {exc}); trying the plaintext "
                  "0600 file instead", flush=True)
    value = _load_file(config_dir).get(name)
    if value:
        print(
            f"warning: secret '{name}' loaded from plaintext file "
            f"{secrets_path(config_dir)} (0600). Prefer an environment "
            "variable or an OS keyring entry.",
            flush=True,
        )
        return value
    return None


INFERENCE_TOKEN_ENV = "CLOUDFORGE_API_KEY"
LEGACY_INFERENCE_TOKEN_ENV = "ASTRA_CLOUD_API_KEY"


def get_inference_token(config_dir: Path | None = None) -> str | None:
    """Local inference token: CLOUDFORGE_API_KEY preferred, legacy
    ASTRA_CLOUD_API_KEY still honoured during the deprecation window.
    Existing stored credentials are never deleted or migrated silently.
    """
    return (get_secret(INFERENCE_TOKEN_ENV, config_dir)
            or get_secret(LEGACY_INFERENCE_TOKEN_ENV, config_dir))


def set_secret(name: str, value: str, config_dir: Path | None = None) -> str:
    """Store via keyring if available, else the 0600 file. Returns backend."""
    keyring = _keyring_module()
    if keyring is not None:
        try:
            keyring.set_password("cloudai-launcher", name, value)
            return "keyring"
        except Exception as exc:
            # Audit P2-3: backend failures are surfaced, not silently
            # converted into a plaintext write.
            print(f"warning: OS keyring backend failed for {name!r} "
                  f"({exc.__class__.__name__}: {exc}); storing in the "
                  "plaintext 0600 file instead", flush=True)
    directory = config_dir or default_config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    data = _load_file(directory)
    data[name] = value
    path = secrets_path(directory)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return "file-0600 (plaintext at rest; prefer env var or keyring)"


def delete_secret(name: str, config_dir: Path | None = None) -> bool:
    removed = False
    keyring = _keyring_module()
    if keyring is not None:
        try:
            keyring.delete_password("cloudai-launcher", name)
            removed = True
        except Exception as exc:
            print(f"warning: OS keyring backend failed for {name!r} "
                  f"({exc.__class__.__name__}: {exc}); only the plaintext "
                  "0600 file entry can be removed", flush=True)
    data = _load_file(config_dir)
    if name in data:
        del data[name]
        path = secrets_path(config_dir)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        removed = True
    return removed


def redact(text: str, secrets: list[str]) -> str:
    """Replace every known secret value in `text` with ***."""
    out = text
    for secret in secrets:
        if secret:
            out = out.replace(secret, "***REDACTED***")
    return out
