"""Run a suite of end-to-end cases from a case file (TOML), and sum up pass, fail and skip.

A case file:

    [suite]
    name = "astarot-e2e"
    # Run once before the cases and once after them, also when a case fails or the run is
    # interrupted (teardown always). Each entry is one command line.
    setup = [["sergulath", "hmd", "on", "--with-driver"]]
    teardown = [["sergulath", "hmd", "off"]]
    # Run only after a case with status "fail" to restore a known state.
    # If setup fails, the case gets status "error" and the runner skips reset.
    reset = [["sergulath", "app", "home"]]

    [[case]]
    id = "S-01"
    group = "startup"
    title = "SteamVR runs and the app's overlays exist"
    steps = [
        { run = ["sergulath", "steamvr", "status", "--no-devices"] },
        { run = ["sergulath", "overlay", "--key", "ASTAROT0", "--format", "json"],
          json = { found = true } },
    ]

    [[case]]
    id = "W-04"
    group = "watch"
    title = "Tracking comes back after the headset is lifted"
    unsupported = "needs a person to lift the headset; the virtual headset has no tracking loss to recover from"

A step passes when its exit code is in `exit` (default [0]) and, with `json`, some JSON line of
its output has every given key at the given value ("a.b" reaches into objects). `sergulath` at
the start of a command runs this package with the same Python. `wait` (seconds) pauses before a
step. A step that takes longer than `timeout` (seconds, default 300) fails. On Linux it is
interrupted as by Ctrl+C, with what it started, and has 3 minutes to undo what it did before it is
killed; on Windows it is killed at once, and what it started goes on. A case with `unsupported`
(no means yet) or `manual` (needs a person) is not run and is counted apart from failures, with
its reason. A key that is not part of the format makes the whole file bad (exit 2), so a
misspelled `teardown` or `manual` is found before anything runs. So does a `sergulath` command with
an action or option that it does not have, among those to be run, unless the step's `exit` has 2.
"""

from __future__ import annotations

import getopt
import json
import math
import os
import re
import subprocess
import sys
import time
import tomllib
import uuid
from contextlib import suppress
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from . import chaperone, driver, host, settings

SLEEP_LIMIT_SECONDS = 2**63 / 1_000_000_000

PLANNED = "planned"
PASS, FAIL, UNSUPPORTED, MANUAL, ERROR, SKIPPED = "pass", "fail", "unsupported", "manual", "error", "skipped"

TIMEOUT_LIMIT_SECONDS = 2**63 / 1_000_000_000


@dataclass
class Step:
    run: list[str]
    exit: list[int] = field(default_factory=lambda: [0])
    json: dict = field(default_factory=dict)
    unsupported_when: dict = field(default_factory=dict)
    wait: float = 0.0
    timeout: float = 300.0
    hmd_token: str = field(default="", init=False, repr=False)
    expected_hmd: str = field(default="", init=False, repr=False)
    boundary_marker: Path | None = field(default=None, init=False, repr=False)


_STEP_KEYS = tuple(f.name for f in fields(Step) if f.init)


@dataclass
class Case:
    id: str
    title: str
    group: str = ""
    steps: list[Step] = field(default_factory=list)
    unsupported: str = ""
    manual: str = ""
    note: str = ""
    phase: str = ""
    slow: bool = False
    stop_on_failure: bool = False


@dataclass
class Phase:
    setup: list[list[str]] = field(default_factory=list)
    teardown: list[list[str]] = field(default_factory=list)


@dataclass
class Suite:
    name: str
    cases: list[Case]
    setup: list[list[str]] = field(default_factory=list)
    teardown: list[list[str]] = field(default_factory=list)
    phases: dict[str, Phase] = field(default_factory=dict)
    reset: list[list[str]] = field(default_factory=list)


@dataclass
class StepResult:
    run: list[str]
    exit_code: int | None
    ok: bool
    why: str = ""
    seconds: float = 0.0
    unsupported: bool = False


