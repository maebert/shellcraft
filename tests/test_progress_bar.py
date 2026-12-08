"""The progress bar an Action draws."""

import re

import pytest

from shellcraft import _cli_impl
from shellcraft._cli_impl import Action

BAR = re.compile(r"[█-▏░]+")


def draw(monkeypatch, capsys, elapsed: float) -> str:
    """Draw a ten-cell bar for a ten-second action and return its cells."""
    # "Mining clay" is 11 wide and the bar leaves 22 columns for the rest.
    monkeypatch.setattr(_cli_impl, "get_terminal_size", lambda: (43, 24))
    action = Action("mine", "clay", 10.0)
    action.elapsed = elapsed
    action.draw()
    match = BAR.search(capsys.readouterr().out)
    assert match
    return match.group(0)


@pytest.mark.parametrize(
    "elapsed, bar",
    [
        (0.0, "░░░░░░░░░░"),
        (2.0, "██░░░░░░░░"),
        (2.125, "██▏░░░░░░░"),
        (2.25, "██▎░░░░░░░"),
        (2.375, "██▍░░░░░░░"),
        (2.5, "██▌░░░░░░░"),
        (2.625, "██▋░░░░░░░"),
        (2.75, "██▊░░░░░░░"),
        (2.875, "██▉░░░░░░░"),
        (9.5, "█████████▌"),
        (10.0, "██████████"),
        (12.0, "██████████"),
    ],
)
def test_bar_shows_fractions_of_a_cell_in_eighths(monkeypatch, capsys, elapsed, bar):
    assert draw(monkeypatch, capsys, elapsed) == bar
