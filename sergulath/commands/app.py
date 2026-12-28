"""sergulath app: status, start, stop, press, type and home for the selected app.

Use --profile before or after any action name to select a bundled profile or TOML file.

  app status                       Whether it runs, its process ids and executable.
  app start [--profile FILE] [--exe FILE] [--settings-dir DIR [--require-isolation]]
                                   Pass the profile's settings variables to the child. Without a
                                   declaration, use ASTAROT defaults unless isolation is required.
                                   Only ASTAROT is tested. The app may ignore the variables.
                                   --fresh writes ASTAROT config.json from [app.check_settings]
                                   plus any --set KEY=VALUE overrides. Wait for the main process,
                                   also when an AppImage or a script starts it.
  app stop                         End every process of the app, with its WebView2 children.
  app type --field NAME --text TEXT [--then BUTTON ...]
                                   Set a field's text (such as the message box), then press buttons.
  app press NAME [NAME ...] [--prefix]
                                   Press buttons or check boxes, in order, by accessible name
                                   (Windows UI Automation; no mouse, no focus). Each is looked for
                                   in the main window, then in the app's other windows (the
                                   profile's [app.other_windows]: ASTAROT 0.7's settings window).
  app home [--lang ja]             Bring it back to its main page: stop a caption sample that is
                                   still sending, close the settings window (or press "back"
                                   while there is one, up to 0.7.0-beta.2), and check that
                                   the main page's settings button is there (the profile's
                                   [ui.LANG] labels). A suite runs it after a failed case, so a
                                   case that stopped half-way on the settings page does not take
                                   the next cases down with it. Exit 1 when the main page is not
                                   reached.

Pressing can change the app's settings: do it on an app started with --settings-dir.

The executable is the profile's install path (Windows: %LOCALAPPDATA%\\ASTAROT; Linux: the deb or
rpm's /opt/astarot), or SERGULATH_APP_EXE when set (an AppImage or an unpacked tar.gz), or --exe.
On Linux the buttons are pressed through AT-SPI (see sergulath/core/uia.py).
"""

from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from pathlib import Path

from .. import output, profiles
from ..core import app as app_core
from ..core import settings as settings_core
from ..core import host, uia
from ..profiles import check

NAME = "app"
HELP = "the app under check: status, start (optional settings folder), stop, press buttons"


def add_arguments(parser) -> None:
    parser.add_argument("--profile", default="astarot", help="app profile: a bundled name or a TOML file path (default astarot; see docs/profiles.md)")
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    status = sub.add_parser("status", help="whether the app runs")
    output.add_format(status)
    start = sub.add_parser("start", help="start the app")
    start.add_argument("--verify-isolation", action="store_true",
                       help="start ASTAROT in a new subfolder of DIR and require fresh shell and core logs")
    start.add_argument("--require-isolation", action="store_true",
                       help="require --settings-dir and an explicit [app.isolation] declaration")
    start.add_argument("--exe", metavar="FILE", help="executable to start instead of the profile's (or SERGULATH_APP_EXE)")
    start.add_argument("--settings-dir", metavar="DIR", help="request a separate settings folder (tested with ASTAROT)")
    start.add_argument("--fresh", action="store_true", help="write DIR/config.json from the profile's check settings")
    start.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="a setting for --fresh (JSON value)")
    start.add_argument("--wait", type=float, default=20.0, help="seconds to wait for it (default 20)")
    output.add_format(start)
    stop = sub.add_parser("stop", help="end the app")
    output.add_format(stop)
    press = sub.add_parser("press", help="press buttons or check boxes by accessible name")
    press.add_argument("names", nargs="+", metavar="NAME", help="accessible names of the controls, in the order to press them")
    press.add_argument("--prefix", action="store_true", help="match names that start with each non-empty NAME")
    press.add_argument("--timeout", type=float, default=8.0,
                       help="finite non-negative seconds per control (default 8, 0 to look once)")
    output.add_format(press)
    home = sub.add_parser("home", help="bring the app back to its main page (a suite's reset between cases)")
    home.add_argument("--lang", default="ja", help="the app's UI language in the profile (default ja)")
    output.add_format(home)
    typing = sub.add_parser("type", help="set the text of a field by its accessible name")
    typing.add_argument("--field", required=True, help="the field's accessible name")
    typing.add_argument("--text", required=True, help="the field's new text")
    typing.add_argument("--then", action="append", default=[], metavar="NAME", help="press this button after (repeatable)")
    output.add_format(typing)
    for action in (status, start, stop, press, home, typing):
        action.add_argument("--profile", default=argparse.SUPPRESS, metavar="PROFILE",
                            help="bundled profile name or TOML path")


