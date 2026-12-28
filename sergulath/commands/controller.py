"""sergulath controller: move and press the virtual controllers (needs `sergulath driver register`).

  controller connect --hand left|right      Add the controller to SteamVR (the first time) and
                                            report it connected, with a valid pose.
  controller disconnect --hand left|right   Report it not connected again (it lets go of buttons).
  controller pose --hand H --position X Y Z [--look-at X Y Z | --rotation W X Y Z]
                                            Place it, in the standing universe apps read (metres;
                                            y up, -z forward). It points along its -z.
  controller pose --hand H --show KEY [--distance M] [--below M]
                                            Hold it so that the overlay KEY that follows it, such as
                                            a wrist launcher, sits in front of the headset, facing it.
                                            Exit 4 without moving if it does not follow the selected
                                            connected virtual controller.
  controller button --hand H --button trigger|grip|menu|system --state down|up|click [--hold S]
                                            Press or release a button. A click holds it for S seconds
                                            (finite and non-negative, default 0.3). Pressing needs the
                                            controller connected; releasing does not.
  controller dashboard status|close          SteamVR's dashboard. While it is open (SteamVR opens it
                                            when no game runs) apps get no buttons; close presses the
                                            virtual system button, which toggles it.
  controller dashboard close --require-input
                                            Require both a closed dashboard and input for apps.
  controller state [--require-connected H]  Report both hands. Require each specified hand to be connected.

Positions are checked by reading the controller back through OpenVR, as an app would: `pose` exits 1
when apps do not see the virtual controller, also when a real one has that hand.
"""

from __future__ import annotations

import math
import time

from .. import output
from ..core import aim, driver, steamvr

NAME = "controller"
HELP = "move and press SERGULATH's virtual controllers"


def _hand(p) -> None:
    p.add_argument("--hand", choices=("left", "right"), required=True, help="which virtual controller")


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    for name in ("connect", "disconnect"):
        p = sub.add_parser(name, help=f"{name} a controller")
        _hand(p)
        output.add_format(p)
    pose = sub.add_parser("pose", help="place a controller (standing universe)")
    _hand(pose)
    where = pose.add_mutually_exclusive_group(required=True)
    where.add_argument("--position", nargs=3, type=float, metavar=("X", "Y", "Z"),
                       help="finite coordinates in metres in the standing universe")
    where.add_argument("--show", metavar="KEY",
                       help="hold the controller so the overlay that follows it (such as a wrist launcher) sits "
                            "in front of the headset, facing it")
    pose.add_argument("--distance", type=float,
                      help="with --show: metres in front of the head, finite and positive (default 0.45)")
    pose.add_argument("--below", type=float,
                      help="with --show: metres below eye level, negative for above it (default 0.10)")
    turn = pose.add_mutually_exclusive_group()
    turn.add_argument("--look-at", nargs=3, type=float, metavar=("X", "Y", "Z"),
                      help="with --position: point its -z at this point")
    turn.add_argument("--rotation", nargs=4, type=float, metavar=("W", "X", "Y", "Z"),
                      help="with --position: quaternion, of any length but zero")
    output.add_format(pose)
    button = sub.add_parser("button", help="press or release a button")
    _hand(button)
    button.add_argument("--button", choices=("trigger", "grip", "menu", "system"), required=True,
                        help="the button to press or release")
    button.add_argument("--state", choices=("down", "up", "click"), default="click",
                        help="press it, release it, or both (default click)")
    button.add_argument("--hold", type=float, default=0.3,
                        help="seconds a click holds the button, finite and non-negative (default 0.3)")
    output.add_format(button)
    dash = sub.add_parser("dashboard", help="SteamVR's dashboard: while it is open, apps get no buttons")
    dash.add_argument("dashboard_action", choices=("status", "close"), help="status (read-only) or close it")
    dash.add_argument("--hand", choices=("left", "right"), default="right", help="the controller whose system button closes it")
    require_input = ("close only: require a closed dashboard and input for apps together within 3 seconds "
                     "(exit 1 on timeout). By default, closure alone is enough.")
    japanese = "close 専用。3 秒以内に閉鎖と入力可を同時に確認できなければ終了コード 1。既定は閉鎖のみ。"
    dash.add_argument("--require-input", action="store_true",
                      help=output.help_text(f"{require_input} {japanese}", require_input))
    output.add_format(dash)
    state = sub.add_parser("state", help="what the driver holds")
    state.add_argument("--require-connected", choices=("left", "right"), action="append", default=[],
                       help="exit 1 unless the driver reports this hand connected (repeat for both hands)")
    output.add_format(state)


