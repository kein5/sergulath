"""Make a standalone headset lying on a desk act as if someone wore it, and undo that.

A Steam Frame's own SteamVR sends it to standby seconds after nobody uses it: the displays and the
tracking stop, and the PC sees `idle` without a pose. Nothing on the PC prevents that. One setting
of the headset's own SteamVR does: power.turnOffScreensTimeout, 5 seconds by default there. (Measured
on 2026-12-23 on SteamOS 0.5.11: driver_cv.disableProxSensor alone does not, and adds nothing.)

It is written through OpenVR's settings interface over SSH. The value from before goes to a snapshot
on the PC first (records/frame/), and `restore` puts back exactly that.
"""

from __future__ import annotations

import json
import shlex
import time
import uuid
from dataclasses import dataclass, replace
from importlib import resources
from pathlib import Path

from . import frame

SNAPSHOTS = Path("records") / "frame"
KEYS = [["power", "turnOffScreensTimeout", "float"]]
WORN = {("power", "turnOffScreensTimeout"): 86400.0}
HOLD_S = 10.0  # longer than the Frame's 5 s: a wake that does not last is not enough
ACTIVITY = {-1: "unknown", 0: "idle", 1: "user_interaction", 2: "user_interaction_timeout", 3: "standby",
            4: "idle_timeout"}


class HeadsetSteamVRError(RuntimeError):
    """The headset's SteamVR took no client (it is not running, or it is starting)."""


@dataclass
class Result:
    before: list[dict]
    after: list[dict] | None
    saved: bool | None
    awake: bool
    activity: str
    pose_valid: bool


def _ask(target: frame.Target, *, change: list | None = None, watch: float = 0.0) -> Result:
    ask = {"set": change or [], "keys": KEYS, "watch": watch, "hold": HOLD_S}
    script = resources.files(__package__).joinpath("frame_worn_probe.py").read_text(encoding="utf-8")
    limit = int(watch) + 40
    command = " ".join([f"SERGULATH_WORN={shlex.quote(json.dumps(ask))}", *frame.openvr_env(),
                        f"timeout {limit} python3 -"])
    done = frame._run(target.ssh_base() + [target.login, command], stdin=script, timeout=limit + 15)
    record: dict = {}
    for line in done.stdout.splitlines():
        if line.startswith("{"):
            record.update(json.loads(line))
    if "init_error" in record:
        raise HeadsetSteamVRError(f"the headset's SteamVR takes no client (init_error {record['init_error']})")
    if "interface_error" in record:
        raise RuntimeError(f"the headset's SteamVR has no {record['interface']} (error {record['interface_error']})")
    if "error" in record:
        raise RuntimeError(f"on the headset: {record['error']}")
    if "awake" not in record:
        raise RuntimeError(f"no answer from the headset ({frame._reason(done)})")
    return Result(record["before"], record.get("after"), record.get("saved"), record["awake"],
                  ACTIVITY.get(record["activity"], str(record["activity"])), record["pose_valid"])


def status(target: frame.Target) -> Result:
    return _ask(target)


def forced(values: list[dict]) -> bool:
    return all(v["value"] == WORN[v["section"], v["key"]] for v in values)


def pending() -> Path | None:
    found = sorted(p for p in SNAPSHOTS.glob("*-worn.json"))
    return found[-1] if found else None


def apply(target: frame.Target, timeout: float) -> tuple[Path, Result]:
    """Save the headset's values, then change them and wait for it to stay awake."""
    if pending():
        raise RuntimeError("an earlier `frame worn on` is not undone; run `sergulath frame worn off` first")
    before = status(target).before
    if any(v["value"] == WORN[v["section"], v["key"]] for v in before):
        # A snapshot taken now would keep the headset awake for good while `off` says "restored".
        raise RuntimeError("the headset is already kept awake, with no snapshot here: `frame worn on` ran in another "
                           "folder, or someone set it on the headset. Nothing was changed. Run `sergulath frame worn "
                           "off` in that folder")
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    path = SNAPSHOTS / f"{time.strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex}-worn.json"
    record = {"host": target.host, "user": target.user, "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "before": before}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(path)
    return path, _ask(target, change=[[s, k, v] for (s, k), v in WORN.items()], watch=timeout)


def restore(target: frame.Target, path: Path) -> Result:
    """Put back what the snapshot recorded, on the headset it was taken from, and read it back."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        before = {(v["section"], v["key"]): v for v in record["before"]}
        if set(before) != set(WORN):
            raise ValueError("other keys")
        change = [[s, k, v["stored_value"] if v["stored"] else None] for (s, k), v in before.items()]
        for option, key in (("--host", "host"), ("--user", "user")):
            if not isinstance(record[key], str):
                raise TypeError(f"{key} must be a string")
            if error := frame.validate_ssh_name(option, record[key]):
                raise ValueError(error)
        target = replace(target, host=record["host"], user=record["user"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise RuntimeError(f"not a `frame worn` snapshot: {path} ({e})") from e
    result = _ask(target, change=change)
    wrong = [f"{v['section']}.{v['key']} is {v['value']}" for v in result.after or []
             if v["value"] != before[v["section"], v["key"]]["value"]]
    if wrong or not result.saved:
        raise RuntimeError(f"the headset did not take the old values back ({', '.join(wrong) or 'its settings file still has the change'})")
    path.replace(path.with_name(path.stem + ".restored.json"))
    return result