#!/usr/bin/env python3
"""Cross-platform CloudForge installer.

``install.sh`` / ``install.ps1`` / ``install.command`` are thin OS entry
points that hand off to this single Python implementation, so Linux, macOS
and Windows share exactly one install/upgrade/run path.

What a default run does
-----------------------
1. Creates an isolated virtual environment (reusing it on upgrades).
2. Installs this checkout into it with the branded ``cloudforge`` extra
   (Typer + Rich). If the optional extras cannot be fetched, falls back to
   the zero-dependency core so ``cloudai`` always works.
3. Makes ``cloudforge`` / ``cloudai`` reachable from a new shell:
   ``~/.local/bin`` symlinks + a guarded PATH block on Unix, or the user
   ``Path`` registry value on Windows. Set ``CLOUDFORGE_NO_MODIFY_PATH=1``
   to skip shell/registry changes.
4. With no further arguments: prints where everything was installed and
   exits *without* opening an interactive prompt (safe for ``curl | bash``
   and automation). Any further arguments are forwarded to the CLI after
   installation, e.g. ``install.sh doctor`` or ``install.sh wizard``.

Environment overrides: ``CLOUDFORGE_HOME`` (data dir), ``CLOUDFORGE_EXTRAS``
(e.g. ``cloudforge``, ``tui``, or empty for core only),
``CLOUDFORGE_NO_MODIFY_PATH=1``.

Developer shortcut: ``python3 scripts/bootstrap.py run -- <cli args>`` runs
the CLI straight from ``src/`` without installing anything.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 10)
APP_DIR_NAME = "cloudai-launcher"  # kept for upgrade compatibility with 0.3.x
DEFAULT_EXTRAS = "cloudforge"
CLI_NAMES = ("cloudforge", "cloudai")
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

HELP = """CloudForge installer

Usage:
  install.sh [install options] [COMMAND [ARGS...]]
  install.ps1 [install options] [COMMAND [ARGS...]]
  python3 scripts/bootstrap.py [install options] [COMMAND [ARGS...]]

With no COMMAND, installs/upgrades CloudForge and prints the next steps.
Any COMMAND is run with the installed CLI after installation, for example:

  install.sh doctor
  install.sh wizard
  install.sh --version            # forwarded to the CLI after install

Install options:
  --core                 Install the zero-dependency core only (no Rich/Typer)
  --extras NAME[,NAME]   Optional extras to install (default: cloudforge)
  --no-path              Do not edit shell startup files or the Windows user PATH
  -h, --help             Show this help and exit

Developer shortcut (no install):
  python3 scripts/bootstrap.py run -- doctor

Environment:
  CLOUDFORGE_HOME            Override the data directory that holds the venv
  CLOUDFORGE_EXTRAS          Override the default extras (empty = core only)
  CLOUDFORGE_NO_MODIFY_PATH  Set to 1 to skip PATH modifications
