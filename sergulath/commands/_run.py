"""Shared child and recovery exit semantics for driver run and hmd run."""

import subprocess
import sys

from .. import output


def with_recovery(args, setup, recover, advice: str) -> int:
    command = args.command
    if command[0] == "sergulath":
        command = [sys.executable, "-m", "sergulath", *command[1:]]
    child_exit = None
    failed = interrupted = False
    try:
        setup()
        child_exit = subprocess.run(command).returncode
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
