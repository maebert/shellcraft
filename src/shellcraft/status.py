# -*- coding: utf-8 -*-

"""Program Status Protocol (OSC 7501).

Tells the terminal what the game is doing (working, blocked on a prompt, done,
failed) so it can show that outside the terminal grid. Terminals that don't
know the sequence ignore it.

Spec: https://www.superlogical.com/rex/docs/build/program-status
"""

import base64
import re
import sys

APP = "shellcraft"
STATES = ("idle", "working", "done", "blocked", "error", "clear")
KINDS = ("permission", "question", "auth")
MAX_MSG_BYTES = 2048

_ANSI = re.compile(r"\x1b\[[0-9:;?]*[ -/]*[@-~]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")

# True between a `working`/`blocked` report and the report that ends it.
_active = False


def _clean(msg: str) -> str:
    """Reduce text to one line of at most MAX_MSG_BYTES bytes of UTF-8.

    A terminal discards the whole report if its message holds a control
    character or is too long.
    """
    msg = _CONTROL.sub(" ", _ANSI.sub("", msg))
    msg = " ".join(msg.split())
    return msg.encode("utf-8")[:MAX_MSG_BYTES].decode("utf-8", errors="ignore")


def encode(
    state: str,
    msg: str | None = None,
    *,
    kind: str | None = None,
    progress: float | None = None,
) -> str:
    """Build the escape sequence for one report on the root record.

    Args:
        state: one of STATES.
        msg: one human-readable line saying what is happening.
        kind: what a `blocked` program waits for, one of KINDS.
        progress: percentage for `working` or `blocked`; None is indeterminate.
    """
    if state not in STATES:
        raise ValueError(f"Unknown program status state: {state!r}")

    # A report replaces its record completely, so every one names the app.
    pairs = [f"state={state}", f"app={APP}"]
    if state == "blocked" and kind in KINDS:
        pairs.append(f"kind={kind}")
    if state in ("working", "blocked") and progress is not None:
        pairs.append(f"progress={max(0, min(100, int(progress)))}")
    if msg and (text := _clean(msg)):
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        pairs.append(f"msg={encoded}")
    return "\x1b]7501;" + ":".join(pairs) + "\x1b\\"


def report(
    state: str,
    msg: str | None = None,
    *,
    kind: str | None = None,
    progress: float | None = None,
) -> None:
    """Send a report to the terminal. Does nothing when stdout is not one."""
    global _active
    _active = state in ("working", "blocked")

    sequence = encode(state, msg, kind=kind, progress=progress)
    stream = sys.stdout
    if stream.isatty():
        stream.write(sequence)
        stream.flush()


def active() -> bool:
    """Whether work is in flight: reported, and not yet ended."""
    return _active


def finish(state: str, msg: str | None = None) -> None:
    """End the work in flight with a final state; silent if there is none.

    Quick commands that never reported `working` or `blocked` leave no record
    behind this way.
    """
    if _active:
        report(state, msg)
