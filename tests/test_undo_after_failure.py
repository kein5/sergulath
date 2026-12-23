"""A command that changed SteamVR and then failed must say what is left and how to undo it."""

import json
import os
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
        self.enterContext(mock.patch.object(chaperone, "chaperone_file", lambda: self.root / "chaperone_info.vrchap"))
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
