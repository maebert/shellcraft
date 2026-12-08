# -*- coding: utf-8 -*-

"""Basic CLI for ShellCraft."""

import datetime
import os
import platform
import sys
import traceback

from typing import Any, Callable

import click

from shellcraft import status
from shellcraft._cli_impl import (
    VERBS,
    Action,
    _format_cost,
    animate_automaton,
    confirm,
    echo,
    echo_alerts,
    handle_exception,
)
from shellcraft.exceptions import ResourceNotAvailable
from shellcraft.shellcraft import Game
from shellcraft.utils import get_project_version

click.disable_unicode_literals_warning = True


APP_NAME = "ShellCraft"
PYTHON_VERSION = platform.python_version()
APP_VERSION = get_project_version()
GAME: Game | None = None


def get_game(path: str | None = None) -> Game:
    global GAME
    if GAME:
        return GAME
    path = path or os.path.join(click.get_app_dir(APP_NAME), "config.json")
    GAME = Game.load(path) if os.path.exists(path) else Game.create(path)
    return GAME


def action_step(callback: Any, game: Game, name: str) -> Callable[..., None]:
    """Wrapper around actions.

    Args:
        callback: the command's own callback.
        game: the running game.
        name: the command, a key of VERBS.
    """

    def inner(**kwargs: Any) -> None:
        target = next((str(v) for v in kwargs.values() if v), "")
        label = f"{VERBS[name]} {target}".strip()
        # Do the action. Once it has reported `working`, every way out of here
        # reports how it ended, so the terminal isn't left showing stale work.
        try:
            callback(**kwargs)
            game.complete_missions()
            echo_alerts(game)
            game.tutorial.cont()
            game.save()
        except (click.Abort, KeyboardInterrupt):
            status.finish("idle")
            raise
        except SystemExit as e:
            if e.code:
                status.finish("error", f"Failed {label}")
            else:
                status.finish("done", f"Finished {label}")
            raise
        except Exception as e:
            status.finish("error", str(e))
            if game.state.debug:
                traceback.print_exc()
            else:
                handle_exception(e)
        else:
            status.finish("done", f"Finished {label}")

    return inner


def handle_debug(game: Game) -> None:
    if sys.argv[2] == "off":  # Disable hyperlapse
        game.state.debug = False
        echo("Debug mode is `off`")
    elif sys.argv[2] == "on":  # Enable hyperlapse
        game.state.debug = True
        echo("Debug mode is `on`")
    elif sys.argv[2] == "trigger":  # Trigger an event
        game.events.trigger(sys.argv[3])
    elif sys.argv[2] == "contract":  # Trigger an event
        game.add_mission("trade_proposal")
        game.save()
    elif sys.argv[2] == "automata":  # Trigger an event
        from shellcraft.automata import Automaton, World

        name = "".join(sys.stdin.readlines())
        w = World(game, 20, 20)
        a = Automaton(name)
        animate_automaton(a, w)

    echo_alerts(game)
    game.save()


def main(game_path: str | None = None) -> None:
    game = get_game(game_path)

    # Cheat mode, properly hardcoded.
    if len(sys.argv) > 2 and sys.argv[1] == "debug":
        handle_debug(game)
        sys.exit(0)

    # Remove all commands from the main group that are not enabled in the game yet.
    if not game.state.debug:
        cli.commands = {
            cmd: command
            for cmd, command in cli.commands.items()
            if cmd in game.state.commands_enabled
        }

    for cmd in ("mine", "craft", "research"):
        if cmd in cli.commands:
            cli.commands[cmd].callback = action_step(
                cli.commands[cmd].callback, game, cmd
            )
    cli()


@click.group(
    invoke_without_command=True, options_metavar="", subcommand_metavar="<command>"
)
@click.option("--version", is_flag=True, help="Prints the version number and exits.")
@click.pass_context
def cli(ctx: click.Context, version: bool) -> None:
    """ShellCraft is a command line based crafting game."""
    ctx.obj = game = get_game()

    if version:
        click.echo(f"{APP_NAME} {APP_VERSION} (Python {PYTHON_VERSION})")
    elif ctx.invoked_subcommand is None:
        if game.state.tutorial_step == 0:
            game.tutorial.cont()
        else:
            echo(ctx.get_help())


@cli.command(options_metavar="")
@click.pass_obj
def contract(game: Game) -> None:
    game.add_mission("trade_proposal")
    game.save()


