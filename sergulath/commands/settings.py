"""sergulath settings: SteamVR's settings, changed only with a snapshot and restored after.

  settings show [KEY ...]                 Print keys (section.name) from steamvr.vrsettings,
                                          all of them when none are named. Read-only.
  settings set KEY=VALUE ... [--restart]  Snapshot the keys, then write the new values. SteamVR
                                          must be stopped; --restart stops it through its status
                                          window first and starts it through Steam after, also
                                          when nothing could be changed.
  settings restore [--snapshot FILE] [--restart [--timeout SECONDS]]
                                          Put back the keys of the latest (or the named) snapshot.
  settings pending                        Snapshots not restored yet (a check that did not finish).

The section of one app's settings is its app key: steam.app.438100.DominantHand=1.
Values are JSON (300, false, "null"); other text is a string. A number must be finite. Snapshots
are kept in records/settings/ (ignored by git); a restored one is renamed *.restored.json.

Example: keep the screens on during a check, then put it back.
  sergulath settings set power.turnOffScreensTimeout=1800 --restart
  sergulath settings restore --restart
"""

from __future__ import annotations

import math
from functools import partial
from pathlib import Path

from .. import output
from ..core import driver, host, lock, settings, steamvr

NAME = "settings"
HELP = "show SteamVR settings, change them with a snapshot, and restore them"


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    show = sub.add_parser("show", help="print settings (read-only)")
    show.add_argument("keys", nargs="*", metavar="KEY", help="a key as section.name (default: all keys)")
    output.add_format(show)
    change = sub.add_parser("set", help="snapshot, then change settings")
    change.add_argument("pairs", nargs="+", metavar="KEY=VALUE",
                        help="a key as section.name and its new value: JSON, or else a string")
    change.add_argument("--restart", action="store_true", help="stop SteamVR first and start it after")
    output.add_format(change)
    restore = sub.add_parser("restore", help="put back a snapshot's keys")
    restore.add_argument("--snapshot", help="snapshot file (default: the latest not restored)")
    restore.add_argument("--restart", action="store_true", help="stop SteamVR first and start it after")
    restore.add_argument("--timeout", type=float, help="startup seconds per attempt with --restart (default 90)")
    restore.add_argument("--allow-virtual-before", action="store_true",
                         help="restore even a snapshot taken while a virtual headset was on (its before holds "
                              "forcedDriver null); refused otherwise")
    output.add_format(restore)
    pending = sub.add_parser("pending", help="snapshots not restored yet")
    output.add_format(pending)


def _start(timeout):
    if timeout is None:
        driver.start_steamvr()
    else:
        driver.start_steamvr(timeout=timeout)


def restart_and_verify(path, changes, *, timeout=None):
    # Steam may finish an earlier asynchronous launch during the file write.
    # Only accept a startup observed after the new file was in place.
    if "vrserver.exe" in steamvr.running_processes():
        raise RuntimeError("SteamVR already running after settings write; retry restoration")
    _start(timeout)
    missing = steamvr.missing_processes()
    if missing:
        raise RuntimeError("SteamVR exited during startup, missing " + ", ".join(missing))
    if not path.is_file():
        raise RuntimeError(f"settings file missing after restart: {path}")
    data = settings.read(path)
    for change in changes:
        actual = settings.get(data, change.key)
        if actual != change.after or isinstance(actual, bool) != isinstance(change.after, bool):
            raise RuntimeError(f"{change.key}: read {actual!r} after restart, expected {change.after!r}")


