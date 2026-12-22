"""A damaged play area file, or a damaged snapshot of it, must be found while SteamVR still runs."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import hmd
from sergulath.core import chaperone, driver, lock, settings, steamvr
from tests.test_lock import _run

AREA = {"jsonid": "chaperone_info", "version": 5, "universes": [{"universeID": "424242", "play_area": [2, 3]}]}
DAMAGED = {"cut off": '{"universes": [', "empty": "", "a list": "[]", "universes of another shape": '{"universes": [1]}',
           "no list of universes": '{"universes": {}}', "not UTF-8": b"\xff\xfe"}


class DamagedPlayAreaTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.file, self.area = self.root / "steamvr.vrsettings", self.root / "chaperone_info.vrchap"
        self.file.write_text("{}")
        self.area.write_text(json.dumps(AREA))
        self.registry = self.root / "openvrpaths.vrpath"
        self.registry.write_text(json.dumps({"config": [str(self.root)], "external_drivers": []}))
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(self.root / "state"), SERGULATH_OWNER="A",
                                          VR_PATHREG_OVERRIDE=str(self.registry)))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.enterContext(mock.patch.object(steamvr, "running_processes", lambda: {"vrserver.exe"}))
        self.enterContext(mock.patch.object(hmd, "_headset", return_value={
            "headset": "null", "universe": None, "calibration": None}))
        self.stop = self.enterContext(mock.patch.object(driver, "quit_steamvr"))
        self.start = self.enterContext(mock.patch.object(driver, "start_steamvr"))

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and "state" not in p.parts}

    def refused(self, path, *command):
        """Nothing changes, SteamVR keeps running, and the error names the file."""
        self.stop.reset_mock()
        before, held = self.files(), lock.live(lock.read())
        code, out, err = _run([*command])
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn(str(path), err)
        self.stop.assert_not_called()
        self.assertEqual(self.files(), before)
        self.assertEqual((lock.live(lock.read()) or {}).get("holds", []), (held or {}).get("holds", []))
        return err

    def damage(self, path, content):
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def test_a_damaged_play_area_stops_the_virtual_headset_before_anything_changes(self):
        for name, content in DAMAGED.items():
            self.damage(self.area, content)
            for command in (["hmd", "on"], ["hmd", "run", "--", "never-run"]):
                with self.subTest(name, command=command):
                    self.refused(self.area, *command)
        self.area.unlink()  # SteamVR has none yet: `hmd on` makes one
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)
        self.assertFalse(self.area.exists())

    def test_a_damaged_play_area_is_found_before_the_headset_is_put_back(self):
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        for name, content in DAMAGED.items():
            with self.subTest(name):
                self.damage(self.area, content)
                self.refused(self.area, "hmd", "off")
        self.area.rename(self.root / "aside")  # what the error says to do
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertFalse(chaperone.universe_pending() or settings.pending())

    def test_a_damaged_play_area_snapshot_is_found_before_the_headset_is_put_back(self):
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        saved, = chaperone.universe_pending()
        whole = json.loads(saved.read_text())
        for name, content in {"cut off": saved.read_text()[:30], "a list": "[]", "no file": json.dumps({**whole, "file": None}),
                              "no universe": json.dumps({**whole, "universe": 2}), "not UTF-8": b"\xff"}.items():
            with self.subTest(name):
                self.damage(saved, content)
                self.refused(saved, "hmd", "off")
        saved.rename(self.root / "aside")  # what the error says to do
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)  # the play area left behind does no harm
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)

    def keep(self, content):
        path = Path("records/chaperone/20261222T000000.json").resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        with lock.steamvr("chaperone apply"):
            lock.hold("chaperone", path)
        return path

    def test_a_damaged_whole_file_snapshot_is_found_before_steamvr_stops(self):
        record = {"file": str(self.area), "content": "{}"}
        for name, content in {"cut off": '{"file": ', "a list": "[]", "no file": {**record, "file": 5},
                              "no content": {"file": str(self.area)}, "content of another type": {**record, "content": {}}}.items():
            with self.subTest(name):
                self.refused(self.keep(content), "chaperone", "restore")

    def test_a_play_area_that_was_damaged_before_is_put_back_as_it_was(self):
        for name, content in DAMAGED.items():
            if isinstance(content, bytes):
                continue  # the snapshot keeps text
            with self.subTest(name):
                self.keep({"file": str(self.area), "content": content})
                self.area.write_text(json.dumps(AREA))
                code, out, err = _run(["chaperone", "restore", "--format", "json"])
                self.assertEqual((code, json.loads(out)["matches_snapshot"]), (output.OK, True), err)
                self.assertEqual(self.area.read_text(), content)
                self.assertFalse(chaperone.pending())
                self.assertIsNone(lock.live(lock.read()))
        self.keep({"file": str(self.area), "content": '{"universes": ['})
        self.start.side_effect = lambda: self.area.write_text(json.dumps(AREA))  # SteamVR writes its own
        code, out, _ = _run(["chaperone", "restore", "--format", "json"])
        self.assertEqual((code, json.loads(out)["matches_snapshot"]), (output.NOT_MET, False))
        self.assertIsNone(lock.live(lock.read()))


if __name__ == "__main__":
    unittest.main()
