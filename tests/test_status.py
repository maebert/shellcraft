"""Program Status Protocol (OSC 7501) reporting."""

import base64
import io
import re
import types

import click
import pytest

from shellcraft import _cli_impl, status
from shellcraft._cli_impl import Action
from shellcraft.cli import action_step

REPORT = re.compile(r"\x1b\]7501;([^\x1b\x07]*)\x1b\\")
VALUE = re.compile(r"[A-Za-z0-9_.,+/=-]*")


class FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def parse(sequence: str) -> dict[str, str]:
    """Decode one report into its pairs, with msg decoded to text."""
    match = REPORT.fullmatch(sequence)
    assert match, repr(sequence)
    pairs = dict(pair.split("=", 1) for pair in match.group(1).split(":"))
    for value in pairs.values():
        assert VALUE.fullmatch(value), value
    if "msg" in pairs:
        pairs["msg"] = base64.b64decode(pairs["msg"]).decode("utf-8")
    return pairs


@pytest.fixture
def tty(monkeypatch):
    """A fake terminal on stdout; returns a callable listing the reports sent."""
    stream = FakeTTY()
    # pytest's capture puts its own sys.stdout back after fixture setup, so
    # swap the module's view of sys rather than sys.stdout itself.
    monkeypatch.setattr(status, "sys", types.SimpleNamespace(stdout=stream))
    monkeypatch.setattr(status, "_active", False)

    def reports() -> list[dict[str, str]]:
        return [parse(m.group(0)) for m in REPORT.finditer(stream.getvalue())]

    return reports


# --- encode ---------------------------------------------------------------


def test_encode_minimal_report_names_the_app():
    assert status.encode("working") == "\x1b]7501;state=working:app=shellcraft\x1b\\"


def test_encode_msg_is_base64_of_the_text():
    assert parse(status.encode("done", "Finished mining clay ✓")) == {
        "state": "done",
        "app": "shellcraft",
        "msg": "Finished mining clay ✓",
    }


def test_encode_msg_drops_ansi_and_control_characters():
    pairs = parse(status.encode("working", "\x1b[38;5;3mMining\x1b[0m\n\tclay\x07"))
    assert pairs["msg"] == "Mining clay"


def test_encode_msg_is_capped_at_2048_bytes_on_a_character_boundary():
    pairs = parse(status.encode("working", "é" * 2000))
    assert pairs["msg"] == "é" * 1024


def test_encode_progress_is_clamped_to_0_100():
    assert parse(status.encode("working", progress=140))["progress"] == "100"
    assert parse(status.encode("working", progress=-3))["progress"] == "0"


def test_encode_progress_only_with_working_or_blocked():
    assert "progress" not in parse(status.encode("done", progress=50))


def test_encode_kind_only_with_blocked():
    assert parse(status.encode("blocked", kind="permission"))["kind"] == "permission"
    assert "kind" not in parse(status.encode("working", kind="permission"))


def test_encode_rejects_unknown_state():
    with pytest.raises(ValueError):
        status.encode("sleeping")


# --- report / finish ------------------------------------------------------


def test_report_writes_to_a_terminal(tty):
    status.report("working", "Mining clay", progress=10)
    assert tty() == [
        {
            "state": "working",
            "app": "shellcraft",
            "progress": "10",
            "msg": "Mining clay",
        }
    ]


