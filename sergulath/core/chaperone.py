"""SteamVR's chaperone (play area and collision bounds): read it, change it, put it back.

Changes go through IVRChaperoneSetup's working copy and are committed with
EChaperoneConfigFile_Temp, which the API documents as session-only. On SteamVR 2.19.4 it is not:
SteamVR writes the committed universe to chaperone_info.vrchap at once (found 2026-11-23), so it
outlives the session. That is why a change starts with a snapshot of the whole file, and the
restore stops SteamVR, writes the file back as it was (or removes it if there was none) and
starts SteamVR again through Steam.
"""

from __future__ import annotations

import ctypes
import json
import math
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from . import driver, lock

SNAPSHOTS = Path("records") / "chaperone"
WALL_HEIGHT = 2.43  # SteamVR's room setup draws walls this high

CALIBRATION = {
    1: "ok", 100: "warning", 101: "warning_base_station_may_have_moved", 102: "warning_base_station_removed",
    103: "warning_seated_bounds_invalid", 200: "error", 201: "error_base_station_uninitialized",
    202: "error_base_station_conflict", 203: "error_play_area_invalid", 204: "error_collision_bounds_invalid",
}


@dataclass
class State:
    calibration: str
    play_area: tuple[float, float] | None  # width (x), depth (z) in metres
    corners: list[list[float]] = field(default_factory=list)  # play area corners, standing space
    bounds_quads: int = 0  # collision bound walls
    bounds_visible: bool = False

    def to_dict(self) -> dict:
        return {"calibration": self.calibration, "play_area": list(self.play_area) if self.play_area else None,
                "corners": self.corners, "bounds_quads": self.bounds_quads, "bounds_visible": self.bounds_visible}


def chaperone_file() -> Path:
    return driver.config_folder() / "chaperone_info.vrchap"


def _vec(v) -> list[float]:
    return [round(v.v[0], 3), round(v.v[1], 3), round(v.v[2], 3)]


def live_bounds(openvr) -> list:
    """The live collision bounds as HmdQuad_t objects (pyopenvr's wrapper reads one quad only)."""
    fn = openvr.VRChaperoneSetup().function_table.getLiveCollisionBoundsInfo
    count = ctypes.c_uint32(0)
    fn(None, ctypes.byref(count))
    if not count.value:
        return []
    quads = (openvr.HmdQuad_t * count.value)()
    fn(ctypes.byref(quads[0]), ctypes.byref(count))
    return list(quads[: count.value])


def export_live(openvr) -> str:
    """The live chaperone as SteamVR's JSON text (pyopenvr's wrapper passes the length by value)."""
    fn = openvr.VRChaperoneSetup().function_table.exportLiveToBuffer
    length = ctypes.c_uint32(0)
    fn(None, ctypes.byref(length))
    if not length.value:
        return ""
    buffer = ctypes.create_string_buffer(length.value)
    if not fn(buffer, ctypes.byref(length)):
        return ""
    return buffer.value.decode("utf-8")


def read(openvr) -> State:
    chaperone = openvr.VRChaperone()
    status = chaperone.getCalibrationState()
    ok, width, depth = chaperone.getPlayAreaSize()
    ok_rect, rect = chaperone.getPlayAreaRect()
    return State(calibration=CALIBRATION.get(status, str(status)),
                 play_area=(round(width, 3), round(depth, 3)) if ok else None,
                 corners=[_vec(c) for c in rect.vCorners] if ok_rect else [],
                 bounds_quads=len(live_bounds(openvr)),
                 bounds_visible=bool(chaperone.areBoundsVisible()))


def walls(openvr, width: float, depth: float, height: float = WALL_HEIGHT):
    """Four collision-bound walls around a width x depth rectangle centred on the origin."""
    x, z = width / 2, depth / 2
    floor = [(-x, -z), (x, -z), (x, z), (-x, z)]
    quads = (openvr.HmdQuad_t * 4)()
    for i in range(4):
        (ax, az), (bx, bz) = floor[i], floor[(i + 1) % 4]
        for j, (px, py, pz) in enumerate(((ax, 0, az), (bx, 0, bz), (bx, height, bz), (ax, height, az))):
            quads[i].vCorners[j].v[0], quads[i].vCorners[j].v[1], quads[i].vCorners[j].v[2] = px, py, pz
    return quads


