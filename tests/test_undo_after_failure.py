"""A command that changed SteamVR and then failed must say what is left and how to undo it."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import hmd, view
from sergulath.core import chaperone, driver, lock, settings, steamvr
from tests.test_lock import _run

SET = ["settings", "set", "power.turnOffScreensTimeout=1800", "--restart"]
SURROGATE = ["settings", "set", r'power.name="\ud800"', "--restart"]  # JSON, but no text that a file can hold


class UndoAfterFailureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.file = self.root / "steamvr.vrsettings"
        self.file.write_text("{}")
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(self.root / "state"),
                                          VR_PATHREG_OVERRIDE=str(self.root / "openvrpaths.vrpath")))
        os.environ.pop("SERGULATH_OWNER", None)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.enterContext(mock.patch.object(settings, "settings_file", lambda: self.file))
        self.areas = self.root / "chaperone_info.vrchap"
        self.enterContext(mock.patch.object(chaperone, "chaperone_file", lambda: self.areas))
        self.enterContext(mock.patch.object(steamvr, "running_processes", lambda: {"vrserver.exe"}))
        self.headset = {"headset": "null", "universe": None, "calibration": None}
        self.enterContext(mock.patch.object(hmd, "_headset", lambda: self.headset))
        self.enterContext(mock.patch.object(view.window_capture, "require_supported"))
        self.enterContext(mock.patch.object(view, "_find_vr_view", return_value=None))
        self.enterContext(mock.patch.object(driver, "quit_steamvr"))
        self.start = self.enterContext(mock.patch.object(driver, "start_steamvr", side_effect=RuntimeError("no start")))

    def fails(self, argv, *said):
        code, _, err = _run(argv)
        self.assertEqual(code, output.FAILED)
        for text in said:
            self.assertIn(text, err)
        return err

    def undo(self, err):
        """Run the command the message names. It must put everything back."""
        command = err.rsplit("`", 2)[1]
        self.start.side_effect = None
        words = command.split(" --snapshot ")
        argv = words[0].split()[1:] + (["--snapshot", words[1].strip('"')] if words[1:] else [])
        code, _, err = _run(argv + (["--restart"] if argv[0] == "settings" else []))
        self.assertEqual(code, output.OK, err)
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertIsNone(lock.live(lock.read()))

    def test_a_failure_after_the_change_names_the_undo(self):
        for argv, undo in ((["hmd", "on"], "`sergulath hmd off`"), (["view", "open"], "`sergulath view close`"),
                           (SET, "`sergulath settings restore --snapshot ")):
            for error, said in ((RuntimeError("no start"), "no start"), (KeyboardInterrupt, "interrupted")):
                with self.subTest(argv, error=error):
                    self.start.side_effect = error
                    err = self.fails(argv, said, undo, "not undone")
                    self.assertLess(err.index(said), err.index(undo))
                    self.assertEqual("or add --restart" in err, argv == SET)
                    self.undo(err)

    def test_a_virtual_headset_that_did_not_come_up_names_the_undo(self):
        self.start.side_effect = None
        self.headset = {**self.headset, "headset": None}
        self.undo(self.fails(["hmd", "on"], "`sergulath hmd off`"))
        with mock.patch.object(hmd, "_headset", side_effect=steamvr.SteamVRNotRunning("gone")):  # it quit at once
            code, _, err = _run(["hmd", "on"])
        self.assertEqual(code, output.STEAMVR_NOT_RUNNING)
        self.undo(err)

    def test_a_driver_that_must_be_checked_first_is_not_skipped(self):
        """After Ctrl+C the driver was not handed over, so `hmd off` would leave SteamVR stopped."""
        registry = self.root / "openvrpaths.vrpath"

        def register():
            registry.write_text(json.dumps({"external_drivers": [str(driver.STAGE)]}))

        self.start.side_effect = KeyboardInterrupt
        with mock.patch.object(driver, "register", register), mock.patch.object(driver, "require_supported"):
            err = self.fails(["hmd", "on", "--with-driver"], "not undone", "`sergulath lock diagnose`")
        self.assertNotIn("hmd off", err)

    def test_a_failure_that_left_nothing_new_says_nothing_more(self):
        with mock.patch.object(settings, "apply", side_effect=PermissionError("denied")):
            self.assertNotIn("undo", self.fails(SET, "denied"))
        self.start.side_effect = None
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        self.start.side_effect = RuntimeError("no start")
        self.assertNotIn("undo", self.fails(["steamvr", "start"], "no start"))  # an earlier change is not its own
        self.assertNotIn("undo", self.fails(["hmd", "off"], "no start"))  # restored; only the start failed

    def steamvr(self, running):
        """A SteamVR that stops and starts. Returns what happened to it."""
        self.running, log = running, []

        def turn(on):
            log.append("start" if on else "stop")
            self.running = on

        self.enterContext(mock.patch.object(steamvr, "running_processes", lambda: {"vrserver.exe"} if self.running else set()))
        self.enterContext(mock.patch.object(driver, "quit_steamvr", lambda: turn(False)))
        self.enterContext(mock.patch.object(driver, "start_steamvr", lambda: turn(True)))
        return log

    def test_a_change_that_could_not_begin_starts_steamvr_again(self):
        Path("records").write_text("")  # no snapshot can be written here
        for running in (True, False):
            for argv in (SET, ["view", "open"], ["hmd", "on"]):
                with self.subTest(argv, running=running):
                    self.steamvr(running)
                    self.assertIn("records", self.fails(argv))
                    self.assertEqual(self.running, running)
                    self.assertEqual(self.file.read_text(), "{}")
                    self.assertIsNone(lock.live(lock.read()))

    def test_a_change_whose_output_nobody_takes_still_restarts_steamvr(self):
        """`settings set KEY=VALUE --restart | head -0` left SteamVR stopped."""
        lost = mock.patch.object(output, "emit", side_effect=output.Lost("the reader has gone"))
        for running in (True, False):
            for argv, content in ((SET, {"power": {"turnOffScreensTimeout": 1800}}), (["settings", "restore", "--restart"], {})):
                with self.subTest(argv, running=running):
                    log = self.steamvr(running)
                    with lost:
                        self.fails(argv, "the reader has gone")
                    self.assertEqual(log, ["stop", "start"] if running else ["start"])
                    self.assertEqual(json.loads(self.file.read_text()), content)

    def test_without_restart_a_lost_output_starts_nothing(self):
        log = self.steamvr(False)
        with mock.patch.object(output, "emit", side_effect=output.Lost("the reader has gone")):
            self.fails(SET[:-1], "the reader has gone")
        self.assertEqual(log, [])

    def test_an_earlier_change_that_waits_for_its_undo_does_not_keep_steamvr_stopped(self):
        self.steamvr(True)
        self.assertEqual(_run(SET)[0], output.OK)
        with mock.patch.object(settings, "apply", side_effect=OSError("disk full")):
            self.fails(SET, "disk full")
        self.assertTrue(self.running)
        self.assertEqual(len(settings.pending()), 1)

    def test_a_running_steamvr_is_stopped_only_with_restart(self):
        self.steamvr(False)
        self.assertEqual(_run(SET[:-1])[0], output.OK)
        before = self.file.read_text()
        log = self.steamvr(True)
        for argv in (SET[:-1], ["settings", "restore"]):
            with self.subTest(argv):
                self.fails(argv, "--restart")
                self.assertEqual((log, self.file.read_text()), ([], before))

    def test_an_interruption_before_the_change_starts_steamvr_again(self):
        for argv in (SET, ["view", "open"], ["hmd", "on"]):
            with self.subTest(argv, interrupted="the change"):
                self.steamvr(True)
                with mock.patch.object(settings, "apply", side_effect=KeyboardInterrupt):
                    self.fails(argv, "interrupted")
                self.assertTrue(self.running)
            with self.subTest(argv, interrupted="the stop"):  # SteamVR goes on shutting down
                log = self.steamvr(True)
                with mock.patch.object(driver, "quit_steamvr", side_effect=[KeyboardInterrupt, None]) as quit_steamvr:
                    self.fails(argv, "interrupted")
                self.assertEqual((quit_steamvr.call_count, log), (2, ["start"]))

    def test_a_change_with_a_snapshot_left_waits_for_its_undo(self):
        """SteamVR must not start with settings that may be changed already; the message names the undo."""
        for argv, undo in ((SET, "`sergulath settings restore"), (["view", "open"], "`sergulath view close`")):
            with self.subTest(argv):
                log = self.steamvr(True)
                with mock.patch.object(settings, "write", side_effect=KeyboardInterrupt):
                    err = self.fails(argv, "interrupted", undo)
                self.assertEqual(log, ["stop"])
                self.undo(err)
                self.assertTrue(self.running)

    def in_use(self, file=None):
        """The settings file, or this one, cannot be replaced, as when another program has it open on Windows."""
        replace = Path.replace

        def refusing(path, target):
            if Path(target).name == (file or self.file).name:
                raise PermissionError(13, "in use")
            return replace(path, target)

        return mock.patch.object(Path, "replace", refusing)

    def nothing_left(self):
        self.assertEqual((settings.pending(), chaperone.universe_pending()), ([], []))
        self.assertIsNone(lock.live(lock.read()))
        self.assertEqual([p.name for p in self.root.rglob("*") if p.name.endswith("tmp")], [])

    def test_settings_that_cannot_be_written_leave_nothing_to_undo(self):
        for argv, said in ((SET, "in use"), (["view", "open"], "in use"), (["hmd", "on"], "in use"), (SURROGATE, "surrogates")):
            with self.subTest(argv):
                log = self.steamvr(True)
                with self.in_use():
                    err = self.fails(argv, said)
                self.assertNotIn("undo", err)
                self.assertEqual(str(self.file) in err, argv != SURROGATE)
                self.assertEqual((log, self.file.read_text()), (["stop", "start"], "{}"))
                self.nothing_left()

    def keep_areas(self):
        """What `chaperone apply` leaves: a snapshot of the play areas from before."""
        kept = self.root / chaperone.SNAPSHOTS / "20261224T000000.json"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"file": str(self.areas), "content": '{"universes": []}'}))

    def test_a_restore_that_cannot_write_starts_steamvr_again_and_can_be_repeated(self):
        for change, restore, file in ((lambda: _run(SET), ["settings", "restore", "--restart"], self.file),
                                      (lambda: _run(["view", "open", "--timeout", "0.1"]), ["view", "close"], self.file),
                                      (lambda: _run(["hmd", "on"]), ["hmd", "off"], self.file),
                                      (self.keep_areas, ["chaperone", "restore"], self.areas)):
            for running in (True, False):
                with self.subTest(restore, running=running):
                    self.steamvr(False)
                    change()
                    before = self.file.read_text()
                    log = self.steamvr(running)
                    with self.in_use(file):
                        self.fails(restore, "in use", str(file))
                    self.assertEqual((log, self.running), (["stop", "start"] if running else [], running))
                    self.assertEqual(self.file.read_text(), before)
                    self.assertEqual(_run(restore)[0], output.OK)
                    self.assertTrue(self.running)
                    self.assertEqual((json.loads(self.file.read_text()), chaperone.pending()), ({}, []))
                    self.nothing_left()

    def test_an_hmd_off_that_puts_back_only_the_settings_says_that_steamvr_stays_stopped(self):
        self.areas.write_text('{"universes": [{"universeID": "7"}]}')
        self.steamvr(True)
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        with self.in_use(self.areas):
            self.fails(["hmd", "off"], "in use", "SteamVR remains stopped", "`sergulath hmd off`")
        self.assertFalse(self.running)
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)
        self.assertTrue(self.running)
        self.assertEqual(json.loads(self.areas.read_text())["universes"], [{"universeID": "7"}])
        self.nothing_left()

    def test_a_snapshot_that_cannot_be_written_is_not_left_half_written(self):
        write = Path.write_text

        def full(path, text, **kwargs):
            write(path, text[:10], **kwargs)
            raise OSError(28, "No space left on device")

        with mock.patch.object(Path, "write_text", full):
            for change in (lambda: settings.apply({"power.x": 1}, self.file), lambda: chaperone.ensure_universe(path=self.areas)):
                with self.assertRaisesRegex((OSError, RuntimeError), "No space left"):
                    change()
        self.nothing_left()

    def test_a_changed_file_stays_a_link_and_keeps_its_permissions(self):
        other = self.root / "elsewhere"
        other.mkdir()
        files = (self.file, self.areas)
        for file in files:
            real = other / file.name
            real.write_text("{}")
            real.chmod(0o600)
            file.unlink(missing_ok=True)
            try:
                file.symlink_to(real)
            except OSError as e:
                self.skipTest(f"no links here: {e}")
        mode = stat.S_IMODE(os.stat(self.file).st_mode)
        kept = self.root / "kept.json"
        kept.write_text(json.dumps({"file": str(self.areas), "content": '{"universes": []}'}))
        self.steamvr(False)
        for name, change in (("set", lambda: _run(SET[:-1])), ("restore", lambda: _run(["settings", "restore"])),
                             ("hmd on", lambda: chaperone.ensure_universe(path=self.areas)),
                             ("chaperone restore", lambda: chaperone.write_back(kept))):
            with self.subTest(name):
                before = [f.read_text() for f in files]
                change()
                self.assertNotEqual([f.read_text() for f in files], before)
                self.assertEqual([(f.is_symlink(), stat.S_IMODE(os.stat(f).st_mode)) for f in files], [(True, mode)] * 2)
        self.assertEqual(sorted(p.name for p in other.iterdir()), sorted(f.name for f in files))

    def test_steamvr_that_does_not_come_back_does_not_hide_the_first_error(self):
        Path("records").write_text("")
        for argv in (SET, ["view", "open"], ["hmd", "on"]):
            with self.subTest(argv):
                self.steamvr(True)
                with mock.patch.object(driver, "start_steamvr", side_effect=driver.DriverError("Steam was not found")):
                    self.fails(argv, "records", "could not be started again", "Steam was not found")

    def test_damaged_settings_do_not_restart_steamvr(self):
        self.file.write_text("{")
        for argv in (SET, ["view", "open"]):
            with self.subTest(argv):
                log = self.steamvr(True)
                self.fails(argv, self.file.name)
                self.assertEqual(log, [])

    def test_a_child_command_leaves_the_undo_to_its_parent(self):
        parent = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(parent.communicate)
        lock.lease_file().parent.mkdir()
        lock.lease_file().write_text(json.dumps({
            "owner": lock.owner(), "command": "hmd run", "since": "t", "holds": [], "pids": [parent.pid],
            "starts": {str(parent.pid): lock._process(parent.pid)[1]}}))
        self.assertNotIn("undo", self.fails(["view", "open"], "no start"))
        self.assertEqual(len(lock.live(lock.read())["holds"]), 1)

    def test_the_original_error_survives_a_lease_that_cannot_be_read(self):
        def start(*_):
            lock.lease_file().write_text("{")
            raise RuntimeError("no start")

        self.start.side_effect = start
        self.fails(["view", "open"])


if __name__ == "__main__":
    unittest.main()
