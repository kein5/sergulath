"""sergulath chaperone: the play area and its walls, read, changed with a snapshot, put back.

  chaperone show                          Calibration state, play area size and corners, number of
                                          wall quads, whether the bounds are showing. Read-only.
  chaperone apply --size W D [--walls]    Snapshot chaperone_info.vrchap, then set a W x D metre
                                          play area (and four walls around it with --walls) through
                                          the chaperone setup API. It takes effect at once.
  chaperone apply --height-offset M       Shift standing poses by M metres for capture (positive raises).
  chaperone restore                       Stop SteamVR, write the file back as the snapshot kept it,
                                          start SteamVR through Steam, and compare. If `hmd off` ran
                                          first, the virtual headset's play area is left out.

The API's "temporary" commit is meant to last for the session only, but SteamVR 2.19.4 writes it
to chaperone_info.vrchap at once, so a change lasts until `chaperone restore`; a snapshot left
pending is reported by `chaperone show`.

A real headset's play area is refused unless --real-headset says so: a standalone headset that
streams from the PC (a Steam Frame) keeps its own boundary, and what this does to it has not been
checked. On the virtual headset (`sergulath hmd on`) only the virtual headset's universe changes.
"""

from __future__ import annotations

import math
import os
import re

from .. import output
from ..core import chaperone, driver, lock, settings, steamvr

NAME = "chaperone"
HELP = "show the play area, change it with a snapshot, and restore it"


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    show = sub.add_parser("show", help="print the play area and bounds (read-only)")
    output.add_format(show)
    change = sub.add_parser("apply", help="snapshot, then set a play area")
    mode = change.add_mutually_exclusive_group(required=True)
    mode.add_argument("--height-offset", type=float, metavar="M", help="raise standing poses by M metres for capture")
    mode.add_argument("--size", nargs=2, type=float, metavar=("WIDTH", "DEPTH"),
                      help="play area in metres (x, z), each finite and greater than 0")
    change.add_argument("--walls", action="store_true", help="also set four walls around it")
    change.add_argument("--real-headset", action="store_true",
                        help="allow it while a real headset is SteamVR's headset (unchecked on a Steam Frame)")
    output.add_format(change)
    restore = sub.add_parser("restore", help="put the chaperone file back (restarts SteamVR)")
    output.add_format(restore)


def _headset(openvr) -> str | None:
    system = openvr.VRSystem()
    if not system.isTrackedDeviceConnected(openvr.k_unTrackedDeviceIndex_Hmd):
        return None
    return system.getStringTrackedDeviceProperty(openvr.k_unTrackedDeviceIndex_Hmd,
                                                 openvr.Prop_TrackingSystemName_String)


def _text(state: chaperone.State) -> str:
    area = f"{state.play_area[0]} x {state.play_area[1]} m" if state.play_area else "none"
    return (f"play area {area}; {state.bounds_quads} wall quad(s); calibration {state.calibration}; "
            f"bounds {'showing' if state.bounds_visible else 'hidden'}")


def _show(args) -> int:
    with steamvr.background_client() as openvr:
        state = chaperone.read(openvr)
        headset = _headset(openvr)
    pending = chaperone.pending()
    record = {**state.to_dict(), "headset": headset, "pending_snapshot": str(pending[-1]) if pending else None}
    output.emit(record, _text(state) + (f"; snapshot pending: {pending[-1].name}" if pending else ""), args.format)
    return output.OK if state.play_area else output.NOT_MET


def _apply(args) -> int:
    offset = args.height_offset
    if offset is not None and (not math.isfinite(offset) or offset == 0 or args.walls):
        output.note("--height-offset needs a finite nonzero distance and cannot be used with --walls")
        return output.USAGE
    if args.size and not all(math.isfinite(metres) and metres > 0 for metres in args.size):
        output.note("--size WIDTH and DEPTH must be finite and greater than 0")
        return output.USAGE
    if chaperone.pending():
        output.note("a chaperone snapshot is still pending; run `sergulath chaperone restore` first")
        return output.FAILED
    with steamvr.background_client() as openvr:
        headset = _headset(openvr)
        virtual = headset == "null" or (offset is not None and headset == "asvr")
        if not virtual and not args.real_headset:
            output.note(f"SteamVR's headset is {headset or 'none'}, not the virtual one; "
                        "use `sergulath hmd on` or pass --real-headset")
            return output.FAILED
        snapshot = chaperone.snapshot(openvr)
        try:
            if offset is not None:
                measured = chaperone.offset_height(openvr, offset)
            else:
                width, depth = args.size
                chaperone.apply(openvr, width, depth, args.walls)
        except Exception as e:  # noqa: BLE001 - the snapshot stays pending; say how to undo
            output.note(f"{e}; the file may have changed: run `sergulath chaperone restore`")
            return output.FAILED
        state = chaperone.read(openvr)
    if offset is not None:
        applied = math.isclose(measured, offset, abs_tol=1e-5)
        output.emit({**state.to_dict(), "applied": applied, "snapshot": str(snapshot),
                     "requested_m": offset, "height_offset_m": measured},
                    f"standing height change {measured:+.4f} m; snapshot {snapshot.name}; "
                    "undo with `sergulath chaperone restore`", args.format)
        return output.OK if applied else output.NOT_MET
    applied = state.play_area == (round(width, 3), round(depth, 3))
    output.emit({**state.to_dict(), "applied": applied, "snapshot": str(snapshot)},
                _text(state) + f"; snapshot {snapshot.name}; undo with `sergulath chaperone restore`", args.format)
    return output.OK if applied else output.NOT_MET


def _restore(args) -> int:
    pending = chaperone.pending()
    if not pending:
        output.note("no chaperone snapshot is pending: nothing to restore")
        return output.NOT_MET
    snapshot = pending[-1]
    kept = chaperone.load_snapshot(snapshot)
    token = os.environ.pop("SERGULATH_BOUNDARY_TOKEN", "")
    if re.fullmatch(r"[0-9a-f]{32}", token):
        (snapshot.parent / f"{token}.restoring").write_bytes(bytes(snapshot.resolve()))
    with settings.steamvr_stopped("vrserver.exe" in steamvr.running_processes()):
        path = chaperone.write_back(snapshot)
    driver.start_steamvr()
    now = path.read_text(encoding="utf-8") if path.is_file() else None
    same = chaperone.same_areas(now, kept["content"])
    done = chaperone.mark_restored(snapshot)
    lock.unhold("chaperone")
    output.emit({"file": str(path), "snapshot": str(done), "matches_snapshot": same, "left_out": kept["left_out"]},
                f"{path} written back from {snapshot.name}; SteamVR restarted; "
                + ("same as the snapshot" if same else "DIFFERS from the snapshot")
                + (", without the virtual headset's play area that `hmd off` took out" if kept["left_out"] else ""),
                args.format)
    return output.OK if same else output.NOT_MET


def run(args) -> int:
    return {"show": _show, "apply": _apply, "restore": _restore}[args.action](args)
