"""sergulath view: what the headset shows, as far as the PC can see it.

  view open        open the VR View window (the compositor's mirror) unattended: snapshot, set
                   steamvr.showMirrorView=true and restart SteamVR through Steam. Nothing changes
                   when the window is already open.
  view close       restore that snapshot and restart SteamVR (only what `view open` changed)
  view save --out FILE
                   the VR View window: scene and overlays; with --headset, the virtual headset's
                   window (`sergulath hmd on`), which needs no window opened by hand; with
                   --headset --overlay KEY, only where that overlay is in one eye
                   (docs/checks/headset-view.md). Invalid dimensions or a nonfinite overlay transform
                   give exit 1 before calibration, without saving an image.
  view screenshot --dir DIR
                   SteamVR's screenshot API: the scene app's frame only, without overlays

SteamVR reads showMirrorView only when it starts: changing it while SteamVR runs does not open the
window, so `view open` restarts SteamVR. While the headset is not tracking (a Steam Frame lying in
standby), the VR View is one flat colour (black or grey) below its toolbar; `view save` reports that
as blank.

Neither includes screens a standalone headset draws itself, such as a Steam Frame's
"outside the play area" camera screen: those never pass through the PC's compositor.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path

from .. import output
from ..core import driver, headset_view, host, lock, placement, png, screenshots, settings, steamvr, window_capture

NAME = "view"
HELP = "open the VR View, and save what the headset shows: the VR View (scene and overlays) or a screenshot"

_BAD_SCREENSHOT_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def _valid_screenshot_name(name: str) -> bool:
    return (bool(name.strip()) and name not in (".", "..")
            and _BAD_SCREENSHOT_NAME.search(name) is None
            and png._WINDOWS_RESERVED.match(name) is None)

VR_VIEW_TITLES = ("VR View", "VRビュー")
LABEL = "view"
KEY = "steamvr.showMirrorView"

# Why a saved window can be blank. Under the virtual headset, SteamVR 2.19.4's null driver gave the
# VR View no mirror (2026-11-23); on 2.19.6 the VR View showed the scene (2026-12-01).
BLANK_TRACKING = "the headset may have lost tracking or be in standby"
BLANK_VR_VIEW = (BLANK_TRACKING + ", or, under the virtual headset on SteamVR 2.19.4, the null driver may give the "
                 "VR View no mirror (`view save --headset` saves that headset's own window)")


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    opener = sub.add_parser("open", help="open the VR View (snapshot, showMirrorView=true, restart SteamVR)")
    opener.add_argument("--timeout", type=float, default=60.0,
                        help="seconds to wait for the window (finite, non-negative, default 60)")
    output.add_format(opener)
    closer = sub.add_parser("close", help="undo `view open` (restore its snapshot, restart SteamVR)")
    output.add_format(closer)
    save = sub.add_parser("save", help="save the VR View window as PNG (needs the window open, not minimized)")
    save.add_argument("--out", required=True, help="PNG file to write")
    titles = output.help_text("VR View, VRビュー", "VR View and its Japanese title")
    save.add_argument("--title", action="append", help=f"VR View window title to look for (default: {titles})")
    save.add_argument("--headset", action="store_true",
                      help="save the virtual headset's own window instead (`sergulath hmd on`): what the compositor sends "
                           "to the null headset, both eyes, at the window size `hmd on --window` set; opens by itself")
    save.add_argument("--overlay", metavar="KEY",
                      help="with --headset: save only the part of one eye where this overlay is (from its pose and "
                           "size, after a calibration with a probe overlay); the whole window is saved next to it")
    save.add_argument("--eye", choices=("left", "right"), default="left", help="with --overlay: which eye (default left)")
    output.add_format(save)
    shot = sub.add_parser("screenshot", help="take a SteamVR stereo screenshot (scene only) into a folder")
    shot.add_argument("--dir", required=True, help="folder for the screenshot files")
    shot.add_argument("--name", default="sergulath", help="file name prefix (default sergulath)")
    output.add_format(shot)


def _find_vr_view(titles=VR_VIEW_TITLES) -> window_capture.Window | None:
    for w in window_capture.windows("vrmonitor.exe"):
        if w.visible and w.title in titles:
            return w
    return None


def _find_headset_window() -> window_capture.Window | None:
    for w in window_capture.windows("vrcompositor.exe"):
        if w.visible and w.title == "Headset Window":
            return w
    return None


def _wait_window(timeout: float) -> window_capture.Window | None:
    deadline = time.monotonic() + timeout
    while True:
        window = _find_vr_view()
        if window or time.monotonic() >= deadline:
            return window
        time.sleep(1.0)


def _open(args) -> int:
    window = _find_vr_view()
    if window:
        output.emit({"open": True, "changed": False, "window": window.title},
                    f"the VR View is already open ({window.title}); nothing changed", args.format)
        return output.OK
    if settings.latest_snapshot(label=LABEL):
        output.note("a `view open` snapshot is still pending but the window is not open; run `sergulath view close` first")
        return output.FAILED
    settings.read()  # before SteamVR stops
    with settings.steamvr_stopped("vrserver.exe" in steamvr.running_processes()):
        done, snapshot = settings.apply({KEY: True}, settings.settings_file(), label=LABEL, reserve=True)
    driver.start_steamvr()
    window = _wait_window(args.timeout)
    record = {"open": window is not None, "changed": True, "snapshot": str(snapshot),
              "window": window.title if window else None}
    text = f"the VR View is open ({window.title})" if window else \
        f"SteamVR restarted with {KEY}=true but no VR View window appeared within {args.timeout:.0f} s"
    output.emit(record, text + f"; undo with `sergulath view close` (snapshot {snapshot.name})", args.format)
    return output.OK if window else output.NOT_MET


def _close(args) -> int:
    snapshot = settings.latest_snapshot(label=LABEL)
    if not snapshot:
        output.note("no `view open` snapshot is pending: nothing to undo (a VR View opened by hand stays open)")
        return output.NOT_MET
    settings.check_restorable(snapshot)  # before SteamVR stops
    with settings.steamvr_stopped("vrserver.exe" in steamvr.running_processes()):
        undone = settings.restore(snapshot)
    lock.unhold(LABEL)
    driver.start_steamvr()
    output.emit({"restored": [c.to_dict() for c in undone], "snapshot": str(snapshot)},
                f"restored {len(undone)} setting(s) from {snapshot.name}; SteamVR restarted", args.format)
    return output.OK


def _overlay_geometry(openvr, overlay, handle, key):
    world = placement.world_matrix(openvr, overlay, handle)
    if world is None:
        output.note(f"{key}: its position is not known now (it follows a device without a pose, "
                    "or is not placed in the room)")
        return None
    if not all(math.isfinite(v) for row in world for v in row):
        output.note(f"{key!r}: invalid overlay transform")
        return None
    width_m, height_m = headset_view.overlay_size(openvr, overlay, handle)
    if not all(math.isfinite(size) and size > 0 for size in (width_m, height_m)):
        output.note(f"{key!r}: invalid overlay dimensions")
        return None
    return world, width_m, height_m


def _save_overlay(args, window) -> int:
    """The part of the virtual headset's window where one overlay is."""
    capture = lambda: window_capture.capture_client(window.hwnd)  # noqa: E731
    with steamvr.background_client() as openvr:
        overlay = openvr.VROverlay()
        try:
            handle = overlay.findOverlay(args.overlay)
        except Exception:  # noqa: BLE001 - pyopenvr raises on an unknown key
            output.note(f"no overlay {args.overlay!r}")
            return output.NOT_MET
        geometry = _overlay_geometry(openvr, overlay, handle, args.overlay)
        if geometry is None:
            return output.NOT_MET
        world = geometry[0]
        head = openvr.VRSystem().getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, 1)[0]
        head_distance = placement.distance(placement.translation(world),
                                           placement.translation(placement.to_rows(head.mDeviceToAbsoluteTracking))) \
            if head.bPoseIsValid else None
        # The probe goes in front of the overlay: a nearer overlay hides a farther one.
        maps = headset_view.calibrate(openvr, capture, depth=headset_view.probe_depth(head_distance))
        time.sleep(1.0)  # the window shows the probe for a few frames after it is destroyed
        # A hand-held panel can move while the calibration probe is on screen.
        try:
            current = overlay.findOverlay(args.overlay)
        except openvr.error_code.OverlayError:
            current = None
        if current != handle:
            output.note(f"{args.overlay!r}: overlay disappeared or was replaced during calibration")
            return output.NOT_MET
        geometry = _overlay_geometry(openvr, overlay, handle, args.overlay)
        if geometry is None:
            return output.NOT_MET
        world, width_m, height_m = geometry
        visible = bool(overlay.isOverlayVisible(handle))
        eye_from_world, raw = headset_view.eye_views(openvr)[args.eye]
        width, height, rgba = capture()
    eye_map = maps[args.eye]
    area = headset_view.eye_area(eye_map)
    area = [max(0.0, area[0]), max(0.0, area[1]), min(float(width), area[2]), min(float(height), area[3])]
    crop = headset_view.crop_box(headset_view.corners(world, width_m, height_m), eye_from_world, raw, eye_map, area)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    whole = out.with_name(out.stem + "-window" + out.suffix)
    png.write_rgba(whole, width, height, rgba)
    record = {"file": None, "window_file": str(whole), "overlay": args.overlay, "visible": visible, "eye": args.eye,
              "size_m": [round(width_m, 4), round(height_m, 4)], "eye_area": [round(v, 1) for v in area],
              "box": None, "inside": 0.0, "blank": None}
    if crop is None or crop.inside == 0.0:
        text = f"{args.overlay}: not in the {args.eye} eye's view" + (" (behind the head)" if crop is None else "")
        output.emit(record, text + f"; whole window -> {whole}", args.format)
        return output.NOT_MET
    cw, ch, part = headset_view.cut(width, rgba, crop.box)
    png.write_rgba(out, cw, ch, part)
    blank = window_capture.is_blank(part, every_pixel=True)
    record.update({"file": str(out), "box": crop.box, "inside": crop.inside, "blank": blank,
                   "width": cw, "height": ch})
    text = (f"{out}: {args.overlay} in the {args.eye} eye, {cw}x{ch} px at {crop.box[:2]}"
            + (f", {crop.inside:.0%} of it in view" if crop.inside < 1 else "")
            + (" (blank)" if blank else "") + ("" if visible else " (the overlay is hidden)"))
    output.emit(record, text, args.format)
    return output.NOT_MET if blank or not visible else output.OK


