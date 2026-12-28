"""Terminal UI layer for the interactive wizard (see ADR-004).

Two interchangeable backends behind one small interface:

- ``RichUI`` — themed panels, tables, spinners and progress for every
  wizard step, when the optional ``rich`` extra is installed *and* stdout
  is a real terminal. This is what a user sees after
  ``pip install ".[tui]"`` (or anything that pulls in the extra).
- ``PlainUI`` — the original dependency-free numbered prompts. Used when
  Rich is absent, output is piped (tests/CI/scripts), ``TERM=dumb``, or
  the user passes ``--plain`` / sets ``CLOUDAI_PLAIN=1``.

The wizard talks only to this interface, so the setup *flow* (steps,
defaults, ``b`` to go back, confirmations) is identical in both worlds;
only the presentation changes. ``NO_COLOR`` is honoured automatically by
Rich. Research summary: docs/ADR-004-rich-wizard-ui.md.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from typing import Callable, Iterator

TOTAL_STEPS = 9
BACK = -1  # choose_table() return value when the user types `b`

BRAND = "cyan"
ACCENT = "magenta"
OK = "green"
WARN = "yellow"
ERR = "red"
DIM = "dim"


def _plain_requested() -> bool:
    if os.environ.get("CLOUDAI_PLAIN", "").lower() in ("1", "true", "yes"):
        return True
    if os.environ.get("TERM") == "dumb":
        return True
    try:
        return not sys.stdout.isatty()
    except Exception:
        return True


def rich_available() -> bool:
    try:
        import rich  # noqa: F401
        return True
    except Exception:
        return False


def create_ui(plain: bool = False, input_fn: Callable[[str], str] | None = None,
              console=None) -> "TerminalUI":
    """Pick RichUI when possible, else PlainUI. `console`/`input_fn` are
    injection points for tests."""
    if plain or _plain_requested() or not rich_available():
        return PlainUI(input_fn=input_fn)
    return RichUI(input_fn=input_fn, console=console)


def _readline(input_fn: Callable[[str], str], prompt: str) -> str:
    try:
        return input_fn(prompt).strip()
    except (EOFError, KeyboardInterrupt) as exc:
        raise KeyboardInterrupt("cancelled by user") from exc


class TerminalUI:
    """Interface implemented by both backends."""

    def banner(self) -> None: ...
    def step_header(self, step: int, title: str, subtitle: str = "") -> None: ...
    def info(self, msg: str) -> None: ...
    def ok(self, msg: str) -> None: ...
    def warn(self, msg: str) -> None: ...
    def error(self, msg: str) -> None: ...
    def hint(self, msg: str) -> None: ...
    def code_block(self, title: str, text: str) -> None: ...
    def kv(self, title: str, pairs: list[tuple[str, str]]) -> None: ...
    def choose_table(self, title: str, headers: list[str],
                     rows: list[list[str]], prompt: str,
                     default_index: int = 0) -> int:
        """Render rows, ask for a number. Returns 0-based index or BACK."""
        ...
    def ask(self, prompt: str, default: str = "") -> str: ...
    def ask_float(self, prompt: str, default: float) -> float: ...
    def confirm(self, prompt: str, default: bool = False) -> bool: ...
    @contextmanager
    def spinner(self, text: str) -> Iterator[None]:
        yield


def _progress_line(step: int, total: int = TOTAL_STEPS, width: int = 27) -> str:
    step = max(1, min(step, total))
    filled = round(width * step / total)
    return "█" * filled + "░" * (width - filled) + f"  {step}/{total}"


class PlainUI(TerminalUI):
    """Dependency-free fallback: the original numbered-prompt wizard."""

    def __init__(self, input_fn: Callable[[str], str] | None = None):
        self._input = input_fn or input

    def banner(self) -> None:
        print("=" * 64)
        print("  CLOUDFORGE -- CloudAI Launcher")
        print("  open-weight AI in the cloud, coding agents on your laptop.")
        print("  Models run on remote cloud machines. Nothing multi-GB")
        print("  downloads to this computer.")
        print("=" * 64)

    def step_header(self, step: int, title: str, subtitle: str = "") -> None:
        print(f"\nSTEP {step}/{TOTAL_STEPS} -- {title}")
        if subtitle:
            print(f"  {subtitle}")

    def info(self, msg: str) -> None:
        print(f"  {msg}")

    def ok(self, msg: str) -> None:
        print(f"  [ok] {msg}")

    def warn(self, msg: str) -> None:
        print(f"  warning: {msg}")

    def error(self, msg: str) -> None:
        print(f"  error: {msg}")

    def hint(self, msg: str) -> None:
        print(f"  {msg}")

    def code_block(self, title: str, text: str) -> None:
        print(f"  {title}:")
        for line in text.rstrip("\n").splitlines():
            print(f"    {line}")

    def kv(self, title: str, pairs: list[tuple[str, str]]) -> None:
        print(f"  {title}:")
        for k, v in pairs:
            print(f"    {k}: {v}")

    def choose_table(self, title, headers, rows, prompt, default_index=0):
        print(f"  {title}")
        for i, row in enumerate(rows, 1):
            marker = ">" if i - 1 == default_index else " "
            print(f" {marker}{i}. " + " | ".join(row))
        raw = self.ask(prompt, str(default_index + 1))
        if raw.lower() == "b":
            return BACK
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(rows):
                return idx
        except ValueError:
            pass
        print("  (using default)")
        return default_index

    def ask(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        value = _readline(self._input, f"{prompt}{suffix}: ")
        return value or default

    def ask_float(self, prompt: str, default: float) -> float:
        while True:
            raw = self.ask(prompt, ("%g" % default))
            try:
                return float(raw)
            except ValueError:
                self.warn(f"{raw!r} is not a number -- try again.")

    def confirm(self, prompt: str, default: bool = False) -> bool:
        suffix = "yes" if default else "no"
        return self.ask(prompt, suffix).strip().lower() in ("yes", "y")

    @contextmanager
    def spinner(self, text: str) -> Iterator[None]:
        print(f"  … {text}")
        yield


class RichUI(TerminalUI):
    """Themed Rich rendering: one polished screen per wizard step."""

    def __init__(self, input_fn: Callable[[str], str] | None = None, console=None):
        from rich.console import Console

        self.console = console or Console()
        self._input_fn = input_fn

    # -- helpers ---------------------------------------------------------
    def _escape(self, text: str) -> str:
        from rich.markup import escape
        return escape(str(text))

    def _ask_raw(self, styled_prompt: str, plain_prompt: str) -> str:
        if self._input_fn is not None:
            return _readline(self._input_fn, plain_prompt)
        try:
            return self.console.input(styled_prompt).strip()
        except (EOFError, KeyboardInterrupt) as exc:
            raise KeyboardInterrupt("cancelled by user") from exc

    # -- screens ---------------------------------------------------------
    def banner(self) -> None:
        from rich.panel import Panel
        from rich.text import Text

        body = Text()
        body.append("☁ CLOUDFORGE", style=f"bold {BRAND}")
        body.append("  ·  CloudAI Launcher\n", style="bold white")
        body.append("Open-weight AI models on cloud GPUs — coding agents on your laptop.\n")
        body.append("Models run remotely. ", style=DIM)
        body.append("Nothing multi-GB downloads to this computer.", style=DIM)
        self.console.print(Panel(body, border_style=BRAND, padding=(1, 2),
                                 subtitle="setup wizard · type b at any prompt to go back · Ctrl-C to exit",
                                 subtitle_align="left"))

    def step_header(self, step: int, title: str, subtitle: str = "") -> None:
        from rich.text import Text

        self.console.print()
        head = Text()
        head.append(f"STEP {step}/{TOTAL_STEPS}  ", style=f"bold {ACCENT}")
        head.append(title, style=f"bold {BRAND}")
        if subtitle:
            head.append(f"\n{subtitle}", style=DIM)
        self.console.print(head)
        self.console.print(f"[{DIM}]{_progress_line(step)}[/{DIM}]")

    def info(self, msg: str) -> None:
        self.console.print(f"  {self._escape(msg)}")

    def ok(self, msg: str) -> None:
        self.console.print(f"  [{OK}]✓[/{OK}] {self._escape(msg)}")

    def warn(self, msg: str) -> None:
        self.console.print(f"  [{WARN}]⚠ warning:[/{WARN}] {self._escape(msg)}")

    def error(self, msg: str) -> None:
        self.console.print(f"  [{ERR}]✗ error:[/{ERR}] {self._escape(msg)}")

    def hint(self, msg: str) -> None:
        self.console.print(f"  [{DIM}]{self._escape(msg)}[/{DIM}]")

    def code_block(self, title: str, text: str) -> None:
        from rich.panel import Panel
        from rich.text import Text

        self.console.print(Panel(Text(text.rstrip("\n")), title=title,
                                 title_align="left", border_style=DIM, padding=(0, 1)))

    def kv(self, title: str, pairs: list[tuple[str, str]]) -> None:
        from rich.panel import Panel
        from rich.table import Table

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_column("key", style=BRAND, no_wrap=True)
        table.add_column("value", style="white")
        for k, v in pairs:
            table.add_row(self._escape(k), self._escape(v))
        self.console.print(Panel(table, title=title, title_align="left",
                                 border_style=BRAND, padding=(0, 1)))

    def choose_table(self, title, headers, rows, prompt, default_index=0):
        from rich.table import Table

        table = Table(title=self._escape(title), title_style=f"bold {BRAND}",
                      header_style=f"bold {ACCENT}", show_lines=False,
                      expand=True)
        for h in headers:
            table.add_column(self._escape(h))
        for i, row in enumerate(rows):
            style = BRAND if i == default_index else None
            cells = [self._escape(c) for c in row]
            table.add_row(*cells, style=style)
        self.console.print(table)
        raw = self.ask(prompt, str(default_index + 1))
        if raw.lower() == "b":
            return BACK
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(rows):
                return idx
        except ValueError:
            pass
        self.warn("(using default)")
        return default_index

    # -- prompts ---------------------------------------------------------
    def ask(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        plain = f"{prompt}{suffix}: "
        styled = f"[bold {BRAND}]❯[/bold {BRAND}] {self._escape(prompt)}"
        if default:
            styled += f" [{DIM}]{self._escape(default)}[/{DIM}]"
        styled += ": "
        value = self._ask_raw(styled, plain)
        return value or default

    def ask_float(self, prompt: str, default: float) -> float:
        while True:
            raw = self.ask(prompt, "%g" % default)
            try:
                return float(raw)
            except ValueError:
                self.warn(f"{raw!r} is not a number -- try again.")

    def confirm(self, prompt: str, default: bool = False) -> bool:
        from rich.prompt import Confirm

        if self._input_fn is not None:
            suffix = "yes" if default else "no"
            return self.ask(prompt, suffix).strip().lower() in ("yes", "y")
        return Confirm.ask(self._escape(prompt), default=default,
                           console=self.console)

    @contextmanager
    def spinner(self, text: str) -> Iterator[None]:
        with self.console.status(f"[bold {BRAND}]{self._escape(text)}[/bold {BRAND}]",
                                 spinner="dots"):
            yield
