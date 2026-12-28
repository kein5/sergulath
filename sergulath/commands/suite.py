"""sergulath suite: run end-to-end cases from a case file and sum them up.

  suite list --cases FILE            The cases, their groups and whether they can run.
  suite plan --cases FILE [--only ID ...] [--slow] [--require-profile]
                                     Preview setup, cases and teardown offline. Exit 0 even
                                     with no planned cases. Reset is conditional on failure.
  suite run --cases FILE [--only ID ...] [--slow] [--require-profile] [--record DIR] [--strict-cleanup]
                                     Run setup, the cases in order, then teardown (always, also
                                     after a failure or an interruption). When no case will run,
                                     setup and teardown do not either. One line per case, then
                                     a summary. With --record, the runner saves command
                                     output to DIR/<n>-<command>.log even on nonzero exit.
                                     Timeouts and launch failures produce no command log.

Statuses: pass; fail (a step's exit code or JSON did not match); error (a setup failed, so the
case could not run); unsupported (no means yet, with the reason); manual (needs a person, with
the reason); skipped (a long case, without --slow). Only fail and error count as failures.

Exit codes: 0 no failure and no error; 1 a case failed or errored, or no case was run; 2 a bad
case file; 4 the runner itself failed or --strict-cleanup detected a failed reset or teardown
(overrides 1).
The file format is in sergulath/core/suite.py and the bundled
suites are in suites/.
"""

from __future__ import annotations

import argparse
import io
import re
from collections.abc import Iterator
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from .. import output
from ..core import host
from ..core import suite as core
from . import app as app_command
from . import asr as asr_command
from . import audio as audio_command
from . import controller as controller_command
from . import frame as frame_command
from . import logs as logs_command
from . import overlay as overlay_command
from . import settings as settings_command
from . import sleep as sleep_command
from . import soak as soak_command
from . import tts as tts_command
from . import view as view_command
from . import watch as watch_command
from ._run import refusal

NAME = "suite"
HELP = "run end-to-end cases from a case file and sum up pass, fail and skip"

