"""What driver run, hmd run and frame worn run share: the check of CMD, and the child and recovery exit codes."""

import sys

from .. import output
from ..core import host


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
    elif host.program_found(command[0]):
        return None
    else:
        output.note(f"found no program {command[0]!r} that can be started")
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
