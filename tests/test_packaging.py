"""Packaging metadata consistency checks (no build required)."""
from __future__ import annotations

import re
from pathlib import Path

import cloudai_launcher

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_pyproject_version_matches_package_version():
    match = re.search(r'(?m)^version = "([^"]+)"$', PYPROJECT)
    assert match, "version field missing from pyproject.toml"
    assert match.group(1) == cloudai_launcher.__version__


def test_core_runtime_dependencies_stay_empty():
    # ADR-001: the core CLI is standard-library only; extras are optional.
    assert re.search(r'(?m)^dependencies = \[\]$', PYPROJECT)


def test_both_console_scripts_are_declared():
    assert 'cloudai = "cloudai_launcher.cli:main"' in PYPROJECT
    assert 'cloudforge = "cloudai_launcher.cloudforge_cli:main"' in PYPROJECT


def test_license_uses_spdx_expression_and_ships_license_file():
    assert re.search(r'(?m)^license = "MIT"$', PYPROJECT)
    assert 'license-files = ["LICENSE"]' in PYPROJECT
    assert (ROOT / "LICENSE").is_file()
