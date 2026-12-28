"""Wizard UI layer tests (ADR-004).

Covers both backends without a real TTY: PlainUI logic (choose/back/
defaults/retries) and RichUI rendering (forced-terminal Console into a
StringIO), plus full scripted wizard runs on the mock provider through
each backend — including the styled error screen when setup is refused.
"""
from __future__ import annotations

import io
import re

import pytest

from cloudai_launcher.ui import BACK, PlainUI, RichUI, create_ui
from cloudai_launcher.wizard import run_wizard

ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


def scripted(answers):
    it = iter(answers)
    return lambda prompt="": next(it)


def rich_ui(answers):
    pytest.importorskip("rich")
    from rich.console import Console

    buf = io.StringIO()
    ui = RichUI(input_fn=scripted(answers),
                console=Console(file=buf, force_terminal=True, width=110))
    return ui, buf


def clean(buf) -> str:
    return ANSI.sub("", buf.getvalue())


# ---------------------------------------------------------------- PlainUI
def test_plain_choose_back_and_default():
    ui = PlainUI(input_fn=scripted(["b"]))
    assert ui.choose_table("T", ["#", "X"], [["1", "a"], ["2", "b"]], "Pick", 0) == BACK
    ui = PlainUI(input_fn=scripted(["99"]))
    assert ui.choose_table("T", ["#", "X"], [["1", "a"]], "Pick", 0) == 0
    ui = PlainUI(input_fn=scripted([""]))
    assert ui.ask("Name", "bob") == "bob"


def test_plain_ask_float_retries_on_garbage():
    ui = PlainUI(input_fn=scripted(["abc", "12.5"]))
    assert ui.ask_float("Budget", 50.0) == 12.5


def test_plain_confirm():
    assert PlainUI(input_fn=scripted(["yes"])).confirm("Go?") is True
    assert PlainUI(input_fn=scripted([""])).confirm("Go?") is False
    assert PlainUI(input_fn=scripted([""])).confirm("Go?", default=True) is True


def test_factory_falls_back_when_not_a_tty(monkeypatch):
    monkeypatch.delenv("CLOUDAI_PLAIN", raising=False)
    assert isinstance(create_ui(), PlainUI)  # pytest stdout is not a tty
    assert isinstance(create_ui(plain=True), PlainUI)


# ----------------------------------------------------------------- RichUI
def test_rich_screens_render(capsys=None):
    ui, buf = rich_ui(["2", "hello"])
    ui.banner()
    ui.step_header(3, "Authentication", "official method only")
    idx = ui.choose_table("Providers", ["#", "Provider"],
                          [["1", "Mock"], ["2", "RunPod"]], "Provider number", 1)
    assert idx == 1
    assert ui.ask("Name", "bob") == "hello"
    ui.kv("Review", [("provider", "runpod")])
    ui.ok("all good")
    out = clean(buf)
    for probe in ("CLOUDFORGE", "STEP 3/9", "████", "Providers", "RunPod", "Review", "✓"):
        assert probe in out, probe


def test_rich_ask_float_retry():
    ui, buf = rich_ui(["nope", "42"])
    assert ui.ask_float("Budget", 50.0) == 42.0
    assert "not a number" in clean(buf)


# ------------------------------------------------------- full wizard runs
def _wizard_inputs(budget="500"):
    # provider=mock, machine=default, budget, hours=default, engine=default,
    # storage=default(0 GB), ssh=blank, model=default, vram=default,
    # agents=default, confirm=default
    return ["1", "", budget, "", "", "", "", "", "", "", ""]


def test_wizard_rich_full_run_mock(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    monkeypatch.setenv("CLOUDAI_CONFIG_DIR", str(tmp_path / "cfg"))
    ui, buf = rich_ui(_wizard_inputs())
    outcome = run_wizard(tmp_path / "cfg", tmp_path / "out", ui=ui)
    assert outcome["cancelled"] is False
    out = clean(buf)
    for probe in ("STEP 1/9", "STEP 9/9", "Choose a cloud provider",
                  "Cost estimate", "instance_created"):
        assert probe in out, probe
    assert (tmp_path / "out" / "remote-setup.sh").is_file()
    # Phase 1 truthfulness: no engine is listening during the wizard run,
    # so the deployment is NOT ready and agents must NOT be configured
    # against a dead endpoint.
    assert not (tmp_path / "opencode.json").exists()
    assert outcome["result"].state == "instance_created"
    assert outcome["result"].agent_results == []


def test_wizard_plain_full_run_mock(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    monkeypatch.setenv("CLOUDAI_CONFIG_DIR", str(tmp_path / "cfg"))
    ui = PlainUI(input_fn=scripted(_wizard_inputs()))
    outcome = run_wizard(tmp_path / "cfg", tmp_path / "out", ui=ui)
    assert outcome["cancelled"] is False
    out = capsys.readouterr().out
    assert "STEP 9/9 -- Review + run" in out
    # No live engine during the scripted run -> honestly "not ready".
    assert "not ready" in out
    assert outcome["result"].state == "instance_created"


def test_wizard_error_screen_not_traceback(tmp_path, monkeypatch):
    """Budget cap $1 vs a $0.44/hr machine: setup is refused at step 9 and
    the wizard shows a styled error screen instead of raising."""
    monkeypatch.setenv("OPENCODE_CONFIG", str(tmp_path / "opencode.json"))
    monkeypatch.setenv("CLOUDAI_CONFIG_DIR", str(tmp_path / "cfg"))
    ui, buf = rich_ui(_wizard_inputs(budget="1"))
    outcome = run_wizard(tmp_path / "cfg", tmp_path / "out", ui=ui)
    assert outcome["cancelled"] is True
    assert "error" in outcome
    out = clean(buf)
    assert "Setup stopped" in out
    assert "What to try next" in out
    assert "Traceback" not in out


def test_wizard_cancel_at_review(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUDAI_CONFIG_DIR", str(tmp_path / "cfg"))
    answers = _wizard_inputs()
    answers[-1] = "no"
    ui, _buf = rich_ui(answers)
    outcome = run_wizard(tmp_path / "cfg", tmp_path / "out", ui=ui)
    assert outcome["cancelled"] is True