def home_steps(labels: dict, stop_timeout: float = 0.5) -> list:
    """Back to the main page from wherever a case stopped: every press is optional, then the main
    page's settings button must be there. A settings window (0.7.0-beta.3 and later) is closed;
    on older versions two "back" presses cover a page opened from a page."""
    steps = [uia.Step(labels["sample_stop"], optional=True, timeout=stop_timeout)]
    if labels.get("close_settings"):
        steps.append(uia.Step(labels["close_settings"], optional=True, timeout=0.5))
    return steps + [uia.Step(labels["back"], optional=True, timeout=1.5),
                    uia.Step(labels["back"], optional=True, timeout=0.5),
                    uia.Step(labels["open_settings"], check_only=True, timeout=5)]


def pids(process: str) -> list[int]:
    return host.pids(process)


def _fields(args) -> tuple[str, ...]:
    """The profile fields an action reads. `status` reports on the process names itself."""
    if args.action == "status":
        return ("app.exe", "app.legacy_exe")
    if args.action == "stop":
        return check.PROCESS_FIELDS
    if args.action == "home":  # see home_steps
        return (*check.WINDOW_FIELDS, *(f"ui.{args.lang}.{label}" for label in check.HOME_LABELS))
    return check.WINDOW_FIELDS


def _all_pids(names: list[str]) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    for name in names:
        for pid in pids(name):
            found.append((name, pid))
    return found


def _start_refusal(args) -> str:
    if args.verify_isolation and not (args.require_isolation and args.fresh):
        return "--verify-isolation requires --require-isolation and --fresh"
    if not args.settings_dir and (args.require_isolation or args.fresh or args.set):
        return "--require-isolation, --fresh and --set need --settings-dir: the user's own settings are never written"
    if host.WINDOWS and args.settings_dir and not args.settings_dir.strip(" "):
        return "--settings-dir must not contain only spaces"
    if args.settings_dir == "" or args.exe == "" or not math.isfinite(args.wait) or args.wait < 0:
        return "expected non-empty paths and a finite non-negative --wait"
    if host.WINDOWS and args.exe and not args.exe.strip(" "):
        return "--exe must not contain only spaces"
    if args.set and not args.fresh:
        return "--set requires --fresh"
    return ""


def input_refusal(args) -> str:
    if args.action == "start":
        return _start_refusal(args)
    if args.action == "press" and "" in args.names:
        return ("--prefix" if args.prefix else "app press") + " requires a non-empty NAME for each control"
    if args.action == "type" and args.field == "":
        return "--field requires a non-empty NAME"
    if args.action == "press" and (not math.isfinite(args.timeout) or args.timeout < 0):
        return "--timeout must be finite and 0 or more"
    if args.action == "type" and "" in args.then:
        return "--then requires a non-empty NAME"
    return ""


