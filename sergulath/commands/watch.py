"""sergulath watch: sample the headset and controllers at a fixed interval (read-only).

A round in which SteamVR lists no headset and no controller is recorded as well, with its number
and time ("source": "no_devices" with --format json).

With --frame, each sample also reads a standalone headset's own system overlays over SSH (see
`sergulath frame`), so a record shows when the headset put up its own screens. On a Steam
Frame, `XRService-CameraOverlay` shown means the "outside the play space" camera screen is up.

With --overlay KEY, each sample also reads that overlay of the app: shown, alpha, and what it
follows and where (see `sergulath overlay --placement`), so a record shows whether, say, a
launcher on the wrist ever attaches to the hand and fades in while the headset is worn.

`watch summary --input FILE` reads such a record again, saved with --format json, and lists the
intervals in which the headset had no valid pose. It works offline. Exit 1 when the record has no
headset sample, 2 when it is damaged. With --require-all-poses-valid, exit 1 also when any
sample number from zero through the last lacks a valid headset pose.
With --overlay-key KEY, count visible, hidden, not found and missing samples for that OpenVR
key instead. Exit 1 when the recording has no sample for the key. Use --require-found to require
at least one successful lookup, whether visible or hidden. With --require-visible or
--require-hidden, at least one sample must find the key in the requested state. --require-transition
requires a change to visible or hidden between consecutive samples that both found the key.
--require-all requires the requested state at every sample number from zero through the last.
For both --require-all and --require-final, found accepts either visible or hidden.
For both, not-found needs an explicit failed lookup, not a missing row.
--require-final checks the highest sample number in the recording, even if the key is missing there.
"""

from __future__ import annotations

import argparse
import math
import re
from dataclasses import asdict
from pathlib import Path

from .. import output, profiles
from ..core import frame, host, overlay, steamvr, watch, watch_summary

NAME = "watch"
HELP = "log headset and controller connection, pose, tracking result and headset activity"

# The headset's own screens worth watching: the camera view (outside the play space), its
# button sheet, and Steam's UI.
FRAME_OVERLAYS = ["XRService-CameraOverlay", "system.systemui", "valve.steam.gamepadui.main"]


def _input_path(text: str) -> Path:
    if not text or (host.WINDOWS and not text.strip(" ")):
        raise argparse.ArgumentTypeError("expected a non-empty path")
    return Path(text)


def _overlay_key(text: str) -> str:
    if not text.strip():
        raise argparse.ArgumentTypeError("expected a non-empty key")
    return text


def add_arguments(parser) -> None:
    parser.add_argument("--count", type=int, default=21,
                        help="number of samples (default 21: 20 minutes at the default interval)")
    parser.add_argument("--interval", type=float, default=60.0, help="seconds between samples (default 60)")
    parser.add_argument("--csv", metavar="FILE", help="also write every sample to this CSV file")
    parser.add_argument("--frame", action="store_true",
                        help="also read the headset's own system overlays over SSH in every sample")
    parser.add_argument("--frame-host", default=frame.Target.host, help=f"headset address (default {frame.Target.host})")
    parser.add_argument("--profile", help="watch current overlay keys in profile order (bundled name or TOML path); "
                                         "repeat --overlay KEY to select a subset")
    parser.add_argument("--overlay", metavar="KEY", action="append",
                        help="also read this overlay in every sample: shown, alpha and where it sits (once per distinct key), "
                             "e.g. --overlay ASTAROT3 for ASTAROT's launcher")
    output.add_format(parser)
    sub = parser.add_subparsers(dest="action")
    summary = sub.add_parser("summary", help="summarize saved watch JSON Lines offline")
    summary.add_argument("--input", required=True, type=_input_path, metavar="FILE", help="output of watch --format json")
    summary.add_argument("--overlay-key", type=_overlay_key, metavar="KEY",
                         help="summarize one recorded OpenVR overlay instead of the headset")
    condition = summary.add_mutually_exclusive_group()
    condition.add_argument("--require-all-poses-valid", action="store_true",
                           help="require a valid headset pose at every sample number, without gaps")
    condition.add_argument("--require-all", choices=("visible", "hidden", "found", "not-found"),
                           help="with --overlay-key: require this state at every sample, without gaps")
    condition.add_argument("--require-final", choices=("visible", "hidden", "found", "not-found"),
                           help="with --overlay-key: require this state in the last sample of the recording")
    condition.add_argument("--require-transition", choices=("visible", "hidden"),
                           help="with --overlay-key: require a switch to this state in consecutive samples")
    condition.add_argument("--require-found", dest="required_state", action="store_const", const="found",
                           help="with --overlay-key: require at least one successful lookup, visible or hidden")
    condition.add_argument("--require-hidden", dest="required_state", action="store_const", const="hidden",
                           help="with --overlay-key: require at least one found but hidden sample")
    condition.add_argument("--require-visible", dest="required_state", action="store_const", const="visible",
                           help="with --overlay-key: require at least one visible sample (exit 1 otherwise)")
    output.add_format(summary, default=argparse.SUPPRESS)


