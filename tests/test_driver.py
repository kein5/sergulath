"""The virtual controller's aiming, registry handling and commands, without SteamVR."""

import contextlib
import io
import itertools
import json
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import aim, driver, host, lock, placement, registration, settings, steamvr, steamvr_status


def close(a, b, places=6):
    return all(abs(x - y) < 10 ** -places for x, y in zip(a, b))


class AimTest(unittest.TestCase):
    def test_quaternions_round_trip(self):
        for q in ([1, 0, 0, 0], [0, 1, 0, 0], [0.5, 0.5, 0.5, 0.5], [0.9238795, 0, 0.3826834, 0]):
            m = aim.from_quaternion([1, 2, 3], q)
            back = aim.quaternion(m)
            if back[0] * q[0] < 0:
                back = [-c for c in back]
            self.assertTrue(close(back, q), (q, back))

    def test_inverse_undoes_a_pose(self):
        m = aim.from_quaternion([0.3, 1.2, -0.5], [0.9238795, 0.3826834, 0, 0])
        self.assertTrue(close(sum(placement.multiply(m, aim.inverse(m)), []), sum(aim.IDENTITY, [])))

    def test_the_tilted_laser_of_the_body_is_the_wanted_ray(self):
        overlay = aim.from_quaternion([0.1, 1.0, -0.4], [0.7071068, 0, 0.7071068, 0])
        target = aim.point_on(overlay, 0.4, 0.2, 0.25, 0.75)
        ray = aim.ray_at(overlay, target, 0.12)
        body = aim.body_for_ray(ray, 12.0)
        laser = placement.multiply(body, aim.laser_tilt(12.0))
        self.assertTrue(close(sum(laser, []), sum(ray, [])))
        # The laser leaves 0.12 m in front of the target and runs along -z into it.
        start = aim.axis(laser, 3)
        direction = [-c for c in aim.axis(laser, 2)]
        self.assertTrue(close([start[i] + direction[i] * 0.12 for i in range(3)], target))
        # (u, v) = (0.25, 0.75): left of centre and below it, in the overlay's own frame.
        self.assertTrue(close(aim.apply(aim.inverse(overlay), target), [-0.1, -0.05, 0.0]))

    def test_look_at_preserves_direction_for_large_finite_coordinates(self):
        for x in (1e200, 1e308):
            with self.subTest(x=x):
                pose = aim.look_at([-x, 0, 0], [x, 0, -x])
                self.assertTrue(close(aim.axis(pose, 2), [-2 / math.sqrt(5), 0, 1 / math.sqrt(5)]))
                self.assertTrue(close(aim.axis(pose, 1), [0, 1, 0]))
                self.assertEqual(aim.axis(pose, 3), [-x, 0, 0])

    def test_look_at_points_minus_z_at_the_target(self):
        pose = aim.look_at([0, 1, 0], [0, 1, -2])
        self.assertTrue(close([-c for c in aim.axis(pose, 2)], [0, 0, -1]))
        self.assertTrue(close(aim.axis(pose, 1), [0, 1, 0]))
        self.assertAlmostEqual(math.dist(aim.axis(pose, 3), [0, 1, 0]), 0)


