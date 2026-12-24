"""Standalone registration ownership, with real snapshots and simulated SteamVR."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sergulath.commands import driver as driver_command, hmd
from sergulath.core import chaperone, driver, lock, registration, settings
from tests.test_cli import _run


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, SERGULATH_STATE_DIR=str(root / "state")))
        file = root / "steamvr.vrsettings"
        file.write_text("{}")
        self.enterContext(patch.object(settings, "SNAPSHOTS", root / "snapshots"))
        self.enterContext(patch.object(settings, "settings_file", return_value=file))
        self.enterContext(patch.object(chaperone, "UNIVERSE_SNAPSHOTS", root / "chaperone"))
        self.enterContext(patch.object(chaperone, "chaperone_file", return_value=root / "area"))
        self.enterContext(patch.object(hmd.steamvr, "running_processes", return_value=set()))
        self.enterContext(patch.object(hmd, "_headset", return_value={
            "headset": "null", "universe": None, "calibration": None}))
        self.enterContext(patch.object(driver_command, "_status_record", return_value={}))
        self.enterContext(patch.object(driver_command, "_status_text", return_value=""))
        self.present = False
        self.enterContext(patch.object(driver, "is_registered", side_effect=lambda: self.present))
        self.add = self.enterContext(patch.object(driver, "register", side_effect=lambda: self.set_present(True)))
        self.remove = self.enterContext(patch.object(driver, "unregister", side_effect=lambda: self.set_present(False)))
        self.stop = self.enterContext(patch.object(driver, "quit_steamvr"))
        self.start = self.enterContext(patch.object(driver, "start_steamvr"))
        self.enterContext(patch.object(driver, "wait_loaded"))
        self.child = self.enterContext(patch("subprocess.run"))
        self.child.return_value.returncode = 0

    def set_present(self, present):
        self.present = present

    def test_refuses_before_shutdown_even_without_driver_flag(self):
        self.present = True
        for argv in ("driver run --restart --", "hmd on", "hmd on --with-driver",
                     "hmd run --", "hmd run --with-driver --"):
            code, _, err = _run(argv.split() + [sys.executable] * argv.endswith("--"))
            self.assertEqual(code, 4, err)
            self.assertIn("already registered", err)
        self.stop.assert_not_called()
        self.add.assert_not_called()
        self.remove.assert_not_called()
        self.child.assert_not_called()
        self.assertFalse(settings.pending())

    def test_no_driver_flag_leaves_later_registration_alone(self):
        self.child.side_effect = lambda *a: (self.set_present(True) or self.child.return_value)
        self.assertEqual(_run(["hmd", "run", "--", sys.executable])[0], 0)
        self.assertTrue(self.present)
        self.add.assert_not_called()
        self.remove.assert_not_called()

    def test_failed_start_after_add(self):
        for command in ("driver run --restart", "hmd run --with-driver"):
            self.start.side_effect = [RuntimeError("start failed"), None]
            code, _, err = _run(command.split() + ["--", sys.executable])
            self.assertEqual(code, 4, err)
            self.assertIn("start failed", err)
            self.assertFalse(self.present)
            self.assertFalse(settings.pending())
        self.assertEqual(self.remove.call_count, 2)
        self.child.assert_not_called()

    def test_child_and_recovery_exit_codes(self):
        for command in ("driver run", "hmd run --with-driver"):
            for child_exit in (0, 7):
                for strict in (False, True):
                    self.present = False
                    self.remove.side_effect = RuntimeError("remove failed")
                    self.child.return_value.returncode = child_exit
                    flags = ["--strict-restore"] if strict else []
                    code, _, err = _run(command.split() + flags + ["--", sys.executable])
                    self.assertEqual(code, 4 if strict else child_exit, err)
                    self.assertIn(f"child_exit={child_exit}", err)
                    self.assertIn("remove failed", err)
                    self.assertTrue(self.present)

    def test_settings_only_restore_and_repeated_off(self):
        self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
        snapshot = settings.latest_snapshot(label="hmd")
        record = json.loads(registration.receipt().read_text())
        self.assertEqual(record["session"], str(snapshot.resolve()))
        self.assertEqual(record["path"], str(driver.STAGE))
        self.assertEqual(record["owner"], lock.owner())
        self.assertIs(record["present_before"], False)
        self.assertIs(record["added"], True)
        settings.restore(snapshot)
        self.assertEqual(_run(["hmd", "off"])[0], 0)
        self.assertFalse(self.present)
        self.present = True
        self.assertEqual(_run(["hmd", "off"])[0], 0)
        self.remove.assert_called_once()
        self.assertTrue(self.present)

    def test_manual_replacement_revokes_permission(self):
        for argv in ("hmd on --with-driver", "driver unregister", "driver register", "hmd off"):
            self.assertEqual(_run(argv.split())[0], 0)
        self.remove.assert_called_once()
        self.assertTrue(self.present)

    def test_interruption_during_add_or_child_cannot_authorize_later_off(self):
        def interrupted_add(*args):
            self.present = True
            raise KeyboardInterrupt

        for cmd in ("driver run", "hmd run --with-driver"):
            for operation in (self.child, self.add):
                self.present = False
                previous = operation.side_effect
                operation.side_effect = interrupted_add
                try:
                    self.assertEqual(_run(cmd.split() + ["--", sys.executable])[0], 4)
                finally:
                    operation.side_effect = previous
                _run(["hmd", "off"])
                self.assertTrue(self.present)
                self.remove.assert_not_called()

    def test_interrupted_off_cannot_be_replayed(self):
        self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
        self.stop.side_effect = [KeyboardInterrupt, None]
        self.assertEqual(_run(["hmd", "off"])[0], 4)
        code, _, err = _run(["hmd", "off"])
        self.assertEqual(code, 4, err)
        self.assertIn("driver remains registered", err)
        self.assertFalse(settings.pending())
        self.remove.assert_not_called()

    def test_mismatched_or_old_receipt_never_authorizes_removal(self):
        for key, value in (("owner", "other"), ("session", "other"), ("path", "other"), ("registry", "other"),
                           ("added", None), ("present_before", True), ("spent", None)):
            self.present = False
            self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
            path = registration.receipt()
            data = json.loads(path.read_text())
            path.write_text(json.dumps({**data, key: value}))
            _run(["hmd", "off"])
            self.assertFalse(settings.pending())
            self.remove.assert_not_called()

    def test_same_owner_cannot_interleave_registration_changes(self):
        with lock.steamvr("driver run"):
            for command in ("driver register", "driver unregister", "hmd on", "hmd off"):
                with self.assertRaises(lock.Busy):
                    lock.acquire(command)

    def test_run_refuses_replacement_snapshot(self):
        def replace(command):
            settings.latest_snapshot(label="hmd").rename(settings.SNAPSHOTS / "other-hmd.json")
            return self.child.return_value

        self.child.side_effect = replace
        code, _, err = _run(["hmd", "run", "--with-driver", "--strict-restore", "--", sys.executable])
        self.assertEqual(code, 4, err)
        self.assertIn("another session", err)
        self.stop.assert_called_once()
        self.remove.assert_not_called()

    def test_suite_registration_after_off_belongs_to_the_same_snapshot(self):
        self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
        snapshot = settings.latest_snapshot(label="hmd")
        for command in ("hmd off", "driver register", "hmd off"):
            with patch.dict(os.environ, SERGULATH_EXPECTED_HMD=snapshot.name):
                self.assertEqual(_run(command.split() + ["--suite-hmd-v1"])[0], 0)
        self.assertFalse(self.present)
        self.assertEqual(self.remove.call_count, 2)

    def test_failed_removal_is_not_retried_against_a_replacement(self):
        self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
        self.start.reset_mock()
        self.remove.side_effect = RuntimeError("unknown removal result")
        self.assertEqual(_run(["hmd", "off"])[0], 4)
        code, _, err = _run(["hmd", "off"])
        self.assertEqual(code, 4, err)
        self.assertIn("driver remains registered", err)
        self.assertFalse(settings.pending())
        self.remove.assert_called_once()
        self.start.assert_not_called()
        self.assertIn("SteamVR remains stopped", err)

    def test_registries_have_independent_receipts(self):
        with patch.dict(os.environ, VR_PATHREG_OVERRIDE="registry-a"):
            self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
            original = registration.receipt()
            data = original.read_bytes()
            with patch.dict(os.environ, VR_PATHREG_OVERRIDE="registry-b"):
                self.present = False
                self.assertNotEqual(registration.receipt(), original)
                self.assertEqual(_run(["driver", "run", "--", sys.executable])[0], 0)
                self.assertFalse(self.present)
                self.assertEqual(original.read_bytes(), data)
            self.present = True
            self.assertEqual(_run(["hmd", "off"])[0], 0)
            self.assertFalse(self.present)
        self.assertEqual(self.remove.call_count, 2)

    def test_failed_manual_change_reports_remaining_driver_without_retry(self):
        for action in ("unregister", "register"):
            self.present = False
            self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
            with patch.object(driver, action, side_effect=RuntimeError("unknown result")) as change:
                self.assertEqual(_run(["driver", action])[0], 4)
                change.assert_called_once()
            code, _, err = _run(["hmd", "off"])
            self.assertEqual(code, 4, err)
            self.assertIn("driver remains registered", err)
            self.assertFalse(settings.pending())
            self.assertTrue(self.present)
            self.remove.assert_not_called()

    def test_nested_driver_failure_blocks_outer_restart_without_retry(self):
        def nested(command):
            if restore_first:
                settings.restore(settings.latest_snapshot(label="hmd"))
                # The next lease writer prunes the renamed snapshot's hold.
                lock._write(lock.live(lock.read()))
                self.assertFalse(lock.read()["holds"])
            with patch("subprocess.run") as inner:
                inner.return_value.returncode = 7
                result = self.child.return_value
                result.returncode = driver_command.run(args)
                return result

        for strict_inner, strict_outer, restore_first, expected in (
                (False, False, False, 7), (True, False, False, 4), (False, True, False, 4),
                (False, True, True, 4)):
            with self.subTest(inner=strict_inner, outer=strict_outer, restore_first=restore_first):
                self.present = False
                self.start.reset_mock()
                self.remove.reset_mock()
                self.remove.side_effect = RuntimeError("remove failed")
                self.child.side_effect = nested
                args = SimpleNamespace(action="run", command=[sys.executable], restart=False, strict_restore=strict_inner)
                flags = ["--strict-restore"] if strict_outer else []
                code, _, err = _run(["hmd", "run", *flags, "--", sys.executable])
                self.assertEqual(code, expected, err)
                self.assertIn("SteamVR remains stopped", err)
                self.assertFalse(settings.pending())
                self.assertEqual(_run(["hmd", "off"])[0], 4)
                self.start.assert_called_once()
                self.remove.assert_called_once()
                self.assertTrue(self.present)

    def test_legacy_snapshot_restores_without_reloading_an_unknown_driver(self):
        self.assertEqual(_run("hmd on --with-driver".split())[0], 0)
        registration.receipt().unlink()
        self.start.reset_mock()
        for _ in range(2):
            code, _, err = _run(["hmd", "off"])
            self.assertEqual(code, 4, err)
            self.assertIn("ownership unknown", err)
            self.assertIn("SteamVR remains stopped", err)
            self.assertFalse(settings.pending())
            self.assertFalse(chaperone.universe_pending(label="hmd"))
            self.assertTrue(self.present)
            self.remove.assert_not_called()
            self.start.assert_not_called()
        self.assertEqual(_run(["driver", "unregister"])[0], 0)
        self.assertEqual(_run(["hmd", "off"])[0], 0)
        self.start.assert_called_once()

    def test_manual_registration_after_settings_restore_is_intentional(self):
        self.assertEqual(_run(["hmd", "on"])[0], 0)
        snapshot = settings.latest_snapshot(label="hmd")
        settings.restore(snapshot)
        self.assertEqual(_run(["driver", "register"])[0], 0)
        record = json.loads(registration.receipt().read_text())
        self.assertEqual(record["session"], str(snapshot.resolve()))
        self.assertIs(record["manual"], True)
        self.assertEqual(_run(["hmd", "off"])[0], 0)
        self.assertFalse(chaperone.universe_pending(label="hmd"))
        self.assertTrue(self.present)
        self.remove.assert_not_called()
        self.assertEqual(self.start.call_count, 2)

    def test_off_without_snapshot_does_not_reload_failed_standalone_registration(self):
        self.remove.side_effect = RuntimeError("remove failed")
        code, _, err = _run(["driver", "run", "--", sys.executable])
        self.assertEqual(code, 0, err)
        self.assertIn("remove failed", err)
        code, _, err = _run(["hmd", "off"])
        self.assertEqual(code, 4, err)
        self.assertIn("driver remains registered", err)
        self.assertTrue(self.present)
        self.remove.assert_called_once()
        self.start.assert_not_called()
