"""Explain a SteamVR lease that stays behind, without touching it (docs/lease-diagnosis.md).

`_scan` reads the lease file, checks each process and snapshot it names, looks for pending snapshots
it does not name in this folder and the folders it leads to, then for temporary driver registrations
that were not removed. `_decide` turns that into one status and one next step. Nothing here takes the
lease, writes a file or talks to SteamVR, and the one program it runs is Windows' own `tasklist`, for
the list of processes. `lock.read()` and `lock.live()` stay out of it: the first accepts any JSON
object as a lease, the second drops missing snapshots and probes the command markers.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

from . import chaperone, driver, lock, registration, settings, steamvr, watch_summary

MAX_BYTES = 2 ** 20
EXIT = {"clear_in_scope": 0, "blocked": 1, "review": 1, "error": 4}
# What this version leaves to the reader. Even a clear result is only about the lease, `roots` and the
# driver registrations recorded in the state folder. `driver register` keeps no such record.
LIMITS = ("virtual_play_area_not_compared", "other_folders_unsearched", "other_driver_registrations_unsearched",
          "temporary_files_unsearched", "headset_not_probed")
ROLES = {"registration_pid": "registration", "input_pid": "input", "hmd_wrapper_pid": "hmd_wrapper"}
# Whether a value now equals the one before the change, and the one the change set.
MATCHES = {(True, False): "before", (False, True): "after", (True, True): "both", (False, False): "neither"}
OPEN = ("pending", "partly_restored")  # the undo command still has work to do
_TYPES = {"owner": str | None, "command": str | None, "since": str | None, "pids": list, "holds": list,
          "starts": dict, "suite_parents": list}


def _read(path: Path) -> bytes:
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{path.name} is too large")
    return raw


def _object(raw: bytes) -> dict:
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=watch_summary._unique_object,
                        parse_constant=watch_summary._invalid_constant)
    if not isinstance(record, dict):
        raise ValueError("not a JSON object")
    return record


def _parse(raw: bytes) -> dict:
    lease = _object(raw)
    if isinstance(lease.get("owner"), dict):  # a sleep trial tags its owner
        lease["owner"] = lease["owner"].get("sleep_owner")
    for name, expected in _TYPES.items():
        if name in lease and not isinstance(lease[name], expected):
            raise ValueError(f"unexpected {name} in the lease")
    if any(type(pid) is not int for pid in lease.get("pids", [])):
        raise ValueError("unexpected pids in the lease")
    for hold in lease.get("holds", []):
        if (not isinstance(hold, dict) or not isinstance(hold.get("since"), str | None)
                or not all(isinstance(hold.get(name), str) for name in ("label", "snapshot"))):
            raise ValueError("unexpected holds in the lease")
    return lease


def _exists(path: Path) -> bool:
    """Whether a regular file is there. Anything else under that name is not ours to follow."""
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return False
    if not stat.S_ISREG(mode):
        raise ValueError(f"not a regular file: {path}")
    return True


def _process(lease: dict, pid: int) -> dict:
    running, start = lock._process(pid)
    recorded = lease.get("starts", {}).get(str(pid))
    if not running:
        state = "exited"
    elif not recorded or not start:
        state = "unverified"
    else:
        state = "running" if recorded == start else "reused"
    roles = [role for key, role in ROLES.items() if lease.get(key) == pid]
    if pid in lease.get("suite_parents", []):
        roles.append("suite_parent")
    return {"pid": pid, "state": state, "roles": roles}


def _undo_picks(kind: str, snapshot: Path) -> bool:
    """Whether the undo command would restore this snapshot: most take the latest one in the folder."""
    if kind == "chaperone":
        return chaperone.pending(snapshot.parent)[-1:] == [snapshot]
    # `hmd off` takes no snapshot once the settings are back, and goes on with the play area.
    return kind not in ("hmd", "view") or settings.latest_snapshot(snapshot.parent, label=kind) in (snapshot, None)


def _quotable(path: str) -> bool:
    """Safe between double quotes in sh, PowerShell and cmd."""
    return path.isprintable() and not re.search(r'["$`!%]' if os.name == "nt" else r'["$`!%\\]', path)


def _keys(snapshot: Path) -> dict[str, str] | None:
    """How each key of a settings snapshot stands now, or None when this PC's settings cannot tell.

    It informs the person who decides and changes no decision: nobody has measured yet how SteamVR
    rewrites these values while it runs. Raises when the snapshot itself is damaged."""
    record = settings.load_snapshot(snapshot)
    found = {}
    try:
        path = settings.settings_file()
        if Path(record["file"]) != path:
            return None
        data = settings.read(path)
        for change in record["changes"]:
            now = settings.get(data, change["key"])
            found[change["key"]] = MATCHES[tuple(now == then and isinstance(now, bool) == isinstance(then, bool)
                                                 for then in (change["before"], change.get("after")))]
    except (OSError, ValueError, RuntimeError, AttributeError):  # no SteamVR here, or its files are damaged
        return None
    return found


def _play_area(snapshot: Path) -> dict[str, str] | None:
    """The same for a `chaperone apply`, whose snapshot keeps the whole file from before but not what was set."""
    record = chaperone.load_snapshot(snapshot)
    try:
        path = chaperone.chaperone_file()
        if Path(record["file"]) != path:
            return None
        now = path.read_text(encoding="utf-8") if path.is_file() else None
    except (OSError, ValueError, RuntimeError, AttributeError):
        return None
    return {path.name: "before" if chaperone.same_areas(now, record["content"]) else "differs"}


def _finding(hold: dict, owner: str | None) -> dict:
    snapshot = Path(hold["snapshot"])
    kind = lock.hold_kind(hold["label"])
    finding = {"kind": kind, "label": hold["label"], "state": "unknown", "folder": None,
               "snapshot": hold["snapshot"], "since": hold.get("since"), "keys": None, "reason": None}
    layout = ("records", "chaperone" if kind == "chaperone" else "settings")
    if (kind is None or not snapshot.is_absolute() or ".." in snapshot.parts
            or snapshot.drive.startswith("\\\\") or snapshot.parts[-3:-1] != layout):
        return {**finding, "reason": "unrecognized_hold"}
    folder = finding["folder"] = str(snapshot.parents[2])
    finding["state"] = "pending"
    if not _exists(snapshot):
        if not _exists(snapshot.with_suffix(".restored.json")):
            if _exists(snapshot.with_suffix(".tmp")):  # the change comes after this file is renamed to the snapshot
                return {**finding, "state": "not_started"}
            return {**finding, "state": "missing", "reason": "snapshot_missing"}
        if kind != "hmd" or not chaperone.universe_pending(snapshot.parents[1] / "chaperone/universe", label=kind):
            return {**finding, "state": "restored"}
        finding["state"] = "partly_restored"  # `hmd off` stopped between the settings and the play area
    if owner is None:
        finding["reason"] = "owner_missing"
    elif owner not in (os.path.normcase(folder), lock.owner()):
        finding["reason"] = "owner_mismatch"
    elif not _undo_picks(kind, snapshot):
        finding["reason"] = "another_snapshot"
    elif kind == "settings" and not _quotable(hold["snapshot"]):
        finding["reason"] = "unsafe_path"
    if finding["state"] == "partly_restored":
        return finding
    try:
        finding["keys"] = _play_area(snapshot) if kind == "chaperone" else _keys(snapshot)
    except (OSError, RuntimeError):
        finding["reason"] = finding["reason"] or "snapshot_damaged"
    return finding


def _unclaimed(root: Path, holds: list[dict]) -> list[dict]:
    """Pending snapshots in a working folder that no hold names, such as after a forced release."""
    claimed = {Path(hold["snapshot"]) for hold in holds}
    kinds = {"settings": None, "chaperone": "chaperone", "chaperone/universe": "universe"}
    read = {None: _keys, "chaperone": _play_area, "universe": chaperone.load_universe}
    hmd = any(h["kind"] == "hmd" and h["state"] in OPEN and Path(h["folder"]) == root for h in holds)
    found = []
    for layout, kind in kinds.items():
        folder = root / "records" / layout
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            continue
        for name in sorted(names):
            if name.endswith(".json") and not name.endswith(".restored.json") and folder / name not in claimed:
                label = next((k for k in ("hmd", "view", "sleep") if name.endswith(f"-{k}.json")), "settings")
                keys, damaged = None, False
                try:
                    keys = read[kind](folder / name) if _exists(folder / name) else None
                except (OSError, ValueError, RuntimeError):
                    damaged = True
                covered = hmd and kind == "universe"  # `hmd off` puts it back too, if it can read the snapshot
                if covered and not damaged:
                    continue
                found.append({"kind": kind or label, "label": None, "state": "pending", "folder": str(root),
                              "snapshot": str(folder / name), "since": None, "keys": None if kind == "universe" else keys,
                              "reason": "snapshot_damaged" if damaged and kind == "universe" else "unclaimed_snapshot"})
    return found


def _folder(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _registrations(findings: list[dict]) -> list[dict]:
    """Drivers still registered that a temporary registration added, by the receipts in the state folder."""
    try:
        names = sorted(n for n in os.listdir(lock.state_dir()) if n.startswith("registration-") and n.endswith(".json"))
    except FileNotFoundError:
        return []
    if not names:
        return []
    try:
        drivers = {_folder(f) for f in driver.registered_folders()}
    except (OSError, ValueError, AttributeError, TypeError):
        drivers = None
    ours = drivers is None or any(Path(f).parts[-3:] == driver.STAGE.parts[-3:] for f in drivers)
    waiting = {f["snapshot"] for f in findings if f["kind"] == "hmd" and f["state"] == "pending"}
    found = []
    for path in (lock.state_dir() / name for name in names):
        finding = {"kind": "registration", "label": None, "state": "unknown", "folder": None, "snapshot": None,
                   "since": None, "keys": None, "reason": None, "receipt": str(path), "driver": None, "owner": None}
        try:
            record = _object(_read(path)) if _exists(path) else {}
            if not all(isinstance(record.get(name), str) for name in ("path", "registry", "owner", "session")):
                raise ValueError("incomplete")
        except (OSError, ValueError):
            if ours:
                found.append({**finding, "reason": "receipt_damaged"})
            continue
        if registration.settled(record) or record["registry"] != registration._registry():
            continue
        session = Path(record["session"])  # the snapshot of an `hmd on`, or the ID of a `driver run`
        finding.update(driver=record["path"], owner=record["owner"],
                       folder=str(session.parents[2]) if session.parts[-3:-1] == ("records", "settings") else None)
        if drivers is None:
            found.append({**finding, "reason": "drivers_unreadable"})
        elif _folder(record["path"]) in drivers:
            handed_over = registration.removable(record, deferred=True) and record["session"] in waiting
            found.append({**finding, "state": "handed_over" if handed_over else "pending",
                          "reason": None if handed_over else "driver_left_registered"})
    return found


def _scan() -> dict:
    path = lock.lease_file()
    lease = {}
    raw = None
    if _exists(path):
        raw = _read(path)
        lease = _parse(raw)
    owner = lease.get("owner")
    holds = [_finding(hold, owner) for hold in lease.get("holds", [])]
    roots = list(dict.fromkeys([Path.cwd().resolve(), *(Path(h["folder"]) for h in holds if h["folder"])]))
    findings = holds + [snapshot for root in roots for snapshot in _unclaimed(root, holds)]
    return {"raw": raw, "owner": owner, "command": lease.get("command"), "since": lease.get("since"),
            "pids": [_process(lease, pid) for pid in lease.get("pids", [])],
            "roots": [str(root) for root in roots],
            "findings": findings + _registrations(findings)}


def _stable_scan() -> dict:
    """Never combine two generations of the lease in one report."""
    for _ in range(2):
        seen = _scan()
        if _scan() == seen:
            return seen
    raise RuntimeError("the lease or its snapshots changed during the check; run it again")


def _step(actor: str, reason: str | None = None, *, folder=None, check="sergulath lock diagnose",
          command=None, effect=None) -> dict:
    return {"actor": actor, "reason": reason, "folder": folder, "check": check, "command": command, "effect": effect}


def _taken(finding: dict) -> str:
    """Every snapshot's name starts with the local time it was taken."""
    return Path(finding["snapshot"]).name


