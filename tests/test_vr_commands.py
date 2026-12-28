"""Controller and play-area commands without a runtime, driver or SteamVR files."""

import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import output
from sergulath.commands import chaperone, controller
from sergulath.core import driver, lock, steamvr
from sergulath.core.chaperone import State, load_snapshot, same_areas
from tests.test_cli import _run


class ControllerTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(lock, "state_dir", return_value=Path(root)))
        self.driver = self.enterContext(mock.patch.object(controller, "driver"))
        self.clock = self.enterContext(mock.patch.object(controller, "time"))
        self.vr = mock.Mock()
        self.enterContext(mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(self.vr)))

    def test_state_requires_only_the_requested_hands_without_sending_input(self):
        record = {"left": {"connected": True}, "right": {"connected": False}}
        self.driver.state.return_value = record
        for hands, flag, expected in (([], False, 0), (["left"], False, 0), (["right"], False, 1),
                                      (["left", "right"], False, 1), (["left", "right"], True, 0),
                                      (["right"], "false", 1), (["right"], 1, 1)):
            with self.subTest(hands=hands, flag=flag):
                record["right"]["connected"] = flag
                options = [arg for hand in hands for arg in ("--require-connected", hand)]
                code, out, err = _run(["controller", "state", *options, "--format", "json"])
                self.assertEqual(code, expected, err)
                self.assertEqual(json.loads(out), record)
        self.driver.send.assert_not_called()
        steamvr.background_client.assert_not_called()

    def test_required_hand_missing_from_reply_is_unmet_and_preserves_the_reply(self):
        self.driver.DriverError = driver.DriverError
        record = {"left": {"connected": True}}
        self.driver.state.return_value = record
        args = ["controller", "state"]
        for hand, expected in (("left", output.OK), ("right", output.NOT_MET)):
            code, out, err = _run([*args, "--require-connected", hand, "--format", "json"])
            self.assertEqual(code, expected, err)
            self.assertEqual(json.loads(out), record)
        code, out, err = _run([*args, "--require-connected", "left", "--require-connected", "right"])
        self.assertEqual(code, output.NOT_MET, err)
        self.assertIn("right: unknown", out)
        self.assertEqual(_run(args)[0], output.FAILED)

    def test_dashboard_status_does_not_require_a_driver_or_click(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.return_value = True
        self.vr.VRSystem.return_value.isInputAvailable.return_value = False
        self.clock.monotonic.side_effect = [0, 3]
        code, out, _ = _run(["controller", "dashboard", "status", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(json.loads(out), {"open_before": True, "open": True, "apps_get_input": False})
        self.assertEqual(self.driver.mock_calls, [])

    def test_close_toggles_once_and_waits_for_input(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.side_effect = [True, True, False]
        self.vr.VRSystem.return_value.isInputAvailable.side_effect = [False, True]
        self.driver.state.return_value = {"left": {"connected": True, "buttons": {"system": False}}}
        self.clock.monotonic.return_value = 1
        code, out, _ = _run(["controller", "dashboard", "close", "--hand", "left", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertEqual(json.loads(out), {"open_before": True, "open": False, "apps_get_input": True})
        self.driver.send.assert_called_once_with("connect left")
        self.driver.click.assert_called_once_with("left", "system", 0.2)

    def test_require_input_already_closed_waits_without_clicking(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.return_value = False
        self.vr.VRSystem.return_value.isInputAvailable.side_effect = [False, True]
        self.clock.monotonic.return_value = 0
        code, out, _ = _run(["controller", "dashboard", "close", "--require-input", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"open_before": False, "open": False, "apps_get_input": True})
        self.driver.send.assert_not_called()
        self.driver.click.assert_not_called()

    def test_require_input_waits_for_delayed_close(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.side_effect = [True, True, False]
        self.vr.VRSystem.return_value.isInputAvailable.side_effect = [True, True]
        self.driver.state.return_value = {"right": {"connected": True, "buttons": {"system": False}}}
        self.clock.monotonic.return_value = 0
        code, out, _ = _run(["controller", "dashboard", "close", "--require-input", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"open_before": True, "open": False, "apps_get_input": True})
        self.driver.click.assert_called_once_with("right", "system", 0.2)

    def test_require_input_reopened_when_input_returns(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.side_effect = [True, False, True]
        self.vr.VRSystem.return_value.isInputAvailable.side_effect = [False, True]
        self.driver.state.return_value = {"right": {"connected": True, "buttons": {"system": False}}}
        self.clock.monotonic.side_effect = [0, 0, 0.2, 0.2, 3]
        code, out, _ = _run(["controller", "dashboard", "close", "--require-input", "--format", "json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"open_before": True, "open": True, "apps_get_input": True})
        self.driver.click.assert_called_once_with("right", "system", 0.2)

    def test_input_timeout_only_fails_with_require_input(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.return_value = False
        self.vr.VRSystem.return_value.isInputAvailable.return_value = False
        for flags, expected in (([], 0), (["--require-input"], 1)):
            with self.subTest(flags=flags):
                self.clock.monotonic.side_effect = [0, 3]
                code, out, _ = _run(["controller", "dashboard", "close", *flags, "--format", "json"])
                self.assertEqual(code, expected)
                self.assertEqual(json.loads(out), {"open_before": False, "open": False, "apps_get_input": False})

    def test_require_input_poll_finishing_after_deadline_fails(self):
        self.vr.IVROverlay.return_value.isDashboardVisible.return_value = False
        self.vr.VRSystem.return_value.isInputAvailable.return_value = True
        self.clock.monotonic.side_effect = [0, 3.1]
        self.assertEqual(_run(["controller", "dashboard", "close", "--require-input"])[0], 1)

    def test_require_input_rejects_status(self):
        self.assertEqual(_run(["controller", "dashboard", "status", "--require-input"])[0], 2)
        steamvr.background_client.assert_not_called()

    def test_invalid_click_hold_never_reaches_the_driver(self):
        for hold in ("-1", "nan", "inf", "-inf", "1e999"):
            with self.subTest(hold=hold):
                code, out, err = _run(["controller", "button", "--hand", "left", "--button", "trigger",
                                       f"--hold={hold}"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--hold", err)
                self.assertEqual(self.driver.mock_calls, [])

    def test_zero_hold_still_clicks(self):
        self.driver.state.return_value = {"left": {"connected": True, "buttons": {"trigger": False}}}
        code, _, _ = _run(["controller", "button", "--hand", "left", "--button", "trigger", "--hold=0"])
        self.assertEqual(code, output.OK)
        self.driver.click.assert_called_once_with("left", "trigger", 0)

    def test_press_requires_boolean_driver_flags_but_release_needs_no_state(self):
        self.driver.DriverError = driver.DriverError
        button = ["controller", "button", "--hand", "left", "--button", "trigger", "--state"]
        for flag in ("false", 1, None):
            self.driver.state.return_value = {"left": {"connected": flag, "buttons": {"trigger": False}}}
            for state in ("click", "down"):
                with self.subTest(flag=flag, state=state):
                    code, out, err = _run([*button, state])
                    self.assertEqual((code, out), (output.FAILED, ""))
                    self.assertIn("invalid connection state", err)
        for buttons in (None, {}, {"trigger": 0}, {"trigger": None}, {"trigger": "false"}):
            with self.subTest(buttons=buttons):
                self.driver.state.return_value = {"left": {"connected": True, "buttons": buttons}}
                code, out, err = _run([*button, "click"])
                self.assertEqual((code, out), (output.FAILED, ""))
                self.assertIn("invalid button state", err)
        self.driver.click.assert_not_called()
        self.driver.send.assert_not_called()
        self.driver.state.reset_mock()
        self.assertEqual(_run([*button, "up"])[0], output.OK)
        self.driver.state.assert_not_called()
        self.driver.send.assert_called_once_with("button left trigger 0")

    def test_down_and_up_are_single_transitions(self):
        self.driver.state.return_value = {"right": {"connected": True}}
        for state in ("down", "up"):
            code, _, _ = _run(["controller", "button", "--hand", "right", "--button", "menu", "--state", state])
            self.assertEqual(code, output.OK)
        self.assertEqual(self.driver.send.call_args_list, [mock.call("button right menu 1"), mock.call("button right menu 0")])

    def test_a_button_on_an_unconnected_controller_is_refused_but_can_be_let_go(self):
        self.driver.DriverError = driver.DriverError
        self.driver.state.return_value = {"left": {"connected": False, "buttons": {"trigger": False}}}
        button = ["controller", "button", "--hand", "left", "--button", "trigger", "--state"]
        for state in ("click", "down"):
            with self.subTest(state=state):
                code, out, err = _run([*button, state])
                self.assertEqual((code, out), (output.FAILED, ""))
                self.assertIn("sergulath controller connect --hand left", err)
        self.driver.click.assert_not_called()
        self.driver.send.assert_not_called()
        self.assertEqual(_run([*button, "up"])[0], output.OK)
        self.driver.send.assert_called_once_with("button left trigger 0")

    def test_pose_rejects_nonfinite_position_before_connecting(self):
        self.driver.read_pose.return_value = None
        for xyz in (("nan", "0", "2"), ("1", "inf", "2"), ("1", "0", "1e999")):
            with self.subTest(position=xyz):
                code, _, err = _run(["controller", "pose", "--hand", "left", "--position", *xyz])
                self.assertEqual(code, output.USAGE)
                self.assertIn("--position", err)
        steamvr.background_client.assert_not_called()
        self.driver.set_pose.assert_not_called()

    def test_rotation_turns_the_same_way_at_any_length(self):
        self.driver.read_pose.return_value = controller.aim.IDENTITY
        for length in ("0.7", "0.5", "3", "0.70710678", "1.5e308", "5e-324"):  # a quarter turn about x: -z ends up pointing up
            with self.subTest(length=length):
                code, _, _ = _run(["controller", "pose", "--hand", "left", "--position", "1", "2", "3",
                                   "--rotation", length, length, "0", "0"])
                self.assertEqual(code, output.OK)
                standing = self.driver.set_pose.call_args.args[2]
                for got, wanted in [(controller.aim.axis(standing, 2), [0, -1, 0]), (controller.aim.axis(standing, 3), [1, 2, 3])]:
                    for a, b in zip(got, wanted, strict=True):
                        self.assertAlmostEqual(a, b)

    def test_pose_rejects_numbers_that_name_no_pose_before_connecting(self):
        at = ["--position", "1", "2", "3"]
        for option in (["--rotation", "0", "0", "0", "0"], ["--rotation", "nan", "0", "0", "1"], ["--rotation", "1", "0", "0", "inf"],
                       ["--look-at", "nan", "0", "0"], ["--look-at", "0", "0", "1e999"],
                       ["--distance", "nan"], ["--distance", "inf"], ["--below", "nan"], ["--below=-inf"]):
            with self.subTest(option=option):
                where = at if option[0] in ("--rotation", "--look-at") else ["--show", "key"]
                code, out, err = _run(["controller", "pose", "--hand", "left", *where, *option])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn(option[0].split("=")[0], err)
        steamvr.background_client.assert_not_called()
        self.driver.set_pose.assert_not_called()

    def test_pose_without_tracking_is_unmet(self):
        self.driver.read_pose.return_value = None
        code, out, _ = _run(["controller", "pose", "--hand", "left", "--position", "1", "2", "3", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(json.loads(out), {"hand": "left", "position": [1, 2, 3], "seen": None})

    def test_pose_is_read_back_from_the_virtual_controller_only(self):
        """A real controller can have the hand's role: its pose says nothing about the virtual one."""
        self.driver.read_pose = driver.read_pose
        self.vr.k_unMaxTrackedDeviceCount = 2
        system = self.vr.VRSystem.return_value
        system.getTrackedDeviceIndexForControllerRole.return_value = 1
        system.getDeviceToAbsoluteTrackingPose.return_value = [
            SimpleNamespace(bPoseIsValid=True, mDeviceToAbsoluteTracking=controller.aim.IDENTITY)] * 2
        argv = ["controller", "pose", "--hand", "left", "--position", "0", "0", "0", "--format", "json"]
        for serial, connected, code, seen in (("SERGULATH-LEFT", True, output.OK, [0, 0, 0]),
                                              ("SERGULATH-LEFT", False, output.NOT_MET, None),
                                              ("LHR-12345678", True, output.NOT_MET, None)):
            with self.subTest(serial=serial, connected=connected):
                system.isTrackedDeviceConnected.return_value = connected
                system.getStringTrackedDeviceProperty.return_value = serial
                got, out, _ = _run(argv)
                self.assertEqual((got, json.loads(out)["seen"]), (code, seen))
        system.getStringTrackedDeviceProperty.return_value = "SERGULATH-LEFT"
        self.assertIsNotNone(driver.read_pose(self.vr, "left", expected_index=1))
        self.assertIsNone(driver.read_pose(self.vr, "left", expected_index=2))  # added again under another number

    def test_nonfinite_tracking_is_unavailable_even_when_marked_valid(self):
        self.driver.read_pose = driver.read_pose
        self.vr.k_unMaxTrackedDeviceCount = 2
        system = self.vr.VRSystem.return_value
        system.getTrackedDeviceIndexForControllerRole.return_value = 1
        system.isTrackedDeviceConnected.return_value = True
        system.getStringTrackedDeviceProperty.return_value = "SERGULATH-LEFT"
        for column, value in ((3, float("nan")), (0, float("inf"))):
            with self.subTest(column=column):
                matrix = [row[:] for row in controller.aim.IDENTITY]
                matrix[0][column] = value
                system.getDeviceToAbsoluteTrackingPose.return_value = [
                    None, SimpleNamespace(bPoseIsValid=True, mDeviceToAbsoluteTracking=matrix)]
                code, out, _ = _run(["controller", "pose", "--hand", "left", "--position",
                                     "0", "0", "0", "--format", "json"])
                self.assertEqual(code, output.NOT_MET)
                self.assertIsNone(json.loads(out)["seen"])

    def test_show_rejects_an_empty_key_before_connecting(self):
        for key in ("", "   ", "\t", "\u3000"):
            with self.subTest(key=key):
                code, _, err = _run(["controller", "pose", "--hand", "left", "--show", key])
                self.assertEqual(code, output.USAGE)
                self.assertIn("--show", err)
                self.driver.require_supported.assert_not_called()
                steamvr.background_client.assert_not_called()
                self.driver.set_pose.assert_not_called()

    def test_show_needs_a_place_in_front_of_the_head(self):
        """At 0 or less the overlay would be held at the head or behind it, and the command would still succeed."""
        with mock.patch.object(controller, "_holding_to_show", return_value=controller.aim.IDENTITY) as holding:
            self.driver.read_pose.return_value = controller.aim.IDENTITY
            for option in (["--distance", "0"], ["--distance=-0.0"], ["--distance=-0.45"], ["--distance", "0", "--below", "0"]):
                with self.subTest(option=option):
                    code, out, err = _run(["controller", "pose", "--hand", "left", "--show", "key", *option])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--distance", err)
                    self.assertIn("positive", err)
            steamvr.background_client.assert_not_called()
            self.driver.set_pose.assert_not_called()
            for option, wanted in (([], (0.45, 0.10)), (["--distance", "0.05"], (0.05, 0.10)),
                                   (["--below", "0"], (0.45, 0)), (["--below=-0.1"], (0.45, -0.1))):  # below eye level or above it
                with self.subTest(option=option):
                    code, _, _ = _run(["controller", "pose", "--hand", "left", "--show", "key", *option])
                    self.assertEqual(code, output.OK)
                    self.assertEqual(holding.call_args.args[2:], wanted)

    def test_position_rejects_show_offsets_before_connecting(self):
        for option, value in (("--distance", "0.45"), ("--below", "0.10"), ("--below", "0")):
            with self.subTest(option=option, value=value):
                code, out, err = _run(["controller", "pose", "--hand", "left", "--position", "0", "1", "0",
                                       option, value])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn(option, err)
                self.assertIn("--show", err)
        steamvr.background_client.assert_not_called()
        self.assertEqual(self.driver.mock_calls, [])

    def test_show_rejects_an_orientation_before_connecting(self):
        for option in (["--look-at", "1", "0", "0"], ["--rotation", "0", "0", "1", "0"]):
            with self.subTest(option=option[0]), \
                    mock.patch.object(controller, "_holding_to_show", return_value=controller.aim.IDENTITY):
                self.driver.reset_mock()
                steamvr.background_client.reset_mock()
                self.driver.read_pose.return_value = controller.aim.IDENTITY
                code, out, err = _run(["controller", "pose", "--hand", "left", "--show", "key", *option])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn(option[0], err)
                self.assertIn("--position", err)
                self.assertEqual(self.driver.mock_calls, [])
                steamvr.background_client.assert_not_called()

    def test_show_only_moves_the_connected_hand_that_holds_the_overlay(self):
        self.vr.k_unTrackedDeviceIndex_Hmd = 0
        head = SimpleNamespace(bPoseIsValid=True, mDeviceToAbsoluteTracking=controller.aim.IDENTITY)
        self.vr.VRSystem.return_value.getDeviceToAbsoluteTrackingPose.return_value = [head]
        overlay = self.vr.IVROverlay.return_value
        overlay.getOverlayTransformType.return_value = 1
        overlay.getOverlayTransformTrackedDeviceRelative.return_value = (SimpleNamespace(value=3), controller.aim.IDENTITY)
        self.driver.read_pose.return_value = controller.aim.IDENTITY
        argv = ["controller", "pose", "--hand", "right", "--show", "panel"]
        for connected, index in ((True, 2), (True, None), (False, 3), ("false", 3), (1, 3), (True, 3.0)):
            with self.subTest(connected=connected, index=index):
                self.driver.state.return_value = {"right": {"connected": connected, "object_id": index}}
                code, out, err = _run(argv)
                self.assertEqual((code, out), (output.FAILED, ""))
                self.assertIn("right", err)
                self.driver.set_pose.assert_not_called()
        self.driver.state.return_value = {"right": {"connected": True, "object_id": 3}}
        self.assertEqual(_run(argv)[0], output.OK)
        self.driver.set_pose.assert_called_once()

    def test_show_without_a_head_pose_does_not_move_the_hand(self):
        self.vr.k_unTrackedDeviceIndex_Hmd = 0
        self.vr.VRSystem.return_value.getDeviceToAbsoluteTrackingPose.return_value = [mock.Mock(bPoseIsValid=False)]
        code, _, err = _run(["controller", "pose", "--hand", "left", "--show", "key"])
        self.assertEqual(code, output.FAILED)
        self.assertIn("no pose", err)
        self.driver.set_pose.assert_not_called()


class ChaperoneTest(unittest.TestCase):
    apply = ["chaperone", "apply", "--size", "2", "3", "--walls", "--format", "json"]

    def setUp(self):
        self.core = self.enterContext(mock.patch.object(chaperone, "chaperone"))
        self.core.pending.return_value = []
        self.core.snapshot.return_value = Path("before.json")
        self.enterContext(mock.patch.object(chaperone.lock, "steamvr"))
        self.unhold = self.enterContext(mock.patch.object(chaperone.lock, "unhold"))
        self.enterContext(mock.patch.object(steamvr, "running_processes", return_value=["vrserver.exe"]))
        self.enterContext(mock.patch.object(chaperone, "driver"))
        self.enterContext(mock.patch.object(chaperone.settings, "driver", chaperone.driver))
        self.vr = mock.Mock()
        self.headset = self.vr.VRSystem.return_value.getStringTrackedDeviceProperty
        self.headset.return_value = "null"
        self.client = self.enterContext(mock.patch.object(steamvr, "background_client",
                                                          return_value=contextlib.nullcontext(self.vr)))

    def test_invalid_size_is_rejected_before_openvr_and_snapshot(self):
        self.core.read.return_value = State("OK", (2, 3))
        for value in ("nan", "inf", "0", "-1"):
            for size in ((value, "3"), ("2", value)):
                with self.subTest(size=size):
                    self.core.reset_mock()
                    self.client.reset_mock()
                    code, out, err = _run(["chaperone", "apply", "--size", *size, "--walls"])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn("--size", err)
                    self.client.assert_not_called()
                    self.assertEqual(self.core.mock_calls, [])

    def test_height_offset_is_exclusive_and_finite(self):
        for tail in (["nan"], ["inf"], ["0"], ["1", "--walls"]):
            with self.subTest(tail=tail):
                code, _, _ = _run(["chaperone", "apply", "--height-offset", *tail])
                self.assertEqual(code, output.USAGE)
        with self.assertRaises(SystemExit) as error:
            _run(["chaperone", "apply", "--height-offset", "1", "--size", "2", "2"])
        self.assertEqual(error.exception.code, output.USAGE)
        self.client.assert_not_called()
        self.core.snapshot.assert_not_called()

    def test_capture_height_uses_the_snapshot_and_checks_the_readback(self):
        self.headset.return_value = "asvr"
        self.core.read.return_value = State("ok", (2, 2))
        for measured, expected in [(0.85000002, output.OK), (0.0, output.NOT_MET)]:
            self.core.offset_height.return_value = measured
            code, out, err = _run(["chaperone", "apply", "--height-offset", "0.85", "--format", "json"])
            self.assertEqual(code, expected, err)
            self.assertEqual(json.loads(out)["height_offset_m"], measured)
            self.core.assert_has_calls([mock.call.snapshot(self.vr), mock.call.offset_height(self.vr, 0.85)])
        self.core.apply.assert_not_called()

    def test_capture_height_keeps_the_real_headset_guard(self):
        self.headset.return_value = "vrlink"
        self.assertEqual(_run(["chaperone", "apply", "--height-offset", "0.85"])[0], output.FAILED)
        self.core.snapshot.assert_not_called()

    def test_pending_snapshot_blocks_apply_before_openvr(self):
        self.core.pending.return_value = [Path("old.json")]
        self.assertEqual(_run(self.apply)[0], output.FAILED)
        self.client.assert_not_called()
        self.core.snapshot.assert_not_called()

    def test_real_headset_requires_opt_in(self):
        self.headset.return_value = "real"
        code, _, err = _run(self.apply)
        self.assertEqual(code, output.FAILED)
        self.assertIn("--real-headset", err)
        self.core.snapshot.assert_not_called()
        self.core.apply.assert_not_called()

    def test_failed_apply_has_already_taken_the_snapshot(self):
        self.core.apply.side_effect = RuntimeError("commit failed")
        code, _, err = _run(self.apply)
        self.assertEqual(code, output.FAILED)
        self.assertIn("chaperone restore", err)
        self.core.assert_has_calls([mock.call.snapshot(self.vr), mock.call.apply(self.vr, 2, 3, True)])

    def test_apply_compares_the_readback_to_the_request(self):
        for area, expected in [((2, 3), output.OK), ((2, 2), output.NOT_MET)]:
            with self.subTest(area=area):
                self.core.read.return_value = State("OK", area)
                code, out, _ = _run(self.apply)
                self.assertEqual(code, expected)
                self.assertEqual(json.loads(out)["applied"], area == (2, 3))

    def test_no_snapshot_means_no_restart(self):
        self.assertEqual(_run(["chaperone", "restore"])[0], output.NOT_MET)
        self.core.write_back.assert_not_called()
        chaperone.driver.start_steamvr.assert_not_called()

    def test_show_without_play_area_reports_latest_pending_snapshot(self):
        self.core.pending.return_value = [Path("old.json"), Path("latest.json")]
        self.core.read.return_value = State("unknown", None)
        self.vr.VRSystem.return_value.isTrackedDeviceConnected.return_value = False
        code, out, _ = _run(["chaperone", "show", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertEqual(record["pending_snapshot"], "latest.json")
        self.assertIsNone(record["headset"])
        self.headset.assert_not_called()

    def test_restore_identifies_snapshot_before_stopping_steamvr(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        snapshot = root / "boundary.json"
        snapshot.write_text("{}")
        self.core.pending.return_value = [snapshot]
        token = "a" * 32
        chaperone.driver.quit_steamvr.side_effect = KeyboardInterrupt
        with mock.patch.dict(os.environ, {"SERGULATH_BOUNDARY_TOKEN": token}):
            code, _, err = _run(["chaperone", "restore"])
        self.assertEqual(code, output.FAILED)
        self.assertIn("interrupted", err)
        self.assertEqual((root / f"{token}.restoring").read_bytes(), bytes(snapshot.resolve()))
        self.core.write_back.assert_not_called()

    def test_restore_restarts_and_compares_universes_ignoring_timestamps(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        snapshot, live = root / "snapshot.json", root / "live.json"
        original = {"universeID": "1", "play_area": [2, 2], "time": 1}
        snapshot.write_text(json.dumps({"file": str(live), "content": json.dumps({"universes": [original]})}))
        self.core.pending.return_value = [snapshot]
        self.core.write_back.return_value = live
        self.core.mark_restored.return_value = root / "done.json"
        self.core.load_snapshot.side_effect = load_snapshot
        self.core.same_areas.side_effect = same_areas
        self.core.attach_mock(chaperone.driver, "driver")
        self.core.attach_mock(self.unhold, "unhold")
        for area, expected in [([2, 2], output.OK), ([2, 3], output.NOT_MET)]:
            with self.subTest(area=area):
                self.core.reset_mock()
                live.write_text(json.dumps({"universes": [{**original, "play_area": area, "time": 2}]}))
                code, out, _ = _run(["chaperone", "restore", "--format", "json"])
                self.assertEqual(code, expected)
                self.assertEqual(json.loads(out)["matches_snapshot"], expected == output.OK)
                self.core.assert_has_calls([mock.call.driver.quit_steamvr(), mock.call.write_back(snapshot),
                                            mock.call.driver.start_steamvr()])
                self.unhold.assert_called_once_with("chaperone")