def run(args) -> int:
    if args.action == "start":
        return _start(args)
    profile = profiles.load(args.profile)
    if args.action == "status":
        info = profile.get("app")
        if not isinstance(info, dict) or not _valid_names([info.get("process")]):
            output.note("app status requires app.process to be a non-empty string")
            return output.USAGE
        if not _valid_names(info.get("legacy_process", [])):
            output.note("app.legacy_process must be a list of non-empty strings")
            return output.USAGE
    target = {"status": "app-status", "stop": "app-process", "home": "app-home"}.get(args.action, "app-window")
    problems = check.unusable(profile, target, *_fields(args), lang=getattr(args, "lang", "ja"))
    if problems:
        output.note(f"app {args.action} cannot use profile {args.profile}: " + "; ".join(problems))
        return output.USAGE
    info = profile["app"]
    names = app_core.process_names(info)
    process = info["process"]
    if args.action == "status":
        matches = _all_pids(names)
        running = [pid for _, pid in matches]
        active_name = matches[0][0] if matches else process
        output.emit({"running": bool(running), "pids": running, "process": active_name, "exe": str(app_core.executable(info))},
                    f"{active_name}: " + (f"running ({', '.join(map(str, running))})" if running else "not running"), args.format)
        return output.OK if running else output.NOT_MET
    if args.action == "stop":
        before_matches = _all_pids(names)
        before = dict.fromkeys(pid for _, pid in before_matches)
        if before_matches:
            host.end(list(dict.fromkeys(n for n, _ in before_matches)), force=True, with_children=True)
            deadline = time.monotonic() + 10
            while _all_pids(names) and time.monotonic() < deadline:
                time.sleep(0.3)
        left = dict.fromkeys(pid for _, pid in _all_pids(names))
        stopped = [pid for pid in before if pid not in left]
        running = list(left)
        text = f"stopped {len(stopped)}" + (f"; still running {running}" if running else "")
        output.emit({"stopped": stopped, "running": running}, text, args.format)
        return output.FAILED if left else output.OK
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if args.action in ("press", "type", "home"):
        uia.require_supported(f"app {args.action}")
    if args.action == "home":
        pid = app_core.show_main_window(info)
        result = uia.press(pid, uia.windows_for(info), home_steps(profile["ui"][args.lang]))
        output.emit(result, "on the main page" if result.get("ok") else f"not back on the main page: {result}",
                    args.format)
        return output.OK if result.get("ok") else output.NOT_MET
    if args.action == "press":
        pid = app_core.show_main_window(info)
        result = uia.press(pid, uia.windows_for(info),
                           [uia.Step(name, prefix=args.prefix, timeout=args.timeout) for name in args.names])
        output.emit(result, ("pressed " + ", ".join(args.names)) if result.get("ok") else f"failed: {result}", args.format)
        return output.OK if result.get("ok") else output.NOT_MET
    # type
    pid = app_core.show_main_window(info)
    steps = [uia.Step(args.field, value=args.text)] + [uia.Step(name) for name in args.then]
    result = uia.press(pid, uia.windows_for(info), steps)
    output.emit(result, f"typed into {args.field}" if result.get("ok") else f"failed: {result}", args.format)
    return output.OK if result.get("ok") else output.NOT_MET


def _config(args, info: dict, config_format: str) -> bytes | None:
    if not args.fresh:
        return None
    if config_format != "astarot-json":
        raise ValueError("--fresh and --set require the ASTAROT config format")
    settings = info.get("check_settings", {})
    if not isinstance(settings, dict):
        raise ValueError("expected [app.check_settings]")
    values = settings.copy()
    for pair in args.set:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise ValueError("--set expects KEY=VALUE")
        values[key] = settings_core.parse_value(value)
    try:
        return json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("settings must be JSON compatible") from exc


def _valid_names(items) -> bool:
    return isinstance(items, list) and all(isinstance(item, str) and item.strip() for item in items)


def _settings_folder(directory: str) -> Path:
    folder = Path(directory).resolve()
    if folder.exists() and not folder.is_dir():
        raise ValueError("--settings-dir must name a directory")
    for child in ("config.json", "data", "webview"):
        path = folder / child
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("settings destinations must not be redirected")
        if path.exists():
            valid = (path.is_file() and path.stat().st_nlink == 1) if child == "config.json" else path.is_dir()
            if not valid:
                raise ValueError("expected private config.json file and data/webview directories")
    return folder