MARK = {core.PASS: "PASS", core.FAIL: "FAIL", core.ERROR: "ERROR", core.UNSUPPORTED: "UNSUPPORTED", core.MANUAL: "MANUAL",
        core.SKIPPED: "SKIPPED"}


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    for name, text in (("list", "list the cases"), ("plan", "preview the run offline"), ("run", "run the cases")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--cases", required=True, metavar="FILE", help="case file (TOML)")
        if name in ("plan", "run"):
            p.add_argument("--only", action="append", metavar="ID", help="select only this case (repeatable)")
            p.add_argument("--require-profile", action="store_true",
                           help="reject commands that default to ASTAROT unless they name --profile")
            p.add_argument("--slow", action="store_true", help="include the long cases (slow = true)")
        if name == "run":
            p.add_argument("--record", metavar="DIR", help="log each command under DIR, with what it printed until its time was up (none if it could not start)")
            p.add_argument("--strict-cleanup", action="store_true",
                           help="exit 4 if reset or teardown fails, even if a case also failed")
        output.add_format(p)


def _recorder(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    count = [0]

    def log(argv, done):
        count[0] += 1
        name = re.sub(r"[^A-Za-z0-9_.-]+", "-", "-".join(argv[:4]))[:60]
        ended = "timed out" if done.returncode is None else f"exit {done.returncode}"
        stdout, stderr = ("(not known: a program that the command started keeps it open)" if printed is None else printed
                          for printed in (done.stdout, done.stderr))
        (folder / f"{count[0]:03d}-{name}.log").write_text(
            f"$ {' '.join(argv)}\n{ended}\n--- stdout\n{stdout}\n--- stderr\n{stderr}", encoding="utf-8")
    return log


class _PreviewParser(argparse.ArgumentParser):
    """Never print child arguments, show help or exit while inspecting a command."""

    def error(self, message):
        raise ValueError("invalid command")

    def print_help(self, file=None):
        raise ValueError("help requested")


def _operation(argv: list[str]) -> tuple[str, str | None]:
    from . import COMMANDS

    # External commands can take arbitrary positional text. Only show the executable name.
    if argv[0] != "sergulath":
        return Path(argv[0]).name, None
    command = next((c for c in COMMANDS if len(argv) > 1 and c.NAME == argv[1]), None)
    if command is None:
        return "sergulath", None
    parser = _PreviewParser(prog=command.NAME)
    command.add_arguments(parser)
    try:
        args = parser.parse_args(argv[2:])
    except ValueError:
        return command.NAME, None
    action = getattr(args, "action", None)
    if (command.NAME, action) == ("caption", "sample"):
        action += " " + args.state
    if (command.NAME, action) == ("controller", "dashboard"):
        action += " " + args.dashboard_action
    return command.NAME, action


def _parsed_commands(parser: argparse.ArgumentParser, argv: list[str]) -> Iterator[argparse.Namespace]:
    """Include each wrapper as well as the command it runs after --."""
    while argv and argv[0] == "sergulath":
        try:
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                args = parser.parse_args(argv[1:])
        except SystemExit:
            return
        yield args
        child = getattr(args, "during", None) or getattr(args, "command", None)
        if not isinstance(child, list):
            return
        argv = child


MISSING_PROFILE = "specify --profile explicitly instead of defaulting to ASTAROT"


INPUT_CHECKS = {"app": app_command.input_refusal, "asr": asr_command.input_refusal,
                "audio": audio_command.input_refusal, "controller": controller_command.input_refusal,
                "frame": frame_command.input_refusal, "logs": logs_command.input_refusal,
                "overlay": overlay_command.input_refusal, "settings": settings_command.input_refusal,
                "sleep": sleep_command.input_refusal,
                "soak": soak_command.input_refusal, "tts": tts_command.input_refusal,
                "view": view_command.input_refusal, "watch": watch_command.input_refusal}


def refused(suite: core.Suite, cases: list[core.PlannedCase], *, require_profile=False) -> Iterator[tuple[str, list[str], str]]:
    """(where, command, why) for each `sergulath` command to be run that its parser or profile refuses: a mistake
    in the file, unless a step expects that exit code. Explicit profile checks still apply to such steps."""
    from .. import cli  # it imports the commands

    planned = [item.case for item in cases if item.state == core.PLANNED]
    implicit = object()
    parser = cli.build_parser(default_profile=implicit) if require_profile and planned else cli.build_parser()
    hooks = {"suite.setup": suite.setup, "suite.teardown": suite.teardown, "suite.reset": suite.reset}
    for name in dict.fromkeys(case.phase for case in planned if case.phase):
        hooks |= {f"phase.{name}.setup": suite.phases[name].setup, f"phase.{name}.teardown": suite.phases[name].teardown}
    commands = [(f"{where}, command {n}", argv, False) for where, hook in hooks.items() for n, argv in enumerate(hook, 1)]
    commands += [(f"case {case.id}, step {n}", step.run, output.USAGE in step.exit)
                 for case in planned for n, step in enumerate(case.steps, 1)]
    for where, argv, expects_usage in commands:
        if expects_usage and not require_profile:
            continue
        if why := refusal(parser, argv):
            if not expects_usage:
                yield where, argv, why
            continue
        for args in _parsed_commands(parser, argv):
            if getattr(args, "profile", None) is implicit:
                yield where, argv, MISSING_PROFILE
            elif not expects_usage and args.tool in INPUT_CHECKS:
                if why := INPUT_CHECKS[args.tool](args):
                    yield where, argv, why


def _one_line(text: str) -> str:
    """Keep control characters from changing the terminal or adding apparent plan rows."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def _plan(suite: core.Suite, args) -> int:
    cases = core.select(suite, args.only, args.slow)
    counts = dict.fromkeys((core.PLANNED, core.SKIPPED, core.MANUAL, core.UNSUPPORTED), 0)

    def emit(row, text):
        # Keep each plan row intact for readers that use splitlines().
        output.emit(row, _one_line(text), args.format, ensure_ascii=True)

    def operations(source, commands, phase=""):
        scope = "phase" if phase else "suite"
        for argv in commands:
            command, action = _operation(argv)
            row = {"source": source, "scope": scope, "phase": phase or None,
                   "command": command, "action": action}
            label = source
            if source == "reset":
                row["conditional"] = True
                label = "reset (only after case failure)"
            name = f"{command} {action}" if action else command
            emit(row, f"{label:<11} {phase or scope:<10} {name}")

    if not core.idle(cases):
        operations("setup", suite.setup)
    active = ""
    for item in cases:
        case = item.case
        if item.changes_phase(active):
            if active:
                operations("teardown", suite.phases[active].teardown, active)
            active = case.phase
            if active:
                operations("setup", suite.phases[active].setup, active)
        counts[item.state] += 1
        text = f"{item.state:<11} {case.phase or '-':<10} {case.id}"
        if item.reason:
            text += f" ({item.reason})"
        emit({"source": "case", "id": case.id, "phase": case.phase or None,
              "state": item.state, "reason": item.reason}, text)
    if active:
        operations("teardown", suite.phases[active].teardown, active)
    if core.idle(cases):
        output.note("no case will run, so suite run would leave out setup and teardown too, and exit 1")
    else:
        operations("teardown", suite.teardown)
        operations("reset", suite.reset)
    totals = ", ".join(f"{count} {state}" for state, count in counts.items())
    emit({"source": "summary", "selected": len(cases), **counts},
         f"{totals} (of {len(cases)} selected)")
    return output.OK


def run(args) -> int:
    if args.cases == "" or (host.WINDOWS and not args.cases.strip(" ")):
        output.note("--cases requires a non-empty file path")
        return output.USAGE
    try:
        suite = core.load(Path(args.cases))
        if args.action == "plan":
            core.validate_plan(suite)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        if args.action == "plan":
            # Loader errors can include a whole TOML table, including private step arguments.
            output.note("bad case file: check the path, TOML syntax and suite fields")
            return output.USAGE
        if isinstance(e, AttributeError):
            raise
        output.note(f"bad case file: {e}")
        return output.USAGE
    if args.action == "list":
        for case in suite.cases:
            state = ("unsupported" if case.unsupported else "manual" if case.manual
                     else "slow" if case.slow else "runnable")
            output.emit({"id": case.id, "group": case.group, "phase": case.phase or None, "title": case.title,
                         "state": state, "reason": case.unsupported or case.manual},
                        f"{case.id:<6} {case.group:<10} {case.phase or '-':<8} {state:<11} {case.title}", args.format)
        return output.OK
    unknown = [i for i in (args.only or []) if i not in {c.id for c in suite.cases}]
    if unknown:
        output.note(f"unknown case ids: {', '.join(unknown)}")
        return output.USAGE

    selected = core.select(suite, args.only, args.slow)
    mistakes = list(refused(suite, selected, require_profile=args.require_profile))
    for where, argv, why in mistakes:
        if args.action == "plan" and why != MISSING_PROFILE:  # it shows no arguments
            why = f"`{' '.join(dict.fromkeys(('sergulath', _operation(argv)[0])))}` does not take these arguments"
        output.note(_one_line(f"bad case file: {where}: {why}"))
    if mistakes:
        return output.USAGE
    if args.action == "plan":
        return _plan(suite, args)
    if args.record == "" or (host.WINDOWS and args.record and not args.record.strip(" ")):
        output.note("--record requires a non-empty directory")
        return output.USAGE

    def show(result: core.CaseResult) -> None:
        text = f"{MARK[result.status]:<11} {result.id:<6} {result.title}"
        if result.reason:
            text += f" ({result.reason})"
        output.emit({"source": "case", **result.to_dict()}, text, args.format)

    cleanup_errors = []
    results, problem = core.run_suite(suite, args.only, show, _recorder(Path(args.record)) if args.record else None,
                                      slow=args.slow, cleanup_errors=cleanup_errors)
    totals = core.summary(results)
    if problem:
        output.note(problem)
    if core.idle(selected):
        output.note("no case was run, and neither were setup and teardown")
    cleanup_text = f", cleanup errors: {len(cleanup_errors)}" if cleanup_errors else ""
    output.emit({"source": "summary", "suite": suite.name, **totals, "problem": problem or None,
                 "cleanup_errors": cleanup_errors},
                f"{suite.name}: {totals['pass']} passed, {totals['fail']} failed, {totals['error']} errors, "
                f"{totals['unsupported']} unsupported, {totals['manual']} manual, {totals['skipped']} skipped "
                f"(of {totals['cases']}){cleanup_text}", args.format)
    if args.strict_cleanup and cleanup_errors:
        return output.FAILED
    return output.NOT_MET if totals["fail"] or totals["error"] or core.idle(selected) else output.OK
