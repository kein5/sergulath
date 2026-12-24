"""What driver run, hmd run and frame worn run share: the check of CMD, and the child and recovery exit codes.
The check that says why in one line is also for audio check and the commands of a suite."""

from __future__ import annotations

import argparse
import io
import sys
from contextlib import redirect_stderr, redirect_stdout

from .. import output
from ..core import host


def refusal(parser: argparse.ArgumentParser, argv: list[str]) -> str:
    """What `parser` says against a `sergulath` command, or against the one after its `--`; else ""."""
    if argv[0] != "sergulath":
        return ""  # another program can be one that setup makes
    said = io.StringIO()
    try:
        with redirect_stderr(said), redirect_stdout(io.StringIO()):
            args = parser.parse_args(argv[1:])
    except SystemExit as left:
        return said.getvalue().strip().splitlines()[-1] if left.code else ""  # 0: --help
    child = getattr(args, "during", None) or getattr(args, "command", None)  # a str is the name of this command
    return refusal(parser, child) if child and isinstance(child, list) else ""


def cannot_start(command: list[str]) -> str:
    """Why CMD cannot start, in one line; else ""."""
    if command[0] == "sergulath":
        from .. import cli  # it imports the commands

        return refusal(cli.build_parser(), command)
    return "" if host.program_found(command[0]) else f"found no program {command[0]!r} that can be started"


def check_command(command: list[str]) -> int | None:
    """None when CMD can start, else the exit code to leave with. For before anything is changed for CMD."""
    if command[0] == "sergulath":
        from .. import cli  # it imports the commands

        try:
            cli.build_parser().parse_args(command[1:])
            return None
        except SystemExit as left:  # argparse has printed the error, or the help that was asked for
            if not left.code:
                return output.OK
    elif not (why := cannot_start(command)):
        return None
    else:
        output.note(why)
    output.note("the command cannot start, so nothing was changed for it")
    return output.USAGE


def with_recovery(args, setup, recover, advice: str) -> int:
    command = args.command
    if command[0] == "sergulath":
        command = [sys.executable, "-m", "sergulath", *command[1:]]
    child_exit = None
    failed = interrupted = False
    try:
        setup()
        child_exit = host.run_attached(command, lambda: output.note(
            f"interrupted: waiting up to {host.INTERRUPTED_S:.0f} s for the command to end. Ctrl+C again ends it now"))
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        try:
            recover(interrupted)
        except (Exception, KeyboardInterrupt) as exc:
            failed = True
            output.note(f"recovery failed ({str(exc) or type(exc).__name__}), child_exit={child_exit}. {advice}")
    return output.FAILED if failed and args.strict_restore else child_exit