@dataclass
class CaseResult:
    id: str
    title: str
    group: str
    status: str
    reason: str = ""
    steps: list[StepResult] = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class CaseFileError(ValueError):
    pass


def _refuse_unknown(table: dict, where: str, known: tuple[str, ...]) -> None:
    """Left out, a misspelled `teardown` would not run and a misspelled `manual` would start the case."""
    for key in table:
        if key not in known:
            raise CaseFileError(f"{where} has an unknown key {key!r} (known: {', '.join(known)})")


def load(path: Path) -> Suite:
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    _refuse_unknown(data, "the file", ("suite", "phase", "case"))
    head = data.get("suite", {})
    if not isinstance(head, dict):
        raise CaseFileError("[suite] must be a table")
    _refuse_unknown(head, "[suite]", ("name", "setup", "teardown", "reset"))
    cases = []
    seen = set()
    raw_cases = data.get("case", [])
    if not isinstance(raw_cases, list) or not all(isinstance(raw, dict) for raw in raw_cases):
        raise CaseFileError("expected case to be an array of tables")
    for raw in raw_cases:
        if "id" in raw and not isinstance(raw["id"], str):
            raise CaseFileError(f"a case id must be a string, not {type(raw['id']).__name__}")
        if "id" not in raw or "title" not in raw:
            raise CaseFileError(f"a case needs an id and a title: {raw}")
        if not isinstance(raw.get("group", ""), str):
            raise CaseFileError(f"case {raw['id']} needs a string for group")
        if raw["id"] in seen:
            raise CaseFileError(f"case id {raw['id']} appears twice")
        _refuse_unknown(raw, f"case {raw['id']}", tuple(f.name for f in fields(Case)))
        if not isinstance(raw["title"], str):
            raise CaseFileError(f"case {raw['id']} needs a string title")
        raw_steps = raw.get("steps", [])
        if not isinstance(raw_steps, list):
            raise CaseFileError(f"case {raw['id']} steps must be an array")
        for step in raw_steps:
            if not isinstance(step, dict):
                raise CaseFileError(f"case {raw['id']} expects each step to be a table")
            _refuse_unknown(step, f"case {raw['id']} step", _STEP_KEYS)
            if "run" not in step:
                raise CaseFileError(f"case {raw['id']} has a step without run")
        timeouts = (s["timeout"] for s in raw_steps if "timeout" in s)
        if not all(type(t) in (int, float) and 0 < t < TIMEOUT_LIMIT_SECONDS for t in timeouts):
            raise CaseFileError(f"case {raw['id']} expects step timeout above 0 and below {TIMEOUT_LIMIT_SECONDS} seconds")
        seen.add(raw["id"])
        if not isinstance(raw.get("stop_on_failure", False), bool):
            raise CaseFileError(f"case {raw['id']} needs true or false for stop_on_failure")
        if not isinstance(raw.get("manual", ""), str):
            raise CaseFileError(f"case {raw['id']} needs a string reason for manual")
        steps = [Step(**step) for step in raw_steps]
        for step in steps:
            if not isinstance(step.run, list):
                raise CaseFileError(f"case {raw['id']} expects a list for step run")
            if not isinstance(step.exit, list) or not all(type(code) is int for code in step.exit):
                raise CaseFileError(f"case {raw['id']} expects a list of integer exit codes")
            if not all(isinstance(arg, str) for arg in step.run):
                raise CaseFileError(f"case {raw['id']} expects strings for the step command and its arguments")
            if any("\0" in arg for arg in step.run):
                raise CaseFileError(f"case {raw['id']} has a NUL character in a step command")
        if not isinstance(raw.get("unsupported", ""), str):
            raise CaseFileError(f"case {raw['id']} needs a string reason for unsupported")
        if not steps and not raw.get("unsupported") and not raw.get("manual"):
            raise CaseFileError(f"case {raw['id']} has no steps and is not marked unsupported or manual")
        if any(step.run == [] for step in steps):
            raise CaseFileError(f"case {raw['id']} has a step with an empty run command")
        slow = raw.get("slow", False)
        if not isinstance(slow, bool):
            raise CaseFileError(f"case {raw['id']} needs true or false for slow")
        cases.append(Case(id=raw["id"], title=raw["title"], group=raw.get("group", ""), steps=steps,
                          unsupported=raw.get("unsupported", ""), manual=raw.get("manual", ""),
                          stop_on_failure=raw.get("stop_on_failure", False),
                          note=raw.get("note", ""), phase=raw.get("phase", ""), slow=slow))
    table = data.get("phase", {})
    if not isinstance(table, dict) or not all(isinstance(p, dict) for p in table.values()):
        raise CaseFileError("expected a table of named phase tables")
    for name, p in table.items():
        _refuse_unknown(p, f"[phase.{name}]", ("setup", "teardown"))
    phases = {name: Phase(setup=p.get("setup", []), teardown=p.get("teardown", []))
              for name, p in table.items()}
    if any(not isinstance(step.unsupported_when, dict) for case in cases for step in case.steps):
        raise CaseFileError("expected a table for step unsupported_when")
    lists = {f"suite.{key}": head.get(key, []) for key in ("setup", "teardown", "reset")}
    lists |= {f"phase.{name}.{key}": getattr(p, key) for name, p in phases.items() for key in ("setup", "teardown")}
    for where, commands in lists.items():
        if not isinstance(commands, list):
            raise CaseFileError(f"{where} must be an array of commands")
        for argv in commands:
            if not isinstance(argv, list):
                raise CaseFileError("expected each setup, teardown and reset command to be a list")
            if not all(isinstance(arg, str) for arg in argv):
                raise CaseFileError("expected strings for hook command names and arguments")
            if argv and argv[0] == "":
                raise CaseFileError("a setup, teardown or reset command has an empty name")
            if argv == []:
                raise CaseFileError("a setup, teardown or reset command is empty")
            if any("\0" in arg for arg in argv):
                raise CaseFileError("a command name or argument contains a NUL character")
    for case in cases:
        if any(not isinstance(step.json, dict) for step in case.steps):
            raise CaseFileError(f"case {case.id} expects a table for step json")
        if not isinstance(case.phase, str):
            raise CaseFileError(f"case {case.id} has a phase that is not a string")
        if any(step.run and step.run[0] == "" for step in case.steps):
            raise CaseFileError(f"case {case.id} has a step with an empty command name")
        if case.phase and case.phase not in phases:
            raise CaseFileError(f"case {case.id} names an unknown phase {case.phase!r}")
        if not all(type(step.wait) in (int, float) and 0 <= step.wait < SLEEP_LIMIT_SECONDS
                   for step in case.steps):
            raise CaseFileError(f"case {case.id} expects step wait in seconds from 0 to below {SLEEP_LIMIT_SECONDS}")
    name = head.get("name", path.stem)
    if not isinstance(name, str):
        raise CaseFileError(f"suite name must be a string, not {type(name).__name__}")
    return Suite(name=name, cases=cases,
                 setup=head.get("setup", []), teardown=head.get("teardown", []), phases=phases,
                 reset=head.get("reset", []))


