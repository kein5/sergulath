"""The virtual headset command and the hand placement for a wrist overlay, without SteamVR."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output
from sergulath.commands import hmd
from sergulath.core import aim, chaperone, driver, host, placement, settings


def close(a, b):
    return all(abs(x - y) < 1e-6 for x, y in zip(a, b))


class PlacementForShowingTest(unittest.TestCase):
    def test_the_overlay_ends_up_facing_the_viewer(self):
        relative = aim.from_quaternion([-0.06, -0.07, 0.25], [0.8, 0.2, -0.4, 0.4])
        wanted = aim.facing([0.0, -0.1, -0.45], [0.0, 0.0, 0.0])
        holder = aim.holder_for(relative, wanted)
        result = placement.multiply(holder, relative)
        self.assertTrue(close(sum(result, []), sum(wanted, [])))
        # Its front (+z) points back at the viewer.
        to_viewer = [-c for c in aim.axis(result, 3)]
        length = sum(c * c for c in to_viewer) ** 0.5
        self.assertTrue(close(aim.axis(result, 2), [c / length for c in to_viewer]))


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class HmdCommandTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(driver, "is_registered", return_value=False))
        self.enterContext(mock.patch.object(chaperone, "chaperone_file", return_value=Path("no-play-area")))

    def test_invalid_window_size_does_not_stop_steamvr(self):
        for action, command in (("on", []), ("run", ["--", "unused"])):
            for width, height in (("0", "270"), ("480", "-1")):
                with (self.subTest(action=action, width=width, height=height),
                      mock.patch.object(settings, "latest_snapshot", return_value=None),
                      mock.patch.object(settings, "read", return_value={}),
                      mock.patch.object(hmd.steamvr, "running_processes", return_value=set()),
                      mock.patch.object(driver, "quit_steamvr", side_effect=RuntimeError("stop")) as stop):
                    code, _, err = _run(["hmd", action, "--window", "0", "0", width, height, *command])
                    stop.assert_not_called()
                    self.assertEqual(code, output.USAGE)
                    self.assertIn("--window", err)

    def test_snapshot_failure_restarts_only_a_running_server(self):
        for running in (set(), {"vrserver.exe"}):
            with (mock.patch.object(settings, "latest_snapshot", return_value=None),
                  mock.patch.object(settings, "read", return_value={}),
                  mock.patch.object(settings, "settings_file", return_value=Path("mock")),
                  mock.patch.object(settings, "apply", side_effect=PermissionError("snapshot")),
                  mock.patch.object(hmd.steamvr, "running_processes", side_effect=[running, set()]),
                  mock.patch.object(driver, "quit_steamvr") as stop,
                  mock.patch.object(driver, "start_steamvr") as start):
                with self.assertRaisesRegex(PermissionError, "snapshot"):
                    hmd.switch_on([0, 0, 480, 270], with_driver=False)
                stop.assert_called_once()
                self.assertEqual(start.call_count, int(bool(running)))

    def test_interrupt_during_shutdown_finishes_stop_before_restarting(self):
        with (mock.patch.object(settings, "latest_snapshot", return_value=None),
              mock.patch.object(settings, "read", return_value={}),
              mock.patch.object(hmd.steamvr, "running_processes", return_value={"vrserver.exe"}),
              mock.patch.object(driver, "quit_steamvr", side_effect=[KeyboardInterrupt, None]) as stop,
              mock.patch.object(driver, "start_steamvr") as start,
              mock.patch.object(hmd, "switch_off") as off):
            code, _, _ = _run(["hmd", "run", "--", sys.executable])
            self.assertEqual(code, output.FAILED)
            self.assertEqual(stop.call_count, 2)
            start.assert_called_once()
            off.assert_not_called()

    def test_on_sets_the_null_driver_and_off_restores_exactly(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            file = root / "steamvr.vrsettings"
            file.write_text(json.dumps({"steamvr": {"mirrorViewEye": 0}}))
            chap = root / "chaperone_info.vrchap"
            frame_universe = {"universeID": "424242", "play_area": [3, 3]}
            chap_text = json.dumps({"jsonid": "chaperone_info", "universes": [frame_universe], "version": 5})
            chap.write_text(chap_text)
            calls = []
            with mock.patch.object(settings, "SNAPSHOTS", root / "snapshots"), \
                    mock.patch.object(settings, "settings_file", lambda: file), \
                    mock.patch.object(chaperone, "chaperone_file", lambda: chap), \
                    mock.patch.object(chaperone, "UNIVERSE_SNAPSHOTS", root / "chaperone"), \
                    mock.patch.object(hmd.steamvr, "running_processes", return_value=set()), \
                    mock.patch.object(driver, "quit_steamvr", lambda: calls.append("quit")), \
                    mock.patch.object(driver, "start_steamvr", lambda: calls.append("start")), \
                    mock.patch.object(driver, "register", lambda: calls.append("register")), \
                    mock.patch.object(driver, "wait_loaded", lambda: calls.append("loaded")), \
                    mock.patch.object(driver, "is_registered", side_effect=[False, False, True]), \
                    mock.patch.object(driver, "unregister", lambda: calls.append("unregister")), \
                    mock.patch.object(host, "WINDOWS", True):  # the driver DLL is Windows-only; mocked here
                token = "a" * 32
                with mock.patch.dict(hmd.os.environ, SERGULATH_HMD_TOKEN=token):
                    hmd.switch_on([0, 0, 480, 270], with_driver=True)
                owned = settings.latest_snapshot(label=f"{token}-hmd")
                self.assertIsNotNone(owned)
                self.assertEqual(settings.latest_snapshot(label="hmd"), owned)
                data = json.loads(file.read_text())
                self.assertEqual(data["steamvr"]["forcedDriver"], "null")
                self.assertIs(data["driver_null"]["enable"], True)
                self.assertEqual(calls, ["quit", "register", "start", "loaded"])
                # The null headset's universe has a standing play area, so Room Setup does not open.
                ids = [u["universeID"] for u in json.loads(chap.read_text())["universes"]]
                self.assertEqual(ids, ["424242", chaperone.NULL_UNIVERSE])
                with self.assertRaises(RuntimeError):
                    hmd.switch_on([0, 0, 480, 270], with_driver=False)  # a snapshot is pending
                _, universes = hmd.switch_off()
                self.assertEqual(json.loads(file.read_text()), {"steamvr": {"mirrorViewEye": 0}})
                self.assertEqual(json.loads(chap.read_text())["universes"], [frame_universe])
                self.assertEqual(universes, [{"universe": "2", "removed": True, "file_removed": False}])
                self.assertEqual(calls[-3:], ["quit", "unregister", "start"])

    def test_suite_off_refuses_replacement_before_stopping_steamvr(self):
        with (mock.patch.dict(hmd.os.environ, SERGULATH_EXPECTED_HMD="ours-hmd.json"),
              mock.patch.object(settings, "latest_snapshot", return_value=Path("other-hmd.json")),
              mock.patch.object(driver, "quit_steamvr") as stop):
            with self.assertRaisesRegex(RuntimeError, "another session"):
                hmd.switch_off()
            stop.assert_not_called()

    def test_suite_off_stops_before_reloading_an_unverified_legacy_registration(self):
        with (tempfile.TemporaryDirectory() as folder,
              mock.patch.object(settings, "SNAPSHOTS", Path(folder)),
              mock.patch.dict(hmd.os.environ, SERGULATH_EXPECTED_HMD="ours-hmd.json"),
              mock.patch.object(chaperone, "universe_pending", return_value=[]),
              mock.patch.object(driver, "quit_steamvr"),
              mock.patch.object(driver, "is_registered", return_value=True),
              mock.patch.object(driver, "unregister") as unregister,
              mock.patch.object(driver, "start_steamvr") as start,
              mock.patch.object(hmd.lock, "unhold")):
            (Path(folder) / "ours-hmd.restored.json").touch()
            with self.assertRaisesRegex(RuntimeError, "SteamVR remains stopped"):
                hmd.switch_off()
            unregister.assert_not_called()
            start.assert_not_called()

    def test_a_universe_that_was_there_is_left_alone(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            chap = root / "chaperone_info.vrchap"
            own = {"universeID": "2", "play_area": [4, 5], "standing": {"translation": [1, 0, 0], "yaw": 90}}
            chap.write_text(json.dumps({"universes": [own]}))
            before = chap.read_text()
            snap = chaperone.ensure_universe("2", path=chap, snapshot_dir=root / "s")
            self.assertEqual(chap.read_text(), before)
            self.assertEqual(chaperone.restore_universe(snap)["removed"], False)
            self.assertEqual(chap.read_text(), before)
            self.assertTrue(snap.with_name(snap.stem + ".restored.json").is_file())

    def test_no_file_before_means_no_file_after(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            chap = root / "chaperone_info.vrchap"
            snap = chaperone.ensure_universe("2", path=chap, snapshot_dir=root / "s")
            universe = json.loads(chap.read_text())["universes"][0]
            self.assertEqual(universe["play_area"], [2.0, 2.0])
            self.assertEqual(len(universe["collision_bounds"]), 4)
            self.assertEqual(chaperone.restore_universe(snap), {"universe": "2", "removed": True, "file_removed": True})
            self.assertFalse(chap.exists())

    def test_run_does_not_repeat_recovery_before_snapshot(self):
        for pending in (None, Path("partial-hmd.json")):
            with (mock.patch.object(settings, "latest_snapshot", side_effect=[None, pending]),
                  mock.patch.object(hmd, "switch_on", side_effect=PermissionError("setup")),
                  mock.patch.object(hmd, "switch_off") as off):
                code, _, _ = _run(["hmd", "run", "--", sys.executable])
                self.assertEqual(code, output.FAILED)
                self.assertEqual(off.call_count, int(pending is not None))

    def test_run_restores_even_when_the_command_fails(self):
        calls = []
        with mock.patch.object(settings, "latest_snapshot", lambda **k: None), \
                mock.patch.object(hmd, "switch_on", lambda *a, **kw: calls.append("on") or Path("x-hmd.json")), \
                mock.patch.object(hmd, "switch_off", lambda **kw: calls.append("off")), \
                mock.patch("subprocess.run", lambda *a, **k: SimpleNamespace(returncode=5)):
            code, _, _ = _run(["hmd", "run", "--", sys.executable])
        self.assertEqual(code, 5)
        self.assertEqual(calls, ["on", "off"])

    def test_run_refuses_while_a_snapshot_is_pending(self):
        with mock.patch.object(settings, "latest_snapshot", lambda **k: Path("x-hmd.json")):
            code, _, err = _run(["hmd", "run", "--", sys.executable])
        self.assertEqual(code, output.FAILED)
        self.assertIn("hmd off", err)


class HeadsetStatusTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(settings, "latest_snapshot", return_value=None))
        self.enterContext(mock.patch.object(settings, "read", return_value={}))
        self.enterContext(mock.patch.object(chaperone, "universe_pending", return_value=[Path("old"), Path("latest")]))
        self.steam = self.enterContext(mock.patch.object(hmd, "steamvr"))
        self.steam.missing_processes.return_value = []
        self.vr = self.steam.background_client.return_value.__enter__.return_value
        self.system = self.vr.VRSystem.return_value

    def test_stopped_runtime_reports_pending_snapshot_without_connecting(self):
        self.steam.missing_processes.return_value = ["vrserver.exe"]
        code, out, _ = _run(["hmd", "status", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertIsNone(record["forced_driver"])
        self.assertEqual(record["pending_chaperone_snapshot"], "latest")
        self.steam.background_client.assert_not_called()

    def test_disconnected_headset_skips_properties(self):
        self.system.isTrackedDeviceConnected.return_value = False
        self.assertEqual(_run(["hmd", "status"])[0], output.NOT_MET)
        self.system.getStringTrackedDeviceProperty.assert_not_called()

    def test_virtual_headset_without_universe_still_reports_calibration(self):
        self.system.getStringTrackedDeviceProperty.return_value = "null"
        self.system.getUint64TrackedDeviceProperty.side_effect = RuntimeError("unavailable")
        self.vr.VRChaperone.return_value.getCalibrationState.return_value = 9999
        code, out, _ = _run(["hmd", "status", "--format", "json"])
        self.assertEqual(code, output.OK)
        record = json.loads(out)
        self.assertEqual((record["universe"], record["calibration"]), (None, "9999"))


if __name__ == "__main__":
    unittest.main()
