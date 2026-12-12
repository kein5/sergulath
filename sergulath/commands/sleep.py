"""Temporarily delay SteamVR screen-off or keep rendering in standby.

  sleep status
  sleep run --duration 900 --screen-timeout 1800 --restart
  sleep run --duration 900 --keep-rendering --restart
  sleep wait --timeout 30

These are PC-side trials. Tracking is observable, physical screen wake is unknown.
"""

from __future__ import annotations

import argparse
import math
import platform
import signal
import threading
import time
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .. import __version__, output
from ..core import driver, lock, settings, steamvr, steamvr_status, watch

from .settings import restart_and_verify

NAME = "sleep"
HELP = "try temporary SteamVR power settings or observe headset tracking"
SCREEN = "power.turnOffScreensTimeout"
PAUSE = "power.pauseCompositorOnStandby"


def _seconds(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("expected positive finite seconds")
    return value


def add_arguments(parser):
    sub = parser.add_subparsers(dest="action", required=True)
    status = sub.add_parser("status", help="show file values and pending snapshots")
    trial = sub.add_parser("run", help="apply one or both power options, then restore")
    trial.add_argument("--duration", type=_seconds, required=True, help="trial seconds after restart")
    trial.add_argument("--restart", action="store_true", required=True, help="allow both restarts")
    trial.add_argument("--screen-timeout", type=_seconds, help="SteamVR screen-off timeout in seconds")
    trial.add_argument("--keep-rendering", action="store_true", help="set pauseCompositorOnStandby=false")
    wait = sub.add_parser("wait", help="observe active HMD tracking, without waking the headset")
    wait.add_argument("--timeout", type=_seconds, required=True, help="observation limit in seconds")
    for command in (status, trial, wait):
        output.add_format(command)


def _emit(args, status, text, **fields):
    now = datetime.now().astimezone().isoformat(timespec="milliseconds")
    record = {"source": NAME, "action": args.action, "status": status, "time": now,
              "wake": "unknown", **args.context, **fields}
    output.emit(record, f"{now} {status} {text} wake=unknown", args.format)


def _pending():
    paths = {p.resolve() for p in settings.pending()}
    lease = lock.live(lock.read()) or {}
    for hold in lease.get("holds", []):
        if hold["label"] == "sleep":
            paths.add(Path(hold["snapshot"]))
    return sorted(paths)


def _hint(path):
    if path.stem.endswith("-sleep"):
        return f'sergulath settings restore --snapshot "{path}" --restart'
    return f"check sergulath settings pending and undo the originating change ({path})"


def _status(args):
    pending = _pending()
    for path in pending:
        output.note(f"pending; after the owner has finished, {_hint(path)}")
    data = settings.read()
    values = {k: settings.get(data, k) for k in (SCREEN, PAUSE)}
    text = " ".join(f"{k}={'(absent)' if v == settings.MISSING else v}" for k, v in values.items())
    _emit(args, "status", f"{text} pending={len(pending)}", settings=values, pending=list(map(str, pending)),
          virtual_keys=settings.virtual_now(data))
    return output.OK


def _identify(args, vr):
    system = vr.VRSystem()
    index = vr.k_unTrackedDeviceIndex_Hmd
    if system.isTrackedDeviceConnected(index):
        args.context["target_hmd"] = system.getStringTrackedDeviceProperty(index, vr.Prop_ModelNumber_String)


def _wait(args):
    with steamvr.background_client() as vr:
        _identify(args, vr)
        deadline = time.monotonic() + args.timeout
        index = 0
        while index == 0 or time.monotonic() < deadline:
            samples = watch.sample_devices(vr, index)
            hmd = next((s for s in samples if s.device_class == "hmd"), None)
            active = (hmd and hmd.connected and hmd.pose_valid and hmd.tracking == "running_ok"
                      and hmd.activity == "user_interaction")
            _emit(args, "active" if active else "waiting", watch.summary(samples),
                  devices=[asdict(s) for s in samples])
            if active:
                return output.OK
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return output.NOT_MET
            time.sleep(min(1, remaining))
            index += 1
        return output.NOT_MET


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def _trial(args, values):
    pending = _pending()
    if pending:
        raise RuntimeError("pending settings: " + "; ".join(map(_hint, pending)))
    path = settings.settings_file().resolve()
    if settings.virtual_now(settings.read(path)):
        raise RuntimeError("virtual headset settings are active; finish hmd off first")
    lease = lock.live(lock.read())
    if lease and lease["holds"]:
        raise lock.Busy(lease)
    with steamvr.background_client() as vr:
        _identify(args, vr)

    snapshot = None
    applied = False

    def remember(saved):
        nonlocal snapshot
        snapshot = saved.resolve()
        lock.hold("sleep", snapshot)

    try:
        driver.quit_steamvr()
        if settings.virtual_now(settings.read(path)):
            raise RuntimeError("virtual headset settings appeared during shutdown")
        changes, _ = settings.apply(values, path, label=f"{uuid.uuid4().hex}-sleep", before_publish=remember)
        applied = True
        output.note(f"sleep snapshot: {snapshot}")
        restart_and_verify(path, changes)
        deadline = time.monotonic() + args.duration
        _emit(args, "applied", f"{values} for {args.duration}s snapshot={snapshot}",
              duration=args.duration, snapshot=str(snapshot), changes=[c.to_dict() for c in changes])
        while (remaining := deadline - time.monotonic()) > 0:
            time.sleep(min(remaining, 60))
    finally:
        if snapshot is None or (not applied and not snapshot.is_file()):
            if "vrserver.exe" not in steamvr.running_processes():
                driver.start_steamvr()
        else:
            try:
                driver.quit_steamvr()
                undone = settings.restore(snapshot, verify=restart_and_verify)
            except (Exception, KeyboardInterrupt) as exc:
                output.note(f"restore failed: {exc}; retry with {_hint(snapshot)}")
                _emit(args, "restore_failed", str(snapshot), snapshot=str(snapshot), restored=False)
                raise RuntimeError(f"sleep restoration incomplete: {snapshot}") from exc
            _emit(args, "restored", str(snapshot), snapshot=str(snapshot), restored=True,
                  changes=[c.to_dict() for c in undone])
    return output.OK


def run(args):
    values = {}
    if args.action == "run":
        if args.screen_timeout is not None:
            values[SCREEN] = args.screen_timeout
        if args.keep_rendering:
            values[PAUSE] = False
        if not values:
            output.note("choose --screen-timeout SECONDS and/or --keep-rendering")
            return output.USAGE
    try:
        version = steamvr_status.read_status().version
    except OSError:
        version = None
    args.context = {"host": platform.node(), "os": platform.platform(), "sergulath": __version__,
                    "steamvr": version, "target_hmd": "SteamVR HMD #0"}
    if args.action == "status":
        return _status(args)
    if args.action == "wait":
        return _wait(args)
    if threading.current_thread() is not threading.main_thread():
        return _trial(args, values)
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        return _trial(args, values)
    finally:
        signal.signal(signal.SIGTERM, previous)
