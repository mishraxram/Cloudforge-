# ADR-004: Rich-based wizard UI with plain fallback (Textual deferred)

Status: accepted (2026-12-28)

## Context

The original wizard was plain `input()` prints — functional but forgettable.
The spec (§3) asks for a polished, beginner-friendly guided experience where
**every step has its own screen** that makes the user *want* to continue.

Research (Dec 2026, see RESEARCH.md):
- The perceived gold standard is Charm's stack (gum/huh/bubbletea/lipgloss)
  in Go: themed forms, arrow-key selects, spinners, accessible plain mode.
  We are a Python project (ADR-001), so Go libraries are unavailable.
- Python options: **Textual** (full-screen reactive TUI, mouse, CSS themes,
  built on Rich) vs **Rich** (panels/tables/spinners/progress, linear flow)
  vs prompt_toolkit (line-editing/REPL strength) vs curses (no Windows).
- 2026 guidance consensus: start with Rich; move to Textual only when you
  need a full-screen app with mouse/keyboard-driven widgets.

## Decision

Add a UI layer (`src/cloudai_launcher/ui.py`) with two backends behind one
interface, used by every wizard step:

- **RichUI** when the optional `tui` extra (`rich>=13.7`) is installed and
  stdout is a TTY: banner panel, per-step header with progress bar, styled
  tables for providers/machines/models/agents, cost/review cards, spinners
  around network/provisioning work, styled error screen on failure.
- **PlainUI** otherwise (no Rich, piped output, `TERM=dumb`,
  `CLOUDAI_PLAIN=1`, or `cloudai wizard --plain`): numbered prompts with
  identical flow/defaults/`b`-to-go-back semantics.

Textual is **deferred**, not rejected: our setup flow is synchronous and
blocking (provider APIs, SSH), Textual owns the screen (raw `print()` and
subprocess output conflict), and taking over the terminal harms the
scrollback users rely on when copying the tunnel/proxy commands. A future
full-screen dashboard (`cloudai dashboard`) is the natural Textual fit.

## Consequences

+ Every wizard step is a designed screen on real terminals; one-command
  bootstrap still works on a bare stdlib install (auto-fallback).
+ Flow logic (confirmations, budget guards, backups) is presentation-
  independent and now test-covered end-to-end in **both** backends
  (scripted inputs, forced-terminal rendering) — 49 tests total.
+ `NO_COLOR`, pipes (CI/scripts) and screen-reader-friendly plain mode
  keep working, mirroring Charm's accessible-mode practice.
− Numbered selection instead of arrow-key selection (Rich has no select
  widget; a hand-rolled raw-mode selector was judged too fragile across
  Windows/macOS/Linux terminals for this release).
− Arrow-key/mouse full-screen TUI remains future work (Textual).

Bugs found by exercising the wizard end-to-end (fixed here): mock-provider
wizard runs crashed on the paid guard (mock is now wizard-pre-confirmed;
CLI `init` stays strict); setup failures raised a raw traceback (now a
styled error screen); step 4 did not warn when the estimate exceeded the
budget cap (now warns immediately); non-numeric budget/hours input crashed
(now `ask_float` retries).
