"""The SteamVR lease shared by sessions on one PC, and snapshots taken over a virtual headset."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.commands import hmd
from sergulath.core import driver, host, lock, settings


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class LeaseTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SERGULATH_STATE_DIR": self.dir.name, "SERGULATH_OWNER": "A"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def _other_live_process(self):
        """A real process of another owner, holding the lease while it runs."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        lease = {"owner": "B", "command": "suite run", "since": "t", "pids": [child.pid], "holds": []}
        lock._write(lease)
        return lease

    def test_aged_guard_cannot_be_reclaimed_while_owner_is_inside(self):
        guard = lock.state_dir() / (lock.LEASE_NAME + ".guard")
        guard.mkdir()  # abandoned by a new client, whose OS lock has been released
        os.utime(guard, (1, 1))
        with lock._guard():
            with self.assertRaises(OSError):
                guard.unlink()  # delayed cleanup by an old client
            os.utime(guard, (1, 1))
            with mock.patch.object(lock, "GUARD_WAIT_S", 0), self.assertRaises(lock.Busy):
                with lock._guard():
                    self.fail("second recovery entered the critical section")
            self.assertTrue(guard.exists())
        with lock._guard():
            self.assertTrue(guard.exists())

    def test_legacy_marker_is_never_removed_by_a_new_client(self):
        guard = lock.state_dir() / (lock.LEASE_NAME + ".guard")
        guard.touch()
        os.utime(guard, (1, 1))
        with self.assertRaisesRegex(RuntimeError, "legacy"):
            lock.acquire("sleep run")
        self.assertTrue(guard.is_file())
        self.assertIsNone(lock.read())

    def test_delayed_force_release_cannot_displace_sleep_or_recovery(self):
        snapshot = Path(self.dir.name) / "test-sleep.json"
        snapshot.touch()
        with lock.steamvr("sleep run"):
            self.assertEqual(_run(["lock", "release", "--force"])[0], 4)
            lock.hold("sleep", snapshot)
        with lock.steamvr("settings restore"):
            self.assertEqual(_run(["lock", "release", "--force"])[0], 4)
            self.assertEqual(lock.read()["command"], "sleep restore")
            self.assertEqual(lock.sleep_snapshot(lock.read()), snapshot.resolve())
            snapshot.unlink()
            self.assertEqual(_run(["lock", "release", "--force"])[0], 4)
        self.assertIsNone(lock.read())

    def test_unknown_identity_does_not_allow_force_during_recovery(self):
        snapshot = Path(self.dir.name) / "test-sleep.json"
        snapshot.touch()
        lock.hold("sleep", snapshot)
        with mock.patch.object(lock, "_process", return_value=(True, None)):
            with lock.steamvr("settings restore"):
                self.assertEqual(_run(["lock", "release", "--force"])[0], 4)
                with self.assertRaises(lock.Busy):
                    lock.acquire("settings restore")

    def test_crashed_command_with_inaccessible_reused_pid_releases_os_lock(self):
        for command in ("settings set", "sleep run"):
            with self.subTest(command=command):
                script = ("from sergulath.core import lock\nimport os\n"
                          f"with lock.steamvr({command!r}): os._exit(0)")
                subprocess.run([sys.executable, "-c", script], check=True, timeout=10)
                with mock.patch.object(lock, "_process", return_value=(True, None)):
                    self.assertIsNone(lock.live(lock.read()))

    def test_inaccessible_pid_is_reported_as_unverified(self):
        lock._write({"owner": "B", "command": "settings set", "pids": [123], "starts": {"123": "old"}})
        with mock.patch.object(lock, "_process", return_value=(True, None)):
            code, out, _ = _run(["lock", "status", "--format", "json"])
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["lease"]["unverified_pids"], [123])
            self.assertIn("unverified", _run(["lock", "status"])[1])
            with self.assertRaisesRegex(lock.Busy, "unverified"):
                lock.acquire("steamvr stop")

    def test_free_lease_is_taken_and_given_back(self):
        with lock.steamvr("steamvr stop"):
            lease = lock.read()
            self.assertEqual((lease["owner"], lease["pids"]), ("A", [os.getpid()]))
        self.assertIsNone(lock.read())

    def test_another_owner_with_a_running_process_is_refused(self):
        self._other_live_process()
        with self.assertRaises(lock.Busy) as caught:
            with lock.steamvr("hmd on"):
                self.fail("must not run")
        self.assertIn("owner B", str(caught.exception))
        self.assertEqual(lock.read()["owner"], "B")  # untouched

    def test_the_same_owner_shares_it(self):
        self._other_live_process()
        with mock.patch.dict(os.environ, {"SERGULATH_OWNER": "B"}):
            with lock.steamvr("hmd on"):  # e.g. a suite's child command
                self.assertEqual(len(lock.read()["pids"]), 2)
            self.assertEqual(len(lock.read()["pids"]), 1)

    def test_driver_free_hmd_wrapper_only_delegates_to_inherited_driver_commands(self):
        for command in ("driver run", "driver register", "driver unregister"):
            child = [sys.executable, "-c", f"from sergulath.core import lock\nwith lock.steamvr({command!r}): pass"]
            with self.subTest(command=command), lock.steamvr("hmd run"):
                with mock.patch.dict(os.environ, SERGULATH_RUN_TOKENS=""), self.assertRaises(lock.Busy):
                    lock.acquire(command)
                subprocess.run(child, check=True, timeout=10)
                with self.assertRaises(lock.Busy):
                    lock.acquire("hmd off")
            with lock.steamvr("hmd run --with-driver"), self.assertRaises(lock.Busy):
                lock.acquire(command)

    def test_only_inherited_run_wrappers_allow_child_suite(self):
        child = [sys.executable, "-c", "from sergulath.core import lock\nwith lock.steamvr('suite run'): pass"]
        for command in ("hmd run", "driver run"):
            with self.subTest(command=command), lock.steamvr(command):
                with mock.patch.dict(os.environ, {"SERGULATH_RUN_TOKENS": ""}), self.assertRaises(lock.Busy):
                    lock.acquire("suite run")
                subprocess.run(child, check=True, timeout=10)
                self.assertNotIn("suite_id", lock.read())
                self.assertEqual(lock.read()["pids"], [os.getpid()])

    def test_suite_excludes_independent_same_folder_commands_but_allows_children(self):
        snapshot = Path(self.dir.name) / "ours-hmd.json"
        snapshot.touch()
        with lock.steamvr("suite run"):
            lock.hold("hmd", snapshot)
            child = [sys.executable, "-c", "from sergulath.core import lock; lock.acquire('hmd off'); lock.release()"]
            subprocess.run(child, check=True)
            with mock.patch.dict(os.environ):
                del os.environ["SERGULATH_SUITE_ID"]
                with self.assertRaises(lock.Busy):
                    lock.acquire("hmd on")
        # A leftover hold is recoverable by the owner after the suite exits.
        with lock.steamvr("hmd off"):
            lock.unhold("hmd")
        self.assertIsNone(lock.read())

    def test_input_is_exclusive_until_release_even_for_same_owner(self):
        with lock.steamvr("overlay press"):
            with mock.patch.object(driver, "send") as send:
                code, out, _ = _run(["controller", "button", "--hand", "right", "--button", "trigger",
                                   "--state", "down", "--format", "json"])
                send.assert_not_called()
                self.assertEqual(json.loads(out)["status"], "busy")
                self.assertEqual(code, output.FAILED)
            with mock.patch.object(driver, "state", return_value={"left": {}, "right": {}}):
                self.assertEqual(_run(["controller", "state"])[0], output.OK)
        with lock.steamvr("controller button"):
            self.assertEqual(lock.read()["input_pid"], os.getpid())
        self.assertIsNone(lock.read())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux process state")
    def test_zombie_is_not_a_live_lease_holder(self):
        with mock.patch("sergulath.core.host.linux_process_state", return_value=("Z", "123")):
            self.assertFalse(lock.live({"pids": [os.getpid()], "holds": []}))

    def test_a_dead_holder_without_holds_is_stale(self):
        lock._write({"owner": "B", "command": "steamvr start", "since": "t", "pids": [2 ** 22 + 12345], "holds": []})
        with lock.steamvr("steamvr start"):
            self.assertEqual(lock.read()["owner"], "A")

    def test_a_hold_lasts_until_its_snapshot_is_restored(self):
        snapshot = Path(self.dir.name) / "20261126T000000-hmd.json"
        snapshot.write_text("{}")
        with mock.patch.dict(os.environ, {"SERGULATH_OWNER": "B"}):
            with lock.steamvr("hmd on"):
                lock.hold("hmd", snapshot)
        with self.assertRaises(lock.Busy):  # B's process ended, but the virtual headset is still on
            lock.acquire("steamvr stop")
        snapshot.rename(snapshot.with_name(snapshot.stem + ".restored.json"))  # B's `hmd off`
        with lock.steamvr("steamvr stop"):
            self.assertEqual(lock.read()["owner"], "A")

    def test_cli_refuses_with_exit_4_and_changes_nothing(self):
        self._other_live_process()
        with mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, out, err = _run(["steamvr", "stop", "--format", "json"])
        self.assertEqual(code, output.FAILED)
        self.assertEqual(json.loads(out)["status"], "busy")
        self.assertIn("lock release --force", err)

    def test_a_refusal_names_the_commands_that_undo_what_is_held(self):
        folder = Path(self.dir.name).resolve()
        saved = folder / "20261222T000000.json"
        restore = f'`sergulath settings restore --snapshot "{saved}"`'
        off, close, chaperone = "`sergulath hmd off`", "`sergulath view close`", "`sergulath chaperone restore`"
        cases = {
            "settings": ([f"settings {saved.name}"], [restore]),
            "headset": (["hmd"], [off]),
            "headset of a suite": (["0123456789abcdef0123456789abcdef-hmd"], [off]),
            "view": (["view"], [close]),
            "boundary": (["chaperone"], [chaperone]),
            "newest change first": ([f"settings {saved.name}", "hmd", "chaperone"], [chaperone, off, restore]),
            "running command only": ([], []),
        }
        saved.touch()
        for name, (labels, expected) in cases.items():
            with self.subTest(name):
                lock._write(None)
                with mock.patch.dict(os.environ, SERGULATH_OWNER="B"):
                    for label in labels:
                        lock.hold(label, saved)
                if not labels:
                    self._other_live_process()
                code, _, err = _run(["steamvr", "stop"])
                self.assertEqual(code, output.FAILED)
                named = sorted((c for c in (restore, off, close, chaperone) if c in err), key=err.index)
                self.assertEqual(named, expected, err)
                self.assertEqual("undo" in err, bool(expected), err)

    def test_read_only_commands_need_no_lease(self):
        self._other_live_process()
        code, out, _ = _run(["lock", "status", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(json.loads(out)["lease"]["owner"], "B")

    def test_delayed_release_cannot_clear_a_successor_hold(self):
        snapshot = Path(self.dir.name) / "settings.json"
        snapshot.touch()
        lock.hold("settings", snapshot)
        old = json.loads(_run(["lock", "status", "--format", "json"])[1])["lease_id"]
        with lock.steamvr("settings set"):
            lock.hold("settings", snapshot)
        release = ["lock", "release", "--force"]
        self.assertEqual(_run(release)[0], 4)
        self.assertEqual(_run([*release, "--lease-id", old])[0], 4)
        with mock.patch.dict(os.environ, SERGULATH_OWNER="C"), self.assertRaises(lock.Busy):
            lock.acquire("sleep run")
        current = json.loads(_run(["lock", "status", "--format", "json"])[1])["lease_id"]
        self.assertNotEqual(current, old)
        self.assertIn(current, _run(["lock", "status"])[1])
        self.assertEqual(_run([*release, "--lease-id", f" {current} "])[0], output.FAILED)
        self.assertEqual(_run([*release, "--lease-id", current])[0], 0)
        self.assertIsNone(lock.read())
        self.assertTrue(snapshot.exists())

    def test_release_rejects_a_blank_lease_id(self):
        snapshot = Path(self.dir.name) / "settings.json"
        snapshot.touch()
        lock.hold("settings", snapshot)
        before = lock.read()
        for blank in (["--lease-id", ""], ["--lease-id="], ["--lease-id", "   "], ["--lease-id", "\t"],
                      ["--lease-id", "\u3000"]):
            with self.subTest(args=blank):
                code, out, err = _run(["lock", "release", "--force", *blank])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--lease-id", err)
                self.assertEqual(lock.read(), before)

    def test_a_lease_that_cannot_be_read_is_not_a_free_one(self):
        lock._write({"owner": "B", "command": "hmd on", "since": "t", "pids": [], "holds": []})
        file = lock.lease_file()
        whole = file.read_bytes()
        for name, content in {"truncated": whole[:40], "empty": b"", "zero-filled": bytes(len(whole)),
                              "not UTF-8": b"\xff" + whole, "not an object": b"[]"}.items():
            file.write_bytes(content)
            for command in (["lock", "status"], ["steamvr", "stop"], ["lock", "release", "--force"]):
                with self.subTest(name, command=command), mock.patch.object(driver, "quit_steamvr") as stop:
                    code, out, err = _run(command)
                    self.assertEqual((code, out), (output.FAILED, ""))
                    self.assertIn(str(file), err)
                    stop.assert_not_called()
                    self.assertEqual(file.read_bytes(), content)
        file.rename(file.with_name("moved-away"))
        with mock.patch.object(driver, "quit_steamvr") as stop:
            self.assertEqual(_run(["lock", "status"])[:2], (output.OK, "free\n"))
            self.assertEqual(_run(["steamvr", "stop"])[0], output.OK)
        stop.assert_called_once()

    def test_a_lease_the_system_will_not_open_is_not_a_free_one(self):
        lock.lease_file().mkdir()  # refused on every platform, unlike a file without permissions
        code, out, err = _run(["lock", "status"])
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn(str(lock.lease_file()), err)

    def test_release_needs_force(self):
        self._other_live_process()
        self.assertEqual(_run(["lock", "release"])[0], output.USAGE)
        self.assertEqual(_run(["lock", "release", "--force"])[0], output.OK)
        self.assertIsNone(lock.read())


class VirtualBeforeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.file = self.root / "steamvr.vrsettings"
        self.patches = [mock.patch.object(settings, "SNAPSHOTS", self.root / "snapshots"),
                        mock.patch.object(settings, "settings_file", lambda: self.file)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def test_a_snapshot_over_a_virtual_headset_is_marked_and_refused(self):
        self.file.write_text(json.dumps({"steamvr": {"forcedDriver": "null"}, "driver_null": {"enable": True}}))
        _, snap = settings.apply(hmd.changes([0, 0, 1920, 1080]), self.file, label="hmd")
        self.assertEqual(json.loads(snap.read_text())["virtual_before"], ["steamvr.forcedDriver", "driver_null.enable"])
        with self.assertRaises(settings.SuspectSnapshot) as caught:
            settings.restore(snap)
        self.assertIn("keep the virtual headset", str(caught.exception))
        self.assertTrue(snap.is_file())  # still pending, nothing written
        settings.restore(snap, allow_virtual_before=True)  # on purpose only

    def test_the_hint_names_the_last_clean_snapshot(self):
        self.file.write_text(json.dumps({"steamvr": {}}))
        _, clean = settings.apply(hmd.changes([0, 0, 480, 270]), self.file, label="hmd")
        settings.restore(clean)
        self.file.write_text(json.dumps({"steamvr": {"forcedDriver": "null"}}))
        _, suspect = settings.apply(hmd.changes([0, 0, 480, 270]), self.file, label="hmd")
        with self.assertRaises(settings.SuspectSnapshot) as caught:
            settings.check_restorable(suspect)
        self.assertIn(clean.stem + ".restored.json", str(caught.exception))

    def test_hmd_on_refuses_over_someone_elses_virtual_headset(self):
        self.file.write_text(json.dumps({"steamvr": {"forcedDriver": "null"}}))
        with mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, _, err = _run(["hmd", "on"])
        self.assertEqual(code, output.FAILED)
        self.assertIn("already set to a virtual headset", err)
        self.assertEqual(list((self.root / "snapshots").glob("*.json")) if (self.root / "snapshots").exists() else [], [])

    def test_hmd_off_refuses_a_suspect_snapshot_before_stopping_steamvr(self):
        self.file.write_text(json.dumps({"steamvr": {"forcedDriver": "null"}}))
        settings.apply(hmd.changes([0, 0, 480, 270]), self.file, label="hmd")
        with mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, _, err = _run(["hmd", "off"])
        self.assertEqual(code, output.FAILED)
        self.assertIn("Not restored", err)

    def test_settings_restore_refuses_unless_allowed(self):
        self.file.write_text(json.dumps({"steamvr": {"forcedDriver": "null"}}))
        _, snap = settings.apply({"steamvr.forcedDriver": "lighthouse"}, self.file)
        with mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, _, err = _run(["settings", "restore", "--snapshot", str(snap)])
        self.assertEqual(code, output.FAILED)
        with mock.patch("sergulath.core.steamvr.running_processes", lambda: set()):
            code, _, _ = _run(["settings", "restore", "--snapshot", str(snap), "--allow-virtual-before"])
        self.assertEqual(code, output.OK)
        self.assertEqual(json.loads(self.file.read_text())["steamvr"]["forcedDriver"], "null")

    def test_settings_restore_rejects_an_empty_snapshot_without_using_the_latest(self):
        self.file.write_text(json.dumps({"demo": {"key": "before"}}))
        _, snap = settings.apply({"demo.key": "changed"}, self.file)
        spaces = (["--snapshot", " "], ["--snapshot=   "]) if host.WINDOWS else ()
        with mock.patch("sergulath.core.steamvr.running_processes", lambda: set()):
            for option in (["--snapshot", ""], ["--snapshot="], *spaces):
                with self.subTest(option=option):
                    code, _, err = _run(["settings", "restore", *option])
                    self.assertEqual(code, output.USAGE)
                    self.assertIn("--snapshot", err)
                    self.assertEqual(json.loads(self.file.read_text())["demo"]["key"], "changed")
                    self.assertTrue(snap.is_file())
            self.assertEqual(_run(["settings", "restore"])[0], output.OK)
        self.assertEqual(json.loads(self.file.read_text())["demo"]["key"], "before")


if __name__ == "__main__":
    unittest.main()