def _overlay_part(openvr, keys: list[str], sample: int, when: str, fmt: str) -> str:
    states = overlay.capture(openvr, keys, read_placement=True)
    parts = []
    for s in states:
        if fmt == "json":
            output.emit({"source": "overlay", "time": when, "sample": sample, **s.to_dict()}, "", "json")
        # Keep simple keys bare and reserve "; " for the boundary between observations.
        key = s.key if re.fullmatch(r"[\w.:-]+", s.key) else repr(s.key).replace(";", r"\x3b")
        if not s.found:
            parts.append(f"{key} not found")
            continue
        place = s.placement or {}
        if place.get("transform") == "tracked_device_relative":
            where = f"on {place.get('device')}#{place.get('device_index')}"
        else:
            where = place.get("transform", "?")
        if place.get("world_m") is not None:
            where += f" at {place['world_m']}"
        if place.get("head_distance_m") is not None:
            where += f" {place['head_distance_m']} m from head"
        parts.append(f"{key} visible={s.visible} alpha={s.alpha_text} {where}")
    return "; ".join(parts)


def _frame_part(target: frame.Target, sample: int, when: str, fmt: str) -> str:
    try:
        states = frame.overlay_states(target, FRAME_OVERLAYS, None)
    except Exception as e:  # noqa: BLE001 - an unreachable headset must not end the watch
        if fmt == "json":
            output.emit({"source": "frame", "time": when, "sample": sample, "error": str(e)}, "", "json")
        return f"frame: unreachable ({e})"
    shown = [s["key"] for s in states if s.get("visible")]
    if fmt == "json":
        for s in states:
            output.emit({"source": "frame", "time": when, "sample": sample, **s}, "", "json")
    parts = [", ".join(shown) + " shown"] if shown else []
    for s in states:
        # Without a key it is an error of the probe: a screen it did not read may be shown.
        if "unread" in s:
            parts.append(f"{', '.join(s['unread'])} not read ({s['error']})")
        elif "key" not in s:
            parts.append(f"not read ({', '.join(f'{name} {value}' for name, value in s.items())})")
    return "frame: " + (", ".join(parts) or "no system screen shown")


def _summary(args) -> int:
    try:
        if args.overlay_key is not None:
            direction = args.require_transition
            counts = watch_summary.summarize_overlay(args.input, args.overlay_key, transitions=bool(direction),
                                                     final=bool(args.require_final))
            matched = getattr(counts, args.required_state or "samples")
            extra = ""
            if args.require_all:
                required = args.require_all.replace("-", "_")
                matched = counts.samples > 0 and not counts.missing and getattr(counts, required) == counts.samples
            elif isinstance(counts, watch_summary.OverlayFinal):
                matched = (counts.final_state in ("visible", "hidden") if args.require_final == "found"
                           else counts.final_state == args.require_final.replace("-", "_"))
                extra = f" final_state={counts.final_state}"
            elif isinstance(counts, watch_summary.OverlayTransitions):
                matched = counts.became_visible if direction == "visible" else counts.became_hidden
                extra = f" became_visible={counts.became_visible} became_hidden={counts.became_hidden}"
            output.emit({"source": "overlay_summary", **asdict(counts)},
                        f"overlay {counts.key!r} samples={counts.samples} visible={counts.visible} hidden={counts.hidden} "
                        f"not found={counts.not_found} missing={counts.missing}{extra}", args.format)
            return output.OK if matched else output.NOT_MET
        result = watch_summary.summarize(args.input)
    except ValueError as e:
        output.note(f"{str(args.input)!r}: {e}")
        return output.USAGE
    for run in result.invalid_runs:
        output.emit({"source": "invalid_pose", **asdict(run)},
                    f"HMD pose_valid=false samples {run.start_sample}..{run.end_sample} "
                    f"({run.start_time} .. {run.end_time})", args.format)
    output.emit({"source": "summary", "hmd_samples": result.hmd_samples, "missing_hmd": result.missing_hmd,
                 "standby": result.standby, "frame_errors": result.frame_errors, "invalid_runs": len(result.invalid_runs)},
                f"HMD samples={result.hmd_samples} missing={result.missing_hmd} "
                f"invalid runs={len(result.invalid_runs)} standby={result.standby} Frame errors={result.frame_errors}",
                args.format)
    if args.require_all_poses_valid and (result.missing_hmd or result.invalid_runs):
        return output.NOT_MET
    return output.OK if result.hmd_samples else output.NOT_MET


