# -*- coding: utf-8 -*-

"""CLI implementations."""

import re
import sys
import textwrap
import time
from itertools import zip_longest
from shutil import get_terminal_size
from typing import Any

import click

from shellcraft import status
from shellcraft._colors import Color, Gradient
from shellcraft.grammar import VERBS, Grammar

RESOURCE_COLORS = {
    "clay": Color.yellow,
    "ore": Color.green,
    "command": Color.grey,
    "craft": Color.purple,
    "research": Color.blue,
    "automata": Color.pink,
}


def handle_exception(e: Exception) -> None:
    """Echo error message and shut down.

    Args:
        e: Exception
    """
    echo(str(e), err=True)


def alen(s: str) -> int:
    """Length of a string without ANSI characters."""
    return len(s) - len("".join(re.findall(r"((?:\x1b|\033)\[[\d:;]+m)", s)))


def grid_echo(*cols) -> int:
    """Align columns into a grid and echo.

    Args:
        cols: str - columns to print
    Returns:
        int - max height
    """
    cols = [box(col, join=False) for col in cols]
    col_lengths = [max(map(alen, col)) for col in cols]
    line_fmt = "{:{}}" * len(cols)
    for parts in zip_longest(*cols, fillvalue=""):
        values = [j for i in zip(parts, col_lengths) for j in i]
        line = line_fmt.format(*values)
        click.echo(line)
    click.echo()
    return max(map(len, cols))


def box(s: str, join: bool = True) -> str | list[str]:
    """Draw a box around a string.

    Args:
        s: str
        join: bool - if true, return a string. Else, return list of lines.
    """
    lines = s.splitlines()
    w = max(map(alen, lines))
    result: list[str] = ["╭" + "─" * w + "╮"]
    result += [f"│{line:{w}}│" for line in lines]
    result += ["╰" + "─" * w + "╯"]
    if join:
        return "\n".join(result)
    return result


