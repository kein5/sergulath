"""SteamVR's settings file (steamvr.vrsettings): read, change with a snapshot, and restore.

A key is written `section.name`, such as `power.turnOffScreensTimeout`. The section of one app's
settings is its app key, which has dots: `steam.app.438100.DominantHand`. Values are JSON
(`300`, `false`, `"null"`); anything that is not JSON is taken as a string. NaN and infinite
numbers are refused: JSON has none, and SteamVR's file has to stay JSON.

SteamVR reads most settings when it starts and writes the file itself while it runs, so the
file is changed only while SteamVR is stopped (`--restart` stops it first and starts it after).
Every change first writes a snapshot of the keys it touches (their earlier value, or that they
were absent) to records/settings/; `restore` puts exactly those keys back and leaves the rest of
the file as SteamVR left it.
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from . import driver, lock

SNAPSHOTS = Path("records") / "settings"
MISSING = {"__absent__": True}
SCREEN = "power.turnOffScreensTimeout"
PAUSE = "power.pauseCompositorOnStandby"


@dataclass
class Change:
    key: str
    before: object  # MISSING when the key was not in the file
    after: object

    def to_dict(self) -> dict:
        return {"key": self.key, "before": self.before, "after": self.after}


def settings_file() -> Path:
    return driver.config_folder() / "steamvr.vrsettings"


def split(key: str) -> tuple[str, str]:
    """The section and the name. A section can have dots (an app key); a name has them only in a
    device path (`trackers./devices/...`)."""
    section, path, name = key.partition("./")
    if path:
        name = "/" + name
    else:
        section, _, name = key.rpartition(".")
    if not section or not name:
        raise ValueError(f"a key is section.name, not {key!r}")
    return section, name


def parse_value(text: str):
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return text
    try:
        json.dumps(value, allow_nan=False)
    except ValueError as e:  # Python also reads NaN and Infinity, and 1e999 as infinite
        raise ValueError(f"a number must be finite, not {text!r} (for text, add JSON quotes)") from e
    return value


def read(path: Path | None = None) -> dict:
    path = path or settings_file()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        raise RuntimeError(f"cannot read SteamVR's settings {path} ({e}). If SteamVR is running, quit it and try again") from e
    return data


def get(data: dict, key: str):
    section, name = split(key)
    values = data.get(section)
    return values.get(name, MISSING) if isinstance(values, dict) else MISSING


def put(data: dict, key: str, value) -> None:
    section, name = split(key)
    values = data.get(section)
    if value == MISSING:
        if isinstance(values, dict):
            values.pop(name, None)
            if not values:
                del data[section]
    else:
        if section in data and not isinstance(values, dict):
            raise RuntimeError(f"cannot set {key}: section {section!r} in SteamVR's settings is not a JSON object")
        data.setdefault(section, {})[name] = value


def write(data: dict, path: Path) -> None:
    driver.replace_file(path, json.dumps(data, indent=3, ensure_ascii=False) + "\n")


# Values only a virtual headset puts there (`hmd on`: the null driver; driver_asvr when tried). A
# snapshot whose "before" holds one was taken while a virtual headset was already on (another
# session's `hmd on`, or one that never finished): restoring it would put the virtual headset
# back while saying "restored". Such a snapshot is marked and refused by `restore`.
VIRTUAL_HEADSET = {"steamvr.forcedDriver": ("null", "asvr"), "driver_null.enable": (True,)}


class SuspectSnapshot(RuntimeError):
    pass


def virtual_keys(values: dict) -> list[str]:
    """The keys of {key: value} that hold a virtual headset's value."""
    return [k for k, v in values.items() if k in VIRTUAL_HEADSET and v in VIRTUAL_HEADSET[k]]


def virtual_now(data: dict) -> list[str]:
    return virtual_keys({k: get(data, k) for k in VIRTUAL_HEADSET})


def virtual_before(record: dict) -> list[str]:
    return virtual_keys({c["key"]: c["before"] for c in record.get("changes", [])})


