"""Summarize a single watch JSON Lines recording without connecting to SteamVR."""

from __future__ import annotations

import codecs
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass
class InvalidRun:
    start_sample: int
    end_sample: int
    start_time: str
    end_time: str


@dataclass
class Summary:
    hmd_samples: int
    missing_hmd: int
    standby: int
    frame_errors: int
    invalid_runs: list[InvalidRun]


def _invalid_constant(value: str):
    raise ValueError(f"invalid JSON constant {value}")


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON object name")
    return obj


def _row(line: str) -> dict:
    row = json.loads(line, parse_constant=_invalid_constant, object_pairs_hook=_unique_object)
    if not isinstance(row, dict) or row.get("source") not in ("steamvr", "no_devices", "overlay", "frame"):
        raise ValueError("expected a watch record with source steamvr, no_devices, overlay or frame")
    if (row["source"] == "steamvr" and "role" in row
            and (not isinstance(row["role"], str) or not row["role"].strip())):
        raise ValueError("expected nonblank role for the headset or controller")
    number, when = row.get("sample"), row.get("time")
    if row["source"] == "frame" and "key" in row and not isinstance(row.get("found", False), bool):
        raise ValueError("expected boolean found for a Frame overlay")
    if type(number) is not int or number < 0:
        raise ValueError("expected a non-negative integer sample")
    if (row["source"] == "steamvr" and row.get("device_class") == "controller"
            and "activity" in row and not isinstance(row["activity"], str)):
        raise ValueError("expected string activity for the controller")
    # Before `no_devices` rows, a round without devices left only its overlay and Frame rows, with
    # sample 0 and an empty time.
    if (not isinstance(when, str) or when.isspace()
            or (not when and (number or row["source"] in ("steamvr", "no_devices")))):
        raise ValueError("expected a sample time")
    if row["source"] == "frame" and "key" in row and "error" in row:
        if type(row["error"]) is not int or row["error"] == 0:
            raise ValueError("expected a nonzero integer Frame overlay error")
        if row.get("found") is True or row.get("visible") is True:
            raise ValueError("a failed Frame lookup cannot report a found or visible overlay")
    # Run endpoints are printed verbatim on the terminal.
    if not when.isprintable():
        raise ValueError("non-printable character in sample time")
    if row["source"] == "steamvr" and "index" in row and (type(row["index"]) is not int or row["index"] < 0):
        raise ValueError("expected a non-negative integer device index")
    if row["source"] == "steamvr":
        if "connected" in row and not isinstance(row["connected"], bool):
            raise ValueError("expected boolean connected")
        if row.get("device_class") not in ("controller", "hmd"):
            raise ValueError("expected a headset or controller")
        if row["device_class"] == "controller" and "pose_valid" in row and not isinstance(row["pose_valid"], bool):
            raise ValueError("expected boolean pose_valid for the controller")
        if row["device_class"] == "hmd":
            if (not isinstance(row.get("pose_valid"), bool) or not isinstance(row.get("activity"), str)
                    or not row["activity"].strip()):
                raise ValueError("expected boolean pose_valid and nonblank activity for the headset")
        if "tracking" in row and (not isinstance(row["tracking"], str) or not row["tracking"].strip()):
            raise ValueError("expected nonblank tracking for the headset or controller")
    elif row["source"] == "no_devices":
        pass  # its number and time are all it has
    elif row["source"] == "frame" and "key" not in row:
        if not ((isinstance(row.get("error"), str) and row["error"].strip())
                or (type(row.get("init_error")) is int and row["init_error"] != 0)
                or type(row.get("interface_error")) is int):
            raise ValueError("expected a Frame overlay or probe error")
    elif not isinstance(row.get("key"), str) or not row["key"].strip() or "\0" in row["key"]:
        raise ValueError("expected an overlay key")
    elif "visible" in row and not isinstance(row["visible"], bool):
        raise ValueError("expected boolean overlay visible")
    if row["source"] == "overlay":
        if "found" in row and not isinstance(row["found"], bool):
            raise ValueError("expected boolean overlay found")
    if row["source"] in ("overlay", "frame") and "key" in row and row.get("found") is False and row.get("visible"):
        raise ValueError("an overlay that was not found cannot be visible")
    return row