def draw_world(world, automaton, w: int, h: int) -> str:
    def _field(**resources: float) -> str:
        clay = resources.get("clay", 0)
        ore = resources.get("ore", 0)
        elevation = resources.get("elevation", 0)
        if ore:
            return Gradient.green("█", ore)
        elif clay:
            return Gradient.yellow("█", clay)
        else:
            return Gradient.dark("█", elevation)

    result = []
    x, y = automaton.x, automaton.y

    for py in range(y - h // 2, y + h // 2 + 1):
        row = ""
        for px in range(x - w // 2, x + w // 2 + 1):
            if px == x and py == y:
                row += RESOURCE_COLORS["automata"]("▲▶▼◀︎"[automaton.direction])
            else:
                row += _field(**world.get_resources(px, py))
        result.append(row)
    return "\n".join(result)


def draw_automaton_state(automaton) -> str:
    s = ""
    for line in automaton.name._cells:
        for cell in line:
            s += click.style(
                cell.symbol.strip() or "·", bg=[None, "yellow", "red"][cell.state]
            )
        s += "\n"
    return s


def animate_automaton(automaton, world) -> None:
    while True:
        automaton.step()
        a = draw_automaton_state(automaton)
        w = draw_world(world, automaton, 15, 9)
        height = grid_echo(a, w)
        time.sleep(1)
        click.echo(f"\x1b[{height + 2}A")


def echo_alerts(game) -> None:
    """Display all alerts that are currently queued up."""
    for m in game._messages:
        echo(m, use_cursor=True)
    game._messages = []


def _color_in(match: re.Match[str]) -> str:
    s = match.group(0)
    color = Color.white
    if s.startswith("$"):
        color = RESOURCE_COLORS["craft"]
    elif s.startswith("%"):
        color = RESOURCE_COLORS["research"]
    elif s.startswith("`"):
        color = RESOURCE_COLORS["command"]
    elif s.startswith("*"):
        for res, col in RESOURCE_COLORS.items():
            if res in s:
                color = col
    else:
        color = Color.grey
    return color(s.strip("$*%`"))


def _format_str(s: str) -> str:
    return re.sub(r"(([\$\*%`])[{};:.a-z0-9_\- \n]+(\2))", _color_in, s)


def _unformat_str(s: str) -> str:
    return re.sub(r"(([\$\*%`])([{};:.a-z0-9_\- ]+)(\2))", r"\3", s)


def _format_cost(cost: Any) -> str:
    """Format a cost mapping. Accepts a dict or any iterable of (key, value) pairs."""
    items = cost.items() if hasattr(cost, "items") else cost
    return ", ".join(f"*{v} {k}*" for k, v in items)


def confirm(prompt: str, label: str) -> bool:
    """Show a yes/no prompt, reporting to the terminal that we wait on the user.

    Args:
        prompt: the prompt as displayed.
        label: the same question as plain text.
    """
    in_flight = status.active()
    status.report("blocked", label, kind="permission")
    try:
        answer = click.confirm(prompt)
    except click.Abort:
        status.report("idle")
        raise
    # Answered: back to the work the prompt interrupted, if there was any.
    status.report("working" if in_flight else "idle")
    return answer


def ask(msg: str) -> bool:
    """Show a confirmation prompt."""
    return confirm("❯ " + _format_str(msg), _unformat_str(msg))


def echo(s: str, *vals: Any, **kwargs: Any) -> None:
    """Echo a string with colours.

    Args:
        err (bool): If True, print to stderr
        use_cursor (bool): If True, use interaction cursor
    """
    if vals:
        s = s.format(*vals)

    err = kwargs.pop("err", False)
    cont = kwargs.pop("cont", False)
    use_cursor = kwargs.pop("use_cursor", False)

    grammar_match = re.search("^~([a-zA-Z0-9_]+)~ *", s)
    if grammar_match:
        grammar_name = grammar_match.group(1)
        end = grammar_match.end()
        s = s[end:]
        grammar = Grammar.grammars[grammar_name]
        s = grammar.generate(s)
    if use_cursor:
        s = "❯ " + s

    term_width, _ = get_terminal_size()

    result = ""
    for line in s.splitlines():
        if not line.startswith(">"):
            wrapped_lines = textwrap.wrap(line, width=min(80, term_width - 2))
            if wrapped_lines:  # If there are wrapped lines
                for l in wrapped_lines:
                    result += l + "\n"
            else:  # If it's an empty line
                result += "\n"
        else:
            # Format letter

            line = line.replace("> > ", "\n")
            line = line.replace("> ", "")
            w = min(60, term_width - 12)
            result += Color.paper(" ╭┄┬┄" + "┄" * w + "┄╮\n")
            result += Color.paper(" ╰┄┤ " + " " * w + " ┊\n")
            for paragraph in filter(bool, line.splitlines()):
                for l in textwrap.wrap(paragraph, width=w, replace_whitespace=False):
                    result += Color.paper("   ┊ ") + l
                    result += " " * (w - len(_unformat_str(l))) + Color.paper(" ┊\n")
                result += Color.paper("   ┊ " + " " * w + " ┊\n")
            result += Color.paper("   ┊ ╭" + "┄" * w + "┴┄╮\n")
            result += Color.paper("   ╰┄┴" + "┄" * w + "┄┄╯\n")
    result = result.rstrip("\n")
    # if not use_cursor:
    #     result += "\n"
    if err:
        click.echo(Color.red(_unformat_str(result)), err=True)
        if not cont:
            sys.exit(1)
    else:
        click.echo(_format_str(result))


class Action:
    """Represent an action that takes some time to complete."""

    def __init__(self, action: str, target: str, duration: float) -> None:
        """Set up the new action.

        Args:
            action (str): name of the action
            duration (float): duration of the action in seconds
            color (str): color representing the action if progress bar is used.
        """
        self.duration = duration
        self.color = (
            RESOURCE_COLORS[target] if action == "mine" else RESOURCE_COLORS[action]
        )
        self.dark_color = self.color.mix(Color.dark, 0.7)
        target_str = f"*{target}*" if action == "mine" else target
        self.action = _format_str(f"{VERBS[action]} {target_str}".capitalize())
        self.label = f"{VERBS[action]} {target}".capitalize()
        self.elapsed = 0.0

    def _eta(self) -> str:
        """Friendly formatted ETA."""
        t = self.duration - self.elapsed
        if t < 1:
            return f"{t:.2f}s"
        elif t < 60:
            return f"{t:.0f}s"
        elif t < 3600:
            return f"{t // 60:.0f}m {t % 60:.0f}s"
        else:
            return f"{t // 3600:.0f}h {(t % 3600) / 60:.0f}m"

    def draw(self) -> None:
        """Echo the current progress bar."""
        term_width, _ = get_terminal_size()
        # Overhead beyond bar_width: 2 spaces + 18-wide info field, plus a spare
        # column so the line never wraps.
        bar_width = max(1, term_width - alen(self.action) - 22)
        progress = min(1.0, self.elapsed / self.duration) * bar_width
        full = int(progress)
        # The cell being filled grows from the left, one eighth at a time.
        eighths = int(progress % 1 * 8)
        partial = "▏▎▍▌▋▊▉"[eighths - 1] if eighths else ""
        remaining = bar_width - full - len(partial)
        info = self._eta()
        bar = "\r{} {}{} {:<18}".format(
            self.action,
            self.color("█" * full + partial),
            self.dark_color("░" * remaining),
            info,
        )
        click.echo(bar, nl=False)

    def do(self, skip: bool = False) -> None:
        """Start the action."""
        if skip:
            return
        term_width, _ = get_terminal_size()
        blocks = term_width - len(self.action) - 20.0
        delta = min(1, self.duration / blocks / 8)
        if self.duration - self.elapsed <= 2:
            delta = min(delta, 0.85)
        reported = -1
        while self.elapsed < self.duration:
            percent = int(self.elapsed / self.duration * 100)
            if percent != reported:
                status.report("working", self.label, progress=percent)
                reported = percent
            self.draw()
            time.sleep(delta)
            self.elapsed += delta
        term_width, _ = get_terminal_size()
        click.echo("\r" + " " * (term_width - 1) + "\r", nl=False)