def validate_plan(suite: Suite) -> None:
    """Check the fields needed for a preview before emitting any of it."""
    def check_commands(commands):
        if not isinstance(commands, list):
            raise CaseFileError("expected a list of commands")
        for argv in commands:
            if (not isinstance(argv, list) or not argv or not all(isinstance(arg, str) for arg in argv)
                    or not argv[0] or (host.WINDOWS and not argv[0].strip(" "))):
                raise CaseFileError("expected a command with a nonempty name and string arguments")
            if any("\0" in arg for arg in argv):
                raise CaseFileError("a command name or argument contains a NUL character")

    for scope in (suite, *suite.phases.values()):
        check_commands(scope.setup)
        check_commands(scope.teardown)
    check_commands(suite.reset)
    for case in suite.cases:
        if not all(isinstance(v, str) for v in (case.id, case.title, case.phase, case.manual, case.unsupported)):
            raise CaseFileError("expected strings for case id, title, phase and reasons")
        check_commands([step.run for step in case.steps])


def command(argv: list[str]) -> list[str]:
    return [sys.executable, "-m", "sergulath", *argv[1:]] if argv and argv[0] == "sergulath" else list(argv)


def lookup(record: dict, key: str):
    value = record
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return KeyError
        value = value[part]
    return value


def equal(a, b) -> bool:
    """Keep booleans distinct from numbers even inside JSON arrays and objects."""
    pending = [(a, b)]
    while pending:
        left, right = pending.pop()
        if isinstance(left, list) and isinstance(right, list):
            if len(left) != len(right):
                return False
            pending.extend(zip(left, right))
        elif isinstance(left, dict) and isinstance(right, dict):
            if left.keys() != right.keys():
                return False
            pending.extend((left[k], right[k]) for k in left)
        elif isinstance(left, bool) != isinstance(right, bool) or left != right:
            return False
    return True


