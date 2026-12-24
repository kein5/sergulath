"""SteamVR's play area file ends as it began, and damage to it or a snapshot is found while SteamVR still runs."""

import contextlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import chaperone as command
from sergulath.commands import hmd
from sergulath.core import chaperone, driver, lock, settings, steamvr
from tests.test_lock import _run

AREA = {"jsonid": "chaperone_info", "version": 5, "universes": [{"universeID": "424242", "play_area": [2, 3]}]}
DAMAGED = {"cut off": '{"universes": [', "empty": "", "a list": "[]", "universes of another shape": '{"universes": [1]}',
           "no list of universes": '{"universes": {}}', "not UTF-8": b"\xff\xfe"}


class PlayAreaCase(unittest.TestCase):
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
        self.assertIn(path.name, err)
        self.stop.assert_not_called()
        self.assertEqual(self.files(), before)
        self.assertEqual((lock.live(lock.read()) or {}).get("holds", []), (held or {}).get("holds", []))
        return err

    def damage(self, path, content):
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def keep(self, content):
        self.kept = getattr(self, "kept", 0) + 1  # each snapshot has a name of its own
        path = Path(f"records/chaperone/20261222T{self.kept:06}.json").resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        with lock.steamvr("chaperone apply"):
            lock.hold("chaperone", path)
        return path


class DamagedPlayAreaTest(PlayAreaCase):
    def test_a_damaged_play_area_stops_the_virtual_headset_before_anything_changes(self):
        for name, content in DAMAGED.items():
            self.damage(self.area, content)
            for command in (["hmd", "on"], ["hmd", "run", "--", sys.executable]):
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