"""


class InstallerError(RuntimeError):
    """A user-actionable installation failure."""


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _cli_path(venv_dir: Path, name: str) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / f"{name}.exe"
    return venv_dir / "bin" / name


def data_dir() -> Path:
    """Platform-appropriate per-user data directory (overridable)."""
    override = os.environ.get("CLOUDFORGE_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / APP_DIR_NAME


def _probe_python(executable: str, extra_args: list[str] | None = None) -> bool:
    try:
        proc = subprocess.run(
            [executable, *(extra_args or []), "-c",
             "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def ensure_running_python() -> None:
    """Re-exec with a valid interpreter if launched by an ancient Python."""
    if sys.version_info >= MIN_PYTHON:
        return
    candidates: list[tuple[str, list[str]]] = []
    if os.name == "nt":
        candidates += [("py", ["-3"]), ("python3", []), ("python", [])]
    else:
        candidates += [("python3", []), ("python", []),
                       ("python3.13", []), ("python3.12", []),
                       ("python3.11", []), ("python3.10", [])]
    for name, prefix in candidates:
        path = shutil.which(name)
        if not path:
            continue
        if _probe_python(path, prefix):
            os.execv(path, [path, *prefix, str(Path(__file__).resolve()), *sys.argv[1:]])
    raise InstallerError(
        "Python 3.10 or newer is required. Install Python 3.10+ and re-run:\n"
        "  Windows: winget install Python.Python.3.13\n"
        "  macOS:   brew install python   (or https://www.python.org/downloads/)\n"
        "  Linux:   use your package manager (Debian/Ubuntu: python3 + python3-venv)"
    )


def run_from_source(extra_args: list[str]) -> int:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.run([sys.executable, "-m", "cloudai_launcher", *extra_args],
                          env=env, check=False).returncode


def _ensure_venv(venv_dir: Path) -> Path:
    py = _venv_python(venv_dir)
    if py.is_file():
        probe = subprocess.run(
            [str(py), "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        if probe.returncode == 0:
            return py
        print(f"Existing environment at {venv_dir} is unusable; recreating it ...")
        shutil.rmtree(venv_dir, ignore_errors=True)
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    print(f"Creating isolated environment at {venv_dir} ...")
    try:
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    except subprocess.CalledProcessError as exc:
        shutil.rmtree(venv_dir, ignore_errors=True)
        raise InstallerError(
            "Could not create the Python virtual environment.\n"
            "Debian/Ubuntu usually needs: sudo apt install python3 python3-venv\n"
            "Then re-run the installer."
        ) from exc
    if not py.is_file():
        raise InstallerError(f"Virtual environment creation did not produce {py}")
    return py


def _pip_install(py: Path, extras: str) -> bool:
    """Install/upgrade the checkout. Returns True when extras were installed."""
    def spec(with_extras: str) -> str:
        return f"{ROOT}[{with_extras}]" if with_extras else str(ROOT)

    base_cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check",
                "--no-input", "--upgrade", "--quiet"]

    if extras:
        print(f"Installing CloudForge with extras [{extras}] (this can take a moment) ...")
        proc = subprocess.run([*base_cmd, spec(extras)], check=False)
        if proc.returncode == 0:
            return True
        print("Optional UI extras could not be installed; "
              "falling back to the zero-dependency core ...", file=sys.stderr)

    print("Installing CloudForge core ...")
    proc = subprocess.run([*base_cmd, spec("")], check=False)
    if proc.returncode != 0:
        raise InstallerError(
            "pip could not install CloudForge. Check your network/proxy access to PyPI, "
            "then re-run the installer. For an offline install from a clone, run:\n"
            "  python3 -m pip install --no-build-isolation ."
        )
    return False


def _install_unix_links(venv_dir: Path) -> tuple[Path, list[str]]:
    """Expose venv entry points from ~/.local/bin (never overwrite foreign files)."""
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    linked: list[str] = []
    for name in CLI_NAMES:
        target = _cli_path(venv_dir, name)
        if not target.exists():
            continue
        link = bin_dir / name
        if link.is_symlink():
            try:
                if link.resolve() == target.resolve():
                    linked.append(name)
                    continue
            except OSError:
                pass
            link.unlink()
        if link.exists():
            print(f"Warning: {link} already exists and is not managed by CloudForge; "
                  f"leaving it untouched. Use {target} or remove that file and re-run.",
                  file=sys.stderr)
            continue
        link.symlink_to(target)
        linked.append(name)
    return bin_dir, linked


def _ensure_unix_path(bin_dir: Path, modify_path: bool) -> str | None:
    """Add bin_dir to PATH for this process and future shells. Returns rc path."""
    entry = str(bin_dir)
    current = os.environ.get("PATH", "")
    parts = current.split(os.pathsep) if current else []
    if entry not in parts:
        os.environ["PATH"] = entry + (os.pathsep + current if current else "")
    if not modify_path:
        return None

    shell = Path(os.environ.get("SHELL", "")).name
    if shell == "fish":
        rc = Path.home() / ".config" / "fish" / "config.fish"
        block = ('# >>> CloudForge PATH >>>\n'
                 'fish_add_path "$HOME/.local/bin"\n'
                 '# <<< CloudForge PATH <<<\n')
    else:
        if shell == "zsh":
            rc = Path.home() / ".zshrc"
        elif shell == "bash":
            if sys.platform == "darwin":
                rc = Path.home() / ".bash_profile"
            else:
                rc = Path.home() / ".bashrc"
        else:
            rc = Path.home() / ".profile"
        block = ('# >>> CloudForge PATH >>>\n'
                 '# Added by the CloudForge installer; safe to remove.\n'
                 'case ":$PATH:" in\n'
                 '  *":$HOME/.local/bin:"*) ;;\n'
                 '  *) export PATH="$HOME/.local/bin:$PATH" ;;\n'
                 'esac\n'
                 '# <<< CloudForge PATH <<<\n')
    try:
        existing = rc.read_text(encoding="utf-8") if rc.is_file() else ""
        if "# >>> CloudForge PATH >>>" in existing:
            return rc
        rc.parent.mkdir(parents=True, exist_ok=True)
        separator = "" if not existing or existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
        with rc.open("a", encoding="utf-8") as fh:
            fh.write(separator + block)
        return rc
    except OSError as exc:
        print(f"Warning: could not update a shell startup file ({exc}). "
              f"Add {bin_dir} to your PATH manually.", file=sys.stderr)
        return None


def _windows_path_state(bin_dir: Path, modify_path: bool) -> str | None:
    """Prepend Scripts dir to this process + user Path. Returns a note if persisted."""
    entry = str(bin_dir)
    current = os.environ.get("PATH", "")
    parts = [p for p in current.split(os.pathsep) if p]
    if not any(os.path.normcase(os.path.normpath(p)) == os.path.normcase(os.path.normpath(entry)) for p in parts):
        os.environ["PATH"] = entry + (os.pathsep + current if current else "")
    if not modify_path:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                value, _kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                value = ""
            entries = [p for p in str(value).split(";") if p]
            norm_entry = os.path.normcase(os.path.normpath(entry))
            if any(os.path.normcase(os.path.normpath(os.path.expandvars(p))) == norm_entry for p in entries):
                return "already-present"
            winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ,
                              ";".join([*entries, entry]))
        try:
            import ctypes
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment",
                                                     0x0002, 5000, None)
        except (AttributeError, OSError):
            pass
        return "added"
    except OSError as exc:
        print(f"Warning: could not add {bin_dir} to your user PATH ({exc}). "
              "Add it manually in Environment Variables.", file=sys.stderr)
        return None


def _version_of(venv_dir: Path) -> str:
    py = _venv_python(venv_dir)
    try:
        proc = subprocess.run(
            [str(py), "-c", "import cloudai_launcher as c; print(c.__version__)"],
            capture_output=True, text=True, check=False, timeout=30,
        )
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _branded_available(venv_dir: Path) -> bool:
    """True when the optional Typer/Rich UI is importable in the venv."""
    py = _venv_python(venv_dir)
    try:
        proc = subprocess.run(
            [str(py), "-c", "import typer, rich"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _launch(venv_dir: Path, command: list[str], branded: bool) -> int:
    exe = _cli_path(venv_dir, "cloudforge" if branded else "cloudai")
    if not exe.is_file():
        exe = _cli_path(venv_dir, "cloudai")
    env = dict(os.environ)
    env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
    try:
        return subprocess.run([str(exe), *command], env=env, check=False).returncode
    except KeyboardInterrupt:
        return 130


def install(extras: str, modify_path: bool) -> tuple[Path, bool]:
    if not (ROOT / "pyproject.toml").is_file() or not SRC.is_dir():
        raise InstallerError(f"CloudForge source tree looks incomplete at {ROOT}")
    venv_dir = data_dir() / "venv"
    py = _ensure_venv(venv_dir)
    _pip_install(py, extras)
    # Probe what is actually importable: a failed extras install leaves the
    # entry-point scripts behind, so file existence alone is not enough.
    branded = _branded_available(venv_dir)
    preferred = "cloudforge" if branded else "cloudai"

    if os.name == "nt":
        state = _windows_path_state(venv_dir / "Scripts", modify_path)
        if state == "added":
            print("Added CloudForge to your user PATH (open a new terminal to use it).")
        elif state is None and modify_path:
            print(f"Add {venv_dir / 'Scripts'} to your PATH to run {preferred} from any directory.")
        elif state is None:
            print(f"PATH was not modified. Run: {_cli_path(venv_dir, preferred)}")
    else:
        bin_dir, _linked = _install_unix_links(venv_dir)
        rc = _ensure_unix_path(bin_dir, modify_path)
        notes = []
        if rc is not None:
            notes.append(f"PATH updated in {rc} (open a new terminal or run: "
                         f'source "{rc}")')
        elif not modify_path:
            notes.append(f'PATH not modified. Use: export PATH="{bin_dir}:$PATH"')
        else:
            notes.append("~/.local/bin was already configured or PATH could not be updated.")
        for note in notes:
            print(note)

    exe = _cli_path(venv_dir, preferred)
    print(f"\nCloudForge {_version_of(venv_dir)} installed.")
    print(f"  command: {exe}")
    print(f"  data:    {venv_dir}")
    if not branded:
        print("  note:    optional UI extras were skipped; the `cloudai` CLI is ready, "
              "`cloudforge` (Typer/Rich) becomes available once the extras can be installed.")
    return venv_dir, branded


def _print_next_steps(venv_dir: Path, branded: bool) -> None:
    cmd = "cloudforge" if branded else "cloudai"
    print("\nNext steps (in a new terminal):")
    print(f"  {cmd}            # system checks + interactive setup wizard")
    print(f"  {cmd} doctor     # readiness check")
    print(f"  {cmd} --help     # every command")
    print("Docs: https://github.com/mishraxram/Cloudforge-#readme")


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    try:
        ensure_running_python()

        if args and args[0] == "run":
            rest = args[1:]
            if rest and rest[0] == "--":
                rest = rest[1:]
            return run_from_source(rest)

        extras = os.environ.get("CLOUDFORGE_EXTRAS", DEFAULT_EXTRAS).strip()
        modify_path = os.environ.get("CLOUDFORGE_NO_MODIFY_PATH", "").strip() not in ("1", "true", "yes")
        command: list[str] = []
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ("-h", "--help"):
                print(HELP)
                return 0
            if arg == "--core":
                extras = ""
            elif arg == "--extras":
                if i + 1 >= len(args):
                    raise InstallerError("--extras requires a value, e.g. --extras cloudforge")
                i += 1
                extras = args[i].strip()
            elif arg == "--no-path":
                modify_path = False
            elif arg == "--":
                command = args[i + 1:]
                break
            else:
                command = args[i:]
                break
            i += 1

        venv_dir, branded = install(extras, modify_path)
        if command:
            return _launch(venv_dir, command, branded)
        _print_next_steps(venv_dir, branded)
        return 0
    except InstallerError as exc:
        print(f"\nInstall failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