def _ordered(compare):
    # Python orders `true > 0`; a suite comparing a boolean with a number is a mistake, not a match.
    def ordered(a, b):
        while isinstance(a, list) and isinstance(b, list):
            # Use the same equality for the common prefix as for an explicit eq check.
            for left, right in zip(a, b):
                if not equal(left, right):
                    a, b = left, right
                    break
            else:
                return compare(len(a), len(b))
        return isinstance(a, bool) == isinstance(b, bool) and compare(a, b)

    return ordered


OPS = {"gt": _ordered(lambda a, b: a > b), "ge": _ordered(lambda a, b: a >= b),
       "lt": _ordered(lambda a, b: a < b), "le": _ordered(lambda a, b: a <= b),
       "ne": lambda a, b: not equal(a, b), "eq": equal}


def matches(value, want) -> bool:
    """`want` is a value to equal, or a table of tests: {gt = 0}, {present = true}, {ne = "x"}."""
    if isinstance(want, dict) and want and set(want) <= set(OPS) | {"present"}:
        if "present" in want:
            if (value is not KeyError and value is not None) is not want["present"]:
                return False
        for op, operand in want.items():
            if op == "present":
                continue
            try:
                if value is KeyError or not OPS[op](value, operand):
                    return False
            except TypeError:
                return False
        return True
    return equal(value, want)


def _unique_keys(pairs: list) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("duplicate key")
    return record


def _invalid_constant(value: str):
    raise ValueError(f"invalid JSON constant {value}")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number outside the finite float range")
    return number


def json_records(stdout: str):
    """The JSON objects among the output's lines, in order."""
    for line in stdout.split("\n"):
        try:
            record = json.loads(line, object_pairs_hook=_unique_keys, parse_constant=_invalid_constant,
                                parse_float=_finite_float)
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def json_find(stdout: str, wanted: dict) -> dict | None:
    return next((r for r in json_records(stdout) if all(matches(lookup(r, k), v) for k, v in wanted.items())), None)


def json_matches(stdout: str, wanted: dict) -> bool:
    return json_find(stdout, wanted) is not None


def json_gap(stdout: str, wanted: dict) -> str:
    """What the output holds instead of `wanted`, from the line that comes closest: the one that
    agrees on the first keys, which say which record is meant, and the last of several."""
    def differs(record: dict) -> list[bool]:
        return [not matches(lookup(record, key), want) for key, want in wanted.items()]

    closest = min(reversed(list(json_records(stdout))), key=differs, default=None)
    if closest is None:
        return "the output has no JSON line (sergulath prints JSON with --format json)"
    found = []
    for key, differ in zip(wanted, differs(closest)):
        if not differ:
            continue
        value = lookup(closest, key)
        if value is KeyError:
            found.append(f"no {key}")
            continue
        text = json.dumps(value, ensure_ascii=False)
        found.append(f"{key} = {text if len(text) <= 80 else text[:77] + '...'}")
    return "the closest line has " + ", ".join(found)


