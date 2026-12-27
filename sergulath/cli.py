"""SERGULATH's command line, its primary interface.

Every capability is a subcommand that can be scripted: data on stdout (text or JSON Lines),
messages on stderr, no prompts, and documented exit codes (`sergulath.output`).
"""

from __future__ import annotations

import argparse
import sys
from contextlib import nullcontext

from . import __version__, output, profiles
from .commands import COMMANDS
from .commands.lock import EFFECTS
from .core import diagnosis, host, lock
from .core.steamvr import SteamVRNotRunning

# Direct launches only. A suite step or child command can invoke any of these.
STEAMVR_STARTS = (
    "steamvr start", "hmd on", "hmd off", "hmd run",
    "view open", "view close", "chaperone restore",
)
STEAMVR_RESTARTS = (
    "settings set", "settings restore", "driver register", "driver unregister", "driver run", "sleep run",
)

EPILOG = f"""exit codes: 0 done, 1 ran but found nothing (or not available on this OS),
2 usage error, 3 SteamVR is unavailable, 4 failed
frame overlays returns 3 for headset OpenVR initialization errors and 4 for interface errors,
overlays it could not read and images it could not copy back.
Read-only commands never start SteamVR.
These commands can start SteamVR through Steam:
  {", ".join(STEAMVR_STARTS)}
Only with --restart:
  {", ".join(STEAMVR_RESTARTS)}
Suite steps and child commands can invoke these commands too.
driver run and hmd run pass through the child's exit code unless --strict-restore reports recovery failure (4)."""


def build_parser(*, default_profile="astarot") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sergulath",
        description="Operate and check SteamVR overlay apps on a real headset.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"sergulath {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for command in COMMANDS:
        p = sub.add_parser(command.NAME, help=command.HELP, description=command.__doc__,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
        command.add_arguments(p)
        if p.get_default("profile") == "astarot":
            p.set_defaults(profile=default_profile)
        p.set_defaults(run=command.run, tool=command.NAME)  # `command` is taken: hmd/driver run use it for CMD
    return parser


# Commands that start, quit or restart SteamVR, or change its headset, drivers or settings: they
# take the SteamVR lease (`core.lock`), so two sessions on one PC cannot run them over each other.
LOCKED = {
    "steamvr": {"start", "stop"},
    "sleep": {"run"},
    "settings": {"set", "restore"},
    "hmd": {"on", "off", "run"},
    "driver": {"register", "unregister", "run", "worn"},
    "view": {"open", "close"},
    "chaperone": {"apply", "restore"},
    "suite": {"run"},
    "overlay": {"press"},
    "controller": {"connect", "disconnect", "pose", "button", "dashboard"},
}

# These too have something to undo or to end when they are told to end. A read-only command ends on the spot,
# also while a call into OpenVR hangs: Python would not get to undo anything then.
UNDOING = {"frame": {"overlays", "worn"}, "upgrade": {"check"}, "audio": {"check"}}


def _held() -> set[str]:
    """Snapshots of the changes that still hold the lease."""
    try:
        return {hold["snapshot"] for hold in (lock.live(lock.read()) or {}).get("holds", [])}
    except (OSError, RuntimeError):  # this only adds to an error that is already reported
        return set()


def _name_undo(args) -> None:
    """After a failure: the change this command made and did not undo, and what to do, as `lock diagnose` sees it."""
    left = _held() - args.held_before if hasattr(args, "held_before") else None  # it never got the lease
    if not left:
        return
    step = diagnosis.diagnose()["next"]
    if step["actor"] != "owner" or step["reason"] == "sleep_trial":  # its parent, or the trial itself, takes care of it
        return
    output.note(f"this command's change is not undone yet ({', '.join(sorted(left))}). "
                + (f"To undo it, run `{step['command']}` in this folder ({EFFECTS[step['effect']]})" if step["command"]
                   else "Check it with `sergulath lock diagnose` before you undo it"))


def _run(args) -> int:
    if getattr(args, "dashboard_action", None) == "status":
        return args.run(args)
    if getattr(args, "action", None) in LOCKED.get(args.tool, ()):
        command = f"{args.tool} {args.action}"
        if command == "hmd run" and args.with_driver:
            command = "hmd run --with-driver"
        with lock.steamvr(command):
            args.held_before = _held()
            return args.run(args)
    return args.run(args)


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        undoes = getattr(args, "action", None) in LOCKED.get(args.tool, UNDOING.get(args.tool, ()))
        try:
            with host.undone_when_told_to_end() if undoes else nullcontext():
                return _answer(args)
        except output.Lost as e:
            output.note(str(e))
            _name_undo(args)
            return output.FAILED
    finally:
        output.drop_unwritten()


def _answer(args) -> int:
    try:
        return _run(args)
    except output.Lost:
        raise
    except lock.Busy as e:
        output.note(str(e))
        if getattr(args, "format", "text") == "json":
            output.emit({"source": args.tool, "status": "busy", "lease": e.lease, "reason": str(e)}, "", "json")
        return output.FAILED
    except SteamVRNotRunning as e:
        output.note(f"{e}. Start SteamVR first with `sergulath steamvr start`.")
        _name_undo(args)
        return output.STEAMVR_NOT_RUNNING
    except host.NotSupportedHere as e:
        # Reported like other unsupported checks (`upgrade`): exit 1 and, in JSON, status "unsupported",
        # so a suite step with `unsupported_when` counts it apart from failures.
        output.note(str(e))
        if getattr(args, "format", "text") == "json":
            output.emit({"source": args.tool, "status": "unsupported", "unsupported_on": host.system_name(),
                         "feature": e.feature, "reason": str(e)}, "", "json")
        return output.NOT_MET
    except (profiles.UnknownProfile, profiles.InvalidProfile) as e:
        output.note(str(e))
        return output.USAGE
    except KeyboardInterrupt:
        output.note("interrupted")
        _name_undo(args)
        return output.FAILED
    except Exception as e:  # noqa: BLE001 - one line on stderr and a stable exit code
        output.note(f"{type(e).__name__}: {e}")
        _name_undo(args)
        return output.FAILED


if __name__ == "__main__":
    sys.exit(main())
