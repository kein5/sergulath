"""Log the headset's and controllers' connection, pose, tracking result and activity (read-only)."""

from __future__ import annotations

import csv
import os
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DEVICE_CLASS = {1: "hmd", 2: "controller", 3: "tracker", 4: "base_station", 5: "display_redirect"}
ROLE = {1: "left", 2: "right"}
# EDeviceActivityLevel
ACTIVITY = {-1: "unknown", 0: "idle", 1: "user_interaction", 2: "user_interaction_timeout", 3: "standby", 4: "idle_timeout"}
# ETrackingResult
TRACKING = {
    0: "none",  # what SteamVR reports for a device that is not connected
    1: "uninitialized",
    100: "calibrating_in_progress",
    101: "calibrating_out_of_range",
    200: "running_ok",
    201: "running_out_of_range",
    300: "fallback_rotation_only",
}
FIELDS = ["time", "sample", "index", "class", "role", "connected", "pose_valid", "tracking", "activity"]


@dataclass
class DeviceSample:
    time: str
    sample: int
    index: int
    device_class: str
    role: str
    connected: bool
    pose_valid: bool
    tracking: str
    activity: str  # the headset's activity level; empty for other devices

    def row(self) -> list:
        return [self.time, self.sample, self.index, self.device_class, self.role,
                self.connected, self.pose_valid, self.tracking, self.activity]


@dataclass
class Round:
    """One round of a watch. SteamVR may list no headset and no controller: `devices` is empty then."""
    sample: int
    time: str
    devices: list[DeviceSample]

    def rows(self) -> list[list]:
        """CSV rows: one for each device, or the number and time alone."""
        return [s.row() for s in self.devices] or [[self.time, self.sample] + [""] * (len(FIELDS) - 2)]


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sample_devices(openvr, sample: int) -> list[DeviceSample]:
    system = openvr.VRSystem()
    now = _now()
    poses = system.getDeviceToAbsoluteTrackingPose(
        openvr.TrackingUniverseStanding, 0, openvr.k_unMaxTrackedDeviceCount
    )
    activity = ACTIVITY.get(system.getTrackedDeviceActivityLevel(openvr.k_unTrackedDeviceIndex_Hmd), "?")
    samples = []
    for index in range(openvr.k_unMaxTrackedDeviceCount):
        device_class = system.getTrackedDeviceClass(index)
        if device_class not in (1, 2):
            continue
        pose = poses[index]
        role = ROLE.get(system.getControllerRoleForTrackedDeviceIndex(index), "-") if device_class == 2 else "-"
        tracking = int(pose.eTrackingResult)
        samples.append(DeviceSample(
            time=now,
            sample=sample,
            index=index,
            device_class=DEVICE_CLASS[device_class],
            role=role,
            connected=bool(system.isTrackedDeviceConnected(index)),
            pose_valid=bool(pose.bPoseIsValid),
            tracking=TRACKING.get(tracking, str(tracking)),
            activity=activity if device_class == 1 else "",
        ))
    return samples


def summary(samples: list[DeviceSample]) -> str:
    if not samples:
        return "no headset or controllers"
    parts = []
    for s in samples:
        name = s.device_class if s.role == "-" else f"{s.device_class}/{s.role}"
        part = f"{name}#{s.index} connected={s.connected} pose={s.pose_valid} tracking={s.tracking}"
        if s.activity:
            part += f" activity={s.activity}"
        parts.append(part)
    return "; ".join(parts)


def sample_series(openvr, count: int, interval_s: float, sleep=time.sleep) -> Iterator[Round]:
    """Yield `count` rounds of samples, `interval_s` apart (no wait after the last)."""
    for n in range(count):
        devices = sample_devices(openvr, n)
        yield Round(n, devices[0].time if devices else _now(), devices)
        if n < count - 1:
            sleep(interval_s)


class InputOverwriteError(ValueError):
    """The CSV would overwrite the input file."""


def _check_target(target: os.stat_result, protect: tuple[Path, os.stat_result]) -> None:
    source, original = protect
    if not os.path.samestat(target, original):
        try:
            current = source.stat()
        except FileNotFoundError:
            return  # The already loaded profile was moved or removed.
        if not os.path.samestat(target, current):
            return
    raise InputOverwriteError("--csv must not overwrite the selected profile")


class CsvRecord:
    """Appends samples to a CSV file, flushing each round so an interrupted watch keeps its rows."""

    def __init__(self, path: Path, *, protect: tuple[Path, os.stat_result] | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = "w"
        if protect is not None:
            try:
                existing = path.stat()
            except FileNotFoundError:
                # Let the OS follow dangling links, preserving directory requirements
                # such as a trailing slash. Check the opened target before truncation.
                mode = "a" if path.is_symlink() else "x"
            else:
                # Report a conflicting read-only profile before attempting a writable open.
                _check_target(existing, protect)
                mode = "a"
        self._file = path.open(mode, newline="", encoding="utf-8")
        try:
            if protect is not None and mode == "a":
                # Recheck the open file in case the destination changed before open.
                target = os.fstat(self._file.fileno())
                _check_target(target, protect)
                if stat.S_ISREG(target.st_mode):
                    self._file.truncate(0)
            self._writer = csv.writer(self._file)
            self._writer.writerow(FIELDS)
        except Exception:
            self._file.close()
            raise

    def add(self, sampled: Round) -> None:
        self._writer.writerows(sampled.rows())
        self._file.flush()

    def close(self) -> None:
        self._file.close()