class PlayAreaApplyTest(PlayAreaCase):
    """A snapshot that is there always has a hold, so whoever finds it also finds who made it."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(steamvr, "background_client", lambda: contextlib.nullcontext(mock.Mock())))
        self.enterContext(mock.patch.object(command, "_headset", return_value="null"))
        self.enterContext(mock.patch.object(chaperone, "read", return_value=chaperone.State("ok", (4.0, 4.0))))
        self.enterContext(mock.patch.object(chaperone, "export_live", return_value=""))
        self.commit = self.enterContext(mock.patch.object(chaperone, "apply"))

    def apply(self):
        return _run(["chaperone", "apply", "--size", "4", "4"])

    def test_the_lease_names_the_snapshot_when_the_play_area_changes(self):
        def commit(*_):
            snapshot, = chaperone.pending()
            self.assertEqual(json.loads(snapshot.read_text())["content"], json.dumps(AREA))
            self.assertEqual([(h["label"], h["snapshot"]) for h in lock.read()["holds"]], [("chaperone", str(snapshot.resolve()))])

        self.commit.side_effect = commit
        code, _, err = self.apply()
        self.assertEqual((code, err), (output.OK, ""))
        self.commit.assert_called_once()

    def test_a_play_area_that_cannot_be_reserved_is_not_changed_and_leaves_no_snapshot(self):
        write = lock._write

        def full(lease):
            if lease and lease["holds"]:
                raise OSError("disk full")
            write(lease)

        with mock.patch.object(lock, "_write", full):
            code, _, err = self.apply()
        self.assertEqual(code, output.FAILED)
        self.assertIn("disk full", err)
        self.commit.assert_not_called()
        self.assertEqual(list(Path("records/chaperone").iterdir()), [])
        self.assertEqual(self.apply()[0], output.OK)  # nothing pending is in the way


class PlayAreaOrderTest(PlayAreaCase):
    """`chaperone apply` keeps the whole file. Under the virtual headset that has the area `hmd on` added in it."""

    OWN = {"universeID": "2", "play_area": [5, 6]}  # someone's own play area for the virtual headset

    def do(self, *steps):
        for step in steps:
            if step == "apply":  # what it leaves: a snapshot, and a changed play area
                before = self.area.read_text() if self.area.exists() else None
                self.keep({"file": str(self.area), "content": before})
                data = json.loads(before) if before else {"universes": []}
                data["universes"] = [{**u, "play_area": [4, 4]} for u in data["universes"]] or [{"universeID": "9"}]
                self.area.write_text(json.dumps(data))
                continue
            code, out, err = _run([*step.split(), "--format", "json"])
            self.assertEqual(code, output.OK, err)
        return json.loads(out) if step != "apply" else None

    def areas(self):
        return chaperone.universes(self.area.read_text()) if self.area.exists() else None

    def test_the_file_ends_as_it_began_whatever_is_undone_first(self):
        on, off, restore = "hmd on", "hmd off", "chaperone restore"
        for name, begin in {"real": AREA["universes"], "own virtual": [*AREA["universes"], self.OWN], "none": [], "no file": None}.items():
            for steps in ((on, "apply", off, restore), (on, "apply", restore, off), ("apply", on, off, restore),
                          (on, "apply", off, on, restore, off), (on, "apply", off, on, off, restore), (on, "apply", off, restore, on, off)):
                with self.subTest(name, steps=steps):
                    self.area.unlink(missing_ok=True)
                    if begin is not None:
                        self.area.write_text(json.dumps({**AREA, "universes": begin}))
                    before = self.areas()
                    self.do(*steps)
                    self.assertEqual(self.areas(), before)
                    self.assertFalse(chaperone.pending() or chaperone.universe_pending())

    def test_the_virtual_play_area_stays_while_the_virtual_headset_is_on_again(self):
        self.do("hmd on", "apply", "hmd off", "hmd on")
        self.assertEqual(self.do("chaperone restore")["left_out"], [])
        self.assertIn("2", self.areas())  # without one, SteamVR opens Room Setup

    def test_restore_says_what_it_left_out(self):
        self.do("hmd on", "apply", "hmd off")
        finding, = json.loads(_run(["lock", "diagnose", "--format", "json"])[1])["findings"]
        self.assertEqual(finding["keys"], {self.area.name: "differs"})
        self.area.write_text(json.dumps(AREA))  # only the virtual play area had been changed
        finding, = json.loads(_run(["lock", "diagnose", "--format", "json"])[1])["findings"]
        self.assertEqual(finding["keys"], {self.area.name: "before"})
        record = self.do("chaperone restore")
        self.assertEqual((record["matches_snapshot"], record["left_out"]), (True, ["2"]))
        self.do("hmd on", "apply", "hmd off")
        self.assertIn("without the virtual headset's play area", _run(["chaperone", "restore"])[1])
        self.do("apply")
        self.assertNotIn("without", _run(["chaperone", "restore"])[1])

    def test_only_a_play_area_that_hmd_off_took_out_since_is_left_out(self):
        self.do("hmd on", "hmd off")
        self.area.write_text(json.dumps({**AREA, "universes": [*AREA["universes"], self.OWN]}))  # made by hand since
        own = self.areas()
        self.do("apply", "chaperone restore")
        self.assertEqual(self.areas(), own)
        self.area.write_text(json.dumps(AREA))
        self.do("hmd on", "apply", "hmd off")
        noted = sorted(chaperone.UNIVERSE_SNAPSHOTS.glob("*.restored.json"))[-1]
        record, kept = json.loads(noted.read_text()), chaperone.pending()[0]
        whole = json.loads(kept.read_text())["content"]
        for name, other in {"another snapshot": {**record, "also_in": ["20200101T000000.json"]}, "another file": {**record, "file": "elsewhere"},
                            "from an older version": {k: v for k, v in record.items() if k != "also_in"}, "unusable": {**record, "also_in": 5},
                            "damaged": None}.items():
            with self.subTest(name):
                noted.write_text(json.dumps(other) if other else "{")
                self.assertEqual((chaperone.load_snapshot(kept)["content"], chaperone.load_snapshot(kept)["left_out"]), (whole, []))
        noted.write_text(json.dumps(record))
        loaded = chaperone.load_snapshot(kept)
        self.assertEqual((loaded["left_out"], json.loads(loaded["content"])), (["2"], AREA))
        for content in ('{"universes": [', "[]", '{"universes": [1]}', None):  # as the file was before `chaperone apply`
            with self.subTest(content):
                kept.write_text(json.dumps({"file": str(self.area), "content": content}))
                self.assertEqual(chaperone.load_snapshot(kept), {"file": str(self.area), "content": content, "left_out": []})

    def test_what_steamvr_added_to_the_file_meanwhile_is_kept(self):
        self.area.unlink()
        self.do("hmd on")  # makes the file
        data = json.loads(self.area.read_text())
        self.area.write_text(json.dumps({**data, "universes": [*data["universes"], *AREA["universes"]]}))
        self.do("apply", "hmd off")
        self.assertEqual(self.do("chaperone restore")["left_out"], ["2"])
        self.assertEqual(self.areas(), chaperone.universes(json.dumps(AREA)))

    def test_a_snapshot_from_before_the_virtual_headset_is_put_back_whole(self):
        self.do("apply", "hmd on", "hmd off")
        self.assertEqual(self.do("chaperone restore")["left_out"], [])
        self.assertEqual(self.area.read_text(), json.dumps(AREA))


if __name__ == "__main__":
    unittest.main()