def input_refusal(args) -> str:
    """Check watch options without opening files or connecting to devices."""
    if args.action == "summary":
        if args.require_all_poses_valid and args.overlay_key is not None:
            return "--require-all-poses-valid cannot be used with --overlay-key"
        if args.require_all and args.overlay_key is None:
            return "--require-all requires --overlay-key"
        if args.require_final and args.overlay_key is None:
            return "--require-final requires --overlay-key"
        if args.require_transition and args.overlay_key is None:
            return "--require-transition requires --overlay-key"
        if args.required_state and args.overlay_key is None:
            return f"--require-{args.required_state} requires --overlay-key"
        return ""
    if args.count < 1:
        return "--count must be 1 or more"
    if not math.isfinite(args.interval) or args.interval < 0:
        return "--interval must be finite and non-negative"
    if args.frame and (error := frame.validate_ssh_name("--frame-host", args.frame_host)):
        return error
    if args.csv == "" or (host.WINDOWS and args.csv and not args.csv.strip(" ")):
        return "--csv requires a non-empty path"
    if args.overlay and any(not key.strip() for key in args.overlay):
        return "--overlay requires a non-empty key"
    return ""


def run(args) -> int:
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if args.action == "summary":
        return _summary(args)
    source = None
    if args.profile is not None:
        profile, source = profiles.load_with_source(args.profile)
        overlays = profile.get("overlays", {})
        if not isinstance(overlays, dict) or any(not key.strip() or "\0" in key for key in overlays):
            output.note(f"{args.profile!r}: expected an [overlays] table with non-empty overlay keys")
            return output.USAGE
        keys = profiles.overlay_keys(profile)
        if args.overlay:
            absent = [key for key in dict.fromkeys(args.overlay) if key not in keys]
            if absent:
                output.note(f"not in the [overlays] of profile {args.profile!r}, so not watched: {', '.join(map(repr, absent))}")
            selected = set(args.overlay)
            keys = [key for key in keys if key in selected]
        if not keys:
            output.note(f"no matching overlay keys in profile {args.profile!r}")
            return output.NOT_MET
    else:
        keys = list(dict.fromkeys(args.overlay or ()))

    try:
        record = watch.CsvRecord(Path(args.csv), protect=source) if args.csv else None
    except watch.InputOverwriteError as e:
        output.note(str(e))
        return output.USAGE
    target = frame.Target(host=args.frame_host) if args.frame else None
    try:
        with steamvr.background_client() as openvr:
            for sampled in watch.sample_series(openvr, args.count, args.interval):
                if record:
                    record.add(sampled)
                number, when = sampled.sample, sampled.time
                if args.format == "json":
                    for s in sampled.devices:
                        output.emit({"source": "steamvr", **asdict(s)}, "", "json")
                    if not sampled.devices:  # so that the record shows this round was sampled
                        output.emit({"source": "no_devices", "time": when, "sample": number}, "", "json")
                overlay_text = _overlay_part(openvr, keys, number, when, args.format) if keys else ""
                frame_text = _frame_part(target, number, when, args.format) if target else ""
                if args.format != "json":
                    line = "; ".join(part for part in (f"{when} {watch.summary(sampled.devices)}", overlay_text, frame_text) if part)
                    output.emit({}, line, "text")
    finally:
        if record:
            record.close()
    return output.OK
