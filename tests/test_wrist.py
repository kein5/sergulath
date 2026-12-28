"""Exercise the bundled wrist presses with a simulated OpenVR runtime."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from sergulath import cli
from sergulath.core import aim, driver, host, press, steamvr, suite


class WristTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(cli.lock, "state_dir", return_value=Path(directory)))
        self.enterContext(patch.object(suite.settings, "SNAPSHOTS", Path(directory)))
        self.snapshot = self.enterContext(patch.object(suite.settings, "latest_snapshot", side_effect=[None, Path("new"), Path("new")]))
        self.enterContext(patch.object(suite.chaperone, "universe_pending", return_value=[]))
        self.enterContext(patch.object(driver, "is_registered", return_value=False))
        self.plan = suite.load(Path("suites/astarot-e2e.toml"))
        case = next(c for c in self.plan.cases if c.id == "E16")
        self.open, self.close = [s for s in case.steps if s.run[1:3] == ["overlay", "press"]]
        vr = MagicMock(k_unMaxTrackedDeviceCount=3, TrackedControllerRole_LeftHand=1,
                       TrackedControllerRole_RightHand=2)
        self.system = system = vr.VRSystem()
        system.getTrackedDeviceIndexForControllerRole.side_effect = lambda role: role
        system.getStringTrackedDeviceProperty.side_effect = lambda i, prop: ["", "SERGULATH-LEFT", "SERGULATH-RIGHT"][i]
        pose = SimpleNamespace(bPoseIsValid=True, mDeviceToAbsoluteTracking=aim.IDENTITY)
        system.getDeviceToAbsoluteTrackingPose.return_value = [pose] * 3
        system.getRawZeroPoseToStandingAbsoluteTrackingPose.return_value = aim.IDENTITY
        self.overlay = overlay = vr.IVROverlay()
        overlay.findOverlay.side_effect = {"ASTAROT3": 3, "ASTAROT2": 2}.__getitem__
        overlay.getOverlayTransformType.return_value = 1
        overlay.getOverlayTransformTrackedDeviceRelative.return_value = (1, aim.IDENTITY)
        overlay.getOverlayWidthInMeters.return_value = 0.1
        overlay.getOverlayTextureSize.return_value = (2128, 1136)
        overlay.getOverlayTextureBounds.return_value = SimpleNamespace(
            uMin=10 / 2128, uMax=890 / 2128, vMin=708 / 1136, vMax=836 / 1136)
        overlay.getOverlayTexelAspect.return_value = 1.0
        overlay.getOverlayAlpha.return_value = 1.0
        overlay.isDashboardVisible.return_value = False
        self.visible = False
        overlay.isOverlayVisible.side_effect = lambda h: h == 3 or self.visible
        self.enterContext(patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(vr)))
        self.enterContext(patch.object(driver, "state", return_value={
            hand: dict(connected=True, object_id=i, buttons=dict.fromkeys(("trigger", "grip", "menu", "system"), False))
            for i, hand in enumerate(("left", "right"), 1)}))
        self.send = self.enterContext(patch.object(driver, "send"))
        self.hit = ([.252, .5], .12)
        self.intersect = self.enterContext(patch.object(press, "intersect", return_value=self.hit))
        self.sleep = self.enterContext(patch("time.sleep"))

    def invoke(self, step):
        with contextlib.redirect_stdout(io.StringIO()) as stdout, contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(step.run[1:])
        return code == 0 and suite.json_matches(stdout.getvalue(), step.json)

    def test_held_button_is_not_released_by_unrelated_click(self):
        driver.state.return_value["right"]["buttons"]["trigger"] = True
        with contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["controller", "button", "--hand", "right", "--button", "trigger"])
        self.assertNotEqual(code, 0)
        self.send.assert_not_called()

    def test_installed_hmd_launcher_must_accept_suite_protocol(self):
        step = suite.Step(run=[str(Path.cwd() / "sergulath.exe"), "hmd", "on"])
        step.hmd_token = "a" * 32
        with patch.object(host, "run_within", return_value=SimpleNamespace(returncode=2, stdout="", stderr="old")) as child:
            self.assertFalse(suite.run_step(step).ok)
        self.assertIn("--suite-hmd-v1", child.call_args.args[0])
        self.assertEqual(child.call_args.kwargs["env"]["SERGULATH_HMD_TOKEN"], step.hmd_token)
        for action in ("on", "off"):
            cli.build_parser().parse_args(["hmd", action, "--suite-hmd-v1"])

    def test_unverified_app_aborts_before_input(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            failed = "--verify-isolation" in step.run
            return suite.StepResult(step.run, 4 if failed else 0, not failed, "unverified")

        with patch.object(suite, "run_step", run):
            results, _ = suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(results[0].status, suite.ERROR)
        self.assertFalse(any(cmd[1] in ("hmd", "controller", "overlay") for cmd in commands))

    def test_both_transitions(self):
        def toggle(line, **kwargs):
            if line == "button right trigger 1":
                self.visible = not self.visible
        self.send.side_effect = toggle
        self.assertTrue(self.invoke(self.open))
        self.assertTrue(self.invoke(self.close))
        self.assertFalse(self.visible)
        self.assertEqual(self.sleep.call_args_list, [call(.4), call(1.5), call(.3)] * 2)

    def test_panel_transition_alone_cannot_confirm_the_button_hit(self):
        for step, before in ((self.open, False), (self.close, True)):
            record = dict(hit=True, pressed=True, before_visible=before, after_visible=not before)
            with self.subTest(before=before):
                self.assertFalse(suite.json_matches(json.dumps(record), step.json))
                record["on_target"] = False
                self.assertFalse(suite.json_matches(json.dumps(record), step.json))
                record["on_target"] = True
                self.assertTrue(suite.json_matches(json.dumps(record), step.json))

    def test_recheck_after_hover(self):
        for last in (None, ([.421, .5], .12), ([.252, .61], .12)):
            self.intersect.side_effect = [self.hit, last]
            self.assertFalse(self.invoke(self.open))
        self.intersect.side_effect = None
        self.system.getTrackedDeviceIndexForControllerRole.side_effect = [1, 2, 1, 1]
        self.assertFalse(self.invoke(self.open))
        self.system.getTrackedDeviceIndexForControllerRole.side_effect = lambda role: role
        self.system.isInputAvailable.side_effect = [True, False]
        self.assertFalse(self.invoke(self.open))
        self.system.isInputAvailable.side_effect = None
        self.overlay.getOverlayAlpha.side_effect = [1, .5]
        self.assertFalse(self.invoke(self.open))
        self.assertNotIn(call("button right trigger 1", attempts=1), self.send.call_args_list)

    def test_replaced_panel_is_not_a_close(self):
        self.visible = True

        def destroy(line, **kwargs):
            if line == "button right trigger 1":
                self.visible = False
                self.overlay.findOverlay.side_effect = {"ASTAROT3": 3, "ASTAROT2": 4}.__getitem__

        self.send.side_effect = destroy
        self.assertFalse(self.invoke(self.close))
        self.assertFalse(self.visible)

    def test_no_handler_and_wrong_baseline(self):
        clock = MagicMock(sleep=self.sleep)
        clock.monotonic.side_effect = [0, 0, 3]
        with patch.object(press, "time", clock), patch.object(driver, "time", clock):
            self.assertFalse(self.invoke(self.open))
        self.assertFalse(self.invoke(self.close))
        self.assertEqual(self.send.call_args_list.count(call("button right trigger 1", attempts=1)), 1)

    def test_interrupted_hold_and_lost_down_reply_release_once(self):
        for lost in (False, True):
            self.send.reset_mock()
            self.send.side_effect = [None, None, TimeoutError() if lost else None, None]
            self.sleep.side_effect = [None, None, KeyboardInterrupt()]
            self.assertFalse(self.invoke(self.open))
            self.assertEqual(self.send.call_args_list[2:], [call("button right trigger 1", attempts=1),
                                                          call("button right trigger 0")])

    def test_blank_effect_rejected_before_connect(self):
        for step in (self.open, self.close):
            step.run[step.run.index("ASTAROT2")] = ""
            self.assertFalse(self.invoke(step))
        self.send.assert_not_called()
        steamvr.background_client.assert_not_called()

    def test_release_reply_delay_counts_toward_deadline(self):
        now = [0]

        def delayed(line, **kwargs):
            if line == "button right trigger 0":
                now[0] = 2

        def advance(seconds):
            if seconds == .1:
                now[0] += .1
                self.visible = now[0] >= 3.5

        self.send.side_effect = delayed
        self.sleep.side_effect = advance
        with patch("time.monotonic", side_effect=lambda: now[0]):
            self.assertFalse(self.invoke(self.open))
        self.assertLess(now[0], 3.5)

    def test_existing_snapshot_is_untouched(self):
        self.snapshot.side_effect = [Path("existing")]
        with patch.object(suite, "run_step", return_value=SimpleNamespace(ok=True)) as run:
            results, _ = suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(results[0].status, suite.ERROR)
        commands = [c.args[0].run for c in run.call_args_list]
        self.assertFalse(any(cmd[1] in ("controller", "hmd") for cmd in commands))

    def test_interrupted_module_hmd_on(self):
        setup = self.plan.phases["virtual"].setup
        setup[2] = ["python", "-m", *setup[2]]
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.run == setup[2]:
                self.assertTrue(step.hmd_token)
                raise KeyboardInterrupt
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"])
        self.assertIn(setup[2], commands)
        self.assertEqual(commands[-5:], self.plan.phases["virtual"].teardown + self.plan.teardown)

    def test_interrupted_before_acquisition_skips_opaque_cleanup(self):
        self.plan.phases["virtual"].teardown = [["custom-wrapper", "restore"]]
        self.check_interrupted_before_hmd_on()

    def test_interrupted_before_hmd_on(self):
        self.check_interrupted_before_hmd_on()

    def check_interrupted_before_hmd_on(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            if len(commands) == 3:
                raise KeyboardInterrupt
            return SimpleNamespace(ok=True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(commands[3:], self.plan.teardown)
        self.snapshot.assert_not_called()

    def test_disconnect_recording_error_and_uncertain_panel(self):
        commands = []

        def record(argv, done):
            commands.append(argv)
            if argv[2:] == ["disconnect", "--hand", "right"]:
                raise OSError("disk full")

        def run(step, log):
            log(step.run, SimpleNamespace(returncode=0))
            return suite.StepResult(step.run, 0, step.run != self.open.run, "lost reply")

        errors = []
        with patch.object(suite, "run_step", run):
            results, _ = suite.run_suite(self.plan, only=["E16", "E14"], log=record, cleanup_errors=errors)
        self.assertEqual([r.status for r in results], [suite.FAIL, suite.SKIPPED])
        self.assertIn("disk full", errors[0]["problem"])
        self.assertEqual(commands[-5:], [
            ["sergulath", "controller", "disconnect", "--hand", "right"],
            ["sergulath", "controller", "disconnect", "--hand", "left"],
            ["sergulath", "hmd", "off"], *self.plan.teardown])

    def test_successful_off_is_not_repeated_when_recording_is_interrupted(self):
        off = ["sergulath", "hmd", "off"]
        commands = []

        def record(argv, done):
            commands.append(argv)
            if argv == off:
                raise KeyboardInterrupt

        def run(step, log):
            log(step.run, SimpleNamespace(returncode=0))
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"], log=record)
        self.assertEqual(commands.count(off), 1)
        self.assertEqual(commands[-2:], self.plan.teardown)

    def test_settings_receipt_keeps_disconnects_before_failed_off(self):
        ours = suite.settings.SNAPSHOTS / "ours-hmd.json"
        self.snapshot.side_effect = [None, ours, None]
        commands = []
        restore = ["sergulath", "settings", "restore"]
        case = next(c for c in self.plan.cases if c.id == "E16")
        case.steps = [suite.Step(run=restore)]

        def run(step, log):
            commands.append(step.run)
            if step.run == restore:
                ours.with_suffix(".restored.json").touch()
            failed = step.run[1:] == ["hmd", "off"]
            return suite.StepResult(step.run, 4 if failed else 0, not failed, "failed")

        with patch.object(suite, "run_step", run):
            suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(commands[-5:-2], [
            ["sergulath", "controller", "disconnect", "--hand", "right"],
            ["sergulath", "controller", "disconnect", "--hand", "left"],
            ["sergulath", "hmd", "off"]])

    def test_retry_partial_reset_unless_another_session_has_taken_over(self):
        off = ["sergulath", "hmd", "off"]
        explicit = suite.command(off)
        for reset, current, count in ((off, None, 2), (off, Path("another"), 1),
                                      (explicit, None, 2), (explicit, Path("another"), 1)):
            self.plan.reset = [reset]
            self.snapshot.side_effect = [None, Path("ours"), current]
            commands = []

            def run(step, log):
                commands.append(suite.command(step.run))
                failed = step.run == self.open.run or (step.run == reset and commands.count(explicit) == 1)
                return suite.StepResult(step.run, int(failed), not failed, "failed")

            with patch.object(suite, "run_step", run):
                suite.run_suite(self.plan, only=["E16"])
            self.assertEqual(commands.count(explicit), count)
            self.assertFalse(any("disconnect" in cmd for cmd in commands))

    def test_partial_off_in_case_retried_even_when_exit_is_expected(self):
        off = ["sergulath", "hmd", "off"]
        case = next(c for c in self.plan.cases if c.id == "E16")
        case.steps = [suite.Step(run=off, exit=[4])]
        self.snapshot.side_effect = [None, Path("ours"), None]
        commands = []

        def run(step, log):
            commands.append(step.run)
            code = 4 if step.run == off and commands.count(off) == 1 else 0
            return suite.StepResult(step.run, code, code in step.exit)

        with patch.object(suite, "run_step", run):
            results, _ = suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(results[0].status, suite.PASS)
        self.assertEqual(commands.count(off), 2)

    def test_phase_restores_latest_acquisition_or_finishes_settings_only_restore(self):
        off = ["sergulath", "hmd", "off"]
        on = ["sergulath", "hmd", "on", "--with-driver"]
        case = next(c for c in self.plan.cases if c.id == "E16")
        for steps, snapshots, count in (
            ([off, ["python", "-u", "-m", *on]], [None, Path("first"), None, Path("second"), Path("second")], 2),
            ([off, [str(Path.cwd() / "sergulath.exe"), *on[1:]]], [None, Path("first"), None, Path("second"), Path("second")], 2),
            ([off, on], [None, Path("first"), None, Path("second"), Path("second")], 2),
            ([["sergulath", "settings", "restore", "--restart"]], [None, Path("first"), None], 1),
            ([off], [None, Path("first")], 1),
        ):
            case.steps = [suite.Step(run=argv) for argv in steps]
            self.snapshot.side_effect = snapshots
            commands = []

            def run(step, log):
                commands.append(step.run)
                return suite.StepResult(step.run, 0, True)

            with patch.object(suite, "run_step", run):
                results, _ = suite.run_suite(self.plan, only=["E16"])
            self.assertEqual(results[0].status, suite.PASS)
            self.assertEqual(commands.count(off), count)

    def test_failed_phase_setup_stops_before_next_phase(self):
        self.snapshot.side_effect = [Path("existing")]
        with patch.object(suite, "run_step", return_value=SimpleNamespace(ok=True)) as run:
            results, _ = suite.run_suite(self.plan, only=["E16", "E14", "E22"])
        self.assertEqual([r.status for r in results], [suite.ERROR, suite.SKIPPED, suite.SKIPPED])
        self.assertFalse(any(c.args[0].run[1] == "view" for c in run.call_args_list))

    def test_foreign_snapshot_during_interrupted_acquisition(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.hmd_token:
                (suite.settings.SNAPSHOTS / "another-hmd.json").touch()
                raise KeyboardInterrupt
            return suite.StepResult(step.run, 0, True)

        self.snapshot.side_effect = lambda label: next(suite.settings.SNAPSHOTS.glob(f"*-{label}.json"), None)
        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"])
        self.assertFalse(any(cmd in commands for cmd in self.plan.phases["virtual"].teardown))

    def test_recovery_stop_failure_keeps_marker_and_does_not_start(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.hmd_token:
                (suite.settings.SNAPSHOTS / f"{step.hmd_token}.stopping").touch()
                return suite.StepResult(step.run, None, False, "timeout")
            if step.run[1:] == ["steamvr", "stop"]:
                return suite.StepResult(step.run, 4, False, "stop failed")
            return suite.StepResult(step.run, 0, True)

        self.snapshot.side_effect = [None, None, None]
        errors = []
        with patch.object(suite, "run_step", run):
            suite.run_suite(self.plan, only=["E16"], cleanup_errors=errors)
        self.assertIn("stop failed", errors[0]["problem"])
        self.assertNotIn(["sergulath", "steamvr", "start"], commands)
        self.assertEqual(len(list(suite.settings.SNAPSHOTS.glob("*.stopping"))), 1)

    def test_timeout_before_snapshot_reports_failed_restart(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.hmd_token:
                (suite.settings.SNAPSHOTS / f"{step.hmd_token}.stopping").touch()
                return suite.StepResult(step.run, None, False, "timeout")
            if step.run[1:] == ["steamvr", "start"]:
                return suite.StepResult(step.run, 4, False, "restart failed")
            return suite.StepResult(step.run, 0, True)

        self.snapshot.side_effect = [None, None, None]
        errors = []
        with patch.object(suite, "run_step", run):
            results, _ = suite.run_suite(self.plan, only=["E16"], cleanup_errors=errors)
        self.assertEqual(results[0].status, suite.ERROR)
        self.assertIn("restart failed", errors[0]["problem"])
        self.assertEqual(commands[-4:-2], [["sergulath", "steamvr", "stop"], ["sergulath", "steamvr", "start"]])
        self.assertFalse(any(cmd in commands for cmd in self.plan.phases["virtual"].teardown))

    def test_registration_before_first_off_uses_the_active_snapshot(self):
        register = ["sergulath", "driver", "register"]
        case = next(c for c in self.plan.cases if c.id == "E16")
        case.steps = [suite.Step(run=register)]
        self.plan.phases["virtual"].setup = [["sergulath", "hmd", "on"]]
        self.snapshot.side_effect = [None, Path("ours"), Path("ours")]
        calls = []

        def run(step, log):
            if step.run in (register, ["sergulath", "hmd", "off"]):
                calls.append(step.expected_hmd)
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run):
            suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(calls, ["ours", "ours"])

    def test_registration_after_off_is_cleaned_up_without_taking_another_session(self):
        off = ["sergulath", "hmd", "off"]
        register = ["sergulath", "driver", "register"]
        case = next(c for c in self.plan.cases if c.id == "E16")
        case.steps = [suite.Step(run=off), suite.Step(run=register)]
        for current, count in ((None, 2), (Path("another"), 1)):
            self.snapshot.side_effect = [None, Path("ours"), current]
            driver.is_registered.return_value = False
            calls = []

            def run(step, log):
                if step.run == register:
                    driver.is_registered.return_value = True
                if step.run == off:
                    calls.append(step.expected_hmd)
                    driver.is_registered.return_value = False
                return suite.StepResult(step.run, 0, True)

            with patch.object(suite, "run_step", run):
                suite.run_suite(self.plan, only=["E16"])
            self.assertEqual(calls, ["ours"] * count)

    def test_interrupted_phase_transition_retries_only_hmd_restore(self):
        self.check_interrupted_off(["sergulath", "hmd", "off"])

    def test_windows_py_launcher_off_is_retried(self):
        self.check_interrupted_off(["py", "-3", "-m", "sergulath", "hmd", "off"])

    def test_interrupted_joined_module_off_is_retried(self):
        self.check_interrupted_off(["python", "-msergulath", "hmd", "off"])

    def test_interrupted_clustered_python_options(self):
        self.check_interrupted_off(["python", "-uW", "ignore", "-m", "sergulath", "hmd", "off"])

    def test_interrupted_view_setup_preserves_preexisting_snapshot(self):
        old = Path("existing-view.json")
        self.snapshot.side_effect = [old, old]
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.run[1:] == ["view", "open"]:
                raise KeyboardInterrupt
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E22"])
        self.assertNotIn(["sergulath", "view", "close"], commands)
        self.assertEqual(commands[-2:], self.plan.teardown)

    def test_interrupted_boundary_restore_retries_only_same_pending_snapshot(self):
        apply = ["sergulath", "chaperone", "apply", "--size", "2", "2"]
        restore = ["sergulath", "chaperone", "restore"]
        self.plan.phases["vrview"] = suite.Phase([apply], [restore])
        ours = Path("ours.json")
        for after, count in (([ours], 2), ([], 1), ([Path("another.json")], 1)):
            commands = []

            def run(step, log):
                commands.append(step.run)
                if step.run == restore and commands.count(restore) == 1:
                    raise KeyboardInterrupt
                return suite.StepResult(step.run, 0, True)

            with (patch.object(suite.chaperone, "pending", side_effect=[[], [ours], after]),
                  patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt)):
                suite.run_suite(self.plan, only=["E22", "E25"], slow=True)
            self.assertEqual(commands.count(restore), count)
            self.assertEqual(commands[-2:], self.plan.teardown)

    def test_interrupted_wrapper_retries_only_the_identified_boundary(self):
        wrapper = ["custom-launcher", "undo"]
        restore = ["sergulath", "chaperone", "restore"]
        self.plan.phases["vrview"] = suite.Phase([], [wrapper])
        root = suite.settings.SNAPSHOTS
        ours = root / "ours.json"
        for current in (ours, root / "another.json"):
            commands = []

            def run(step, log):
                commands.append(step.run)
                if step.run == wrapper:
                    step.boundary_marker.write_text(str(ours.resolve()), encoding="utf-8")
                    raise KeyboardInterrupt
                return suite.StepResult(step.run, 0, True)

            with (patch.object(suite.chaperone, "SNAPSHOTS", root),
                  patch.object(suite.chaperone, "pending", return_value=[current]),
                  patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt)):
                suite.run_suite(self.plan, only=["E22", "E25"], slow=True)
            self.assertEqual(commands.count(wrapper), 1)
            self.assertEqual(commands.count(restore), int(current == ours))
            self.assertFalse(list(root.glob("*.restoring")))

    def test_boundary_recovery_precedes_later_replacement(self):
        restore = ["py", "-3", "-m", "sergulath", "chaperone", "restore"]
        apply = ["sergulath", "chaperone", "apply", "--size", "3", "3"]
        self.plan.phases["vrview"] = suite.Phase([], [restore, apply])
        pending = [Path("first.json")]
        restored = []

        def run(step, log):
            if step.run == restore and pending:
                restored.append(pending[-1])
                if len(restored) == 1:
                    raise KeyboardInterrupt
                pending.pop()
            if step.run == apply:
                pending.append(Path("second.json"))
            return suite.StepResult(step.run, 0, True)

        with (patch.object(suite.chaperone, "pending", return_value=pending),
              patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt)):
            suite.run_suite(self.plan, only=["E22", "E25"], slow=True)
        self.assertEqual(pending, [Path("second.json")])
        self.assertEqual(restored, [Path("first.json")] * 2)

    def test_interrupted_view_close_during_phase_transition(self):
        close = ["sergulath", "view", "close"]
        snapshot = suite.settings.SNAPSHOTS / "test-view.json"
        for consumed in (False, True):
            commands = []
            self.snapshot.side_effect = [None, snapshot, None if consumed else snapshot]
            if consumed:
                snapshot.with_suffix(".restored.json").touch()

            def run(step, log):
                commands.append(step.run)
                if step.run == close and commands.count(close) == 1:
                    raise KeyboardInterrupt
                return suite.StepResult(step.run, 0, True)

            with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
                suite.run_suite(self.plan, only=["E22", "E25"], slow=True)
            recovery = ["sergulath", "steamvr", "start"] if consumed else close
            self.assertEqual(commands[-4:], [close, recovery] + self.plan.teardown)

    def check_interrupted_off(self, off):
        self.plan.phases["virtual"].teardown[-1] = off
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.run == off:
                self.assertEqual(step.expected_hmd, "new")
                if commands.count(off) == 1:
                    raise KeyboardInterrupt
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16", "E22"])
        self.assertEqual(commands[-6:], self.plan.phases["virtual"].teardown + [off] + self.plan.teardown)
        self.assertFalse(any(cmd[1:3] == ["view", "open"] for cmd in commands))

    def test_interrupted_disconnect(self):
        commands = []

        def run(step, log):
            commands.append(step.run)
            if step.run[2:] == ["disconnect", "--hand", "right"]:
                raise KeyboardInterrupt
            if step.run[1:] == ["hmd", "off"]:
                self.assertEqual(step.expected_hmd, "new")
            return suite.StepResult(step.run, 0, True)

        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(commands[-5:], self.plan.phases["virtual"].teardown + self.plan.teardown)

    def test_interrupted_setup_still_attempts_every_cleanup(self):
        commands = []
        def run(step, log):
            commands.append(step.run)
            if step.run[1:3] == ["controller", "dashboard"]:
                raise KeyboardInterrupt
            return suite.StepResult(step.run, 0, step.run[-1] != "right" or "disconnect" not in step.run, "lost")
        with patch.object(suite, "run_step", run), self.assertRaises(KeyboardInterrupt):
            suite.run_suite(self.plan, only=["E16"])
        self.assertEqual(commands[-5:], self.plan.phases["virtual"].teardown + self.plan.teardown)