def _holding_to_show(openvr, key: str, distance: float, below: float, *, hand: str):
    """The pose for the device an overlay follows, so the overlay sits in front of the head."""
    from ..core import placement

    system = openvr.VRSystem()
    poses = system.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, openvr.k_unMaxTrackedDeviceCount)
    head = poses[openvr.k_unTrackedDeviceIndex_Hmd]
    if not head.bPoseIsValid:
        output.note("the headset has no pose: nothing to show the overlay to (a virtual headset: `sergulath hmd on`)")
        return None
    overlay = openvr.IVROverlay()
    handle = overlay.findOverlay(key)
    kind = overlay.getOverlayTransformType(handle)
    if placement.TRANSFORM.get(int(getattr(kind, "value", kind))) != "tracked_device_relative":
        output.note(f"{key} does not follow a device (connect the hand it follows first)")
        return None
    device, relative = overlay.getOverlayTransformTrackedDeviceRelative(handle)
    state = driver.state().get(hand)
    index = state.get("object_id") if isinstance(state, dict) else None
    if (type(index) is not int or index < 0 or state.get("connected") is not True
            or index != getattr(device, "value", device)):
        output.note(f"{key!r} does not follow the connected virtual {hand} controller")
        return None
    head_m = placement.to_rows(head.mDeviceToAbsoluteTracking)
    forward = [-c for c in aim.axis(head_m, 2)]
    eye = aim.axis(head_m, 3)
    spot = [eye[i] + forward[i] * distance for i in range(3)]
    spot[1] -= below
    return aim.holder_for(placement.to_rows(relative), aim.facing(spot, eye))


def _connected(hand) -> dict:
    """What the driver holds for the hand. It accepts a press for an unconnected controller too, but no app gets it."""
    held = driver.state().get(hand)
    if not isinstance(held, dict) or not isinstance(held.get("connected"), bool):
        raise driver.DriverError(f"invalid connection state for the virtual {hand} controller")
    if not held["connected"]:
        raise driver.DriverError(f"the virtual {hand} controller is not connected, so no app would get the button: "
                                 f"run `sergulath controller connect --hand {hand}` first")
    return held


def _click(hand, button, hold):
    buttons = _connected(hand).get("buttons")
    if not isinstance(buttons, dict) or not isinstance(buttons.get(button), bool):
        raise driver.DriverError(f"invalid button state for {hand} {button}")
    if buttons[button]:
        raise driver.DriverError(f"{hand} {button} is already held")
    driver.click(hand, button, hold)


def dashboard_open(openvr) -> bool:
    return bool(openvr.IVROverlay().isDashboardVisible())


def _wait_for_closed_and_input(openvr) -> tuple[bool, bool, bool]:
    deadline = time.monotonic() + 3
    while True:
        # The dashboard can reopen while apps are waiting for input.
        opened = dashboard_open(openvr)
        available = bool(openvr.VRSystem().isInputAvailable())
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return opened, available, False
        if not opened and available:
            return opened, available, True
        time.sleep(min(0.2, remaining))
        if time.monotonic() >= deadline:
            return opened, available, False


def _dashboard(args) -> int:
    with steamvr.background_client() as openvr:
        before = dashboard_open(openvr)
        closing = args.dashboard_action == "close" and before
        if closing:
            # SteamVR keeps the system button for itself: a click toggles the dashboard.
            driver.send(f"connect {args.hand}")
            _click(args.hand, "system", 0.2)
        if args.require_input:
            after, available, met = _wait_for_closed_and_input(openvr)
        else:
            after = before
            if closing:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline and (after := dashboard_open(openvr)):
                    time.sleep(0.2)
            # Apps get buttons again a moment after it closes.
            deadline = time.monotonic() + 3
            while not (available := bool(openvr.VRSystem().isInputAvailable())) and time.monotonic() < deadline:
                time.sleep(0.2)
            met = not after
    record = {"open_before": before, "open": after, "apps_get_input": available}
    output.emit(record, f"dashboard {'open' if after else 'closed'}" + (" (was open)" if before and not after else "") +
                f"; apps {'get' if available else 'do not get'} buttons", args.format)
    return output.OK if met else output.NOT_MET


