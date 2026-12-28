"""sergulath driver: SERGULATH's virtual controller driver for SteamVR.

  driver build [--toolchain NAME]   Build the driver with cargo and stage the folder SteamVR loads
                                    (build/driver/sergulath): a DLL in bin/win64 on Windows, a
                                    shared library in bin/linux64 (x86-64) or bin/linuxarm64
                                    (ARM64) on Linux. Needs a Rust toolchain.
  driver register [--restart]       Add the staged driver to SteamVR's driver list (vrpathreg).
                                    SteamVR loads it at its next start; --restart quits SteamVR
                                    through its status window, starts it again through Steam and
                                    waits until the driver answers (exit 4 if it never does).
  driver unregister [--restart]     Remove it again, and with --restart start SteamVR without it.
  driver status [--require-loaded]  Report registration and controller state. By default, registration
                                    alone is enough. With --require-loaded the driver must also answer.
  driver worn on | off              Tell SteamVR on this PC that someone wears the headset (its
                                    proximity input), so it does not go to standby during a check
                                    nobody wears. Needs the driver loaded; ends with SteamVR.
                                    A Steam Frame also has to be kept awake: `frame worn`.
  driver run [--restart] -- CMD ... Temporarily register for CMD. Refuse an existing registration.
                                    With --restart, CMD runs only once the driver answers.
                                    Changes nothing (exit 2) when CMD cannot start: no such
                                    program, or a `sergulath` command with a mistake in it.

The driver adds its two controllers (left and right hand) only when asked
(`sergulath controller connect`), so a driver left registered adds nothing. It is meant for a
check, not for an ordinary VR session: unregister it when done.
"""

from __future__ import annotations

import argparse
import os
import uuid

from .. import output
from ..core import driver, host, registration, settings
from ._run import check_command, with_recovery