def _decide(seen: dict) -> tuple[str, dict]:
    """One status and one next step. A process that may be alive withholds every change."""
    states = {process["state"] for process in seen["pids"]}
    unclaimed = max((f for f in seen["findings"] if f["reason"] == "unclaimed_snapshot"), key=_taken, default=None)
    doubt = next((f for f in seen["findings"] if f["reason"] not in (None, "unclaimed_snapshot")), None)
    if "unverified" in states:
        return "review", _step("wait", "unverified_process")
    if "running" in states:  # it may still remove the driver it registered
        return ("review" if doubt and doubt["kind"] != "registration" else "blocked"), _step("wait", "running_command")
    if doubt and doubt["kind"] == "registration":  # before any undo: that starts SteamVR, which loads the driver
        return "review", _step("owner", doubt["reason"], folder=doubt["folder"], check="sergulath driver status")
    if doubt:
        return "review", _step("owner", doubt["reason"], folder=doubt["folder"])
    newest = next((f for f in reversed(seen["findings"]) if f["state"] in OPEN and not f["reason"]), None)
    if newest and unclaimed and _taken(unclaimed) > _taken(newest):
        newest = None  # undoing the older change first can leave the newer one's starting value behind
    if newest and newest["kind"] == "sleep":
        return "blocked", _step("owner", "sleep_trial", folder=newest["folder"], check="sergulath sleep status")
    if newest:
        effect = "needs_steamvr_stopped" if newest["kind"] == "settings" else "starts_or_restarts_steamvr"
        return "blocked", _step("owner", "pending_change", folder=newest["folder"],
                                command=lock.undo_command(newest), effect=effect)
    if unclaimed:
        return "review", _step("owner", "unclaimed_snapshot", folder=unclaimed["folder"])
    if states:  # a normal exit removes its process from the lease
        return "review", _step("owner", "interrupted_command", check="sergulath steamvr status --no-devices")
    return "clear_in_scope", _step("none", check=None)


def _steamvr_running() -> bool | None:
    """From the list of processes alone. It is often what an interrupted command left undone."""
    try:
        running = steamvr.running_processes()
    except (OSError, subprocess.SubprocessError):
        return None
    return "vrserver.exe" in running if running else None  # an unreadable /proc gives an empty list


def diagnose() -> dict:
    record = {"status": "error", "exit": EXIT["error"], "reason": None, "cwd": str(Path.cwd().resolve()),
              "state_dir": str(lock.state_dir()), "lease_file": str(lock.lease_file()), "owner": None, "mine": None,
              "command": None, "since": None, "pids": None, "roots": None, "findings": None,
              "steamvr_running": _steamvr_running(), "next": _step("review", "unreadable"), "limits": list(LIMITS)}
    try:
        seen = _stable_scan()
    except (OSError, ValueError, RuntimeError) as e:
        return {**record, "reason": f"{type(e).__name__}: {e}"}
    status, step = _decide(seen)
    del seen["raw"]
    seen["findings"].sort(key=lambda f: (f["kind"] or "", f["snapshot"]))
    return {**record, **seen, "status": status, "exit": EXIT[status], "next": step,
            "mine": None if seen["owner"] is None else seen["owner"] == lock.owner()}