def input_refusal(args) -> str:
    """Check controller arguments without contacting SteamVR or the driver."""
    if args.action == "dashboard" and args.require_input and args.dashboard_action != "close":
        return "--require-input requires dashboard close"
    if args.action == "button" and args.state == "click" and (not math.isfinite(args.hold) or args.hold < 0):
        return "--hold must be finite and non-negative"
    if args.action != "pose":
        return ""
    if args.show is not None and not args.show.strip():
        return "--show requires a non-empty overlay key"
    if args.show and (args.look_at or args.rotation):
        return f"{'--look-at' if args.look_at else '--rotation'} requires --position; --show sets the orientation itself"
    for option, value in (("--distance", args.distance), ("--below", args.below)):
        if value is not None:
            if not args.show:
                return f"{option} requires --show"
            if not math.isfinite(value):
                return f"{option} must be finite"
    if args.distance is not None and args.distance <= 0:
        return "--distance must be finite and positive"
    for option, values in (("--position", args.position), ("--look-at", args.look_at)):
        if values and not all(math.isfinite(x) for x in values):
            return f"{option} must be finite"
    if args.rotation and (not all(map(math.isfinite, args.rotation)) or not any(args.rotation)):
        return "--rotation must be finite and not all zero"
    return ""


def run(args) -> int:
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if not (args.action == "dashboard" and args.dashboard_action == "status"):
        driver.require_supported()
    if args.action == "dashboard":
        return _dashboard(args)
    if args.action == "state":
        record = driver.state()
        hands = ("left", "right")
        if not args.require_connected and not all(hand in record for hand in hands):
            raise driver.DriverError("missing hand in driver state reply")
        output.emit(record, "\n".join(f"{h}: {record.get(h, 'unknown')}" for h in hands), args.format)
        for hand in args.require_connected:
            state = record.get(hand)
            if not isinstance(state, dict) or state.get("connected") is not True:
                return output.NOT_MET
        return output.OK
    if args.action in ("connect", "disconnect"):
        driver.send(f"{args.action} {args.hand}")
        record = {"hand": args.hand, "connected": args.action == "connect"}
        output.emit(record, f"{args.hand} {args.action}ed", args.format)
        return output.OK
    if args.action == "button":
        if args.state == "click":
            _click(args.hand, args.button, args.hold)
        else:
            if args.state == "down":
                _connected(args.hand)
            driver.send(f"button {args.hand} {args.button} {1 if args.state == 'down' else 0}")
        output.emit({"hand": args.hand, "button": args.button, "state": args.state},
                    f"{args.hand} {args.button} {args.state}", args.format)
        return output.OK
    # pose
    with steamvr.background_client() as openvr:
        if args.show:
            distance = 0.45 if args.distance is None else args.distance
            below = 0.10 if args.below is None else args.below
            standing = _holding_to_show(openvr, args.show, distance, below, hand=args.hand)
            if standing is None:
                return output.FAILED
            position = [round(standing[r][3], 4) for r in range(3)]
        else:
            position = list(args.position)
            if args.look_at:
                standing = aim.look_at(position, list(args.look_at))
            else:
                standing = aim.from_quaternion(position, list(args.rotation) if args.rotation else [1.0, 0.0, 0.0, 0.0])
        driver.set_pose(openvr, args.hand, standing)
        time.sleep(0.2)
        seen = driver.read_pose(openvr, args.hand)
    record = {"hand": args.hand, "position": position,
              "seen": [round(seen[r][3], 4) for r in range(3)] if seen else None}
    output.emit(record, f"{args.hand} at {position}; apps see " +
                (str(record["seen"]) if seen else
                 "no valid pose from it (is it connected? does a real controller have that hand?)"), args.format)
    return output.OK if seen else output.NOT_MET
