"""Restoring from a file that is not a settings snapshot must not cost the user a running SteamVR."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import view
from sergulath.core import driver, settings, steamvr
from tests.test_lock import _run

KEY = "power.turnOffScreensTimeout"


class WrongFileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.file = self.root / "steamvr.vrsettings"
        self.file.write_text(json.dumps({"power": {"turnOffScreensTimeout": 1800}}))
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(self.root / "state"), SERGULATH_OWNER="A"))
        self.enterContext(mock.patch.object(settings, "SNAPSHOTS", self.root / "records" / "settings"))
        self.enterContext(mock.patch.object(settings, "settings_file", lambda: self.file))
        self.enterContext(mock.patch.object(steamvr, "running_processes", lambda: {"vrserver.exe"}))
        # `view` needs a display on Linux, which CI does not have.
        self.enterContext(mock.patch.object(view.window_capture, "require_supported"))
        self.stop = self.enterContext(mock.patch.object(driver, "quit_steamvr"))
        self.start = self.enterContext(mock.patch.object(driver, "start_steamvr"))
        settings.SNAPSHOTS.mkdir(parents=True)

    def snapshot(self, name, content):
        path = settings.SNAPSHOTS / name
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        return path

    def record(self, **fields):
        return {"file": str(self.file), "changes": [{"key": KEY, "before": 300, "after": 1800}], **fields}

    def wrong(self):
        return {"cut off": json.dumps(self.record())[:30], "empty": "", "a list": [],
                "a play area snapshot": {"taken": "t", "file": str(self.root / "chaperone_info.vrchap"), "content": None},
                "no settings file": self.record(file=None), "no changes": self.record(changes=None),
                "a change without its old value": self.record(changes=[{"key": KEY}]),
                "a key without a section": self.record(changes=[{"key": "power", "before": 1}])}

    def refused(self, path, *command):
        before = self.file.read_bytes()
        code, out, err = _run([*command])
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn(str(path), err)
        self.stop.assert_not_called()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(path.is_file())  # still there, not marked as restored

    def test_the_named_file_is_checked_before_steamvr_stops(self):
        for name, content in self.wrong().items():
            path = self.snapshot("20261222T000000.json", content)
            for extra in ([], ["--allow-virtual-before"]):
                with self.subTest(name, extra=extra):
                    self.refused(path, "settings", "restore", "--restart", "--snapshot", str(path), *extra)
        path = self.snapshot("20261222T000000.json", self.record())
        self.assertEqual(_run(["settings", "restore", "--restart", "--snapshot", str(path)])[0], output.OK)
        self.stop.assert_called_once()
        self.start.assert_called_once()
        self.assertEqual(json.loads(self.file.read_text()), {"power": {"turnOffScreensTimeout": 300}})

    def test_the_pending_snapshot_is_checked_before_steamvr_stops(self):
        for command, label in ((["view", "close"], "view"), (["hmd", "off"], "hmd")):
            for name, content in self.wrong().items():
                with self.subTest(name, command=command):
                    self.refused(self.snapshot(f"20261222T000000-{label}.json", content), *command)
        self.snapshot("20261222T000000-view.json", self.record())
        self.assertEqual(_run(["view", "close"])[0], output.OK)
        self.stop.assert_called_once()
        self.start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