def _save(args) -> int:
    titles = tuple(args.title or VR_VIEW_TITLES)
    window = _find_headset_window() if args.headset else _find_vr_view(titles)
    if window is None and args.headset:
        output.note("no virtual headset window: run `sergulath hmd on` first")
        return output.NOT_MET
    if window is None:
        output.note("the VR View window is not open; run `sergulath view open`")
        return output.NOT_MET
    if window.minimized:
        name = "the virtual headset's window" if args.headset else "the VR View window"
        output.note(f"{name} is minimized; restore it first")
        return output.NOT_MET
    if args.overlay:
        return _save_overlay(args, window)
    width, height, rgba = window_capture.capture_client(window.hwnd)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    png.write_rgba(out, width, height, rgba)
    blank = window_capture.is_blank(rgba) if args.headset else window_capture.vr_view_is_blank(rgba, width, height)
    record = {"file": str(out), "width": width, "height": height, "blank": blank, "window": window.title}
    text = f"{out}: {width}x{height}" + (f" (blank: {BLANK_TRACKING if args.headset else BLANK_VR_VIEW})" if blank else "")
    output.emit(record, text, args.format)
    return output.NOT_MET if blank else output.OK


def _screenshot(args) -> int:
    folder = Path(args.dir).resolve()  # the compositor writes from its own process: an absolute path
    with steamvr.background_client() as openvr:
        files, missing = screenshots.take_stereo(openvr, folder, args.name)
    for f in files:
        output.emit({"file": str(f)}, str(f), args.format)
    if missing:
        output.note(screenshots.not_written(folder, missing))
    return output.NOT_MET if missing else output.OK