def _parse_pairs(pairs) -> dict:
    changes = {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if not equals:
            raise ValueError(f"a setting is KEY=VALUE, not {pair!r}")
        settings.split(key)
        try:
            changes[key] = settings.parse_value(value)
        except ValueError as e:
            raise ValueError(f"{key}: {e}") from e
    return changes


def _emit_changes(changes, fmt, snapshot=None) -> None:
    for change in changes:
        record = {**change.to_dict(), "snapshot": str(snapshot) if snapshot else None}
        before = "(absent)" if change.before == settings.MISSING else change.before
        after = "(absent)" if change.after == settings.MISSING else change.after
        output.emit(record, f"{change.key}: {before} -> {after}", fmt)


def input_refusal(args) -> str:
    # Suite diagnostics must not echo keys or values from the case file.
    if args.action == "show":
        try:
            for key in args.keys:
                settings.split(key)
        except ValueError:
            return "settings show requires keys in section.name form"
    if args.action == "set":
        try:
            _parse_pairs(args.pairs)
        except (ValueError, RecursionError):
            return "settings set requires section.name=VALUE with finite numbers"
    if args.action != "restore":
        return ""
    if args.timeout is not None and (not args.restart or not math.isfinite(args.timeout) or args.timeout <= 0):
        return "--timeout requires --restart and positive finite seconds"
    if args.snapshot == "" or (host.WINDOWS and args.snapshot and not args.snapshot.strip(" ")):
        return "--snapshot requires a non-empty path"
    return ""


def run(args) -> int:
    if args.action == "show":
        try:
            for key in args.keys:
                settings.split(key)
        except ValueError as e:
            output.note(str(e))
            return output.USAGE
        data = settings.read()
        shown = [(key, settings.get(data, key)) for key in args.keys] or [
            (f"{section}.{name}", value) for section, values in data.items() if isinstance(values, dict) for name, value in values.items()]
        for key, value in shown:
            output.emit({"key": key, "value": None if value == settings.MISSING else value,
                         "present": value != settings.MISSING},
                        f"{key} = {'(absent)' if value == settings.MISSING else value}", args.format)
        return output.OK
    if args.action == "pending":
        found = settings.pending()
        for path in found:
            output.emit({"snapshot": str(path)}, str(path), args.format)
        return output.OK if found else output.NOT_MET
    snapshot = None
    trial = False
    if args.action == "restore":  # find and check it before SteamVR is stopped
        if why := input_refusal(args):
            output.note(why)
            return output.USAGE
        snapshot = Path(args.snapshot) if args.snapshot else settings.latest_snapshot()
        held = lock.sleep_snapshot(lock.live(lock.read()))
        if held and (snapshot is None or snapshot.resolve() != held):
            output.note(f'pending sleep trial: sergulath settings restore --snapshot "{held}" --restart')
            return output.FAILED
        if held:
            snapshot = held
        if snapshot is None:
            output.note("no snapshot to restore")
            return output.NOT_MET
        trial = settings.is_sleep_trial(snapshot, explicit=bool(args.snapshot))
        if held and not trial:
            raise RuntimeError(f"expected a sleep trial snapshot: {snapshot}")
        if trial or not args.allow_virtual_before:
            try:
                settings.check_restorable(snapshot)
            except settings.SuspectSnapshot as e:
                output.note(str(e))
                return output.FAILED
    if trial:
        # Only a verified trial consumes the canonical snapshot. Ordinary restores
        # rename the specified directory entry, including a symbolic link.
        snapshot = snapshot.resolve()
        if not args.restart:
            output.note(f"restore {snapshot} with --restart to verify the sleep trial's settings")
            return output.USAGE
        if not held:
            lock.reserve_recovery(snapshot)
        try:
            driver.quit_steamvr()
            verify = partial(restart_and_verify, timeout=args.timeout)
            undone = settings.restore(snapshot, verify=verify)
        except (Exception, KeyboardInterrupt) as exc:
            raise RuntimeError(f"restore failed for {snapshot}: {exc}") from exc
        _emit_changes(undone, args.format, snapshot)
        return output.OK
    if args.action == "set":
        try:
            changes = _parse_pairs(args.pairs)
        except ValueError as e:
            output.note(str(e))
            return output.USAGE
    running = "vrserver.exe" in steamvr.running_processes()
    if running:
        if not args.restart:
            output.note("SteamVR is running and rewrites its settings file; pass --restart (or quit SteamVR)")
            return output.FAILED
        settings.read()  # damaged settings are found while SteamVR still runs
    if args.action == "set":
        with settings.steamvr_stopped(running):
            done, snapshot = settings.apply(changes, settings.settings_file(), reserve=True)
    else:
        with settings.steamvr_stopped(running):
            done = settings.restore(snapshot, allow_virtual_before=True)
    try:
        _emit_changes(done, args.format, snapshot)
    finally:  # also when nobody takes the output: the change is made
        if args.restart:
            _start(getattr(args, "timeout", None))
    return output.OK
