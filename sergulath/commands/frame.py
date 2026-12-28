"""sergulath frame: read the headset's own SteamVR over SSH (a Steam Frame runs SteamVR on board).

  frame overlays [--key KEY ...] [--save DIR]
      Lists the headset's own system overlays: found, shown, alpha, and the image size where
      the overlay holds raw pixels. The "outside the play space" screen is drawn on the headset
      from `system.systemui` (its button) and `XRService-CameraOverlay` (the camera view), so
      `visible` on those tells whether that screen is up. Only raw-pixel overlays can be read
      as images (`system.systemui` is one); GPU-texture overlays answer image_error 24.
      With --save, exits 1 when there was no image to save. Exits 4 when an image could not be
      copied back (`copy_error`) or the probe stopped before it read every overlay (`unread`).

  frame worn status | on | off | run -- CMD ...
      Keep a headset that lies on a desk awake, as if someone wore it. This CHANGES a setting of the
      headset's own SteamVR (a long standby timeout); `off` puts back the value from before, saved
      on the PC in records/frame/. `run` does on, CMD, off, also when CMD
      fails. It changes nothing (exit 2) when CMD cannot start: no such program, or a `sergulath`
      command with a mistake in it. The displays stay lit meanwhile, so do not leave it on.

Needs SSH on the headset and a registered key (default ~/.ssh/id_ed25519_steamframe for
steamos@10.35.78.1; the address is the original author's Frame, pass --host for yours).
One-time setup: docs/frame-setup.md. `frame overlays` is read-only: nothing is installed or changed on the
headset; temporary images are removed after they are copied back. If they could not be removed,
stderr names their folder on the headset and the exit code stays the same.
"""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path

from .. import output
from ..core import frame, frame_worn
from ._run import check_command, with_recovery

NAME = "frame"
HELP = ("read a standalone headset's own SteamVR over SSH (system overlays, which the PC cannot see), or keep it "
        "awake as if worn")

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
    o.add_argument("--save", metavar="DIR", help="copy readable overlay images to DIR/<key>.png (characters a file name cannot hold as %%XX)")
    output.add_format(o)
    worn = sub.add_parser("worn", help="keep the headset awake as if worn (changes a setting on it), and undo that")
    worn_sub = worn.add_subparsers(dest="worn", required=True, metavar="ACTION")
    output.add_format(worn_sub.add_parser("status", help="whether it is kept awake, and its state (read-only)"))
    on = worn_sub.add_parser("on", help="save its settings, change them and wait until it stays awake")
    output.add_format(on)
    output.add_format(worn_sub.add_parser("off", help="put its settings back"))
    run_ = worn_sub.add_parser("run", help="on, run a command, off")
    run_.add_argument("--strict-restore", action="store_true", help="return 4 if recovery fails")
    for p in (on, run_):
        p.add_argument("--timeout", type=_timeout, default=30.0,
                       help=f"seconds to wait until it has stayed awake for {frame_worn.HOLD_S:g} s "
                            f"({frame_worn.HOLD_S:g} to 600, default 30)")
    run_.add_argument("command", nargs="+", help="the command to run, after --")


def _timeout(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or not frame_worn.HOLD_S <= value <= 600:
        raise argparse.ArgumentTypeError(f"expected {frame_worn.HOLD_S:g} to 600 seconds: the headset has to stay "
                                         f"awake for {frame_worn.HOLD_S:g} s")
    return value


def _emit_worn(args, result, snapshot=None, **fields) -> None:
    values = result.after or result.before
    record = {"source": "frame", "action": f"worn {args.worn}", "forced": frame_worn.forced(values), "awake": result.awake,
              "activity": result.activity, "pose_valid": result.pose_valid, "settings": values,
              "snapshot": str(snapshot) if snapshot else None, **fields}
    text = (f"kept awake: {'yes' if record['forced'] else 'no'}; headset {result.activity}, "
            f"pose {'valid' if result.pose_valid else 'not valid'}; "
            + ", ".join(f"{v['section']}.{v['key']}={v['value']}" for v in values))
    output.emit(record, text, args.format)


WORN_UNDO = "To put the headset's settings back, run `sergulath frame worn off` in this folder"


def _worn(args, target) -> int:
    snapshot = frame_worn.pending()
    if args.worn == "status":
        result = frame_worn.status(target)
        _emit_worn(args, result, snapshot)
        return output.OK if frame_worn.forced(result.before) else output.NOT_MET
    if args.worn == "off":
        if not snapshot:
            output.note("no `frame worn on` is pending in this folder: nothing to undo")
            return output.NOT_MET
        _emit_worn(args, frame_worn.restore(target, snapshot), snapshot)
        return output.OK

    def switch_on():
        try:
            return frame_worn.apply(target, args.timeout)
        except (Exception, KeyboardInterrupt):
            if args.worn == "on" and not snapshot and frame_worn.pending():
                output.note(WORN_UNDO)
            raise

    if args.worn == "on":
        path, result = switch_on()
        _emit_worn(args, result, path)
        if not result.awake:
            output.note(f"the headset did not stay awake within {args.timeout:g} s. {WORN_UNDO}")
            return output.NOT_MET
        return output.OK
    refused = check_command(args.command)
    if refused is not None:
        return refused
    if snapshot:
        output.note("an earlier `frame worn on` is not undone; run `sergulath frame worn off` first")
        return output.FAILED

    def setup():
        if not switch_on()[1].awake:
            raise RuntimeError(f"the headset did not stay awake within {args.timeout:g} s; the command was not run")

    def recover(_interrupted):
        path = frame_worn.pending()
        if path:
            frame_worn.restore(target, path)

    return with_recovery(args, setup, recover, WORN_UNDO + ".")


def _note_left(folder: str, reason: str) -> None:
    output.note(f"could not remove the temporary folder {folder} from the headset ({reason}). It may still hold images")


def input_refusal(args) -> str:
    """Validate local arguments without contacting the headset or opening the key file."""
    for option, value in (("--host", args.host), ("--user", args.user)):
        if error := frame.validate_ssh_name(option, value):
            return error
    if args.identity == "" or (os.name == "nt" and not args.identity.strip(" ")):
        return "--identity requires a non-empty key file path"
    if args.action == "overlays":
        if args.save == "" or (os.name == "nt" and args.save is not None and not args.save.strip(" ")):
            return "--save requires a non-empty folder"
        if args.key and any(not key.strip() for key in args.key):
            return "--key requires a non-empty key"
    return ""


def run(args) -> int:
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if args.action == "worn":
        try:
            return _worn(args, frame.Target(args.host, args.user, Path(args.identity)))
        except frame_worn.HeadsetSteamVRError as e:
            output.note(str(e))
            return output.STEAMVR_NOT_RUNNING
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