class RegistryTest(unittest.TestCase):
    def test_registration_is_read_from_openvrpaths(self):
        folder = Path(tempfile.gettempdir()) / "sergulath-driver"
        self.assertFalse(driver.is_registered(folder, {"external_drivers": None}))
        self.assertTrue(driver.is_registered(folder, {"external_drivers": [str(folder) + os.sep]}))

    def test_platform_folder_resolves_windows_x86_64_and_arm64(self):
        with mock.patch.object(host, "WINDOWS", True):
            self.assertEqual(driver.platform_folder("x86_64"), "win64")
            self.assertEqual(driver.platform_folder("aarch64"), "win64")
        with mock.patch.object(host, "WINDOWS", False):
            self.assertEqual(driver.platform_folder("aarch64"), "linuxarm64")
            self.assertEqual(driver.platform_folder("arm64"), "linuxarm64")
            self.assertEqual(driver.platform_folder("x86_64"), "linux64")
            self.assertEqual(driver.platform_folder("amd64"), "linux64")
            self.assertEqual(driver.platform_folder("riscv64"), "linux64")

    def test_vrpathreg_resolves_linuxarm64_and_system_runtime(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            rt = root_path / "steamvr"
            arm_exe = rt / "bin" / "linuxarm64" / "vrpathreg"
            x64_exe = rt / "bin" / "linux64" / "vrpathreg"
            arm_exe.parent.mkdir(parents=True)
            x64_exe.parent.mkdir(parents=True)
            arm_exe.write_text("", encoding="utf-8")
            x64_exe.write_text("", encoding="utf-8")

            with mock.patch.object(host, "WINDOWS", False), mock.patch.object(host, "LINUX", True), \
                    mock.patch.object(driver, "openvr_paths", lambda: {"runtime": [str(rt)]}), \
                    mock.patch.object(steamvr, "_LINUX_SYSTEM_RUNTIMES", ()):
                self.assertEqual(driver.vrpathreg(machine="aarch64"), arm_exe)
                self.assertEqual(driver.vrpathreg(machine="x86_64"), x64_exe)

            sys_rt = root_path / "opt-steamvr"
            sys_arm_exe = sys_rt / "bin" / "linuxarm64" / "vrpathreg"
            sys_arm_exe.parent.mkdir(parents=True)
            sys_arm_exe.write_text("", encoding="utf-8")

            with mock.patch.object(host, "WINDOWS", False), mock.patch.object(host, "LINUX", True), \
                    mock.patch.object(driver, "openvr_paths", lambda: {}), \
                    mock.patch.object(steamvr, "_LINUX_SYSTEM_RUNTIMES", (sys_rt,)):
                self.assertEqual(driver.vrpathreg(machine="aarch64"), sys_arm_exe)

            with mock.patch.object(host, "WINDOWS", False), mock.patch.object(host, "LINUX", True), \
                    mock.patch.object(driver, "openvr_paths", lambda: {}), \
                    mock.patch.object(steamvr, "_LINUX_SYSTEM_RUNTIMES", ()):
                with self.assertRaises(driver.DriverError) as raised:
                    driver.vrpathreg(machine="aarch64")
            self.assertIn("bin/linuxarm64", str(raised.exception))

    def test_vrpathreg_resolves_windows_exe(self):
        with tempfile.TemporaryDirectory() as root:
            rt = Path(root) / "SteamVR"
            win_exe = rt / "bin" / "win64" / "vrpathreg.exe"
            win_exe.parent.mkdir(parents=True)
            win_exe.write_text("", encoding="utf-8")

            with mock.patch.object(host, "WINDOWS", True), mock.patch.object(host, "LINUX", False), \
                    mock.patch.object(driver, "openvr_paths", lambda: {"runtime": [str(rt)]}):
                self.assertEqual(driver.vrpathreg(), win_exe)

    def test_openvr_paths_file_honors_override_and_xdg(self):
        with mock.patch.object(host, "WINDOWS", True), \
                mock.patch.dict(os.environ, {"VR_PATHREG_OVERRIDE": "/custom/openvrpaths.vrpath"}, clear=False):
            self.assertEqual(driver.openvr_paths_file(), Path("/custom/openvrpaths.vrpath"))
        with mock.patch.object(host, "WINDOWS", False), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/xdg/cfg", "VR_PATHREG_OVERRIDE": ""}, clear=False):
            self.assertEqual(driver.openvr_paths_file(), Path("/xdg/cfg/openvr/openvrpaths.vrpath"))

    def test_a_reply_that_is_not_ok_is_an_error(self):
        class Socket:
            def __init__(self, reply):
                self.reply = reply

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def settimeout(self, t):
                pass

            def sendto(self, data, address):
                self.sent = data

            def recv(self, n):
                return self.reply

        with mock.patch("socket.socket", lambda *a: Socket(b"ok {\"version\": \"0.1.0\"}")):
            self.assertEqual(driver.state(), {"version": "0.1.0"})
        with mock.patch("socket.socket", lambda *a: Socket(b"error unknown hand \"middle\"")):
            with self.assertRaises(driver.DriverError):
                driver.send("connect middle")


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


# What SteamVR's startup logs said in the measured failures (Linux, 2026-11-29 and 2026-12-01).
LAUNCHER = ("[2026-11-29 20:15:09] steam-runtime-launch-client[3530228]: E: Unable to connect to any of the "
            "specified bus names (is steam-runtime-launcher-service running?)\n")
DRM_LEASE = ("Tue Dec 01 2026 22:34:57.081485 [Info] - Failed to start compositor: "
             "VRInitError_Compositor_CannotDRMLeaseDisplay\n")
NO_HMD = "Tue Dec 01 2026 22:39:06.680599 [Info] - VR_Init error, exiting: Hmd Not Found (108)\n"
COMPOSITOR_CONNECT = ("Tue Dec 01 2026 22:36:38.243537 [Info] - VR_Init error, exiting: "
                      "Shared IPC Compositor Connect Failed (306)\n")


class StartFailureHintTest(unittest.TestCase):
    folder = Path(tempfile.gettempdir()) / "logs"

    def test_each_sign_names_its_cause(self):
        cases = [({"vrstartup-linux.txt": LAUNCHER}, "Steam's runtime launcher service"),
                 ({"vrcompositor.txt": DRM_LEASE, "vrstartup.txt": COMPOSITOR_CONNECT}, "DRM lease"),
                 ({"vrstartup.txt": NO_HMD}, "no headset was found")]
        for texts, cause in cases:
            hint = driver.start_failure_hint(texts, self.folder)
            self.assertIn(cause, hint)
            self.assertNotIn(str(self.folder), hint)

    def test_the_launcher_service_comes_first(self):
        # Without the launcher service the compositor cannot start at all, whatever else follows.
        texts = {"vrstartup-linux.txt": LAUNCHER, "vrcompositor.txt": DRM_LEASE, "vrstartup.txt": NO_HMD}
        self.assertIn("signed in", driver.start_failure_hint(texts, self.folder))

    def test_without_a_known_sign_the_hint_names_the_log(self):
        hint = driver.start_failure_hint({"vrstartup.txt": COMPOSITOR_CONNECT}, self.folder)
        self.assertIn(str(self.folder / "vrstartup.txt"), hint)
        self.assertIn("not found", driver.start_failure_hint({}, None))

    def test_only_what_the_start_wrote_counts(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            # newline="": the logs are read as bytes, so Windows must not turn \n into \r\n here
            (folder / "vrstartup.txt").write_text(NO_HMD, newline="")  # an earlier start's failure
            (folder / "vrcompositor.txt").write_text(DRM_LEASE * 3, newline="")
            marks = driver.log_marks(folder)
            self.assertEqual(marks["vrstartup-linux.txt"], (0, None))  # not there yet
            with (folder / "vrstartup.txt").open("a", newline="") as f:
                f.write(COMPOSITOR_CONNECT)
            (folder / "vrcompositor.txt").write_text("started anew\n", newline="")  # shorter: a new log
            (folder / "vrstartup-linux.txt").write_text(LAUNCHER, newline="")
            texts = driver.written_since(folder, marks)
        self.assertEqual(texts, {"vrstartup.txt": COMPOSITOR_CONNECT, "vrcompositor.txt": "started anew\n",
                                 "vrstartup-linux.txt": LAUNCHER})
        self.assertEqual(driver.written_since(None, {}), {})

    def test_a_log_replaced_by_a_longer_one_is_read_from_its_start(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "vrstartup.txt").write_text(COMPOSITOR_CONNECT, newline="")
            marks = driver.log_marks(folder)
            # Another file takes the name (both exist at once, so it cannot reuse the inode).
            (folder / "new.txt").write_text(NO_HMD + COMPOSITOR_CONNECT * 2, newline="")
            os.replace(folder / "new.txt", folder / "vrstartup.txt")
            texts = driver.written_since(folder, marks)
        if marks["vrstartup.txt"][1] is None:
            self.skipTest("this file system gives no file identity")
        self.assertEqual(texts["vrstartup.txt"], NO_HMD + COMPOSITOR_CONNECT * 2)
        self.assertIn("no headset was found", driver.start_failure_hint(texts, folder))

    def test_a_long_log_is_read_from_its_end_and_other_entries_are_skipped(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(driver, "MAX_LOG_READ", len(NO_HMD)):
            folder = Path(root)
            (folder / "vrstartup.txt").write_text(COMPOSITOR_CONNECT + NO_HMD, newline="")
            (folder / "vrcompositor.txt").mkdir()  # not a plain file: left unread
            texts = driver.written_since(folder, {})
        self.assertEqual(texts, {"vrstartup.txt": NO_HMD})

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes in the file system are POSIX only")
    def test_a_pipe_in_place_of_a_log_does_not_block(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            os.mkfifo(folder / "vrstartup.txt")  # no writer: a plain open would wait for one
            self.assertEqual(driver.written_since(folder, {}), {})

    def test_a_failed_read_still_reports_the_failed_start(self):
        with mock.patch.object(host, "steam_launcher", lambda: ["steam"]), \
                mock.patch.object(driver, "startup_logs_folder", lambda: self.folder), \
                mock.patch.object(driver, "log_marks", lambda folder: {}), \
                mock.patch.object(driver, "written_since", side_effect=MemoryError), \
                mock.patch.object(driver, "_wait", lambda *a, **k: False), \
                mock.patch.object(driver, "quit_steamvr", lambda: None), \
                mock.patch.object(driver.time, "sleep", lambda s: None), \
                mock.patch("subprocess.Popen", lambda *a, **k: None):
            with self.assertRaises(driver.DriverError) as raised:
                driver.start_steamvr(timeout=1)
        self.assertIn(str(self.folder / "vrstartup.txt"), str(raised.exception))

    def test_a_stalled_or_failed_read_gives_the_default(self):
        release = threading.Event()
        try:
            started = time.monotonic()
            self.assertEqual(driver.best_effort(release.wait, "default", seconds=0.05), "default")
            self.assertLess(time.monotonic() - started, 2)
        finally:
            release.set()  # let the left-behind thread end
        self.assertEqual(driver.best_effort(lambda: 1 / 0, "default"), "default")
        self.assertEqual(driver.best_effort(lambda: "read", "default"), "read")

    def test_no_thread_to_be_had_gives_the_default(self):
        class NoThread:
            def __init__(self, **kwargs):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")

        with mock.patch.object(driver.threading, "Thread", NoThread):
            self.assertEqual(driver.best_effort(lambda: "read", "default"), "default")

    def test_a_first_start_still_finds_the_logs_folder(self):
        # Before SteamVR has written vrserver.txt, the folder comes from Steam's own folder.
        steam = Path(tempfile.gettempdir()) / "Steam"
        with mock.patch.object(steamvr_status, "steam_logs_folder", lambda: None), \
                mock.patch.object(host, "steam_root", lambda: steam):
            self.assertEqual(driver.startup_logs_folder(), steam / "logs")
        with mock.patch.object(steamvr_status, "steam_logs_folder", lambda: None), \
                mock.patch.object(host, "steam_root", lambda: None):
            self.assertIsNone(driver.startup_logs_folder())

    def test_a_failed_log_search_does_not_stop_the_start(self):
        launched = []
        with mock.patch.object(host, "steam_launcher", lambda: ["steam"]), \
                mock.patch.object(driver, "startup_logs_folder", side_effect=PermissionError), \
                mock.patch.object(driver, "_wait", lambda *a, **k: False), \
                mock.patch.object(driver, "quit_steamvr", lambda: None), \
                mock.patch.object(driver.time, "sleep", lambda s: None), \
                mock.patch("subprocess.Popen", lambda *a, **k: launched.append(a)):
            with self.assertRaises(driver.DriverError) as raised:
                driver.start_steamvr(timeout=1)
        self.assertEqual(len(launched), 2)
        self.assertIn("logs folder was not found", str(raised.exception))

    def test_steamvr_start_rejects_invalid_timeout_before_launch(self):
        with (mock.patch.object(lock, "steamvr", return_value=contextlib.nullcontext()),
              mock.patch("sergulath.core.settings.pending", return_value=[]),
              mock.patch.object(steamvr, "missing_processes", return_value=["vrserver.exe"]),
              mock.patch.object(steamvr, "background_client", contextlib.nullcontext),
              mock.patch.object(driver, "start_steamvr") as start):
            for timeout in ("-1", "nan", "inf", "-inf", "1e999"):
                with self.subTest(timeout=timeout):
                    code, out, err = _run(["steamvr", "start", f"--timeout={timeout}"])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--timeout", err)
                    start.assert_not_called()
            self.assertEqual(_run(["steamvr", "start", "--timeout=0"])[0], output.OK)
            start.assert_called_once_with(0.0)

    def test_a_start_that_does_not_stay_up_is_tried_again_and_then_reported(self):
        up, down = [], ["vrcompositor.exe"]
        for looks, launches, fails in (([up, up], 1, False), ([up, down, up, up], 2, False), ([up, down] * 2, 2, True)):
            with self.subTest(looks), \
                    mock.patch.object(host, "steam_launcher", lambda: ["steam"]), \
                    mock.patch.object(driver, "startup_logs_folder", lambda: self.folder), \
                    mock.patch.object(steamvr, "missing_processes", side_effect=looks), \
                    mock.patch.object(driver, "quit_steamvr") as quit_, \
                    mock.patch("time.sleep"), \
                    mock.patch("subprocess.Popen") as launch:
                with self.assertRaisesRegex(driver.DriverError, "vrstartup") if fails else contextlib.nullcontext():
                    driver.start_steamvr(timeout=0)
                self.assertEqual((launch.call_count, quit_.call_count), (launches, launches - 1))

    def test_steamvr_start_waits_until_steamvr_takes_clients(self):
        refused = steamvr.ClientRefused("it may still be starting")
        with mock.patch.object(lock, "steamvr", lambda command: contextlib.nullcontext()), \
                mock.patch("sergulath.core.settings.pending", return_value=[]), \
                mock.patch.object(steamvr, "missing_processes", return_value=["vrserver.exe"]), \
                mock.patch.object(driver, "start_steamvr"), \
                mock.patch("time.sleep") as sleep, \
                mock.patch.object(steamvr, "background_client") as client:
            client.side_effect = [refused, steamvr.SteamVRNotRunning("not yet"), contextlib.nullcontext()]
            self.assertEqual(_run(["steamvr", "start"])[:2], (output.OK, "SteamVR started\n"))
            self.assertEqual((client.call_count, sleep.call_count), (3, 2))
            client.side_effect = refused
            code, out, err = _run(["steamvr", "start", "--timeout=0"])
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn("took no client within 0 s: it may still be starting", err)

    def test_steamvr_start_exits_4_with_the_cause_on_stderr(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "vrstartup.txt").write_text(COMPOSITOR_CONNECT)

            def launch(*a, **k):  # each try of the start ends at Hmd Not Found
                with (folder / "vrstartup.txt").open("a") as f:
                    f.write(NO_HMD)

            with mock.patch.object(host, "steam_launcher", lambda: ["steam"]), \
                    mock.patch.object(driver, "startup_logs_folder", lambda: folder), \
                    mock.patch.object(driver, "_wait", lambda *a, **k: False), \
                    mock.patch.object(driver, "quit_steamvr", lambda: None), \
                    mock.patch.object(driver.time, "sleep", lambda s: None), \
                    mock.patch.object(steamvr, "missing_processes", lambda: ["vrserver.exe"]), \
                    mock.patch.object(lock, "steamvr", lambda command: contextlib.nullcontext()), \
                    mock.patch("subprocess.Popen", launch):
                code, out, err = _run(["steamvr", "start", "--timeout", "1"])
        self.assertEqual(code, output.FAILED)
        self.assertEqual(out, "")
        self.assertIn("SteamVR did not start within 1 s (2 attempts); no headset was found", err)


class CommandsTest(unittest.TestCase):
    def test_require_loaded_checks_both_registration_and_state_reply(self):
        for registered, loaded in itertools.product((False, True), repeat=2):
            failure = None if loaded else driver.DriverNotLoaded("no reply")
            with self.subTest(registered=registered, loaded=loaded), \
                    mock.patch.object(driver, "is_registered", return_value=registered), \
                    mock.patch.object(driver, "state", return_value={"version": "0.2.0"}, side_effect=failure):
                args = ["driver", "status", "--format", "json"]
                default, out, err = _run(args)
                self.assertEqual(default, output.OK if registered else output.NOT_MET, err)
                strict, report, err = _run([*args, "--require-loaded"])
                self.assertEqual(strict, output.OK if registered and loaded else output.NOT_MET, err)
                self.assertEqual(json.loads(report), json.loads(out))
                self.assertEqual(json.loads(report)["loaded"], loaded)

    def test_driver_status_preserves_partial_replies_without_guessing_input_state(self):
        reply = {"left": {"connected": "false", "buttons": {"trigger": "false", "grip": False,
                                                                     "menu": False, "system": False}},
                 "right": {"connected": True}, "hold_worn": "false"}
        with mock.patch.object(driver, "is_registered", return_value=True), \
                mock.patch.object(driver, "state", return_value=reply):
            args = ["driver", "status", "--require-loaded"]
            code, out, err = _run([*args, "--format", "json"])
            self.assertEqual(code, output.OK, err)
            self.assertEqual(json.loads(out)["controllers"], reply)
            code, out, err = _run(args)
            self.assertEqual(code, output.OK, err)
            self.assertIn("left: unknown", out)
            self.assertIn("right: connected", out)
            self.assertEqual(out.count("pressed unknown"), 2)
            self.assertNotIn("reported as worn", out)
            reply["right"]["buttons"] = {"trigger": False}
            self.assertEqual(_run(args)[1].count("pressed unknown"), 2)
            reply["right"]["buttons"].update(grip=True, menu=False, system=False)
            self.assertIn("pressed ['grip']", _run(args)[1])

    def test_driver_status_without_steamvr_says_not_loaded(self):
        with mock.patch.object(driver, "is_registered", lambda *a: False), \
                mock.patch.object(driver, "state", side_effect=driver.DriverNotLoaded("no")):
            code, out, _ = _run(["driver", "status", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertEqual((record["registered"], record["loaded"]), (False, False))

    def test_driver_status_does_not_report_malformed_state_as_loaded(self):
        for reply in ("", '{"left":', "null", "[]", "true", '"state"'):
            with self.subTest(reply=reply), mock.patch.object(driver, "is_registered", return_value=False), \
                    mock.patch.object(driver, "send", return_value=reply):
                with self.assertRaisesRegex(driver.DriverError, "driver state"):
                    driver.state()
                code, out, err = _run(["driver", "status", "--format", "json"])
                self.assertEqual(code, output.NOT_MET, err)
                record = json.loads(out)
                self.assertIs(record["loaded"], False)
                self.assertNotIn("controllers", record)

    def worn(self, state, replies):
        sent = []
        replies = iter(replies)
        with mock.patch.object(driver, "send", side_effect=lambda line: sent.append(line) or ""), \
                mock.patch.object(driver, "state", side_effect=lambda: {"worn_error": next(replies)}), \
                mock.patch.object(driver.time, "monotonic", side_effect=iter(range(100))), \
                mock.patch.object(driver.time, "sleep"), \
                mock.patch.object(lock, "steamvr", lambda command: contextlib.nullcontext()):
            code, _, err = _run(["driver", "worn", state])
        return code, sent, err

    def test_driver_worn_waits_until_steamvr_took_the_input(self):
        self.assertEqual(self.worn("on", [None, 0])[:2], (output.OK, ["worn hold"]))
        self.assertEqual(self.worn("off", [])[:2], (output.OK, ["worn release"]))

    def test_worn_releases_if_the_hold_acknowledgement_is_lost(self):
        with mock.patch.object(driver, "send", side_effect=[driver.DriverNotLoaded("lost"), ""]) as send:
            with self.assertRaises(driver.DriverNotLoaded):
                driver.hold_worn(True)
            self.assertEqual(send.call_args_list, [mock.call("worn hold"), mock.call("worn release")])

    def test_worn_releases_when_confirmation_fails_or_is_interrupted(self):
        for failure in (driver.DriverError("bad state"), driver.DriverNotLoaded("lost"), KeyboardInterrupt()):
            with self.subTest(failure=failure), mock.patch.object(driver, "send") as send, \
                    mock.patch.object(driver, "state", side_effect=failure):
                with self.assertRaises(type(failure)) as raised:
                    driver.hold_worn(True)
                self.assertIs(raised.exception, failure)
                self.assertEqual(send.call_args_list, [mock.call("worn hold"), mock.call("worn release")])

    def test_driver_worn_accepts_only_integer_zero_as_success(self):
        for invalid in (False, 0.0, "0"):
            with self.subTest(invalid=invalid):
                code, sent, err = self.worn("on", [invalid])
                self.assertEqual((code, sent), (output.FAILED, ["worn hold", "worn release"]))
                self.assertIn("invalid worn_error", err)

    def test_driver_worn_lets_go_when_steamvr_refuses_the_input(self):
        code, sent, err = self.worn("on", [None] + [4] * 9)
        self.assertEqual((code, sent), (output.FAILED, ["worn hold", "worn release"]))
        self.assertIn("input error 4", err)

    def test_driver_build_rejects_an_empty_target_dir(self):
        for option in (["--target-dir", ""], ["--target-dir="]):
            with self.subTest(option=option), \
                    mock.patch.object(driver, "build", return_value=Path("staged")) as build:
                code, out, err = _run(["driver", "build", *option])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--target-dir", err)
                build.assert_not_called()

    def test_driver_build_passes_on_a_given_or_omitted_target_dir(self):
        for option, target in (([], None), (["--target-dir", "custom"], "custom")):
            with self.subTest(option=option), \
                    mock.patch.object(driver, "build", return_value=Path("staged")) as build:
                self.assertEqual(_run(["driver", "build", *option])[0], output.OK)
                build.assert_called_once_with("cargo", None, target)

    def test_driver_build_rejects_a_space_only_target_dir_on_windows(self):
        for option in (["--target-dir", " "], ["--target-dir=   "]):
            with self.subTest(option=option), mock.patch.object(host, "WINDOWS", True), \
                    mock.patch.object(driver, "build", return_value=Path("staged")) as build:
                code, out, err = _run(["driver", "build", *option])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--target-dir", err)
                build.assert_not_called()

    def test_driver_build_passes_on_a_target_dir_the_platform_can_create(self):
        for windows, option, target in ((True, [], None),
                                        (True, ["--target-dir", " target"], " target"),
                                        (True, ["--target-dir", "\u3000"], "\u3000"),
                                        (False, ["--target-dir", " "], " ")):
            with self.subTest(windows=windows, option=option), mock.patch.object(host, "WINDOWS", windows), \
                    mock.patch.object(driver, "build", return_value=Path("staged")) as build:
                self.assertEqual(_run(["driver", "build", *option])[0], output.OK)
                build.assert_called_once_with("cargo", None, target)

    def test_driver_run_unregisters_even_when_the_command_fails(self):
        calls = []
        with mock.patch.object(driver, "is_registered", side_effect=[False, True]), \
                mock.patch.object(driver, "register", lambda *a: calls.append("register")), \
                mock.patch.object(driver, "unregister", lambda *a: calls.append("unregister")), \
                mock.patch("sergulath.core.host.run_attached", lambda *a, **k: 7):
            code, _, _ = _run(["driver", "run", "--", sys.executable])
        self.assertEqual(code, 7)
        self.assertEqual(calls, ["register", "unregister"])

    def restarted(self, argv, answers):
        """Run a driver command whose restarted SteamVR has the driver answer (or never): its result and what it did."""
        done = []
        registered = lambda *a: done.count("register") > done.count("unregister")
        reply = {} if answers else {"side_effect": driver.DriverNotLoaded("no answer")}
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(registration, "receipt", lambda: Path(folder) / "receipt.json"), \
                mock.patch.object(settings, "SNAPSHOTS", Path(folder)), \
                mock.patch.object(driver, "is_registered", registered), \
                mock.patch.object(driver, "require_supported"), \
                mock.patch.object(driver, "register", lambda *a: done.append("register")), \
                mock.patch.object(driver, "unregister", lambda *a: done.append("unregister")), \
                mock.patch.object(driver, "restart_steamvr", lambda: done.append("restart")), \
                mock.patch.object(driver, "send", return_value="{}", **reply), \
                mock.patch.object(driver.time, "monotonic", side_effect=itertools.count()), \
                mock.patch.object(driver.time, "sleep"), \
                mock.patch.object(lock, "steamvr", lambda command: contextlib.nullcontext()), \
                mock.patch("sergulath.core.host.run_attached", lambda *a, **k: done.append("command") or 7):
            code, out, err = _run(argv)
        return code, out, err, done

    def test_driver_register_with_restart_needs_the_driver_to_answer(self):
        code, out, _, done = self.restarted(["driver", "register", "--restart", "--format", "json"], answers=True)
        self.assertEqual((code, json.loads(out)["loaded"], done), (output.OK, True, ["register", "restart"]))
        code, out, err, done = self.restarted(["driver", "register", "--restart", "--format", "json"], answers=False)
        self.assertEqual((code, out, done), (output.FAILED, "", ["register", "restart"]))
        self.assertIn("does not answer", err)
        self.assertIn("still registered", err)
        self.assertIn("sergulath driver unregister --restart", err)

    def test_driver_register_without_restart_does_not_wait_for_the_driver(self):
        code, out, _, done = self.restarted(["driver", "register", "--format", "json"], answers=False)
        self.assertEqual((code, json.loads(out)["loaded"], done), (output.OK, False, ["register"]))

    def test_driver_run_with_restart_runs_the_command_only_with_the_driver(self):
        for options in ([], ["--strict-restore"]):
            with self.subTest(options=options):
                argv = ["driver", "run", "--restart", *options, "--", sys.executable]
                code, _, _, done = self.restarted(argv, answers=True)
                self.assertEqual((code, done), (7, ["register", "restart", "command", "unregister", "restart"]))
                code, _, err, done = self.restarted(argv, answers=False)
                self.assertEqual((code, done), (output.FAILED, ["register", "restart", "unregister", "restart"]))
                self.assertIn("does not answer", err)

    def test_driver_run_without_restart_leaves_loading_to_the_command(self):
        code, _, _, done = self.restarted(["driver", "run", "--", sys.executable], answers=False)
        self.assertEqual((code, done), (7, ["register", "command", "unregister"]))

    @mock.patch.object(host, "WINDOWS", True)  # pressing needs the Windows-only driver; mocked here
    def test_press_needs_a_button_the_profile_knows(self):
        for name in ("nothing", ""):
            with self.subTest(name=name):
                code, _, err = _run(["overlay", "press", "--overlay", "ASTAROT3", "--button", name])
                self.assertEqual(code, output.USAGE, err)
                self.assertIn("log", err)

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_accepts_profile_and_json_on_either_side_of_press(self):
        from sergulath.core import press

        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder) / "custom.toml"
            profile.write_text("[buttons.APP]\nopen = [0.2, 0.7]\n", encoding="utf-8")
            options = ["--profile", str(profile), "--format", "json"]
            result = press.PressResult("APP", "right", [0.2, 0.7])
            for before, after in ((options, []), ([], options), (["--profile", "astarot", "--format", "text"], options)):
                with self.subTest(before=before, after=after), \
                        mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(object())), \
                        mock.patch.object(press, "press", return_value=result):
                    code, out, err = _run(["overlay", *before, "press", *after, "--overlay", "APP",
                                           "--button", "open", "--dry-run"])
                    self.assertEqual(code, output.NOT_MET, err)
                    self.assertEqual(json.loads(out)["button"], "open")

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_reports_the_hit_and_exits_1_without_one(self):
        from sergulath.core import press

        result = press.PressResult("ASTAROT3", "right", [0.58, 0.5], target_m=[0, 1, 0], controller_m=[0, 1, 0.12])

        @contextlib.contextmanager
        def client():
            yield object()

        with mock.patch.object(steamvr, "background_client", client), \
                mock.patch.object(press, "press", lambda *a, **k: result):
            code, out, _ = _run(["overlay", "press", "--overlay", "ASTAROT3", "--button", "log", "--dry-run"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("does not hit", out)

    @mock.patch.object(host, "WINDOWS", True)
    def test_require_on_target_checks_the_spot_only_in_a_dry_run(self):
        from sergulath.core import press

        args = ["overlay", "press", "--overlay", "ASTAROT3", "--button", "log"]
        with mock.patch.object(steamvr, "background_client") as client, mock.patch.object(press, "press") as aim:
            code, _, err = _run([*args, "--require-on-target"])
            self.assertEqual(code, output.USAGE)
            self.assertIn("--dry-run", err)
            client.assert_not_called()
            aim.assert_not_called()
            args.append("--dry-run")
            result = press.PressResult("ASTAROT3", "right", [0.58, 0.5], hit=True)
            aim.return_value = result
            self.assertEqual(_run(args)[0], output.OK)
            args.append("--require-on-target")
            code, out, _ = _run(args)
            self.assertEqual(code, output.NOT_MET)
            self.assertIn("outside the requested spot", out)
            for matched in (False, True):
                result.on_target = matched
                code, out, _ = _run([*args, "--format", "json"])
                self.assertEqual(code, output.OK if matched else output.NOT_MET)
                self.assertIs(json.loads(out)["on_target"], matched)
                self.assertTrue(aim.call_args.kwargs["dry_run"])

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_rejects_invalid_distance_or_timing_before_steamvr(self):
        cases = [(option, value) for option in ("--distance", "--hold")
                 for value in ("0", "-1", "nan", "inf", "-inf", "1e999")]
        cases += [("--hover", value) for value in ("-1", "nan", "inf", "-inf", "1e999")]
        for option, value in cases:
            for extra in ([], ["--dry-run"]):
                with self.subTest(option=option, value=value, extra=extra), \
                        mock.patch.object(steamvr, "background_client",
                                          return_value=contextlib.nullcontext(object())) as client:
                    code, out, err = _run(["overlay", "press", "--overlay", "ASTAROT3", "--at", "0.5", "0.5",
                                           f"{option}={value}", *extra])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn(option, err)
                    client.assert_not_called()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_rejects_malformed_button_coordinates_before_steamvr(self):
        spots = ("[-0.1, 0]", "[0, 1.1]", "[nan, 0]", "[0, inf]", "[true, 0]", "[0, false]", '["x", 0]',
                 "[]", "[0]", "[0, 0, 0]", "1", '"01"', "{u = 0, v = 0}")
        for spot in spots:
            with self.subTest(spot=spot), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(steamvr, "background_client",
                                      side_effect=RuntimeError("SteamVR reached")) as client:
                profile = Path(d) / "app.toml"
                profile.write_text(f"[buttons.TEST]\nspot = {spot}\n", encoding="utf-8")
                code, out, err = _run(["overlay", "press", "--profile", str(profile), "--overlay", "TEST",
                                       "--button", "spot"])
                self.assertEqual(code, output.USAGE, err)
                self.assertEqual(out, "")
                self.assertIn("spot", err)
                client.assert_not_called()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_rejects_malformed_profile_fields_before_steamvr(self):
        for field, text in (
            ("holders.TEST", '[holders]\nTEST = "Left"'),
            ("holders.TEST", '[holders]\nTEST = ""'),
            ("holders", "holders = 3"),
            ("laser.pitch_up_deg", "[laser]\npitch_up_deg = nan"),
            ("laser.pitch_up_deg", '[laser]\npitch_up_deg = "up"'),
            ("laser", "laser = 3"),
            ("button_bounds.TEST.spot", "[button_bounds.TEST]\nspot = [0.4, 0.6]"),
            ("button_bounds.TEST.spot", "[button_bounds.TEST]\nspot = [0.1, 0.1, 0.2, 0.2]"),
        ):
            for extra in ([], ["--dry-run"]):
                with self.subTest(text=text, extra=extra), tempfile.TemporaryDirectory() as d, \
                        mock.patch.object(steamvr, "background_client",
                                          side_effect=RuntimeError("SteamVR reached")) as client:
                    profile = Path(d) / "app.toml"
                    profile.write_text(f"{text}\n[buttons.TEST]\nspot = [0.5, 0.5]\n", encoding="utf-8")
                    code, out, err = _run(["overlay", "press", "--profile", str(profile), "--overlay", "TEST",
                                           "--button", "spot", *extra])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn(field, err)
                    client.assert_not_called()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_distinguishes_dots_in_overlay_and_button_names(self):
        from sergulath.core import press

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(steamvr, "background_client"), \
                mock.patch.object(press, "press", return_value=press.PressResult("panel.left", "right", [0.5, 0.5], hit=True)) as aim:
            profile = Path(folder) / "app.toml"
            profile.write_text('[buttons."panel.left"]\nconfirm = [0.5, 0.5]\n'
                               '[buttons.panel]\n"left.confirm" = [2, 0]\n', encoding="utf-8")
            args = ["overlay", "press", "--profile", str(profile), "--dry-run", "--overlay"]
            self.assertEqual(_run([*args, "panel.left", "--button", "confirm"])[0], output.OK)
            self.assertEqual(_run([*args, "panel", "--button", "left.confirm"])[0], output.USAGE)
            aim.assert_called_once()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_ignores_mistakes_in_fields_it_does_not_read(self):
        from sergulath.core import press

        result = press.PressResult("TEST", "right", [0.5, 0.5], hit=True)
        text = ('[holders]\nOTHER = "Left"\n[buttons.OTHER]\nspot = 3\n[buttons.TEST]\nspot = [0.5, 0.5]\nbad = [2, 0]\n'
                "[button_bounds.TEST]\nbad = 3\nunknown = [0, 0, 1, 1]\n")
        for spot in (["--button", "spot"], ["--at", "0.5", "0.5"]):
            with self.subTest(spot=spot), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(object())), \
                    mock.patch.object(press, "press", return_value=result):
                profile = Path(d) / "app.toml"
                profile.write_text(text, encoding="utf-8")
                code, _, err = _run(["overlay", "press", "--profile", str(profile), "--overlay", "TEST", *spot, "--dry-run"])
                self.assertEqual(code, output.OK, err)

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_accepts_button_coordinates_up_to_the_edges(self):
        from sergulath.core import press

        result = press.PressResult("TEST", "right", [0, 0], hit=True)
        for spot, expected in (("[0, 1]", (0, 1)), ("[1.0, 0.0]", (1, 0)), ("[0.3, 0.8]", (0.3, 0.8))):
            with self.subTest(spot=spot), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(steamvr, "background_client",
                                      return_value=contextlib.nullcontext(object())), \
                    mock.patch.object(press, "press", return_value=result) as pressed:
                profile = Path(d) / "app.toml"
                profile.write_text(f"[buttons.TEST]\nspot = {spot}\nunused = [2, 0]\n", encoding="utf-8")
                code, _, err = _run(["overlay", "press", "--profile", str(profile), "--overlay", "TEST",
                                     "--button", "spot", "--dry-run"])
                self.assertEqual(code, output.OK, err)
                self.assertEqual(pressed.call_args.args[2:4], expected)

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_rejects_invalid_coordinates_before_steamvr(self):
        for u, v in (("-0.1", "0"), ("0", "1.1"), ("nan", "0"), ("0", "inf")):
            with self.subTest(u=u, v=v), mock.patch.object(steamvr, "background_client") as client:
                code, out, err = _run(["overlay", "press", "--overlay", "ASTAROT3", "--at", u, v])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")
                self.assertIn("--at", err)
                client.assert_not_called()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_rejects_a_blank_overlay_key_before_steamvr(self):
        for key in ("", "  ", "\t"):
            for extra in ([], ["--dry-run"]):
                with self.subTest(key=key, extra=extra), \
                        mock.patch.object(steamvr, "background_client",
                                          side_effect=RuntimeError("connected")) as client:
                    code, out, err = _run(["overlay", "press", "--overlay", key, "--at", "0.5", "0.5", *extra])
                    self.assertEqual(code, output.USAGE, err)
                    self.assertEqual(out, "")
                    self.assertIn("--overlay", err)
                    client.assert_not_called()

    @mock.patch.object(host, "WINDOWS", True)
    def test_press_accepts_zero_hover_and_positive_hold(self):
        from sergulath.core import press

        result = press.PressResult("ASTAROT3", "right", [0.5, 0.5], hit=True, pressed=True)
        with mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(object())) as client, \
                mock.patch.object(press, "press", return_value=result) as pressed:
            code, _, _ = _run(["overlay", "press", "--overlay", "ASTAROT3", "--at", "0.5", "0.5",
                               "--hold", "0.001", "--hover", "0"])
        self.assertEqual(code, output.OK)
        client.assert_called_once()
        self.assertEqual((pressed.call_args.kwargs["hold_s"], pressed.call_args.kwargs["hover_s"]), (0.001, 0))

    def test_replace_file_uses_unique_temporary_names_for_concurrent_writes(self):
        import threading

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            a, b = root / "state.json", root / "state.txt"
            seen, errors = [], []
            barrier = threading.Barrier(2, timeout=2.0)
            orig_write = Path.write_text

            def tracked(path, *args, **kwargs):
                seen.append(path.name)
                try:
                    barrier.wait()
                except threading.BrokenBarrierError:
                    pass
                return orig_write(path, *args, **kwargs)

            def worker(path, content):
                try:
                    driver.replace_file(path, content)
                except Exception as exc:
                    errors.append(exc)

            with mock.patch.object(Path, "write_text", tracked):
                threads = [threading.Thread(target=worker, args=(a, "AAA")),
                           threading.Thread(target=worker, args=(b, "BBB"))]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(set(seen)), 2)
            self.assertEqual(a.read_text(encoding="utf-8"), "AAA")
            self.assertEqual(b.read_text(encoding="utf-8"), "BBB")
            self.assertEqual(list(root.glob("*.sergulath-tmp")), [])
            with mock.patch.object(Path, "replace", side_effect=PermissionError("locked")):
                with self.assertRaisesRegex(RuntimeError, "cannot write"):
                    driver.replace_file(a, "CCC")
            self.assertEqual(list(root.glob("*.sergulath-tmp")), [])


if __name__ == "__main__":
    unittest.main()