def _isolation_evidence(folder: Path) -> bool:
    # Both shells write startup.log in the settings folder. The core writes
    # process.log alongside the config it loaded. Never emit either log.
    startup = folder / "logs" / "startup.log"
    process = startup.with_name("process.log")
    try:
        for path in (startup, process):
            if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
                return False
        with startup.open("rb") as stream:
            return b"ASTAROT startup began" in stream.read(65536) and process.stat().st_size > 0
    except OSError:
        return False


def _is_up(pid: int, names: list[str]) -> bool:
    """Whether the program started as `pid` runs under one of `names`, itself or below it: an AppImage
    is replaced by the app inside it, and a script by the app or keeps it as a child."""
    family = host.tree(pid, host.parent_map()) or [pid]  # no parents on Windows
    return any(found in family for name in names for found in pids(name))


def _start(args) -> int:
    profile = profiles.load(args.profile)
    info = profile.get("app")
    if (not isinstance(info, dict) or not _valid_names([info.get("process")])
            or not _valid_names(info.get("legacy_process", []))):
        output.note("app start requires app.process")
        return output.USAGE
    try:
        mapping, config_format = app_core.isolation_settings(info)
        if why := input_refusal(args):
            raise ValueError(why)
        config = _config(args, info, config_format)
    except ValueError as exc:
        output.note(str(exc))
        return output.USAGE
    declared = "isolation" in info
    if args.require_isolation and not declared:
        output.note("profile has no [app.isolation] declaration")
        return output.NOT_MET
    if not args.exe and not app_core.given_executable():
        if not _valid_names([info.get("exe")]) or not _valid_names(info.get("legacy_exe", [])):
            output.note("invalid or missing app executable settings")
            return output.USAGE
    exe = Path(args.exe).resolve() if args.exe else app_core.executable(info)
    target_process = exe.name
    if not exe.is_file():
        hint = "" if host.WINDOWS else (" (the profile's Linux path is the deb/rpm install; for an AppImage or the "
                                        "tar.gz pass --exe or set SERGULATH_APP_EXE)")
        output.note(f"no executable at {exe}{hint}")
        return output.FAILED
    isolation = {"method": "none", "variables": []}
    env = app_core.launch_env()
    if args.settings_dir:
        try:
            folder = _settings_folder(args.settings_dir)
            if args.verify_isolation:
                folder.mkdir(parents=True, exist_ok=True)
                folder = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
        except ValueError as exc:
            output.note(str(exc))
            return output.USAGE
        except (OSError, RuntimeError):
            output.note("could not inspect the settings directory")
            return output.FAILED
        overrides = app_core.isolated_env(folder, mapping)
        isolation = {"method": "profile" if declared else "legacy", "variables": list(overrides)}
        env.update(overrides)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if config is not None:
                (folder / "config.json").write_bytes(config)
        except OSError:
            output.note("could not prepare the settings directory")
            return output.FAILED
    else:
        existing = [pid for _, pid in _all_pids(app_core.process_names(info))]
        if existing:
            output.emit({"started": False, "pids": existing, "isolation": isolation},
                        f"{target_process} already runs (isolation: none)", args.format)
            return output.OK
    started = host.spawn([str(exe)], cwd=str(exe.parent), env=env)
    deadline = time.monotonic() + args.wait
    names = [target_process, *app_core.process_names(info)]
    while not (running := _is_up(started.pid, names)) and started.poll() is None and time.monotonic() < deadline:
        time.sleep(0.3)
    if args.verify_isolation:
        while not _isolation_evidence(folder) and started.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        running = _is_up(started.pid, names)
        isolation["verified"] = running and _isolation_evidence(folder)
        if not isolation["verified"]:
            output.note("could not confirm ASTAROT settings use from fresh startup and process logs")
    description = " ".join([isolation["method"], *isolation["variables"]])
    if args.verify_isolation:
        description += f" verified={isolation['verified']}"
    output.emit({"started": running, "pid": started.pid, "process": target_process, "isolation": isolation},
                f"{'started' if running else 'did not start'} {target_process} ({started.pid})"
                + f" isolation: {description}", args.format)
    return output.OK if running and isolation.get("verified", True) else output.FAILED