def test_report_writes_nothing_when_stdout_is_not_a_terminal(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(status, "sys", types.SimpleNamespace(stdout=stream))
    status.report("working", "Mining clay")
    assert stream.getvalue() == ""


def test_finish_reports_after_work_was_reported(tty):
    status.report("working")
    status.finish("done", "Finished")
    assert [r["state"] for r in tty()] == ["working", "done"]


def test_finish_is_silent_when_nothing_was_in_flight(tty):
    status.finish("done", "Finished")
    assert tty() == []


def test_finish_only_reports_once(tty):
    status.report("working")
    status.finish("done")
    status.finish("error")
    assert [r["state"] for r in tty()] == ["working", "done"]


# --- Action progress bar --------------------------------------------------


def test_action_reports_working_with_rising_progress(tty, monkeypatch):
    monkeypatch.setattr(_cli_impl.time, "sleep", lambda _: None)
    Action("mine", "clay", 2.0).do()
    reports = tty()
    assert reports, "no reports sent"
    assert {r["state"] for r in reports} == {"working"}
    assert {r["msg"] for r in reports} == {"Mining clay"}
    progress = [int(r["progress"]) for r in reports]
    assert progress[0] == 0
    assert progress == sorted(set(progress))
    assert progress[-1] <= 100


def test_skipped_action_reports_nothing(tty):
    Action("mine", "clay", 2.0).do(skip=True)
    assert tty() == []


# --- prompts --------------------------------------------------------------


def test_ask_reports_blocked_then_idle_once_answered(tty, monkeypatch):
    monkeypatch.setattr(click, "confirm", lambda *a, **k: True)
    assert _cli_impl.ask("Accept *10 clay* for $shovel$?") is True
    assert tty() == [
        {
            "state": "blocked",
            "app": "shellcraft",
            "kind": "permission",
            "msg": "Accept 10 clay for shovel?",
        },
        {"state": "idle", "app": "shellcraft"},
    ]


def test_ask_reports_idle_when_the_prompt_is_aborted(tty, monkeypatch):
    def abort(*a, **k):
        raise click.Abort()

    monkeypatch.setattr(click, "confirm", abort)
    with pytest.raises(click.Abort):
        _cli_impl.ask("Really?")
    assert [r["state"] for r in tty()] == ["blocked", "idle"]


# --- action_step terminal state -------------------------------------------


def working(**kwargs):
    status.report("working", "Mining clay")


def test_action_step_reports_done_after_work(tty, new_game):
    action_step(working, new_game, "mine")(resource="clay")
    assert tty()[-1] == {
        "state": "done",
        "app": "shellcraft",
        "msg": "Finished mining clay",
    }


def test_action_step_stays_silent_when_no_work_was_reported(tty, new_game):
    action_step(lambda **kwargs: None, new_game, "craft")(item=None)
    assert tty() == []


def test_action_step_reports_error_when_the_action_fails(tty, new_game):
    def fail(**kwargs):
        working()
        raise RuntimeError("The mine collapsed")

    new_game.state.debug = False
    with pytest.raises(SystemExit):
        action_step(fail, new_game, "mine")(resource="clay")
    assert tty()[-1] == {
        "state": "error",
        "app": "shellcraft",
        "msg": "The mine collapsed",
    }


def test_action_step_reports_error_when_the_action_exits_nonzero(tty, new_game):
    def bail(**kwargs):
        working()
        raise SystemExit(1)

    with pytest.raises(SystemExit):
        action_step(bail, new_game, "mine")(resource="clay")
    assert tty()[-1]["state"] == "error"


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, click.Abort])
def test_action_step_reports_idle_when_interrupted(tty, new_game, interrupt):
    def cancel(**kwargs):
        working()
        raise interrupt()

    with pytest.raises(interrupt):
        action_step(cancel, new_game, "mine")(resource="clay")
    assert tty()[-1] == {"state": "idle", "app": "shellcraft"}


def test_action_step_reports_done_after_a_prompt_inside_the_action(
    tty, new_game, monkeypatch
):
    monkeypatch.setattr(click, "confirm", lambda *a, **k: True)

    def work_then_ask(**kwargs):
        working()
        _cli_impl.ask("Accept the contract?")

    action_step(work_then_ask, new_game, "mine")(resource="clay")
    assert [r["state"] for r in tty()] == ["working", "blocked", "working", "done"]


def test_action_step_reports_done_when_the_action_exits_zero(tty, new_game):
    def leave(**kwargs):
        working()
        raise SystemExit(0)

    with pytest.raises(SystemExit):
        action_step(leave, new_game, "mine")(resource="clay")
    assert tty()[-1]["msg"] == "Finished mining clay"