def input_refusal(args) -> str:
    """Validate capture options before opening a window or restarting SteamVR."""
    if args.action == "open" and (not math.isfinite(args.timeout) or args.timeout < 0):
        return "--timeout must be finite and non-negative"
    if args.action == "save" and args.overlay is not None and not args.overlay.strip():
        return "--overlay requires a non-empty key"
    if args.action == "save" and any(not title.strip() for title in args.title or ()):
        return "--title requires a non-empty title"
    if args.action == "screenshot" and (args.dir == "" or (host.WINDOWS and not args.dir.strip(" "))):
        return "--dir requires a non-empty folder"
    if args.action == "screenshot" and not _valid_screenshot_name(args.name):
        return "--name must be a single file name prefix without path separators or invalid characters"
    if args.action == "save" and (args.out == "" or (host.WINDOWS and not args.out.strip(" "))):
        return "--out requires a non-empty path"
    if args.action == "save" and args.overlay and not args.headset:
        return "--overlay works with --headset (the virtual headset's window) only"
    return ""


def run(args) -> int:
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if args.action != "screenshot":  # before anything changes: open restarts SteamVR, then looks for the window
        window_capture.require_supported(f"view {args.action}")
    return {"open": _open, "close": _close, "save": _save, "screenshot": _screenshot}[args.action](args)