@lock.changing_settings()
def apply(changes: dict, path: Path, snapshot_dir: Path | None = None, label: str = "",
          *, reserve: bool = False, before_publish: Callable[[Path], None] | None = None) -> tuple[list[Change], Path]:
    """Write a snapshot, then the new values. Returns the changes and the snapshot file.
    When the values cannot be written, no snapshot is left: there is nothing to undo."""
    snapshot_dir = snapshot_dir or SNAPSHOTS
    data = read(path)
    done = [Change(key, get(data, key), value) for key, value in changes.items()]
    for change in done:
        put(data, change.key, change.after)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    # Sort by creation time and isolate both staged and published files across processes.
    stamp = time.time_ns()
    prefix = time.strftime("%Y%m%dT%H%M%S", time.localtime(stamp // 10**9))
    tick = f"{prefix}_{stamp % 10**9:09d}_"
    # Even separate CLI processes can see the same clock tick. Keep the UUID for
    # independent staging, but order successive changes before comparing UUIDs.
    prior = (p.name[len(tick):].partition("_")[0] for p in snapshot_dir.glob(f"{tick}*"))
    sequence = 1 + max((int(n) for n in prior if len(n) == 10 and n.isascii() and n.isdigit()), default=0)
    name = f"{tick}{sequence:010d}_{uuid.uuid4().hex}"
    snapshot = snapshot_dir / (name + (f"-{label}" if label else "") + ".json")
    record = {"file": str(path), "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "changes": [c.to_dict() for c in done]}
    if label == "sleep":
        record["sleep_trial"] = {"owner": lock.owner(), "snapshot": str(snapshot.resolve())}
    suspect = virtual_before(record)
    if suspect:
        record["virtual_before"] = suspect
    temporary = snapshot.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
        # A published trial must already have a reservation if the process dies.
        if before_publish:
            before_publish(snapshot)
        reservation = lock.reserving(label or f"settings {snapshot.name}", snapshot) if reserve else nullcontext()
        with reservation:
            temporary.replace(snapshot)
            try:
                write(data, path)
            except Exception:  # not Ctrl+C, which may come when the file is written already
                snapshot.unlink()
                raise
    finally:
        temporary.unlink(missing_ok=True)
    return done, snapshot


@contextmanager
def steamvr_stopped(running: bool):
    """Stop SteamVR, if it is `running`, to change its files or to put them back. When that fails with the same
    snapshots pending as before, the settings are as they were, so SteamVR is started again."""
    before = pending()
    try:
        if running:
            driver.quit_steamvr()
        yield
    except (Exception, KeyboardInterrupt) as e:
        if running and pending() == before:
            driver.undo_stop(e)
        raise


def latest_snapshot(snapshot_dir: Path | None = None, label: str = "") -> Path | None:
    found = [p for p in pending(snapshot_dir) if not label or p.stem.endswith(f"-{label}")]
    return found[-1] if found else None


def clean_restored(label: str, snapshot_dir: Path | None = None) -> Path | None:
    """The newest restored snapshot with this label whose "before" has no virtual headset values:
    the one to restore from when the pending one is suspect."""
    snapshot_dir = snapshot_dir or SNAPSHOTS
    found = sorted(snapshot_dir.glob(f"*-{label}.restored.json"))
    for path in reversed(found):
        try:
            if not virtual_before(json.loads(path.read_text(encoding="utf-8"))):
                return path
        except (OSError, ValueError):
            continue
    return None


def restored_snapshot_name(label: str) -> Path | None:
    """Original path used as a session identifier after a settings-only restore."""
    restored = clean_restored(label)
    if restored:
        return restored.with_name(restored.name.removesuffix(".restored.json") + ".json")
    return None


def load_snapshot(snapshot: Path) -> dict:
    """A snapshot `apply` wrote. Callers read it before they stop SteamVR, so a wrong file leaves SteamVR running."""
    try:
        record = json.loads(snapshot.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or not isinstance(record.get("file"), str):
            raise ValueError("it names no settings file")
        changes = record.get("changes")
        if not isinstance(changes, list) or not all(
                isinstance(c, dict) and isinstance(c.get("key"), str) and "before" in c for c in changes):
            raise ValueError("it does not list the changed keys and their old values")
        for change in changes:
            split(change["key"])
    except ValueError as e:
        raise RuntimeError(f"not a settings snapshot: {snapshot} ({e})") from e
    return record


# Pre-release trial builds used three timestamp/UUID layouts without owner metadata.
_LEGACY_TRIAL = re.compile(r"[0-9]{8}T[0-9]{6}(?:-|_[0-9]{9}_(?:[0-9]{10}_)?)[a-f0-9]{32}-sleep[.]json")


def is_sleep_trial(snapshot: Path, record: dict | None = None, *, explicit: bool = True) -> bool:
    """Validate the trial before reserving it and again before writing its keys."""
    if record is None:
        record = load_snapshot(snapshot)
    path = snapshot.resolve()
    if "sleep_trial" in record:
        if record["sleep_trial"] != {"owner": lock.owner(), "snapshot": str(path)}:
            raise RuntimeError(f"sleep snapshot does not match owner or path: {snapshot}")
    elif _LEGACY_TRIAL.fullmatch(path.name):
        held = lock.sleep_snapshot(lock.live(lock.read()))
        if held != path and (not explicit or path.parent != SNAPSHOTS.resolve()):
            raise RuntimeError(f'restore the legacy trial from its original folder with --snapshot "{path}" --restart')
    else:
        return False
    keys = [item["key"] for item in record["changes"]]
    if (Path(record["file"]).resolve() != settings_file().resolve()
            or not keys or len(keys) != len(set(keys)) or not set(keys) <= {SCREEN, PAUSE}):
        raise RuntimeError(f"sleep snapshot does not match settings path or power keys: {snapshot}")
    for item in record["changes"]:
        value = item.get("after")
        if ("before" not in item or (item["key"] == PAUSE and value is not False)
                or (item["key"] == SCREEN and
                    (type(value) not in (int, float) or not math.isfinite(value) or value <= 0))):
            raise RuntimeError(f"invalid sleep trial change: {snapshot}")
    return True


def check_restorable(snapshot: Path) -> None:
    """Raise when `restore` would fail, or SuspectSnapshot when "before" holds a virtual headset's values."""
    record = load_snapshot(snapshot)
    read(Path(record["file"]))
    suspect = virtual_before(record)
    if suspect:
        label = snapshot.stem.removesuffix(".restored").rpartition("-")[2] if "-" in snapshot.stem else ""
        clean = clean_restored(label, snapshot.parent) if label else None
        hint = (f"`sergulath settings restore --snapshot {clean}` puts back the values from before the "
                "virtual headset" if clean else "set those keys back by hand (`sergulath settings show`)")
        raise SuspectSnapshot(
            f"{snapshot.name} was taken while a virtual headset was already on ({', '.join(suspect)} held "
            f"its value before): restoring it would keep the virtual headset. Not restored; {hint}. "
            "To restore it anyway: `sergulath settings restore --snapshot FILE --allow-virtual-before`")


@lock.changing_settings()
def restore(snapshot: Path, allow_virtual_before: bool = False, *,
            verify: Callable[[Path, list[Change]], None] | None = None) -> list[Change]:
    """Put back the keys a snapshot recorded, and mark the snapshot as restored."""
    if not allow_virtual_before:
        check_restorable(snapshot)
    record = load_snapshot(snapshot)
    if verify and not is_sleep_trial(snapshot, record):
        raise RuntimeError(f"expected a sleep trial snapshot: {snapshot}")
    path = Path(record["file"])
    data = read(path)
    undone = []
    for item in record["changes"]:
        now = get(data, item["key"])
        put(data, item["key"], item["before"])
        undone.append(Change(item["key"], now, item["before"]))
    write(data, path)
    if verify:  # Leave it pending if restarting or checking the file fails.
        verify(path, undone)
    snapshot.replace(snapshot.with_name(snapshot.stem + ".restored.json"))
    return undone


def pending(snapshot_dir: Path | None = None) -> list[Path]:
    """Snapshots not restored yet: a check that changed settings and did not finish."""
    snapshot_dir = snapshot_dir or SNAPSHOTS
    return sorted(p for p in snapshot_dir.glob("*.json") if not p.name.endswith(".restored.json"))