def _rows(path: Path) -> Iterator[tuple[int, dict]]:
    device_sources: dict[int, str] = {}
    device_classes: dict[tuple[int, int], str] = {}
    times: dict[int, str] = {}
    with path.open("rb") as raw:
        # Windows PowerShell 5.1 redirects native output to UTF-16 with a BOM.
        utf16 = raw.peek(2).startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        stream = io.TextIOWrapper(raw, encoding="utf-16" if utf16 else "utf-8-sig")
        for line_number, line in enumerate(stream, 1):
            try:
                row = _row(line)
            except (ValueError, RecursionError) as e:
                raise ValueError(f"line {line_number}: {e}") from e
            number, when, source = row["sample"], row["time"], row["source"]
            # Legacy device-free rounds have no timestamp and reuse sample zero.
            if when and times.setdefault(number, when) != when:
                raise ValueError(f"line {line_number}: conflicting times for sample {number}")
            if source in ("steamvr", "no_devices"):
                if device_sources.setdefault(number, source) != source:
                    raise ValueError(f"line {line_number}: both steamvr and no_devices for sample {number}")
            if source == "steamvr" and "index" in row:
                index = row["index"]
                if device_classes.setdefault((number, index), row["device_class"]) != row["device_class"]:
                    raise ValueError(f"line {line_number}: conflicting classes for device {index} in sample {number}")
            yield line_number, row


@dataclass
class OverlaySummary:
    key: str
    samples: int
    visible: int
    hidden: int
    not_found: int
    missing: int

    @property
    def found(self) -> int:
        return self.visible + self.hidden


@dataclass
class OverlayTransitions(OverlaySummary):
    became_visible: int
    became_hidden: int


@dataclass
class OverlayFinal(OverlaySummary):
    final_state: str


def summarize_overlay(path: Path, key: str, *, transitions: bool = False, final: bool = False) -> OverlaySummary:
    states: dict[int, tuple[str, bool, bool]] = {}
    last = -1
    for line, row in _rows(path):
        number = row["sample"]
        last = max(last, number)
        if row["source"] != "overlay" or row["key"] != key:
            continue
        found, visible = row.get("found"), row.get("visible")
        if found is None or visible is None:
            raise ValueError(f"line {line}: expected consistent boolean found and visible for the overlay")
        state = (row["time"], found, visible)
        if states.setdefault(number, state) != state:
            raise ValueError(f"line {line}: conflicting overlay rows for sample {number}")
    shown = sum(visible for _, _, visible in states.values())
    found_count = sum(found for _, found, _ in states.values())
    count = len(states)
    totals = (key, count, shown, found_count - shown, count - found_count, last + 1 - count)
    if final:
        state = states.get(last)
        if state is None:
            return OverlayFinal(*totals, "missing")
        _, found, visible = state
        if not found:
            return OverlayFinal(*totals, "not_found")
        return OverlayFinal(*totals, "visible" if visible else "hidden")
    if not transitions:
        return OverlaySummary(*totals)
    # A gap or a failed lookup provides no evidence of a switch in visibility.
    appeared = disappeared = 0
    for number, (_, found, visible) in states.items():
        previous = states.get(number - 1)
        if not found or previous is None or not previous[1] or previous[2] == visible:
            continue
        if visible:
            appeared += 1
        else:
            disappeared += 1
    return OverlayTransitions(*totals, appeared, disappeared)


def summarize(path: Path) -> Summary:
    hmd: dict[int, tuple[str, bool, str]] = {}
    errors: set[int] = set()
    last = -1
    for line_number, row in _rows(path):
        number = row["sample"]
        last = max(last, number)
        if row["source"] == "steamvr" and row["device_class"] == "hmd":
            state = (row["time"], row["pose_valid"], row["activity"])
            if hmd.setdefault(number, state) != state:
                raise ValueError(f"line {line_number}: conflicting headset rows for sample {number}")
        # A keyed error means one overlay was not found. The probe itself ran.
        elif row["source"] == "frame" and "key" not in row:
            errors.add(number)

    runs: list[InvalidRun] = []
    standby = 0
    for number, (when, valid, activity) in sorted(hmd.items()):
        if activity == "standby":
            standby += 1
        if valid:
            continue
        if runs and runs[-1].end_sample + 1 == number:
            runs[-1].end_sample = number
            runs[-1].end_time = when
        else:
            runs.append(InvalidRun(number, number, when, when))
    return Summary(len(hmd), last + 1 - len(hmd), standby, len(errors), runs)
