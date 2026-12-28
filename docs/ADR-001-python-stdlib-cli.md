# ADR-001: Stdlib-only Python CLI as the cross-platform vehicle

Status: accepted (2026-12-28)

## Context
The spec demands a one-command experience on Windows, macOS and Linux and
explicitly warns against assuming one shell script behaves identically
everywhere. Options considered: Node/npm launcher, native binaries
(Go/Rust), shell scripts per OS, Python package.

## Decision
Python ≥3.10 package (`cloudai`) with **zero required runtime dependencies**
(argparse, urllib, http.server from stdlib). Optional extras only:
PyYAML (Continue merge convenience), keyring (secret storage hardening).
`install.sh` / `install.ps1` / `install.command` are thin locators that hand
off to one Python bootstrap (`scripts/bootstrap.py`).

## Consequences
+ One logic path for all OSes; `pipx install .` / venv install is boring and
  reliable; tests run anywhere with `python3 -m pytest`.
+ Interactive wizard falls back to stdlib `input()` on bare installs.
  (Update 2026-12-28: ADR-004 adds an optional Rich UI layer via the
  `tui` extra; stdlib remains the required-runtime baseline.)
− Python itself must be present (all three installers check + explain).
− YAML editing without PyYAML falls back to snippet generation (honest
  degradation, covered in tests).
