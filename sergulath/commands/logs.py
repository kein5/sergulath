"""sergulath logs: one timeline from SteamVR's logs and the app's log (read-only).

  logs [--minutes N] [--grep TEXT] [--source vrserver|vrcompositor|app ...]

Reads vrserver.txt and vrcompositor.txt from Steam's logs folder and the app's log named in the
profile ([app] log), puts every line on one clock (local time with the UTC offset of that moment)
and prints them in order. SteamVR writes local time. An app's lines have to start with the date, the
time and the zone (2026-12-25T10:00:00.123Z, or ASTAROT's 2026-12-25 10:00:00,123 UTC). Lines
without a time (continuations) stay with the line before them. When SteamVR starts, it moves a log that
has grown aside (vrserver.previous.txt): that one is read too when the period goes back so far.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .. import output, profiles
from ..core import host, steamvr_status

NAME = "logs"
HELP = "one timeline from vrserver.txt, vrcompositor.txt and the app's log"

# English abbreviated month names written by SteamVR regardless of process locale.
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# SteamVR logs use 3 fractional digits (ms) on Windows and 6 (us) on Linux/Frame; some lines omit them.
STEAMVR_TIME = re.compile(
    r"^[A-Za-z]{3} ([A-Za-z]{3})\s+(\d{1,2}) (\d{4}) (\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))? ",
    re.ASCII,
)
# An app's log: ISO 8601 with the zone, which ASTAROT writes as "2026-12-25 10:00:00,123 UTC".
ZONED_TIME = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,](\d{1,9}))? ?(?:Z|UTC|([+-]\d{2}):?([0-5]\d))(?=\s|$)",
    re.ASCII,
)

TAIL_BYTES = 8 * 1024 * 1024  # the first read from the end of a log
OUT_OF_ORDER = timedelta(seconds=1)  # threads write to one log, so neighbouring lines can be swapped


@dataclass
class Line:
    when: datetime
    source: str
    text: str


def _parse_steamvr_time(match: re.Match[str]) -> datetime | None:
    month = _MONTHS.get(match.group(1).lower())
    if month is None:
        return None
    frac = match.group(7)
    microsecond = int(frac.ljust(6, "0")) if frac else 0
    try:
        return datetime(
            int(match.group(3)), month, int(match.group(2)),
            int(match.group(4)), int(match.group(5)), int(match.group(6)),
            microsecond,
        ).astimezone()
    except (ValueError, OverflowError, OSError):  # Windows converts no time before 1970
        return None


def _parse_zoned_time(match: re.Match[str]) -> datetime | None:
    day, clock, fraction, hours, minutes = match.groups()
    zone = f"{hours}:{minutes}" if hours else "+00:00"
    try:
        return datetime.fromisoformat(f"{day}T{clock}.{(fraction or '')[:6].ljust(6, '0')}{zone}").astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def _tell_repeated_hour_apart(lines: list[Line], latest: datetime | None) -> None:
    """When the clocks go back, an hour of local time comes twice; `lines` have it as the first.
    From the last line backwards, it is the second unless that is after the next line, or after
    `latest` (None: now)."""
    latest = latest or datetime.now().astimezone()
    for line in reversed(lines):
        second = line.when.replace(tzinfo=None, fold=1).astimezone()
        if line.when < second <= latest + OUT_OF_ORDER:
            line.when = second
        latest = line.when


def parse(lines, source: str, latest: datetime | None = None) -> list[Line]:
    """Timed lines from one log; untimed lines are joined to the line before them. The log ends by `latest`."""
    found: list[Line] = []
    from_local: list[Line] = []
    untimed: dict[int, list[str]] = {}  # joined at the end: one at a time, a long dump would take minutes
    for raw in lines:
        raw = raw.rstrip("\r\n")
        m = STEAMVR_TIME.match(raw)
        if m:
            when = _parse_steamvr_time(m)
            if when is not None:
                found.append(Line(when, source, raw[m.end():].strip()))
                from_local.append(found[-1])
                continue
        m = ZONED_TIME.match(raw)
        if m:
            when = _parse_zoned_time(m)
            if when is not None:
                found.append(Line(when, source, raw[m.end():].strip()))
                continue
        if found and raw.strip():
            untimed.setdefault(len(found) - 1, []).append(raw.strip())
    for number, more in untimed.items():
        found[number].text = " ".join([found[number].text, *more])
    _tell_repeated_hour_apart(from_local, latest)
    return found


def merge(*logs: list[Line]) -> list[Line]:
    return sorted((line for log in logs for line in log), key=lambda line: line.when)


def _read(path: Path, since: datetime | None, source: str) -> list[Line]:
    if not path.is_file():
        output.note(f"no {source} log at {path}")
        return []
    lines = _read_back(path, since, source)
    if not lines:
        with path.open("rb") as f:
            if any(raw.strip() for raw in f):
                output.note(f"none of the {source} log {path} is shown: no line starts with a time that can be read. "
                            "An app has to write the time zone too, as in 2026-12-25T10:00:00.123Z")
    aside = path.with_name(f"{path.stem}.previous.txt")
    if source != "app" and (since is None or not lines or lines[0].when >= since) and aside.is_file():
        lines = _read_back(aside, since, source, lines[0].when if lines else None) + lines
    return [line for line in lines if since is None or line.when >= since]


def _read_back(path: Path, since: datetime | None, source: str, latest: datetime | None = None) -> list[Line]:
    """The lines of one file from its end back to `since` or further, or all of them."""
    # The app keeps its log open; reading shares it. A large log is read from its tail, going
    # further back until a line from before `since` shows that the whole period was read.
    with path.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        start = 0 if since is None else max(0, size - TAIL_BYTES)
        while True:
            f.seek(start)
            lines = parse(f.read().decode("utf-8-sig", "replace").splitlines(), source, latest)
            if not start or (lines and lines[0].when < since):
                return lines
            start = max(0, size - 4 * (size - start))


def add_arguments(parser) -> None:
    parser.add_argument("--profile", default="astarot", help="app profile for the app's log: a bundled name or a TOML file path (default astarot)")
    parser.add_argument("--minutes", type=float, default=10.0, help="only the last N minutes (default 10; 0 for all)")
    parser.add_argument("--grep", help="only lines containing this text (case-insensitive)")
    parser.add_argument("--source", action="append", choices=("vrserver", "vrcompositor", "app"),
                        help="only these logs (repeatable; default all)")
    output.add_format(parser)


def _filters(args) -> tuple[datetime | None, str]:
    """Return the cutoff and any error without opening the profile or logs."""
    if not math.isfinite(args.minutes) or args.minutes < 0:
        return None, "--minutes must be finite and 0 or more"
    try:
        since = datetime.now().astimezone() - timedelta(minutes=args.minutes) if args.minutes > 0 else None
    except OverflowError:
        return None, "--minutes is too large"
    if args.grep is not None and not args.grep.strip():  # nearly every line has it: a check would always pass
        return None, "--grep must not be blank"
    return since, ""


def input_refusal(args) -> str:
    return _filters(args)[1]


def run(args) -> int:
    since, problem = _filters(args)
    if problem:
        output.note(problem)
        return output.USAGE
    sources = set(args.source or ("vrserver", "vrcompositor", "app"))
    folder = steamvr_status.steam_logs_folder()
    logs = []
    if folder:
        for name in ("vrserver", "vrcompositor"):
            if name in sources:
                logs.append(_read(folder / f"{name}.txt", since, name))
    elif sources & {"vrserver", "vrcompositor"}:
        output.note("Steam's logs folder was not found")
    app_info = profiles.load(args.profile).get("app", {}) if "app" in sources else {}
    if not isinstance(app_info, dict):
        output.note(f"{args.profile!r}: expected an [app] table")
        return output.USAGE
    app_log = app_info.get("log", "")
    if not isinstance(app_log, str):
        output.note("app.log must be a string")
        return output.USAGE
    if app_log:
        log_path = host.expand_path(app_log)
        if not log_path.is_file():
            legacy = app_info.get("legacy_log", [])
            if not isinstance(legacy, list) or not all(isinstance(raw, str) for raw in legacy):
                output.note("app.legacy_log must be a list of strings")
                return output.USAGE
            for raw in legacy:
                candidate = host.expand_path(raw)
                if candidate.is_file():
                    log_path = candidate
                    break
        logs.append(_read(log_path, since, "app"))
    lines = merge(*logs)
    if args.grep:
        wanted = args.grep.casefold()
        lines = [line for line in lines if wanted in line.text.casefold()]
    for line in lines:
        output.emit({"time": line.when.isoformat(timespec="milliseconds"), "source": line.source, "text": line.text},
                    f"{line.when.isoformat(timespec='milliseconds')} {line.source:<12} {line.text}", args.format)
    return output.OK if lines else output.NOT_MET