NAME = "driver"
HELP = "build, register, remove and check SERGULATH's virtual controller driver"


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    build = sub.add_parser("build", help="build the DLL and stage the driver folder")
    build.add_argument("--cargo", default="cargo", help="cargo to run (default: cargo on PATH)")
    build.add_argument("--toolchain", help="rustup toolchain, such as 1.100.0-x86_64-pc-windows-gnu "
                       "or 1.100.0-x86_64-unknown-linux-gnu")
    build.add_argument("--target-dir", help="cargo's build folder (default build/driver-target, or CARGO_TARGET_DIR)")
    output.add_format(build)
    for name, text in (("register", "add the driver to SteamVR"), ("unregister", "remove the driver from SteamVR")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--restart", action="store_true", help="restart SteamVR so the change takes effect now")
        if name == "register":
            p.add_argument("--suite-hmd-v1", action="store_true", help=argparse.SUPPRESS)
        output.add_format(p)
    status = sub.add_parser("status", help="registered, loaded, and the controllers' state")
    status.add_argument("--require-loaded", action="store_true",
                        help="exit 1 unless the driver is registered and answers the state request")
    output.add_format(status)
    worn = sub.add_parser("worn", help="tell SteamVR on this PC that the headset is worn, or stop that")
    worn.add_argument("state", choices=("on", "off"), help="on until SteamVR ends, or off")
    output.add_format(worn)
    run = sub.add_parser("run", help="temporarily register an unregistered driver")
    run.add_argument("--restart", action="store_true", help="restart SteamVR before and after")
    run.add_argument("--strict-restore", action="store_true", help="return 4 if recovery fails")
    run.add_argument("command", nargs="+", help="the command to run, after --")


def _status_record() -> dict:
    record = {"folder": str(driver.STAGE), "staged": driver.binary().is_file(),
              "registered": driver.is_registered(), "loaded": False}
    try:
        record["controllers"] = driver.state()
        record["loaded"] = True
    except (driver.DriverNotLoaded, driver.DriverError):
        pass
    return record


def _status_text(record: dict) -> str:
    text = (f"driver {'staged' if record['staged'] else 'not built'}, "
            f"{'registered' if record['registered'] else 'not registered'}, "
            f"{'loaded' if record['loaded'] else 'not loaded'} ({record['folder']})")
    controllers = record.get("controllers", {})
    for hand in ("left", "right"):
        if hand not in controllers:
            continue
        c = controllers[hand]
        if not isinstance(c, dict):
            text += f"\n  {hand}: unknown"
            continue
        connected = c.get("connected")
        status = "connected" if connected is True else "not connected" if connected is False else "unknown"
        buttons = c.get("buttons")
        pressed = "unknown"
        if (isinstance(buttons, dict) and {"trigger", "grip", "menu", "system"} <= buttons.keys()
                and all(isinstance(v, bool) for v in buttons.values())):
            pressed = [name for name, down in buttons.items() if down] or "none"
        text += (f"\n  {hand}: {status}, device {c.get('object_id', 'unknown')}, "
                 f"at {c.get('position', 'unknown')}, pressed {pressed}")
    if controllers.get("hold_worn") is True:
        text += "\n  headset: reported as worn (`sergulath driver worn off` ends it)"
    return text


def run(args) -> int:
    if args.action == "build":
        if not args.cargo.strip():
            output.note("--cargo must not be blank")
            return output.USAGE
        if args.toolchain is not None and not args.toolchain.strip():
            output.note("--toolchain must not be blank")
            return output.USAGE
        if args.target_dir == "" or (host.WINDOWS and args.target_dir and not args.target_dir.strip(" ")):
            output.note("--target-dir must not be empty")
            return output.USAGE
        folder = driver.build(args.cargo, args.toolchain, args.target_dir)
        output.emit({"folder": str(folder)}, f"staged {folder}", args.format)
        return output.OK
    if args.action == "status":
        record = _status_record()
        output.emit(record, _status_text(record), args.format)
        met = record["registered"] and (not args.require_loaded or record["loaded"])
        return output.OK if met else output.NOT_MET
    if args.action == "worn":
        driver.hold_worn(args.state == "on")
        output.emit({"worn": args.state == "on"},
                    "SteamVR takes the headset for worn; end it with `sergulath driver worn off`" if args.state == "on"
                    else "the headset is no longer reported as worn", args.format)
        return output.OK
    if args.action == "register":
        expected = os.environ.pop("SERGULATH_EXPECTED_HMD", "") if args.suite_hmd_v1 else ""
        if expected:
            registration.hand_over(registration.add(str((settings.SNAPSHOTS / expected).resolve())))
        else:
            driver.require_supported()
            snapshot = settings.latest_snapshot(label="hmd") or settings.restored_snapshot_name("hmd")
            registration.manual_change(driver.register, hmd_snapshot=snapshot)
        if args.restart:
            output.note("restarting SteamVR to load the driver")
            driver.restart_steamvr()
            try:
                driver.wait_loaded()
            except driver.DriverNotLoaded as exc:
                raise driver.DriverNotLoaded(f"{exc}; it is still registered "
                                             "(`sergulath driver unregister --restart` removes it)") from None
        record = _status_record()
        output.emit(record, _status_text(record), args.format)
        return output.OK
    if args.action == "unregister":
        registration.manual_change(driver.unregister)
        if args.restart:
            output.note("restarting SteamVR without the driver")
            driver.restart_steamvr()
        record = _status_record()
        output.emit(record, _status_text(record), args.format)
        return output.OK
    # run
    refused = check_command(args.command)
    if refused is not None:
        return refused
    session = uuid.uuid4().hex
    registration.add(session)

    def setup():
        if args.restart:
            output.note("restarting SteamVR to load the driver")
            driver.restart_steamvr()
            driver.wait_loaded()

    def recover(interrupted):
        if interrupted:
            raise RuntimeError("interrupted, leaving registration in place")
        owned = registration.claim(session)
        if owned:
            registration.remove(owned)
        if args.restart:
            output.note("restarting SteamVR without the driver")
            driver.restart_steamvr()

    return with_recovery(args, setup, recover, "Check `sergulath driver status` before manual cleanup.")