@cli.command(options_metavar="")
@click.argument("resource", metavar="<resource>")
@click.pass_obj
def mine(game: Game, resource: str) -> None:
    """Mine a resource."""
    if resource not in game.state.resources_enabled:
        raise ResourceNotAvailable(resource)

    duration, quantity = game.mine(resource)
    game.save()

    action = Action("mine", resource, duration)
    action.do(skip=game.state.debug)


@cli.command(options_metavar="")
@click.argument("item", required=False, type=str, metavar="<item>")
@click.pass_obj
def craft(game: Game, item: Any) -> None:
    """Craft an item."""
    if not item:
        if not game.workshop.available_items:
            echo("There's nothing you can craft right now.", err=True)
        for item in game.workshop.available_items:
            echo("{} ({}) - {}", item, _format_cost(item.cost), item.description)
    else:
        item = game.workshop.get(item)

        if not item:
            echo(
                "No such item. Use 'shellcraft craft' to see a list of available items.",
                err=True,
            )
            return None

        if not game.workshop.is_available(item):
            echo("{} is not available yet.", item, err=True)
            return None

        if not game.workshop.can_afford(item):
            missing_resources = game.workshop._resources_missing_to_craft(item)
            e = f"Need another {_format_cost(missing_resources)} to craft {item}."
            echo(e, err=True)

        difficulty = game.craft(item)
        game.save()

        action = Action("craft", item.name, difficulty)
        action.do(skip=game.state.debug)


@cli.command(options_metavar="")
@click.argument("resource_types", nargs=-1, type=str, metavar="<resource>")
@click.pass_obj
def resources(game: Game, resource_types: tuple[str, ...] | None = None) -> None:
    """Show available resources."""
    types = resource_types or ("clay", "ore", "energy")
    for resource in types:
        if resource in game.state.resources_enabled:
            echo("*{}: {:.0f}*", resource, game.resources.get(resource))
        elif resource_types:
            echo("*{}* is not available yet.", resource, err=True, cont=True)


@cli.command(options_metavar="")
@click.pass_obj
def inventory(game: Game) -> None:
    """Commence a research projec."""
    if not game.tools:
        echo("You don't own any items", err=True)
    else:
        for item in game.tools:
            echo(str(item))
            # echo("${}$ ({:.0%})", item.name, item.condition / item.durability)


@cli.command(options_metavar="")
@click.pass_obj
def automata(game: Game) -> None:
    """Control your automata."""
    if not game.tools:
        echo("You don't own any automata", err=True)
    else:
        for item in game.automata:
            echo(str(item))
            # echo("${}$ ({:.0%})", item.name, item.condition / item.durability)


@cli.command(options_metavar="")
@click.argument("project", required=False, type=str, metavar="<project>")
@click.pass_obj
def research(game: Game, project: Any = None) -> None:
    """Show owned items and their condition."""
    if not project:
        for item in game.lab.available_items:
            echo("{} ({} sec) - {}", item, item.difficulty, item.description)
        if not game.lab.available_items:
            echo("There are currently no projects available for research.", err=True)
    else:
        # Researching something now
        if game.is_busy:
            from shellcraft.utils import format_duration

            action = game.state.action
            assert action is not None and action.completion is not None
            dt = action.completion - datetime.datetime.now()
            target = f" {action.target}" if action.target else ""
            echo(
                "You're busy {}{} for another {}.",
                VERBS[action.task],
                target,
                format_duration(dt.total_seconds()),
                err=True,
            )

        project = game.lab.get(project)
        if not project:
            echo(
                "No such research project. Use 'shellcraft research' to see a list of available projects.",
                err=True,
            )

        if project.name in game.state.research_completed:
            echo("You've already researched {}.", project, err=True)
            return None

        if not game.lab.is_available(project):
            echo("You can't research {} yet.", project, err=True)
            return None

        difficulty = game.research(project)
        game.save()

        action = Action("research", project.name, difficulty)
        action.do(skip=game.state.debug)


@cli.command(options_metavar="")
@click.option(
    "--force", is_flag=True, help="Don't question my orders, just execute them!"
)
@click.pass_obj
def reset(game: Game, force: bool) -> None:
    """Reset all progress."""
    question = "Do you really want to reset the game and start over again?"
    if force or confirm(question, question):
        if game.save_file is None:
            raise click.ClickException("No save_file is configured; cannot reset.")
        Game.create(game.save_file)
        echo("Tohu wa-bohu.")
    else:
        echo("Nevermind then.")


@cli.command()
@click.pass_obj
def tutorial(game: Game) -> None:
    """Print the last step of the tutorial."""
    game.tutorial.print_last_step()


if __name__ == "__main__":
    main()
