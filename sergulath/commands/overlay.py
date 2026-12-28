"""sergulath overlay: list an app's overlays, or press a spot on one with a virtual controller.

  overlay [--placement] [--save DIR] [--key KEY ...]
      List the profile's overlays: found, shown, alpha, width; --placement adds what each follows
      and where it sits; --save writes their pixels as PNG. Read-only. While the headset is in
      standby, --save reads and writes no pixels (SteamVR hands out none, or the ones from
      before standby): each record has "headset": "standby" and the command exits 1. It also
      exits 1 when no pixels could be read from any of the overlays, and 4 when a PNG cannot be
      written.
      If OpenVR returns NaN or infinity for the width, text shows width=invalid and JSON uses null for width_m.

  overlay press --overlay KEY (--at U V | --button NAME) [--hand right] [--dry-run]
      Point a virtual controller's laser at a spot and click its trigger. U and V run 0..1 from
      the left and the top of what the overlay shows; --button takes the spot from the profile
      ([buttons.KEY]). The laser follows the profile's [laser] (ASTAROT: tilted up 12 degrees).
      Needs the virtual controller driver (`sergulath driver register --restart`). Reports the
      spot SteamVR's own intersection test hit; --dry-run aims without pressing.
      If the expected panel disappears or is replaced, check pressed in JSON before retrying:
      the click may already have happened even though the visibility check failed.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from .. import output, profiles
from ..core import driver, host, overlay, press, steamvr
from ..profiles import check

NAME = "overlay"
HELP = "list an app's overlays (found, shown, alpha, width, placement), or press a spot on one"


def add_arguments(parser) -> None:
    parser.add_argument("--profile", default="astarot", help="app profile: a bundled name or a TOML file path (default astarot; see `sergulath profiles` and docs/profiles.md)")
    requirement = parser.add_mutually_exclusive_group()
    requirement.add_argument("--require-all-visible", action="store_true",
                             help="when listing, require every selected key to be found and marked visible by OpenVR")
    requirement.add_argument("--require-all-hidden", action="store_true",
                             help="when listing, require every selected key to be found and marked hidden by OpenVR")
    requirement.add_argument("--require-all-found", action="store_true",
                             help="when listing, exit 1 if any selected overlay is not found, even if others are found")
    parser.add_argument("--legacy", action="store_true", help="use the profile's older overlay keys")
    parser.add_argument("--key", action="append", help="overlay key to read instead of the profile's (repeatable)")
    parser.add_argument("--save", metavar="DIR", help="save each overlay's pixels as DIR/<key>.png (characters a file name cannot hold as %%XX)")
    parser.add_argument("--pixels", choices=("profile", "rgba", "bgra"),
                        help="byte order of the overlays' images for --save: from the profile's [overlay_pixels] "
                             "(default), or every key as rgba (SetOverlayRaw) or bgra (a B8G8R8A8 texture)")
    parser.add_argument("--placement", action="store_true",
                        help="also read where each overlay sits: what it follows (headset, which hand, the room), "
                             "its offset, its world position and its distance from the head")
    output.add_format(parser)
    sub = parser.add_subparsers(dest="action", metavar="ACTION")
    p = sub.add_parser("press", help="click a spot on an overlay with a virtual controller")
    p.add_argument("--profile", default=argparse.SUPPRESS, help="app profile: a bundled name or a TOML file path (default astarot; see docs/profiles.md)")
    p.add_argument("--overlay", required=True, metavar="KEY", help="overlay key, such as ASTAROT3")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--at", nargs=2, type=float, metavar=("U", "V"), help="0..1 from the left and the top")
    where.add_argument("--button", metavar="NAME", help="a spot named in the profile's [buttons.KEY]")
    p.add_argument("--hand", choices=("left", "right"), default="right", help="the controller that presses (default right)")
    p.add_argument("--distance", type=float, default=0.12, help="finite, positive distance in metres in front of the overlay (default 0.12)")
    p.add_argument("--hold", type=float, default=0.3, help="finite, positive seconds to hold the trigger (default 0.3: ASTAROT missed 0.15 s, and 0.6 s is its long press)")
    p.add_argument("--hover", type=float, default=1.5,
                   help="finite seconds to hover before pressing, 0 or more (default 1.5; the app needs to see it first)")
    p.add_argument("--dry-run", action="store_true", help="aim and report the hit, but do not press")
    p.add_argument("--require-on-target", action="store_true",
                   help="with --dry-run: exit 1 if the laser misses the requested spot, even if it hits the overlay")
    effect = p.add_mutually_exclusive_group()
    effect.add_argument("--expect-visible", metavar="KEY", help="require KEY to transition from hidden to visible")
    effect.add_argument("--expect-hidden", metavar="KEY", help="require KEY to transition from visible to hidden")
    output.add_format(p, default=argparse.SUPPRESS)


def _press_profile_problems(args, profile: dict) -> list[str]:
    # Refuse what `profiles check --for overlay-press` calls invalid, among the fields this press reads.
    # Diagnostic paths join keys with dots, which can also occur inside either name.
    selected = profile.copy()
    fields = ["laser", "laser.pitch_up_deg", "holders", f"holders.{args.overlay}"]
    if args.button is not None:
        for section in ("buttons", "button_bounds"):
            overlays = profile.get(section)
            if isinstance(overlays, dict):
                names = overlays.get(args.overlay, {})
                if isinstance(names, dict):
                    names = {args.button: names[args.button]} if args.button in names else {}
                selected[section] = {args.overlay: names}
            fields += [section, f"{section}.{args.overlay}", f"{section}.{args.overlay}.{args.button}"]
    problems = [f"{item['path']} in profile {args.profile}: expected {item['expected']}"
                for item in check.requirements(selected, "overlay-press")
                if item["status"] == "invalid" and item["path"] in fields]
    if problems or args.button is None:
        return problems
    spots = profile.get("buttons", {}).get(args.overlay, {})
    if args.button not in spots:
        return [f"no button {args.button!r} for {args.overlay} in profile {args.profile} "
                f"(known: {', '.join(spots) or 'none'})"]
    return []


def _press_option_problem(args) -> str:
    for option, supplied in (
        ("--require-all-visible", args.require_all_visible),
        ("--require-all-hidden", args.require_all_hidden),
        ("--require-all-found", args.require_all_found),
        ("--key", args.key is not None),
        ("--legacy", args.legacy),
        ("--placement", args.placement),
        ("--save", args.save is not None),
        ("--pixels", args.pixels is not None),
    ):
        if supplied:
            return f"{option} is only for listing overlays"
    if any(key is not None and not key.strip() for key in (args.expect_visible, args.expect_hidden)):
        return "expected overlay key must not be blank"
    if args.require_on_target and not args.dry_run:
        return "--require-on-target requires --dry-run"
    if args.dry_run and (args.expect_visible or args.expect_hidden):
        return "a dry run cannot verify a visibility change"
    if not args.overlay.strip():
        return "--overlay must not be blank"
    if args.at is not None and not all(0 <= value <= 1 for value in args.at):
        return "--at coordinates must be between 0 and 1 inclusive"
    if not math.isfinite(args.distance) or args.distance <= 0:
        return "--distance must be finite and positive"
    if not math.isfinite(args.hold) or args.hold <= 0:
        return "--hold must be finite and positive"
    if not math.isfinite(args.hover) or args.hover < 0:
        return "--hover must be finite and non-negative"
    return ""


def press_refusal(args) -> str:
    """Check press options even when setup has yet to create the profile."""
    if problem := _press_option_problem(args):
        return problem
    try:
        profile = profiles.load(args.profile)
    except profiles.UnknownProfile:
        return ""  # a file path may be created by setup, or planned from another folder
    except profiles.InvalidProfile as error:
        return f"bad profile {args.profile}: {error}"
    return "; ".join(_press_profile_problems(args, profile))


def _press(args) -> int:
    profile = profiles.load(args.profile)
    if problem := _press_option_problem(args):
        output.note(problem)
        return output.USAGE
    if problems := _press_profile_problems(args, profile):
        for problem in problems:
            output.note(problem)
        return output.USAGE
    bounds = None
    if args.button is not None:
        u, v = profile["buttons"][args.overlay][args.button]
        bounds = profile.get("button_bounds", {}).get(args.overlay, {}).get(args.button)
    else:
        u, v = args.at
    pitch = float(profile.get("laser", {}).get("pitch_up_deg", 0.0))
    with steamvr.background_client() as openvr:
        result = press.press(openvr, args.overlay, u, v, hand=args.hand, distance_m=args.distance,
                             bounds=bounds, holder=profile.get("holders", {}).get(args.overlay),
                             expect_visible=args.expect_visible, expect_hidden=args.expect_hidden,
                             pitch_up_deg=pitch, hold_s=args.hold, hover_s=args.hover, dry_run=args.dry_run)
    record = {**result.to_dict(), "button": args.button}
    if result.error:
        text = f"{args.overlay} at ({u}, {v}): {result.error}"
        if result.pressed:
            text += "; trigger already pressed"
    else:
        hit = (f"SteamVR's test hits uv {result.hit_uv} at {result.hit_distance_m} m" if result.hit
               else "SteamVR's test does not hit the overlay")
        if args.require_on_target and result.hit and not result.on_target:
            hit += " outside the requested spot"
        text = (f"{args.overlay} at ({u}, {v}) -> {result.target_m}; {args.hand} controller at {result.controller_m}; "
                f"{hit}; {'pressed' if result.pressed else 'not pressed (dry run)'}")
    output.emit(record, text, args.format)
    if result.error:
        return output.FAILED
    matched = result.on_target if args.require_on_target else result.hit
    return output.OK if matched else output.NOT_MET


def _bgra_keys(args, profile: dict, keys: list[str]) -> set[str]:
    if not args.save:
        return set()
    if args.pixels == "bgra":
        return set(keys)
    if args.pixels == "rgba":
        return set()
    return profiles.bgra_keys(profile)


def _listing_problems(args, profile: dict) -> list[str]:
    table = "legacy_overlays" if args.legacy else "overlays"
    fields = [table]
    labels = profile.get(table, {})
    if args.key and isinstance(labels, dict):
        # Dots belong to OpenVR keys. "panel.left" is not a field inside "panel".
        selected = {key: labels[key] for key in args.key if key in labels}
        if selected:
            profile = {**profile, table: selected}
        else:
            fields = []  # Explicit keys need no labels.
    if args.save and args.pixels in (None, "profile"):
        fields.append("overlay_pixels")
    return check.unusable(profile, "overlay", *fields)


def input_refusal(args) -> str:
    """Validate listing options without opening a profile that setup may create."""
    if getattr(args, "action", None) == "press":
        return press_refusal(args)
    if args.save == "" or (host.WINDOWS and args.save and not args.save.strip(" ")):
        return "--save must not be empty"
    if args.key and any(not key.strip() for key in args.key):
        return "--key requires a non-empty key"
    return ""


def run(args) -> int:
    if getattr(args, "action", None) == "press":
        driver.require_supported()
        return _press(args)
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    profile = profiles.load(args.profile)
    if problems := _listing_problems(args, profile):
        output.note(f"overlay cannot use profile {args.profile}: " + "; ".join(problems))
        return output.USAGE
    labels = profile.get("legacy_overlays" if args.legacy else "overlays", {})
    keys = args.key or list(labels)
    with steamvr.background_client() as openvr:
        states = overlay.capture(openvr, keys, Path(args.save) if args.save else None,
                                 read_placement=args.placement, bgra_keys=_bgra_keys(args, profile, keys),
                                 verify_hidden=args.require_all_hidden)
    for state in states:
        label = labels.get(state.key, "")
        output.emit({**state.to_dict(), "label": label}, overlay.describe(state, label), args.format)
    if args.save and any(s.standby for s in states):
        # The pixels asked for are not there: report it like a blank view (exit 1), not as done.
        output.note("the headset is in standby: no pixels were read or saved. Wake it, or restart SteamVR "
                    "under the virtual headset (`sergulath hmd off` then `hmd on`); `sergulath view save "
                    "--headset --overlay KEY` reads overlays from the virtual headset's window instead")
        return output.NOT_MET
    if problem := overlay.unwritten(states):
        output.note(problem)
        return output.FAILED
    if args.save and any(s.found for s in states) and not any(s.image for s in states):
        output.note("no pixels were saved: no image could be read from these overlays (SteamVR may hand out none for "
                    "one drawn from a GPU texture or not drawn yet). `sergulath view save --headset --overlay KEY` "
                    "reads overlays from the virtual headset's window instead")
        return output.NOT_MET
    if args.require_all_visible and any(not s.found or not s.visible for s in states):
        return output.NOT_MET
    if args.require_all_hidden and any(not s.found or s.visible for s in states):
        return output.NOT_MET
    if args.require_all_found and any(not s.found for s in states):
        return output.NOT_MET
    return output.OK if any(s.found for s in states) else output.NOT_MET