def _snapshot_path(snapshot_dir: Path, label: str = "") -> Path:
    """Unique, chronologically sorted snapshot path matching `settings.apply`."""
    stamp = time.time_ns()
    prefix = time.strftime("%Y%m%dT%H%M%S", time.localtime(stamp // 10**9))
    tick = f"{prefix}_{stamp % 10**9:09d}_"
    prior = (p.name[len(tick):].partition("_")[0] for p in snapshot_dir.glob(f"{tick}*"))
    sequence = 1 + max((int(n) for n in prior if len(n) == 10 and n.isascii() and n.isdigit()), default=0)
    name = f"{tick}{sequence:010d}_{uuid.uuid4().hex}"
    return snapshot_dir / (name + (f"-{label}" if label else "") + ".json")


def snapshot(openvr, path: Path | None = None, snapshot_dir: Path | None = None) -> Path:
    """Keep the chaperone file as it is now (None when absent) and the live chaperone's export.
    The lease names it before it is there, like a settings snapshot, and until `chaperone restore`."""
    path = path or chaperone_file()
    snapshot_dir = snapshot_dir or SNAPSHOTS
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    out = _snapshot_path(snapshot_dir)
    record = {"taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "file": str(path),
              "content": path.read_text(encoding="utf-8") if path.is_file() else None,
              "state": read(openvr).to_dict(), "live": export_live(openvr)}
    temporary = out.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        with lock.reserving("chaperone", out):
            temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
    return out


def offset_height(openvr, metres: float) -> float:
    """Raise standing poses by lowering the standing origin along its own up axis."""
    setup = openvr.VRChaperoneSetup()
    setup.revertWorkingCopy()
    ok, origin = setup.getWorkingStandingZeroPoseToRawTrackingPose()
    if not ok:
        raise RuntimeError("no calibrated standing origin")
    before = [row[3] for row in origin.m]
    up = [row[1] for row in origin.m]
    for row in origin.m:
        row[3] -= metres * row[1]
    if not all(math.isfinite(row[3]) for row in origin.m):
        raise ValueError("height offset exceeds the OpenVR coordinate range")
    setup.setWorkingStandingZeroPoseToRawTrackingPose(origin)
    if not setup.commitWorkingCopy(openvr.EChaperoneConfigFile_Temp):
        raise RuntimeError("SteamVR refused the height offset")
    setup.revertWorkingCopy()
    ok, current = setup.getWorkingStandingZeroPoseToRawTrackingPose()
    if not ok:
        raise RuntimeError("could not read the standing origin after commit")
    return sum((before[i] - current.m[i][3]) * up[i] for i in range(3))


def apply(openvr, width: float, depth: float, with_walls: bool) -> None:
    """Set the play area (and walls) in the working copy and commit it."""
    setup = openvr.VRChaperoneSetup()
    setup.revertWorkingCopy()
    if not setup.getWorkingStandingZeroPoseToRawTrackingPose()[0]:
        # An uncalibrated universe (the virtual headset has none) has no standing origin, and
        # SteamVR refuses the commit without one: use the raw origin for standing and seated.
        identity = openvr.HmdMatrix34_t()
        for i in range(3):
            identity.m[i][i] = 1.0
        setup.setWorkingStandingZeroPoseToRawTrackingPose(identity)
        setup.setWorkingSeatedZeroPoseToRawTrackingPose(identity)
    setup.setWorkingPlayAreaSize(width, depth)
    if with_walls:
        quads = walls(openvr, width, depth)
        setup.function_table.setWorkingCollisionBoundsInfo(ctypes.byref(quads[0]), len(quads))
    if not setup.commitWorkingCopy(openvr.EChaperoneConfigFile_Temp):
        raise RuntimeError("SteamVR refused to commit the working chaperone")


def load_snapshot(path: Path) -> dict:
    """A snapshot `snapshot` wrote, with the content to put back and the universes `left_out` of it.
    Read it before SteamVR stops, so a damaged one leaves SteamVR running."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if not (isinstance(record, dict) and isinstance(record.get("file"), str) and "content" in record
                and isinstance(record["content"], str | None)):
            raise ValueError("it does not hold the file and its content")
    except ValueError as e:
        raise RuntimeError(f"not a play area snapshot: {path} ({e})") from e
    return {**record, **_without_virtual(path, record)}


def _without_virtual(path: Path, record: dict) -> dict:
    """Leaves out the virtual headset's universe when `hmd off` took it out of the file after this snapshot
    was taken (`restore_universe` notes that). Putting it back would leave it there for good: the next
    `hmd on` would take it for the user's own."""
    whole = {"content": record["content"], "left_out": []}
    if record["content"] is None:
        return whole
    folder = path.parent / UNIVERSE_SNAPSHOTS.name
    removed = []
    for file in folder.glob("*.restored.json"):
        with suppress(OSError, RuntimeError):  # old evidence that cannot be read changes nothing
            done = load_universe(file)
            if isinstance(done.get("also_in"), list) and path.name in done["also_in"] and done["file"] == record["file"]:
                removed.append(done)
    if not removed or universe_pending(folder):  # the virtual headset is on again: its `hmd off` takes it out
        return whole
    try:
        data = json.loads(record["content"])
        kept = [u for u in data["universes"] if str(u.get("universeID")) not in {done["universe"] for done in removed}]
    except (ValueError, TypeError, KeyError, AttributeError):  # the file was damaged already: put that back
        return whole
    if len(kept) == len(data["universes"]):
        return whole
    created = not kept and not all(done.get("file_existed") for done in removed)
    return {"content": None if created else json.dumps({**data, "universes": kept}, indent=3) + "\n",
            "left_out": sorted({done["universe"] for done in removed})}


def write_back(snapshot_path: Path) -> Path:
    """Put the chaperone file back as the snapshot kept it. SteamVR must be stopped."""
    record = load_snapshot(snapshot_path)
    path = Path(record["file"])
    if record["content"] is None:
        path.unlink(missing_ok=True)
    else:
        driver.replace_file(path, record["content"])
    return path


def universes(text: str | None) -> dict:
    """universeID -> the universe's play area and bounds, without SteamVR's time stamp."""
    if not text:
        return {}
    found = {}
    for universe in json.loads(text).get("universes", []):
        found[universe.get("universeID")] = {k: v for k, v in universe.items() if k not in ("time", "universeID")}
    return found


def same_areas(now: str | None, kept: str | None) -> bool:
    """Whether two chaperone files hold the same play areas. One that was damaged already can only match as it is."""
    try:
        return universes(now) == universes(kept)
    except (ValueError, TypeError, AttributeError):
        return now == kept


# ---- a calibrated universe for the virtual headset -------------------------------------------
#
# SteamVR keeps one play area per tracking universe (chaperone_info.vrchap, keyed by the headset's
# Prop_CurrentUniverseId). The null driver reports universe 2 and SteamVR has no play area for it,
# so every start with the virtual headset is uncalibrated (calibration state 201,
# error_base_station_uninitialized) and SteamVR opens Room Setup ("Welcome to Room Setup!").
# `hmd on` adds a standing play area for that universe while SteamVR is stopped, and `hmd off`
# takes it out again, so the file ends as it began. A Steam Frame brings its own universe
# (424242, from the headset over Steam Link), which this never touches.

NULL_UNIVERSE = "2"  # the null driver's Prop_CurrentUniverseId_Uint64 (SteamVR 2.19.5, 2026-11-26)
UNIVERSE_SNAPSHOTS = SNAPSHOTS / "universe"  # apart from `chaperone apply`'s whole-file snapshots
PLAY_AREA = (2.0, 2.0)  # metres; standing at the raw origin, where the null headset sits


def standing_universe(universe_id: str, width: float = PLAY_AREA[0], depth: float = PLAY_AREA[1],
                      height: float = WALL_HEIGHT) -> dict:
    """A universe as Room Setup writes it: standing and seated at the raw origin, a width x depth
    play area centred there, and four walls around it."""
    x, z = width / 2, depth / 2
    floor = [(-x, -z), (x, -z), (x, z), (-x, z)]
    bounds = []
    for i in range(4):
        (ax, az), (bx, bz) = floor[i], floor[(i + 1) % 4]
        bounds.append([[ax, 0, az], [bx, 0, bz], [bx, height, bz], [ax, height, az]])
    return {"collision_bounds": bounds, "play_area": [width, depth],
            "seated": {"translation": [0, 0, 0], "yaw": 0}, "standing": {"translation": [0, 0, 0], "yaw": 0},
            "time": time.strftime("%a %b %d %H:%M:%S %Y"), "universeID": universe_id}


def read_file(path: Path | None = None) -> dict:
    """SteamVR's play areas. `hmd on` and `hmd off` read them once before they stop SteamVR."""
    path = path or chaperone_file()
    if not path.is_file():
        return {"jsonid": "chaperone_info", "universes": [], "version": 5}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        areas = data.get("universes", []) if isinstance(data, dict) else None
        if not isinstance(areas, list) or not all(isinstance(u, dict) for u in areas):
            raise ValueError("it holds no list of play areas")
    except ValueError as e:
        raise RuntimeError(f"cannot read SteamVR's play areas {path} ({e}). Try again. If it stays, quit SteamVR, "
                           "move that file away and set up the play area again") from e
    return data


def _write_file(path: Path, data: dict) -> None:
    driver.replace_file(path, json.dumps(data, indent=3) + "\n")


def ensure_universe(universe_id: str = NULL_UNIVERSE, path: Path | None = None, snapshot_dir: Path | None = None,
                    label: str = "hmd") -> Path:
    """Give `universe_id` a standing play area unless the file has one. SteamVR must be stopped.

    Writes a snapshot first (whether the file existed, and the universe's entry before) and
    returns it; `restore_universe` puts back exactly that."""
    path = path or chaperone_file()
    snapshot_dir = snapshot_dir or UNIVERSE_SNAPSHOTS
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    existed = path.is_file()
    data = read_file(path)
    before = next((u for u in data.get("universes", []) if str(u.get("universeID")) == universe_id), None)
    out = _snapshot_path(snapshot_dir, label)
    _write_file(out, {"taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "file": str(path), "file_existed": existed,
                      "universe": universe_id, "before": before, "added": before is None})
    if before is None:
        data.setdefault("universes", []).append(standing_universe(universe_id))
        _write_file(path, data)
    return out


def load_universe(snapshot: Path) -> dict:
    try:
        record = json.loads(snapshot.read_text(encoding="utf-8"))
        if not (isinstance(record, dict) and all(isinstance(record.get(k), str) for k in ("file", "universe"))):
            raise ValueError("it does not name the file and the play area")
    except ValueError as e:
        raise RuntimeError(f"cannot read {snapshot} ({e}), so the virtual headset's play area cannot be taken out. "
                           "To go on without that, move the snapshot away and try again") from e
    return record


def check_universes(label: str) -> None:
    """Raise when `restore_universe` would fail for a pending snapshot. Call it before SteamVR stops."""
    for snapshot in universe_pending(label=label):
        record = load_universe(snapshot)
        if record.get("added"):
            read_file(Path(record["file"]))


def restore_universe(snapshot: Path) -> dict:
    """Undo `ensure_universe`: take out the universe it added (or the file it created).
    SteamVR must be stopped. Returns what was done and marks the snapshot restored."""
    record = load_universe(snapshot)
    applied = [p.name for p in pending(snapshot.parent.parent)]
    if record.get("added") and applied:  # the file kept by a pending `chaperone apply` has this universe in it
        _write_file(snapshot, {**record, "also_in": applied})
    path, universe_id = Path(record["file"]), record["universe"]
    done = {"universe": universe_id, "removed": False, "file_removed": False}
    if record.get("added") and path.is_file():
        data = read_file(path)
        kept = [u for u in data.get("universes", []) if str(u.get("universeID")) != universe_id]
        done["removed"] = len(kept) != len(data.get("universes", []))
        if not kept and not record.get("file_existed"):
            path.unlink()
            done["file_removed"] = True
        else:
            data["universes"] = kept
            _write_file(path, data)
    mark_restored(snapshot)
    return done


def universe_pending(snapshot_dir: Path | None = None, label: str = "") -> list[Path]:
    found = pending(snapshot_dir or UNIVERSE_SNAPSHOTS)
    return [p for p in found if not label or p.stem.endswith(f"-{label}")]


def pending(snapshot_dir: Path | None = None) -> list[Path]:
    snapshot_dir = snapshot_dir or SNAPSHOTS
    return sorted(p for p in snapshot_dir.glob("*.json") if not p.name.endswith(".restored.json"))


def mark_restored(path: Path) -> Path:
    done = path.with_name(path.stem + ".restored.json")
    path.replace(done)
    return done
