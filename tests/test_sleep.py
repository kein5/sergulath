"""SteamVR is fake. Snapshots, readback, leases and CLI dispatch use temporary files."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli
from sergulath.commands import sleep
from sergulath.core import driver, lock, settings, steamvr, steamvr_status, watch

RUN = ["sleep", "run", "--restart", "--duration", "0.001", "--screen-timeout", "1800"]


def invoke(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main([*argv, "--format", "json"])
    return code, [json.loads(line) for line in out.getvalue().splitlines()], err.getvalue()


class SleepTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = root / "steamvr.vrsettings"
        self.original = {"power": {"turnOffScreensTimeout": 300, "other": True}}
        settings.write(self.original, self.path)
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(root), SERGULATH_OWNER="A"))
        self.enterContext(mock.patch.object(settings, "SNAPSHOTS", root / "records"))
        self.enterContext(mock.patch.object(settings, "settings_file", return_value=self.path))
        self.enterContext(mock.patch.object(steamvr_status, "read_status", return_value=steamvr_status.Status(version="2")))
        self.enterContext(mock.patch.object(steamvr, "running_processes", return_value=set()))
        self.enterContext(mock.patch.object(steamvr, "missing_processes", return_value=[]))
        self.client = self.enterContext(mock.patch.object(steamvr, "background_client"))
        vr = self.client.return_value.__enter__.return_value
        vr.VRSystem.return_value.getStringTrackedDeviceProperty.return_value = "Test HMD"
        self.stop = self.enterContext(mock.patch.object(driver, "quit_steamvr"))
        self.start = self.enterContext(mock.patch.object(driver, "start_steamvr"))

    def test_wait_reports_activity_after_standby(self):
        standby = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_ok", "standby")
        active = watch.DeviceSample("t", 1, 0, "hmd", "-", True, True, "running_ok", "user_interaction")
        with mock.patch.object(watch, "sample_devices", side_effect=[[standby], [active]]):
            with mock.patch.object(sleep.time, "sleep"):
                code, rows, _ = invoke(["sleep", "wait", "--timeout", "30"])
        self.assertEqual(code, 0)
        self.assertEqual([row["status"] for row in rows], ["waiting", "active"])

    def test_wait_looks_until_the_timeout_and_not_longer(self):
        for timeout, ready, code in ((0.5, 0.4, 0), (30, 2.5, 0), (3, 2.5, 0), (3, 3, 0), (3, 3.5, 1)):
            with self.subTest(timeout=timeout, ready=ready):
                now = [0.0]

                def pause(seconds):
                    now[0] += seconds

                headset = lambda vr, index: [watch.DeviceSample("t", index, 0, "hmd", "-", True, True, "running_ok",
                                                                "user_interaction" if now[0] >= ready else "standby")]
                with mock.patch.object(watch, "sample_devices", headset), \
                        mock.patch.object(sleep, "time", mock.Mock(monotonic=lambda: now[0], sleep=pause)):
                    got, rows, _ = invoke(["sleep", "wait", "--timeout", str(timeout)])
                self.assertEqual((got, rows[-1]["status"]), (code, "waiting" if code else "active"))
                self.assertLessEqual(now[0], min(timeout, ready + 1))

    def test_status_is_read_only(self):
        code, rows, _ = invoke(["sleep", "status"])
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]["settings"][sleep.SCREEN], 300)
        self.assertEqual(rows[0]["settings"][sleep.PAUSE], settings.MISSING)
        self.assertEqual(rows[0]["pending"], [])
        self.assertFalse(lock.lease_file().exists())
        self.client.assert_not_called()
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_wait_times_out_without_devices(self):
        with mock.patch.object(watch, "sample_devices", return_value=[]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")
        self.assertEqual(rows[-1]["devices"], [])

    def test_restore_absent_and_preserve_unrelated_changes(self):
        seen = []

        def restart():
            data = settings.read()
            seen.append(data["power"].copy())
            data["power"]["other"] = False
            settings.write(data, self.path)

        self.start.side_effect = restart
        code, rows, _ = invoke([*RUN, "--keep-rendering"])
        self.assertEqual(code, 0)
        self.assertEqual(seen, [{"turnOffScreensTimeout": 1800, "pauseCompositorOnStandby": False, "other": True},
                                {"turnOffScreensTimeout": 300, "other": False}])
        self.assertIn("sleep run", cli.STEAMVR_RESTARTS)
        self.assertEqual(self.start.call_count, 2)
        self.assertEqual(self.stop.call_count, 2)
        self.assertEqual([r["status"] for r in rows], ["applied", "restored"])
        self.assertEqual([r["wake"] for r in rows], ["unknown", "unknown"])
        self.assertEqual(rows[0]["snapshot"], rows[1]["snapshot"])
        self.assertEqual(rows[0]["target_hmd"], "Test HMD")
        self.assertEqual(settings.pending(), [])
        self.assertIsNone(lock.read())

    def test_interrupt_restores(self):
        with mock.patch.object(sleep.time, "sleep", side_effect=KeyboardInterrupt):
            code, rows, _ = invoke(["sleep", "run", "--restart", "--duration", "90", "--keep-rendering"])
        self.assertEqual(code, 4)
        self.assertTrue(rows[-1]["restored"])
        self.assertEqual(rows[0]["duration"], 90)
        self.assertEqual(len(rows[0]["changes"]), 1)
        self.assertEqual(rows[0]["changes"][0]["key"], sleep.PAUSE)
        self.assertIs(rows[0]["changes"][0]["after"], False)
        self.assertEqual(settings.read(), self.original)
        self.assertEqual(self.start.call_count, 2)

    def test_first_restart_fails(self):
        self.start.side_effect = [RuntimeError("failed"), None]
        code, rows, _ = invoke(RUN)
        self.assertEqual(code, 4)
        self.assertTrue(rows[-1]["restored"])
        self.assertEqual(settings.read(), self.original)

    def test_failed_restore_blocks_new_run_and_can_be_retried(self):
        self.stop.side_effect = [None, RuntimeError("still running")]
        code, rows, err = invoke(RUN)
        self.assertEqual(code, 4)
        snapshot, = settings.pending()
        self.assertEqual(rows[-1]["status"], "restore_failed")
        self.assertFalse(rows[-1]["restored"])
        self.assertEqual(rows[-1]["snapshot"], str(snapshot))
        self.assertIn(str(snapshot), err)
        self.assertEqual(invoke(["settings", "pending"])[0], 0)
        self.assertIn(str(snapshot), invoke(["sleep", "status"])[1][0]["pending"])
        code, _, err = invoke(RUN)
        self.assertEqual(code, 4)
        self.assertIn("settings restore", err)
        self.assertEqual(self.stop.call_count, 2)
        self.stop.side_effect = None
        retry = ["settings", "restore", "--snapshot", str(snapshot), "--restart"]
        self.start.side_effect = RuntimeError("startup failed")
        self.assertEqual(invoke(retry)[0], 4)
        self.assertTrue(snapshot.exists())
        self.start.side_effect = None
        self.assertEqual(invoke(retry)[0], 0)
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())
        self.assertEqual(invoke(["sleep", "status"])[1][0]["pending"], [])
        self.assertEqual(invoke(RUN)[0], 0)

    def test_abandoned_trial_is_visible_even_from_another_folder(self):
        _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
        lock.hold("sleep", saved)
        with mock.patch.object(settings, "SNAPSHOTS", self.path.parent / "elsewhere"):
            code, rows, err = invoke(["sleep", "status"])
            self.assertEqual(code, 0)
            self.assertIn(str(saved.resolve()), rows[0]["pending"])
            self.assertIn(f'settings restore --snapshot "{saved.resolve()}" --restart', err)
            self.assertEqual(invoke(RUN)[0], 4)
        self.stop.assert_not_called()
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(saved), "--restart"])[0], 0)
        self.assertEqual(settings.read(), self.original)

    def test_pending_trial_reserves_settings_and_serializes_recovery(self):
        _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
        lock.hold("sleep", saved)
        retry = ["settings", "restore", "--snapshot", str(saved), "--restart"]
        self.assertEqual(invoke(["settings", "set", f"{sleep.PAUSE}=true", "--restart"])[0], 4)
        other = self.path.parent / "other.json"
        other.write_bytes(saved.read_bytes())
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(other), "--restart"])[0], 4)
        self.stop.assert_not_called()
        with lock.steamvr("settings restore"):
            self.assertEqual(invoke(retry)[0], 4)
            self.stop.assert_not_called()
        self.assertEqual(invoke(retry)[0], 0)
        self.stop.assert_called_once()
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())

    def test_interruption_before_hold_publishes_no_snapshot(self):
        pending = []

        def interrupt(label, snapshot):
            pending.extend(settings.pending())
            raise KeyboardInterrupt

        with mock.patch.object(lock, "hold", side_effect=interrupt):
            self.assertEqual(invoke(RUN)[0], 4)
        self.assertEqual(pending, [])
        self.assertEqual(settings.pending(), [])
        self.assertEqual(settings.read(), self.original)
        self.start.assert_called_once()

    def test_unheld_recovery_is_exclusive_and_can_extend_startup_timeout(self):
        _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
        retry = ["settings", "restore", "--restart"]
        for seconds in ("0", "nan", "inf"):
            self.assertEqual(invoke([*retry, "--timeout", seconds])[0], 2)
        with lock.steamvr("settings set"):
            self.assertEqual(invoke(retry)[0], 4)
        self.stop.assert_not_called()
        results = []

        def during_stop():
            results.append(invoke([*retry, "--snapshot", str(saved)])[0])

        self.stop.side_effect = during_stop
        self.assertEqual(invoke([*retry, "--timeout", "240"])[0], 0)
        self.assertEqual(results, [4])
        self.stop.assert_called_once()
        self.start.assert_called_once_with(timeout=240)
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())

    def test_interrupted_snapshot_cannot_replace_another_staged_record(self):
        def interrupt(path):
            raise KeyboardInterrupt

        def overlap(path):  # from a client with a state folder of its own, which waits for nobody here
            with mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(path.parent / "state")), \
                    self.assertRaises(KeyboardInterrupt):
                settings.apply({sleep.PAUSE: False}, self.path, before_publish=interrupt)

        with mock.patch.object(settings.time, "strftime", return_value="20261213T000000"):
            _, first = settings.apply({sleep.SCREEN: 600}, self.path, before_publish=overlap)
        self.assertEqual(settings.pending(), [first])
        settings.restore(first)
        self.assertEqual(settings.read(), self.original)

    def test_same_second_changes_keep_independent_snapshots(self):
        with mock.patch.object(settings.time, "time_ns", return_value=1800000000000000000), \
                mock.patch.object(settings.uuid, "uuid4", side_effect=[mock.Mock(hex="ffff"), mock.Mock(hex="aaaa")]):
            _, first = settings.apply({sleep.SCREEN: 600}, self.path)
            _, second = settings.apply({sleep.SCREEN: 900}, self.path)
        self.assertNotEqual(first, second)
        self.assertEqual(settings.latest_snapshot(), second)
        settings.restore(second)
        self.assertEqual(settings.get(settings.read(), sleep.SCREEN), 600)
        settings.restore(first)
        self.assertEqual(settings.read(), self.original)

    def test_default_restore_selects_after_acquiring_lease(self):
        _, first = settings.apply({sleep.SCREEN: 600}, self.path)
        acquire = lock.acquire

        def intervening_change(command, token=None):
            settings.apply({sleep.SCREEN: 900}, self.path)
            return acquire(command, token)

        with mock.patch.object(lock, "acquire", side_effect=intervening_change):
            self.assertEqual(invoke(["settings", "restore"])[0], 0)
        self.assertEqual(settings.get(settings.read(), sleep.SCREEN), 600)
        self.assertEqual(settings.pending(), [first])

    def test_force_release_clears_only_unverified_pids_until_recovery(self):
        with mock.patch.object(lock, "_process", return_value=(True, "trial")):
            lock.acquire("sleep run")
            _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
            lock.hold("sleep", saved)
        with mock.patch.object(lock, "_process", return_value=(True, None)):
            code, rows, _ = invoke(["lock", "release", "--force"])
        self.assertEqual(code, 0)
        self.assertEqual(lock.read()["pids"], [])
        self.assertEqual(rows[0]["retained_snapshot"], str(saved.resolve()))
        self.assertEqual(invoke(["lock", "release", "--force"])[0], 4)
        for owner in ("A", "B"):
            with mock.patch.dict(os.environ, SERGULATH_OWNER=owner):
                self.assertEqual(invoke(["settings", "set", f"{sleep.PAUSE}=true", "--restart"])[0], 4)
        self.stop.assert_not_called()
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(saved), "--restart"])[0], 0)
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())

    def test_reused_trial_pid_cannot_prevent_recovery(self):
        with mock.patch.object(lock, "_process", return_value=(True, "original")):
            lock.acquire("sleep run")
            _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
            lock.hold("sleep", saved)
            self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 4)
        with mock.patch.object(lock, "_process", return_value=(True, "replacement")):
            self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 0)
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())

    def test_legacy_cli_cannot_join_active_or_pending_sleep_lease(self):
        def legacy_owner():
            return json.loads(lock.lease_file().read_text(encoding="utf-8"))["owner"]

        with lock.steamvr("sleep run"):
            self.assertNotEqual(legacy_owner(), lock.owner())
            _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
            lock.hold("sleep", saved)
        self.assertNotEqual(legacy_owner(), lock.owner())
        self.assertEqual(lock.read()["owner"], lock.owner())
        self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 0)
        with lock.steamvr("settings set"):
            self.assertEqual(legacy_owner(), lock.owner())

    def test_runtime_dies_during_restart_keeps_recovery_pending(self):
        with mock.patch.object(steamvr, "missing_processes", side_effect=[[], ["vrserver.exe"], ["vrcompositor.exe"]]):
            code, rows, err = invoke(RUN)
            self.assertEqual(code, 4)
            self.assertFalse(rows[-1]["restored"])
            self.assertIn("vrserver.exe", err)
            saved, = settings.pending()
            self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 4)
            self.assertEqual(settings.pending(), [saved])
        self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 0)

    def test_pre_marker_trial_requires_verified_restore_with_or_without_hold(self):
        for held in (True, False):
            with self.subTest(held=held):
                _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
                record = json.loads(saved.read_text())
                del record["sleep_trial"]
                saved.write_text(json.dumps(record))
                if held:
                    lock.hold("sleep", saved)
                else:
                    self.assertNotEqual(invoke(["settings", "restore", "--restart"])[0], 0)
                retry = ["settings", "restore", "--snapshot", str(saved)]
                self.assertEqual(invoke(retry)[0], 2)
                self.start.side_effect = RuntimeError("startup failed")
                self.assertEqual(invoke([*retry, "--restart"])[0], 4)
                self.assertTrue(saved.exists())
                self.start.side_effect = None
                self.assertEqual(invoke([*retry, "--restart"])[0], 0)
                self.assertEqual(settings.read(), self.original)
                self.assertIsNone(lock.read())

    def test_force_release_cannot_displace_an_active_normal_command(self):
        with lock.steamvr("steamvr stop"):
            self.assertEqual(invoke(["lock", "release", "--force"])[0], 4)
            self.assertEqual(invoke(RUN)[0], 4)
        self.stop.assert_not_called()

    def test_interrupted_settings_set_reserves_snapshot_before_power_write(self):
        write = settings.write

        def interrupted(data, path):
            write(data, path)
            raise KeyboardInterrupt

        with mock.patch.object(settings, "write", side_effect=interrupted):
            self.assertEqual(invoke(["settings", "set", f"{sleep.SCREEN}=600"])[0], 4)
        saved, = settings.pending()
        self.assertEqual(settings.get(settings.read(), sleep.SCREEN), 600)
        with mock.patch.dict(os.environ, SERGULATH_OWNER="B"), \
                mock.patch.object(settings, "SNAPSHOTS", self.path.parent / "elsewhere"):
            self.assertEqual(invoke(RUN)[0], 4)
        self.stop.assert_not_called()
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(saved)])[0], 0)
        self.assertEqual(settings.read(), self.original)
        self.assertIsNone(lock.read())

    def test_settings_that_cannot_be_written_only_start_steamvr_again(self):
        with mock.patch.object(settings, "write", side_effect=RuntimeError("cannot write")):
            code, rows, err = invoke(RUN)
        self.assertEqual((code, rows), (4, []))
        self.assertIn("cannot write", err)
        self.assertEqual((self.stop.call_count, self.start.call_count), (1, 1))
        self.assertEqual(settings.pending(), [])
        self.assertIsNone(lock.live(lock.read()))

    def test_regular_restore_renames_explicit_symlink_only(self):
        _, original = settings.apply({"power.other": False}, self.path)
        link = self.path.parent / "backup.json"
        try:
            link.symlink_to(original)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(link)])[0], 0)
        self.assertEqual(settings.pending(), [original])
        self.assertTrue(link.with_name("backup.restored.json").is_symlink())
        self.assertEqual(settings.read(), self.original)

    def test_verified_orphan_remains_reserved_until_successful_retry(self):
        _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
        retry = ["settings", "restore", "--snapshot", str(saved), "--restart"]
        self.start.side_effect = RuntimeError("failed startup")
        self.assertEqual(invoke(retry)[0], 4)
        self.assertEqual(lock.sleep_snapshot(lock.live(lock.read())), saved.resolve())
        for owner in ("A", "B"):
            with mock.patch.dict(os.environ, SERGULATH_OWNER=owner):
                self.assertEqual(invoke(["settings", "set", f"{sleep.PAUSE}=true"])[0], 4)
        self.start.side_effect = None
        self.assertEqual(invoke(retry)[0], 0)
        self.assertEqual(settings.pending(), [])
        self.assertIsNone(lock.read())

    def test_renaming_regular_snapshot_cannot_reserve_steamvr(self):
        _, regular = settings.apply({"power.other": False}, self.path)
        renamed = regular.rename(regular.with_name("archive-sleep.json"))
        self.start.side_effect = RuntimeError("failed startup")
        self.assertEqual(invoke(["settings", "restore", "--snapshot", str(renamed), "--restart"])[0], 4)
        self.assertIsNone(lock.read())
        self.assertEqual(settings.read(), self.original)

    def test_unheld_sleep_snapshot_requires_matching_owner_file_and_keys(self):
        _, saved = settings.apply({sleep.PAUSE: False}, self.path, label="sleep")
        retry = ["settings", "restore", "--restart"]
        with mock.patch.dict(os.environ, SERGULATH_OWNER="B"):
            self.assertEqual(invoke(retry)[0], 4)
        record = json.loads(saved.read_text())
        for invalid in (dict(record, file=str(self.path.parent / "other")),
                        dict(record, changes=[dict(record["changes"][0], key="power.other")])):
            saved.write_text(json.dumps(invalid))
            self.assertEqual(invoke(retry)[0], 4)
        self.stop.assert_not_called()
        self.assertIsNone(lock.read())

    def test_late_start_during_write_keeps_trial_pending(self):
        with mock.patch.object(steamvr, "running_processes", side_effect=[set(), {"vrserver.exe"}, {"vrserver.exe"}]):
            code, rows, _ = invoke(RUN)
            self.assertEqual(code, 4)
            self.assertFalse(rows[-1]["restored"])
            saved, = settings.pending()
            self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 4)
            self.assertEqual(settings.pending(), [saved])
        self.start.assert_called_once()
        self.assertEqual(invoke(["settings", "restore", "--restart"])[0], 0)

    def test_wait_does_not_count_expired_user_interaction_as_active(self):
        hmd = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_ok", "user_interaction_timeout")
        with mock.patch.object(watch, "sample_devices", return_value=[hmd]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")

    def test_readback_mismatch_keeps_snapshot(self):
        def rewrite():
            settings.write({"power": {"turnOffScreensTimeout": 1800}}, self.path)

        self.start.side_effect = rewrite
        code, _, err = invoke(RUN)
        self.assertEqual(code, 4)
        self.assertIn("expected 300", err)
        self.assertEqual(len(settings.pending()), 1)

    def test_wait_accepts_active_hmd_when_controller_pose_is_invalid(self):
        hmd = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_ok", "user_interaction")
        controller = watch.DeviceSample("t", 0, 1, "controller", "left", True, False, "running_out_of_range", "")
        with mock.patch.object(watch, "sample_devices", return_value=[hmd, controller]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]["status"], "active")

    def test_virtual_and_pending_refused(self):
        settings.write({"steamvr": {"forcedDriver": "null"}}, self.path)
        self.assertIn("virtual headset", invoke(RUN)[2])
        settings.write(self.original, self.path)
        settings.apply({sleep.PAUSE: False}, self.path)
        self.assertEqual(invoke(RUN)[0], 4)
        self.stop.assert_not_called()

    def test_wait_ignores_controller_activity_while_hmd_is_in_standby(self):
        hmd = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_ok", "standby")
        controller = watch.DeviceSample("t", 0, 1, "controller", "left", True, True, "running_ok", "user_interaction")
        with mock.patch.object(watch, "sample_devices", return_value=[hmd, controller]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")

    def test_busy_even_in_same_working_folder(self):
        with lock.steamvr("suite run"):
            self.assertEqual(invoke(RUN)[0], 4)
            with mock.patch.dict(os.environ, SERGULATH_OWNER="B"):
                self.assertEqual(invoke(RUN)[0], 4)
        with lock.steamvr("sleep run"):
            self.assertEqual(invoke(["settings", "restore"])[0], 4)
        self.stop.assert_not_called()

    def test_wait_times_out_when_hmd_tracking_is_out_of_range(self):
        sample = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_out_of_range", "user_interaction")
        with mock.patch.object(watch, "sample_devices", return_value=[sample]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")

    def test_wait_observes_tracking_only(self):
        sample = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "running_ok", "standby")
        with mock.patch.object(watch, "sample_devices", return_value=[sample]):
            wait = ["sleep", "wait", "--timeout", "0.001"]
            code, rows, _ = invoke(wait)
            self.assertEqual(code, 1)
            self.assertEqual(rows[-1]["wake"], "unknown")
            sample.activity = "user_interaction"
            sample.pose_valid = False
            self.assertEqual(invoke(wait)[0], 1)
            sample.pose_valid = True
            code, rows, _ = invoke(wait)
            self.assertEqual(code, 0)
            self.assertEqual(rows[0]["wake"], "unknown")
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_wait_times_out_for_disconnected_hmd(self):
        sample = watch.DeviceSample("t", 0, 0, "hmd", "-", False, True, "running_ok", "user_interaction")
        with mock.patch.object(watch, "sample_devices", return_value=[sample]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")

    def test_not_running(self):
        self.client.side_effect = steamvr.SteamVRNotRunning("stopped")
        self.assertEqual(invoke(RUN)[0], 3)
        self.assertEqual(invoke(["sleep", "wait", "--timeout", "1"])[0], 3)
        self.stop.assert_not_called()

    def test_wait_times_out_with_only_an_active_controller(self):
        sample = watch.DeviceSample("t", 0, 1, "controller", "left", True, True, "running_ok", "user_interaction")
        with mock.patch.object(watch, "sample_devices", return_value=[sample]):
            code, rows, _ = invoke(["sleep", "wait", "--timeout", "0.001"])
        self.assertEqual(code, 1)
        self.assertEqual(rows[-1]["status"], "waiting")

    def test_usage(self):
        for flags in (["--restart", "--keep-rendering"], ["--duration", "1", "--keep-rendering"],
                      ["--restart", "--duration", "nan"], ["--restart", "--duration", "0"],
                      ["--restart", "--duration", "1", "--screen-timeout", "inf"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit) as caught:
                invoke(["sleep", "run", *flags])
            self.assertEqual(caught.exception.code, 2)
        self.assertEqual(invoke(["sleep", "run", "--duration", "1", "--restart"])[0], 2)
        self.stop.assert_not_called()

    def test_wait_rejects_invalid_timeouts_before_connecting(self):
        self.client.side_effect = steamvr.SteamVRNotRunning("stopped")
        for timeout in ("0", "-1", "nan", "inf"):
            with self.subTest(timeout=timeout):
                with self.assertRaises(SystemExit) as caught:
                    invoke(["sleep", "wait", "--timeout", timeout])
                self.assertEqual(caught.exception.code, 2)
        self.client.assert_not_called()