def run_step(step: Step, log=None) -> StepResult:
    if step.wait:
        time.sleep(step.wait)
    started = time.monotonic()
    try:
        env = {**os.environ, "SERGULATH_HMD_TOKEN": step.hmd_token} if step.hmd_token else None
        if step.expected_hmd:
            env = {**os.environ, "SERGULATH_EXPECTED_HMD": step.expected_hmd}
        if step.boundary_marker:
            env = {**(env or os.environ), "SERGULATH_BOUNDARY_TOKEN": step.boundary_marker.stem}
        argv = command(step.run)
        if step.hmd_token or step.expected_hmd:
            # Older launchers must fail argument parsing before touching SteamVR.
            argv.append("--suite-hmd-v1")
        done = host.run_within(argv, env=env, timeout=step.timeout)
    except subprocess.TimeoutExpired as e:
        limit = int(step.timeout) if float(step.timeout).is_integer() else step.timeout
        seconds = time.monotonic() - started
        if log:
            log(step.run, subprocess.CompletedProcess(step.run, None, e.stdout, e.stderr))
        return StepResult(step.run, None, False, f"timed out after {limit} s", seconds)
    except OSError as e:
        return StepResult(step.run, None, False, f"could not start: {e}", time.monotonic() - started)
    if log:
        log(step.run, done)
    seconds = time.monotonic() - started
    if done.returncode == 1:
        # A step's own `unsupported_when`, or any sergulath command that reports a feature this OS
        # lacks (`"status": "unsupported"` with `unsupported_on`, see `host.NotSupportedHere`).
        matched = json_find(done.stdout, step.unsupported_when) if step.unsupported_when else None
        if matched is None:
            matched = json_find(done.stdout, {"status": "unsupported"})
            platform = matched.get("unsupported_on") if matched else None
            matched = matched if isinstance(platform, str) and platform.strip() else None
        if matched is not None:
            reason = str(matched.get("reason") or "reported unsupported")
            return StepResult(step.run, done.returncode, False, reason, seconds, unsupported=True)
    if done.returncode not in step.exit:
        last = (done.stderr.strip().splitlines() or done.stdout.strip().splitlines() or [""])[-1]
        return StepResult(step.run, done.returncode, False, f"exit {done.returncode}, wanted {step.exit}: {last}", seconds)
    if step.json and not json_matches(done.stdout, step.json):
        why = f"no output line with {step.json}; {json_gap(done.stdout, step.json)}"
        return StepResult(step.run, done.returncode, False, why, seconds)
    return StepResult(step.run, done.returncode, True, "", seconds)


@dataclass
class PlannedCase:
    case: Case
    state: str = PLANNED
    reason: str = ""

    def changes_phase(self, active: str) -> bool:
        return self.state == PLANNED and self.case.phase != active


def _classify(case: Case, slow: bool) -> PlannedCase:
    if case.slow and not slow:
        return PlannedCase(case, SKIPPED, "a long case; run with --slow")
    if case.unsupported:
        return PlannedCase(case, UNSUPPORTED, case.unsupported)
    if case.manual:
        return PlannedCase(case, MANUAL, case.manual)
    return PlannedCase(case)


def select(suite: Suite, only: list[str] | None, slow: bool) -> list[PlannedCase]:
    return [_classify(c, slow) for c in suite.cases if not only or c.id in only]


def idle(cases: list[PlannedCase]) -> bool:
    """No case will run, so there is nothing to set up either."""
    return not any(item.state == PLANNED for item in cases)


def run_case(case: Case, log=None, slow: bool = False) -> CaseResult:
    return _run_selected(_classify(case, slow), lambda step: run_step(step, log))


