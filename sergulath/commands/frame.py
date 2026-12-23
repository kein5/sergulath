"""sergulath frame: read the headset's own SteamVR over SSH (a Steam Frame runs SteamVR on board).

  frame overlays [--key KEY ...] [--save DIR]
      Lists the headset's own system overlays: found, shown, alpha, and the image size where
      the overlay holds raw pixels. The "outside the play space" screen is drawn on the headset
      from `system.systemui` (its button) and `XRService-CameraOverlay` (the camera view), so
      `visible` on those tells whether that screen is up. Only raw-pixel overlays can be read
      as images (`system.systemui` is one); GPU-texture overlays answer image_error 24.
      With --save, exits 1 when there was no image to save. Exits 4 when an image could not be
      copied back (`copy_error`) or the probe stopped before it read every overlay (`unread`).

Needs SSH on the headset and a registered key (default ~/.ssh/id_ed25519_steamframe for
steamos@10.35.78.1; the address is the original author's Frame, pass --host for yours).
One-time setup: docs/frame-setup.md. Read-only: nothing is installed or changed on the
headset; temporary images are removed after they are copied back. If they could not be removed,
stderr names their folder on the headset and the exit code stays the same.
"""

from __future__ import annotations

import os
from pathlib import Path

from .. import output
from ..core import frame

NAME = "frame"
HELP = "read a standalone headset's own SteamVR over SSH (system overlays, which the PC cannot see)"

SYSTEM_OVERLAYS = [
    "system.systemui", "XRService-CameraOverlay", "system.HeadsetView", "system.standalone",
    "system.toast", "valve.steam.gamepadui.main", "valve.steam.desktopgame.0",
]


def add_arguments(parser) -> None:
    parser.add_argument("--host", default=frame.Target.host, help=f"headset address (default {frame.Target.host})")
    parser.add_argument("--user", default=frame.Target.user, help=f"user (default {frame.Target.user})")
    parser.add_argument("--identity", default=str(frame.Target.key), help="private key file")
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    o = sub.add_parser("overlays", help="list the headset's own system overlays, optionally saving readable images")
    o.add_argument("--key", action="append", help="overlay key to read instead of the default system set (repeatable)")
    o.add_argument("--save", metavar="DIR", help="copy readable overlay images to DIR/<key>.png")
    output.add_format(o)


def _note_left(folder: str, reason: str) -> None:
    output.note(f"could not remove the temporary folder {folder} from the headset ({reason}). It may still hold images")


def run(args) -> int:
    if not args.host.strip():
        output.note("--host requires a non-empty address")
        return output.USAGE
    if args.save == "" or (os.name == "nt" and args.save is not None and not args.save.strip(" ")):
        output.note("--save requires a non-empty folder")
        return output.USAGE
    target = frame.Target(args.host, args.user, Path(args.identity))
    records = frame.overlay_states(target, args.key or SYSTEM_OVERLAYS, Path(args.save) if args.save else None,
                                   _note_left)
    for rec in records:
        if not rec.get("found", True) or "key" not in rec:
            text = f"{rec.get('key', '?')}: not found" if "key" in rec else str(rec)
        else:
            text = f"{rec['key']}: visible={rec['visible']} alpha={rec['alpha']:.2f}"
            text += f" image={rec['width']}x{rec['height']} drawn_px={rec['drawn_px']}" if not rec["image_error"] \
                else f" image_error={rec['image_error']}"
            if rec.get("file"):
                text += f" -> {rec['file']}"
        output.emit(rec, text, args.format)
    # The probe emits a single error record before it can query any overlays.
    if any("init_error" in r for r in records):
        return output.STEAMVR_NOT_RUNNING
    if any("interface_error" in r for r in records):
        return output.FAILED
    stopped = [f"{', '.join(r['unread'])} ({r['error']})" for r in records if "unread" in r]
    lost = [f"{r['key']} ({r['copy_error']})" for r in records if "copy_error" in r]
    if stopped:
        output.note(f"the probe stopped on the headset before it read {stopped[0]}")
    if lost:
        output.note(f"could not copy these images from the headset: {', '.join(lost)}")
    if stopped or lost:
        return output.FAILED
    found = any(r.get("found") for r in records)
    if args.save and found and not any(r.get("file") for r in records):
        output.note("no image was saved: none of these overlays holds readable, drawn pixels")
        return output.NOT_MET
    return output.OK if found else output.NOT_MET