def _run_selected(item: PlannedCase, execute) -> CaseResult:
    case = item.case
    if item.state != PLANNED:
        return CaseResult(case.id, case.title, case.group, item.state, item.reason)
    result = CaseResult(case.id, case.title, case.group, PASS)
    started = time.monotonic()
    for step in case.steps:
        outcome = execute(step)
        result.steps.append(outcome)
        if outcome.unsupported:
            result.status, result.reason = UNSUPPORTED, outcome.why
            break
        if not outcome.ok:
            result.status, result.reason = FAIL, f"{' '.join(step.run)}: {outcome.why}"
            break
    result.seconds = round(time.monotonic() - started, 1)
    return result


def _run_all(commands: list[list[str]], execute) -> str:
    """Run setup or teardown commands; return the first problem ("" when none)."""
    for argv in commands:
        outcome = execute(Step(run=argv))
        if not outcome.ok:
            return f"{' '.join(argv)}: {outcome.why}"
    return ""


def run_suite(suite: Suite, only: list[str] | None = None, on_result=None, log=None,
              slow: bool = False, *, cleanup_errors: list[dict] | None = None) -> tuple[list[CaseResult], str]:
    """Run the suite's setup, the cases in file order, then its teardown (always).

    When no case will run, neither do setup and teardown. Cases of a phase run inside that phase's
    setup and teardown; consecutive cases of the same phase share one. A failed setup marks its cases
    as errors and skips them. Returns the results and all problems ("" when none). If supplied,
    cleanup_errors collects failed resets and teardowns."""
    cases = select(suite, only, slow)
    if idle(cases):
        suite = replace(suite, setup=[], teardown=[])
    results: list[CaseResult] = []
    problems: list[str] = []

    def report(result: CaseResult) -> None:
        results.append(result)
        if on_result:
            on_result(result)

    def invokes(argv, tool, action):
        if argv and Path(argv[0]).name.casefold() in ("sergulath", "sergulath.exe"):
            return argv[1:3] == [tool, action]
        # CPython accepts clustered short options and attached or separate values
        # for -W, -X and -m. Stop at the first positional argument (the CLI tool).
        args = argv[1:]
        if args and re.fullmatch(r"-(?:[23](?:[.]\d+)?(?:t)?(?:-32|-64)?|V:.+)", args[0]):
            args = args[1:]  # Windows py launcher version selector
        try:
            options, rest = getopt.getopt(args, "bBc:dEhiIJ:m:OPqRsStuvVW:xX:?",
                                          ["check-hash-based-pycs="])
        except getopt.GetoptError:
            return False
        for flag, value in options:
            if flag in ("-m", "-c"):
                return flag == "-m" and value == "sergulath" and rest[:2] == [tool, action]
        return False

    def execute(step):
        nonlocal hmd_snapshot, uses_hmd, restored_hmd, registered_here
        session = hmd_snapshot or restored_hmd
        if active and session and invokes(step.run, "driver", "register") and not driver.is_registered():
            step.expected_hmd = session.name
            try:
                return run_step(step, log)
            finally:
                step.expected_hmd = ""
                # Registration may have succeeded even if a requested restart failed.
                registered_here = driver.is_registered()
        if active and invokes(step.run, "hmd", "on"):
            uses_hmd = True
            if (settings.latest_snapshot(label="hmd") or chaperone.universe_pending(label="hmd")
                    or driver.is_registered()):
                return StepResult(step.run, None, False, "virtual headset snapshot or driver registration already present")
            token = uuid.uuid4().hex
            marker = settings.SNAPSHOTS / f"{token}.stopping"
            step.hmd_token = token
            try:
                outcome = run_step(step, log)
            finally:
                step.hmd_token = ""
                # Only the child given this token can create this snapshot. A killed
                # child may have stopped SteamVR before it could write the snapshot.
                snapshot = settings.latest_snapshot(label=f"{token}-hmd")
                if snapshot:
                    hmd_snapshot = snapshot
                    restored_hmd = None
                    registered_here = False
                    marker.unlink(missing_ok=True)
                elif marker.exists() and not settings.latest_snapshot(label="hmd"):
                    # Never mistake a server still shutting down for a successful restart.
                    for action in ("stop", "start"):
                        if not cleanup([["sergulath", "steamvr", action]], "phase_teardown",
                                       f"recovery pending ({marker}) after setup of {active}:", phase=active):
                            break
                    else:
                        marker.unlink(missing_ok=True)
            if outcome.ok and outcome.exit_code == 0 and not snapshot:
                return StepResult(step.run, 0, False, "hmd on did not leave a restore snapshot")
            return outcome

        if not hmd_snapshot or not invokes(step.run, "hmd", "off"):
            return run_step(step, log)

        def completed():
            nonlocal restored_hmd, hmd_snapshot, registered_here
            restored_hmd, hmd_snapshot = hmd_snapshot, None
            registered_here = False

        def record(argv, done):
            if done.returncode == 0:
                completed()  # logging may fail or be interrupted after the child exited
            log(argv, done)

        step.expected_hmd = hmd_snapshot.name
        try:
            outcome = run_step(step, record if log else None)
        finally:
            step.expected_hmd = ""
        if hmd_snapshot and outcome.exit_code == 0:
            completed()
        return outcome

    def pending_boundary():
        pending = chaperone.pending()
        return pending[-1] if pending else None

    def cleanup(commands, kind, label, **context):
        interrupted = False
        ok = True
        for argv in commands:
            view_snapshot = boundary = None
            if kind == "phase_teardown":
                if invokes(argv, "view", "close"):
                    view_snapshot = settings.latest_snapshot(label="view")
                    if protect_view and (not view_snapshot or view_snapshot == previous_view):
                        continue
                elif invokes(argv, "chaperone", "restore"):
                    boundary = pending_boundary()
                    if protect_boundary and (not boundary or boundary == previous_boundary):
                        continue
            # A custom launcher can invoke the CLI without exposing its
            # arguments. Let the child identify the boundary before stopping VR.
            marker = None
            if kind == "phase_teardown" and not boundary and argv[0] != "sergulath":
                marker = (chaperone.SNAPSHOTS / f"{uuid.uuid4().hex}.restoring").resolve()

            def run_cleanup(step):
                step.boundary_marker = marker
                return execute(step)

            try:
                problem = _run_all([argv], run_cleanup)
            except KeyboardInterrupt:
                interrupted = True
                # Retry immediately while this exact snapshot is still pending.
                # Later teardown commands may acquire a different one.
                restore = None
                if kind == "phase_teardown" and hmd_snapshot and invokes(argv, "hmd", "off"):
                    restore = argv  # the child revalidates the expected name
                elif boundary and pending_boundary() == boundary:
                    restore = argv
                elif marker and marker.is_file():
                    current = pending_boundary()
                    with suppress(OSError):
                        if current and bytes(current.resolve()) == marker.read_bytes():
                            restore = ["sergulath", "chaperone", "restore"]
                elif view_snapshot:
                    current = settings.latest_snapshot(label="view")
                    if current == view_snapshot:
                        restore = argv
                    elif current is None and view_snapshot.with_suffix(".restored.json").is_file():
                        restore = ["sergulath", "steamvr", "start"]
                problem = f"{' '.join(argv)}: interrupted"
                if restore:
                    try:
                        problem = _run_all([restore], execute) or problem
                    except OSError as e:
                        problem = f"{problem}, recording failed: {e}"
            except OSError as e:
                problem = f"{' '.join(argv)}: recording failed: {e}"
            finally:
                if marker:
                    with suppress(OSError):
                        marker.unlink(missing_ok=True)
            if problem:
                ok = False
                problems.append(f"{label} {problem}")
                if cleanup_errors is not None:
                    cleanup_errors.append({"kind": kind, **context, "problem": problem})
                if kind == "reset":
                    break
        if interrupted:
            raise KeyboardInterrupt
        return ok

    def teardown_phase(phase):
        nonlocal hmd_snapshot
        commands = suite.phases[phase].teardown
        if restored_hmd and registered_here and driver.is_registered():
            # The earlier off finished, but this phase registered the driver again.
            # Reuse the restored receipt so a different live HMD cannot be removed.
            hmd_snapshot = restored_hmd
        if uses_hmd:
            current = settings.latest_snapshot(label="hmd") if hmd_snapshot else None
            receipt = hmd_snapshot and current is None and hmd_snapshot.with_suffix(".restored.json").is_file()
            if not hmd_snapshot or (current != hmd_snapshot and not receipt):
                commands = [argv for argv in commands if not invokes(argv, "controller", "disconnect")]
                if not hmd_snapshot or current is not None:
                    commands = [argv for argv in commands if not invokes(argv, "hmd", "off")]
        cleanup(commands, "phase_teardown", f"teardown of {phase}:", phase=phase)

    hmd_snapshot = restored_hmd = None
    registered_here = False
    uses_hmd = False
    stopped_by = ""

    active = ""  # the phase whose setup ran and whose teardown is owed
    failed_phase = ""  # a phase whose setup failed
    try:
        setup_problem = _run_all(suite.setup, execute)
        if setup_problem:
            problems.append(f"setup {setup_problem}")
        for item in cases:
            case = item.case
            if setup_problem:
                report(CaseResult(case.id, case.title, case.group, ERROR, f"setup {setup_problem}"))
                continue
            if stopped_by and item.state == PLANNED:
                report(CaseResult(case.id, case.title, case.group, SKIPPED, f"stopped after {stopped_by} failed"))
                continue
            if item.changes_phase(active):
                if active:
                    previous, active = active, ""
                    teardown_phase(previous)
                failed_phase = ""
                if case.phase:
                    hmd_snapshot = restored_hmd = None
                    registered_here = False
                    setup = suite.phases[case.phase].setup
                    uses_hmd = any(invokes(argv, "hmd", "on") for argv in setup)
                    # A no-op or interrupted open must not consume an earlier session's hold.
                    protect_view = any(invokes(argv, "view", "open") for argv in setup)
                    protect_boundary = any(invokes(argv, "chaperone", "apply") for argv in setup)
                    previous_view = settings.latest_snapshot(label="view") if protect_view else None
                    previous_boundary = pending_boundary() if protect_boundary else None
                    active = case.phase
                    try:
                        problem = _run_all(setup, execute)
                    except BaseException:
                        # An opaque wrapper may itself call hmd off. Before acquisition,
                        # do not run arbitrary teardown from an incomplete setup.
                        if not hmd_snapshot and not registered_here:
                            active = ""
                            owned = [argv for argv in suite.phases[case.phase].teardown
                                     if (protect_view and invokes(argv, "view", "close"))
                                     or (protect_boundary and invokes(argv, "chaperone", "restore"))]
                            cleanup(owned, "phase_teardown", f"teardown of {case.phase}:", phase=case.phase)
                        raise
                    if problem:
                        failed_phase = case.phase
                        problems.append(f"setup of {case.phase}: {problem}")
            if item.state == PLANNED and case.phase and case.phase == failed_phase:
                result = CaseResult(case.id, case.title, case.group, ERROR, f"setup of {case.phase} failed")
            else:
                result = _run_selected(item, execute)
            if result.status == FAIL and suite.reset:
                # Put the app back in a known state, so a case that stopped half-way (on a
                # settings page, say) does not take the next cases down with it.
                cleanup(suite.reset, "reset", f"reset after {case.id}:", case_id=case.id)
            if result.status in (FAIL, ERROR) and case.stop_on_failure:
                stopped_by = case.id
            report(result)
    finally:
        try:
            if active:
                teardown_phase(active)
        finally:
            cleanup(suite.teardown, "suite_teardown", "teardown")
    return results, "; ".join(problems)

def summary(results: list[CaseResult]) -> dict:
    counts = {s: sum(r.status == s for r in results) for s in (PASS, FAIL, ERROR, UNSUPPORTED, MANUAL, SKIPPED)}
    return {"cases": len(results), **counts}
