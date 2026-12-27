"""`lock diagnose`: what an interrupted session left, and who can undo it. It must change nothing."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import chaperone, driver, lock, registration, settings, steamvr
from tests.test_lock import _run

# Runs one change and dies, as if killed, at the moment its snapshot would be saved under its own name.
STOPS_BEFORE_ITS_SNAPSHOT = """import os, sys
from pathlib import Path
from sergulath.core import chaperone, lock, settings
replace = Path.replace
Path.replace = lambda self, target: os._exit(9) if self.resolve().parents[1].name == "records" else replace(self, target)
command, label, file = sys.argv[1:]
with lock.steamvr(command):
    if label == "chaperone":
        chaperone.read, chaperone.export_live = lambda vr: chaperone.State("ok", None), lambda vr: ""
        chaperone.snapshot(None, Path(file))
    else:
        settings.apply({"power.turnOffScreensTimeout": 1800}, Path(file), label=label, reserve=True)
"""


class DiagnoseTest(unittest.TestCase):
    """Folder `a` leaves something behind, folder `b` diagnoses it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.a, self.b, self.state = self.root / "a dir", self.root / "b", self.root / "state"
        self.a.mkdir()
        self.b.mkdir()
        self.vrsettings, self.area = self.root / "steamvr.vrsettings", self.root / "chaperone_info.vrchap"
        self.area.write_text(json.dumps({"universes": [{"universeID": "424242", "play_area": [2, 3], "time": "then"}]}))
        self.registry = self.root / "openvrpaths.vrpath"
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(self.state),
                                          VR_PATHREG_OVERRIDE=str(self.registry)))
        os.environ.pop("SERGULATH_OWNER", None)
        self.enterContext(mock.patch.object(settings, "settings_file", lambda: self.vrsettings))
        self.enterContext(mock.patch.object(chaperone, "chaperone_file", lambda: self.area))
        self.running = {"vrserver.exe"}
        self.enterContext(mock.patch.object(steamvr, "running_processes", lambda: self.running))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.b)

    def leave(self, command, folder=None):
        """What `command` leaves pending once its process has ended. Returns the snapshot."""
        os.chdir(folder or self.a)
        try:
            with lock.steamvr(command):
                if command == "chaperone apply":
                    saved = Path("records/chaperone/20261222T000000.json").resolve()
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_text(json.dumps({"file": str(self.area), "content": self.area.read_text()}))
                    lock.hold("chaperone", saved)
                    return saved
                keys, label = {"settings set": ({"power.turnOffScreensTimeout": 1800}, ""),
                               "view open": ({"steamvr.showMirrorView": True}, "view"),
                               "hmd on": ({"steamvr.forcedDriver": "null"}, "hmd"),
                               "sleep run": ({"power.turnOffScreensTimeout": 1800}, "sleep")}[command]
                return settings.apply(keys, self.vrsettings, label=label, reserve=True)[1].resolve()
        finally:
            os.chdir(self.b)

    def leave_area(self, folder=None):
        """The play area snapshot of an `hmd on` in `folder`."""
        area = (folder or self.a) / "records/chaperone/universe/20261222T000000-hmd.json"
        area.parent.mkdir(parents=True)
        area.write_text(json.dumps({"file": str(self.area), "universe": "2", "added": True}))
        return area

    def write(self, **fields):
        self.state.mkdir(exist_ok=True)
        lease = {"owner": os.path.normcase(str(self.a)), "command": "steamvr start", "since": "t", "pids": [],
                 "holds": [], **fields}
        lock.lease_file().write_text(json.dumps(lease), encoding="utf-8")

    def files(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None) for p in self.root.rglob("*")}

    def diagnose(self, status, code):
        """Both formats agree, nothing on disk changes, and a forced release is never suggested."""
        before = self.files()
        with (mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("must not stop SteamVR")),
              mock.patch.object(driver, "start_steamvr", side_effect=AssertionError("must not start SteamVR")),
              mock.patch.object(lock, "_try_lock", side_effect=AssertionError("must not probe markers"))):
            text = _run(["lock", "diagnose"])
            result = _run(["lock", "diagnose", "--format", "json"])
        self.assertEqual(self.files(), before)
        self.assertEqual((text[0], result[0]), (code, code), text[1] + text[2])
        self.assertEqual(len(result[1].splitlines()), 1)
        record = json.loads(result[1])
        self.assertEqual((record["status"], record["exit"]), (status, code), record)
        self.assertTrue(record["limits"])
        self.assertIn(status, text[1])
        self.assertNotIn("lock release", text[1] + result[1])
        for command in (record["next"]["check"], record["next"]["command"]):
            if command and record["next"]["actor"] == "owner":
                self.assertIn(command, text[1])
                cli.build_parser().parse_args(shlex.split(command.replace("\\", "/"))[1:])
        return record, text[1]

    def test_no_lease_is_clear_and_creates_nothing(self):
        record, _ = self.diagnose("clear_in_scope", output.OK)
        self.assertFalse(self.state.exists())
        self.assertEqual((record["owner"], record["mine"], record["pids"], record["findings"]), (None, None, [], []))
        self.assertIsNone(record["next"]["command"])

    def test_a_pending_change_names_the_folder_and_the_command_that_undoes_it(self):
        for command, kind, undo in (("settings set", "settings", 'sergulath settings restore --snapshot "{}"'),
                                    ("view open", "view", "sergulath view close"),
                                    ("hmd on", "hmd", "sergulath hmd off"),
                                    ("chaperone apply", "chaperone", "sergulath chaperone restore")):
            with self.subTest(command):
                saved = self.leave(command)
                record, text = self.diagnose("blocked", output.NOT_MET)
                self.assertEqual(record["owner"], os.path.normcase(str(self.a)))
                self.assertIs(record["mine"], False)
                finding, = record["findings"]
                self.assertEqual((finding["kind"], finding["state"], finding["folder"], finding["snapshot"]),
                                 (kind, "pending", str(self.a), str(saved)))
                self.assertEqual((record["next"]["actor"], record["next"]["folder"], record["next"]["command"]),
                                 ("owner", str(self.a), undo.format(saved)))
                self.assertIn(str(self.a), text)
                saved.unlink()

    def test_documented_view_diagnosis_matches_the_cli_in_another_folder(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "lease-diagnosis.md"
        section = guide.read_text(encoding="utf-8").split("### Read the current JSON output", 1)[1]
        example = json.loads(section.split("```json", 1)[1].split("```", 1)[0])
        self.leave("view open")
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["next"]["folder"], str(self.a))
        example["next"]["folder"] = str(self.a)
        finding, = record["findings"]
        expected, = example.pop("findings")
        self.assertEqual({key: finding[key] for key in expected}, expected)
        step = example.pop("next")
        self.assertEqual({key: record["next"][key] for key in step}, step)
        self.assertEqual({key: record[key] for key in example}, example)

    def test_changes_are_undone_newest_first(self):
        older = self.leave("settings set")
        newer = self.leave("view open")
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(len(record["findings"]), 2)
        self.assertEqual(record["next"]["command"], "sergulath view close")
        newer.rename(newer.with_suffix(".restored.json"))
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(sorted(f["state"] for f in record["findings"]), ["pending", "restored"])
        self.assertEqual(record["next"]["command"], f'sergulath settings restore --snapshot "{older}"')

    def test_a_restored_change_is_history(self):
        saved = self.leave("settings set")
        saved.rename(saved.with_suffix(".restored.json"))
        record, _ = self.diagnose("clear_in_scope", output.OK)
        self.assertEqual(record["findings"][0]["state"], "restored")

    def test_the_owner_sees_its_own_lease(self):
        self.leave("view open", folder=self.b)
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertIs(record["mine"], True)
        self.assertEqual(record["next"]["command"], "sergulath view close")

    def test_a_process_that_may_hold_the_lease_withholds_the_undo(self):
        saved = self.leave("view open")
        holds = lock.read()["holds"]
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        start = lock._process(child.pid)[1]
        gone = 2 ** 22 + 12345
        cases = {
            "running": ([child.pid], {str(child.pid): start}, "running", "blocked", "wait"),
            "start not recorded": ([child.pid], {}, "unverified", "review", "wait"),
            "reused": ([child.pid], {str(child.pid): start + "0"}, "reused", "blocked", "owner"),
            "exited": ([gone], {str(gone): "1"}, "exited", "blocked", "owner"),
            "exited parent, running child": ([gone, child.pid], {str(gone): "1", str(child.pid): start},
                                             "running", "blocked", "wait"),
        }
        for name, (pids, starts, state, status, actor) in cases.items():
            with self.subTest(name):
                self.write(holds=holds, pids=pids, starts=starts, input_pid=pids[-1])
                record, _ = self.diagnose(status, output.NOT_MET)
                self.assertEqual((record["pids"][-1]["state"], record["pids"][-1]["roles"]), (state, ["input"]))
                self.assertEqual(record["next"]["actor"], actor)
                self.assertEqual(record["next"]["command"], None if actor == "wait" else "sergulath view close")
        self.assertTrue(saved.is_file())

    def test_unclear_evidence_withholds_the_undo(self):
        def hold(label, snapshot):
            return [{"label": label, "snapshot": str(snapshot), "since": "t"}]

        saved = self.leave("view open")
        elsewhere = self.root / "notes" / "20261222T000000-view.json"
        elsewhere.parent.mkdir()
        elsewhere.write_text("{}")
        odd = self.root / 'a"$(x)' / "records" / "settings" / "1.json"
        cases = {
            "snapshot_missing": {"holds": hold("view", saved.with_name("gone-view.json"))},
            "owner_mismatch": {"holds": hold("view", saved), "owner": "C"},
            "owner_missing": {"holds": hold("view", saved), "owner": None},
            "unrecognized_hold": {"holds": hold("view", elsewhere)},
            "interrupted_command": {"pids": [2 ** 22 + 12345], "starts": {}},
        }
        if os.name == "posix":  # Windows forbids the quote in a file name
            odd.parent.mkdir(parents=True)
            odd.write_text("{}")
            cases["unsafe_path"] = {"holds": hold("settings 1.json", odd), "owner": str(odd.parents[2])}
        for reason, fields in cases.items():
            with self.subTest(reason):
                self.write(**fields)
                record, _ = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["command"]), (reason, None))
        with self.subTest("a network path is not looked up"):
            self.write(holds=hold("view", r"\\server\share\records\settings\1-view.json"))
            record, _ = self.diagnose("review", output.NOT_MET)
            self.assertEqual((record["findings"][0]["state"], record["next"]["reason"]), ("unknown", "unrecognized_hold"))
        with self.subTest("a newer snapshot the command would pick instead"):
            self.write(holds=hold("view", saved))
            saved.with_name("29991231T000000-view.json").write_text("{}")
            record, _ = self.diagnose("review", output.NOT_MET)
            self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("another_snapshot", None))

    def test_a_command_that_stopped_before_its_snapshot_was_saved_has_nothing_to_undo(self):
        for command, label, kind in (("settings set", "", "settings"), ("view open", "view", "view"), ("hmd on", "hmd", "hmd"),
                                     ("sleep run", "sleep", "sleep"), ("chaperone apply", "chaperone", "chaperone")):
            with self.subTest(command):
                file = self.area if kind == "chaperone" else self.vrsettings
                before = file.read_bytes() if file.is_file() else None
                done = subprocess.run([sys.executable, "-c", STOPS_BEFORE_ITS_SNAPSHOT, command, label, str(file)], cwd=self.a,
                                      env={**os.environ, "PYTHONPATH": str(Path(cli.__file__).parents[1])})
                self.assertEqual(done.returncode, 9)
                self.assertEqual(file.read_bytes() if file.is_file() else None, before)
                self.running = {"steam.exe"}
                record, text = self.diagnose("review", output.NOT_MET)
                finding, = record["findings"]
                self.assertEqual((finding["kind"], finding["state"], finding["reason"], finding["folder"]),
                                 (kind, "not_started", None, str(self.a)))
                self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("interrupted_command", None))
                self.assertIn("the change has not been made", text)
                self.assertIn("`sergulath steamvr start`", text)
                os.chdir(self.a)
                with lock.steamvr("steamvr start"):  # the next command drops the hold
                    pass
                os.chdir(self.b)
                self.diagnose("clear_in_scope", output.OK)

    def test_a_snapshot_that_was_saved_and_is_gone_is_not_taken_for_a_change_that_did_not_start(self):
        saved = self.leave("view open")
        saved.with_name("20261222T000000-view.tmp").write_text("{}")  # of another command
        saved.unlink()
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["findings"][0]["state"], record["next"]["reason"]), ("missing", "snapshot_missing"))

    def test_a_sleep_trial_points_to_its_own_check(self):
        self.leave("sleep run")
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["owner"], os.path.normcase(str(self.a)))
        self.assertEqual((record["next"]["check"], record["next"]["command"]), ("sergulath sleep status", None))

    def test_each_changed_key_is_compared_with_the_settings_now(self):
        """The person who decides sees whether undoing would overwrite something newer. Never the values."""
        self.vrsettings.write_text('{"power": {"turnOffScreensTimeout": 300}}')
        saved = self.leave("settings set")
        key = "power.turnOffScreensTimeout"
        for now, comparison, said in (({"power": {"turnOffScreensTimeout": 1800}}, "after", "still changed"),
                                      ({"power": {"turnOffScreensTimeout": 300}}, "before", "already back"),
                                      ({"power": {"turnOffScreensTimeout": 777.25}}, "neither", "now a different value"),
                                      ({}, "neither", "now a different value")):
            with self.subTest(now):
                self.vrsettings.write_text(json.dumps(now))
                record, text = self.diagnose("blocked", output.NOT_MET)
                self.assertEqual(record["findings"][0]["keys"], {key: comparison})
                self.assertIn(f"{key}: {said}", text)
                self.assertNotIn("777.25", text + json.dumps(record))  # a file name can hold 777
                self.assertEqual(record["next"]["command"], f'sergulath settings restore --snapshot "{saved}"')
        lock.lease_file().unlink()
        self.vrsettings.write_text('{"power": {"turnOffScreensTimeout": 1800}}')
        os.chdir(self.a)
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual(record["findings"][0]["keys"], {key: "after"})

    def test_a_value_of_another_type_or_a_change_without_effect_is_told_apart(self):
        self.vrsettings.write_text('{"steamvr": {"showMirrorView": true}}')
        self.leave("view open")  # it was on already
        record, text = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["findings"][0]["keys"], {"steamvr.showMirrorView": "both"})
        self.vrsettings.write_text('{"steamvr": {"showMirrorView": 1}}')
        record, text = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["findings"][0]["keys"], {"steamvr.showMirrorView": "neither"})

    def test_settings_that_cannot_be_compared_do_not_stop_the_diagnosis(self):
        saved = self.leave("settings set")
        other = self.root / "other.vrsettings"
        for name, change in {"another settings file": lambda: mock.patch.object(settings, "settings_file", lambda: other),
                             "no SteamVR": lambda: mock.patch.object(settings, "settings_file", side_effect=RuntimeError("none")),
                             "damaged settings": lambda: mock.patch.object(settings, "read", side_effect=ValueError("bad")),
                             "settings of another shape": lambda: mock.patch.object(settings, "read", return_value=[])}.items():
            with self.subTest(name), change():
                record, text = self.diagnose("blocked", output.NOT_MET)
                self.assertIsNone(record["findings"][0]["keys"])
                self.assertIn("not compared with the current values", text)
                self.assertIn(str(saved), record["next"]["command"])

    def test_a_damaged_snapshot_withholds_the_undo_that_would_fail(self):
        saved = self.leave("settings set")
        saved.write_text(saved.read_text()[:40])
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("snapshot_damaged", None))
        self.assertEqual(record["findings"][0]["state"], "pending")
        lock.lease_file().unlink()
        os.chdir(self.a)
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual(record["next"]["reason"], "unclaimed_snapshot")

    def test_a_change_the_lease_no_longer_names_is_found_in_its_folder(self):
        for command, kind in (("settings set", "settings"), ("view open", "view"), ("hmd on", "hmd"),
                              ("sleep run", "sleep"), ("chaperone apply", "chaperone")):
            with self.subTest(command):
                saved = self.leave(command)
                lock.lease_file().unlink()  # a forced release, or a damaged lease moved away
                record, _ = self.diagnose("clear_in_scope", output.OK)
                self.assertEqual((record["roots"], record["findings"]), ([str(self.b)], []))
                self.assertIn("other_folders_unsearched", record["limits"])
                os.chdir(self.a)
                record, text = self.diagnose("review", output.NOT_MET)
                finding, = record["findings"]
                self.assertEqual((finding["kind"], finding["state"], finding["snapshot"], finding["reason"]),
                                 (kind, "pending", str(saved), "unclaimed_snapshot"))
                self.assertEqual((record["next"]["reason"], record["next"]["folder"], record["next"]["command"]),
                                 ("unclaimed_snapshot", str(self.a), None))
                self.assertIn(str(saved), text)
                saved.rename(saved.with_suffix(".restored.json"))
                self.assertEqual(self.diagnose("clear_in_scope", output.OK)[0]["findings"], [])
                os.chdir(self.b)

    def test_a_change_the_lease_names_is_undone_before_an_unclaimed_one(self):
        old = self.leave("settings set")
        lock.lease_file().unlink()
        new = self.leave("view open")
        record, text = self.diagnose("blocked", output.NOT_MET)  # from b: the lease leads to folder a
        self.assertEqual(record["roots"], [str(self.b), str(self.a)])
        self.assertEqual({f["snapshot"]: f["reason"] for f in record["findings"]},
                         {str(old): "unclaimed_snapshot", str(new): None})
        self.assertEqual(record["next"]["command"], "sergulath view close")
        self.assertIn(str(old), text)
        new.rename(new.with_suffix(".restored.json"))
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["folder"]), ("unclaimed_snapshot", str(self.a)))

    def test_a_newer_unclaimed_change_withholds_the_undo_of_an_older_one(self):
        self.leave("settings set")
        lock.lease_file().rename(self.root / "first")  # as if each change used its own SERGULATH_STATE_DIR
        newer = self.leave("settings set")
        (self.root / "first").replace(lock.lease_file())
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("unclaimed_snapshot", None))
        newer.rename(newer.with_suffix(".restored.json"))
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertIn("settings restore", record["next"]["command"])

    def test_the_play_area_of_a_virtual_headset_goes_with_its_hold(self):
        saved = self.leave("hmd on")
        self.leave_area()
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual([f["snapshot"] for f in record["findings"]], [str(saved)])
        self.assertEqual(record["next"]["command"], "sergulath hmd off")

    def test_an_hmd_off_that_stopped_between_settings_and_play_area_is_finished_with_hmd_off(self):
        saved = self.leave("hmd on")
        area = self.leave_area()
        saved.rename(saved.with_suffix(".restored.json"))
        self.running = {"python.exe"}  # `hmd off` stops SteamVR first
        record, text = self.diagnose("blocked", output.NOT_MET)
        finding, = record["findings"]
        self.assertEqual((finding["kind"], finding["state"], finding["reason"], finding["snapshot"], finding["keys"]),
                         ("hmd", "partly_restored", None, str(saved), None))
        self.assertEqual((record["next"]["reason"], record["next"]["folder"], record["next"]["command"], record["next"]["effect"]),
                         ("pending_change", str(self.a), "sergulath hmd off", "starts_or_restarts_steamvr"))
        self.assertIn(f"hmd: partly restored, since {finding['since']}, {saved}", text)
        self.assertIn("has not finished with the virtual headset's play area", text)
        area.rename(area.with_name(area.stem + ".restored.json"))
        record, _ = self.diagnose("clear_in_scope", output.OK)
        self.assertEqual([f["state"] for f in record["findings"]], ["restored"])

    def test_a_play_area_applied_under_the_virtual_headset_is_undone_before_the_rest_of_hmd_off(self):
        saved = self.leave("hmd on")  # the later snapshot has the virtual play area in it and would bring it back
        self.leave_area()
        applied = self.leave("chaperone apply")
        saved.rename(saved.with_suffix(".restored.json"))
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["next"]["command"], "sergulath chaperone restore")
        applied.rename(applied.with_suffix(".restored.json"))
        self.assertEqual(self.diagnose("blocked", output.NOT_MET)[0]["next"]["command"], "sergulath hmd off")

    def test_a_play_area_left_without_a_lease_names_what_takes_it_out(self):
        hint = "`sergulath hmd off` in that folder takes it out"
        saved = self.leave("hmd on")
        area = self.leave_area()
        saved.rename(saved.with_suffix(".restored.json"))
        lock.lease_file().unlink()  # such as after `driver unregister`, which drops a hold without its snapshot
        os.chdir(self.a)
        record, text = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("unclaimed_snapshot", None))
        self.assertIn(hint, text)
        content = area.read_text()
        area.write_text("{")  # `hmd off` would refuse it
        record, text = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("snapshot_damaged", None))
        self.assertNotIn(hint, text)
        area.write_text(content)
        applied = self.leave("chaperone apply")  # to be undone first: it has the virtual play area in it
        lock.lease_file().unlink()
        os.chdir(self.a)
        self.assertNotIn(hint, self.diagnose("review", output.NOT_MET)[1])
        applied.unlink()
        self.assertIn(hint, self.diagnose("review", output.NOT_MET)[1])
        area.unlink()
        self.leave("settings set")
        lock.lease_file().unlink()
        os.chdir(self.a)
        self.assertNotIn(hint, self.diagnose("review", output.NOT_MET)[1])

    def test_the_rest_of_an_hmd_off_is_only_named_when_it_is_this_session_s(self):
        saved = self.leave("hmd on")
        area = self.leave_area()
        lease = json.loads(lock.lease_file().read_text())
        saved.rename(saved.with_suffix(".restored.json"))
        for owner, reason in ((None, "owner_missing"), ("someone else", "owner_mismatch")):
            with self.subTest(reason):
                lock.lease_file().write_text(json.dumps({**lease, "owner": owner}))
                record, _ = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["command"]), (reason, None))
        lock.lease_file().write_text(json.dumps(lease))
        other = saved.with_name("20990101T000000-hmd.json")  # `hmd off` would restore this one as well
        other.write_text(saved.with_suffix(".restored.json").read_text())
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("another_snapshot", None))
        other.unlink()
        area.write_text("{")
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("snapshot_damaged", None))
        area.unlink()
        self.leave_area(self.b)  # another folder's play area is not this hold's
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual({f["kind"]: (f["state"], f["reason"]) for f in record["findings"]},
                         {"hmd": ("restored", None), "universe": ("pending", "unclaimed_snapshot")})
        lock.lease_file().unlink()
        os.chdir(self.b)
        self.assertEqual(self.diagnose("review", output.NOT_MET)[0]["next"]["reason"], "unclaimed_snapshot")

    def test_a_play_area_is_compared_with_the_one_before_the_change(self):
        saved = self.leave("chaperone apply")
        before, key = self.area.read_text(), "chaperone_info.vrchap"
        for now, comparison, said in ((before.replace("[2, 3]", "[777.25, 4]"), "differs", "not the play area from before"),
                                      (before, "before", "already back"), (before.replace("then", "now"), "before", "already back"),
                                      ("{", "differs", "not the play area from before")):
            with self.subTest(now):
                self.area.write_text(now)
                record, text = self.diagnose("blocked", output.NOT_MET)
                self.assertEqual(record["findings"][0]["keys"], {key: comparison})
                self.assertIn(f"{key}: {said}", text)
                self.assertNotIn("777.25", text + json.dumps(record))
                self.assertEqual(record["next"]["command"], "sergulath chaperone restore")
        self.area.unlink()
        self.assertEqual(self.diagnose("blocked", output.NOT_MET)[0]["findings"][0]["keys"], {key: "differs"})
        for name, change in {"another file": mock.patch.object(chaperone, "chaperone_file", lambda: self.root / "other"),
                             "no SteamVR": mock.patch.object(chaperone, "chaperone_file", side_effect=RuntimeError("none"))}.items():
            with self.subTest(name), change:
                record, text = self.diagnose("blocked", output.NOT_MET)
                self.assertIsNone(record["findings"][0]["keys"])
                self.assertIn("not compared with the current values", text)
        self.area.write_text(before)
        lock.lease_file().unlink()
        os.chdir(self.a)
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["findings"][0]["snapshot"], record["findings"][0]["keys"]), (str(saved), {key: "before"}))

    def test_a_damaged_play_area_snapshot_withholds_the_undo_that_would_fail(self):
        saved = self.leave("chaperone apply")
        for content in (saved.read_text()[:30], "[]", json.dumps({"file": str(self.area)})):
            with self.subTest(content):
                saved.write_text(content)
                record, _ = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["folder"], record["next"]["command"]),
                                 ("snapshot_damaged", str(self.a), None))
        saved.unlink()
        held = self.leave("hmd on")
        area = self.a / "records/chaperone/universe/20261222T000000-hmd.json"
        area.parent.mkdir(parents=True)
        for content in ('{"file": ', "[]", json.dumps({"file": str(self.area)})):
            with self.subTest(content, hmd=True):
                area.write_text(content)
                record, text = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["folder"], record["next"]["command"]),
                                 ("snapshot_damaged", str(self.a), None))
                self.assertEqual({f["snapshot"]: f["reason"] for f in record["findings"]},
                                 {str(held): None, str(area): "snapshot_damaged"})
                self.assertIn(f"universe: pending, {area}", text)
        area.rename(area.with_name("aside"))  # what `hmd off` says to do
        self.assertEqual(self.diagnose("blocked", output.NOT_MET)[0]["next"]["command"], "sergulath hmd off")

    def test_a_running_command_is_waited_for_before_an_unclaimed_change(self):
        self.leave("settings set", folder=self.b)
        self.write(pids=[os.getpid()], starts={str(os.getpid()): lock._process(os.getpid())[1]})
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual((record["next"]["actor"], record["next"]["reason"]), ("wait", "running_command"))

    def test_a_folder_that_cannot_be_searched_is_an_error_not_clear(self):
        (self.b / "records").mkdir()
        (self.b / "records" / "settings").touch()
        record, _ = self.diagnose("error", output.FAILED)
        self.assertIn("settings", record["reason"])

    def drivers(self, *folders):
        self.registry.write_text(json.dumps({"external_drivers": [str(folder) for folder in folders]}))

    def add_driver(self, session):
        """What `driver run` or `hmd on --with-driver` in folder `a` records, with a real receipt."""
        self.drivers()
        os.chdir(self.a)
        try:
            with mock.patch.object(driver, "register", lambda: self.drivers(driver.STAGE)):
                return registration.add(session)
        finally:
            os.chdir(self.b)

    def test_a_driver_left_registered_is_reported_even_after_the_lease_moved_on(self):
        self.add_driver("not-for-display")
        self.write(command="driver run", pids=[2 ** 22 + 12345])
        for lease in ("the interrupted command", "gone"):
            with self.subTest(lease):
                record, text = self.diagnose("review", output.NOT_MET)
                finding, = record["findings"]
                self.assertEqual((finding["kind"], finding["state"], finding["reason"], finding["receipt"]),
                                 ("registration", "pending", "driver_left_registered", str(registration.receipt())))
                self.assertEqual((finding["driver"], finding["owner"]),
                                 (str(driver.STAGE), os.path.normcase(str(self.a))))
                self.assertEqual((record["next"]["reason"], record["next"]["check"], record["next"]["command"]),
                                 ("driver_left_registered", "sergulath driver status", None))
                self.assertIn(f"{driver.STAGE} is still registered, by {os.path.normcase(str(self.a))}", text)
                self.assertNotIn("not compared with the current values", text)
                self.assertNotIn("not-for-display", text + json.dumps(record))
                lock.lease_file().unlink(missing_ok=True)
        self.drivers()  # taken out by hand: nothing is left
        self.assertEqual(self.diagnose("clear_in_scope", output.OK)[0]["findings"], [])

    def test_the_undo_of_a_virtual_headset_needs_its_driver_handed_over(self):
        saved = self.leave("hmd on")
        added = self.add_driver(str(saved))
        record, _ = self.diagnose("review", output.NOT_MET)  # `hmd off` would leave SteamVR stopped
        self.assertEqual((record["next"]["reason"], record["next"]["folder"], record["next"]["command"]),
                         ("driver_left_registered", str(self.a), None))
        self.assertEqual({f["kind"]: f["state"] for f in record["findings"]}, {"hmd": "pending", "registration": "pending"})
        registration.hand_over(added)
        record, text = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual(record["next"]["command"], "sergulath hmd off")
        self.assertEqual({f["kind"]: f["state"] for f in record["findings"]},
                         {"hmd": "pending", "registration": "handed_over"})
        self.assertIn("`hmd off` removes it", text)
        for change in ({"added": None}, {"spent": True}, {"present_before": True}):
            with self.subTest(change):  # `hmd off` refuses each of them
                registration._write({**added, "deferred": True, **change})
                self.assertEqual(self.diagnose("review", output.NOT_MET)[0]["next"]["reason"], "driver_left_registered")
        registration.hand_over(added)
        saved.rename(saved.with_suffix(".restored.json"))  # `settings restore` leaves the driver behind
        record, _ = self.diagnose("review", output.NOT_MET)
        self.assertEqual((record["next"]["reason"], record["next"]["folder"]), ("driver_left_registered", str(self.a)))

    def test_a_driver_registered_on_purpose_or_already_removed_is_not_reported(self):
        added = self.add_driver("not-for-display")
        for name, receipt in {"removed, then registered by someone else": {**added, "spent": True, "removed": True},
                              "registered by hand": {**registration._identity("s"), "manual": True},
                              "another list of drivers": {**added, "registry": str(self.root / "other.vrpath")}}.items():
            with self.subTest(name):
                registration._write(receipt)
                self.assertEqual(self.diagnose("clear_in_scope", output.OK)[0]["findings"], [])
        registration._write({**registration._identity("s"), "manual": True, "spent": True})  # its removal failed
        self.assertEqual(self.diagnose("review", output.NOT_MET)[0]["next"]["reason"], "driver_left_registered")

    def test_the_driver_of_another_installation_is_reported(self):
        with mock.patch.object(driver, "STAGE", self.root / "other/build/driver/sergulath"):
            self.add_driver("not-for-display")
        finding, = self.diagnose("review", output.NOT_MET)[0]["findings"]
        self.assertEqual(finding["driver"], str(self.root / "other/build/driver/sergulath"))

    def test_a_running_command_may_still_need_its_driver(self):
        self.add_driver("not-for-display")
        self.write(command="driver run", pids=[os.getpid()], starts={str(os.getpid()): lock._process(os.getpid())[1]})
        record, _ = self.diagnose("blocked", output.NOT_MET)
        self.assertEqual((record["next"]["actor"], record["next"]["reason"]), ("wait", "running_command"))

    def test_a_driver_record_that_cannot_be_checked_is_not_clear(self):
        added = self.add_driver("not-for-display")
        whole = registration.receipt().read_text()
        for name, content in {"truncated": whole[:40], "not an object": "[]", "no driver": '{"registry": "x"}',
                              "duplicate key": '{"path": "a", ' + whole[1:]}.items():
            with self.subTest(name):
                registration.receipt().write_text(content)
                self.drivers(driver.STAGE)
                record, _ = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("receipt_damaged", None))
                self.assertEqual(record["findings"][0]["state"], "unknown")
                self.drivers(self.root / "someone/elses/driver")  # none of ours is left to explain
                self.diagnose("clear_in_scope", output.OK)
        registration._write(added)
        for name, content in {"truncated": '{"external', "not an object": "[]", "not a list": '{"external_drivers": 1}'}.items():
            with self.subTest(drivers=name):
                self.registry.write_text(content)
                record, _ = self.diagnose("review", output.NOT_MET)
                self.assertEqual((record["next"]["reason"], record["next"]["command"]), ("drivers_unreadable", None))
        self.registry.unlink()  # SteamVR has no list, so it loads no driver of ours
        self.diagnose("clear_in_scope", output.OK)

    def test_a_lease_that_cannot_be_read_is_an_error_not_free(self):
        self.state.mkdir()
        for name, content in {
            "truncated": '{"owner": "A"', "not an object": "[]", "duplicate key": '{"owner": "A", "owner": "B"}',
            "pids of text": '{"owner": "A", "pids": ["1"]}', "hold without a snapshot": '{"holds": [{"label": "view"}]}',
            "not a number": '{"owner": "A", "extra": NaN}', "too large": json.dumps({"extra": "x" * 2 ** 20}),
        }.items():
            with self.subTest(name):
                lock.lease_file().write_text(content, encoding="utf-8")
                record, _ = self.diagnose("error", output.FAILED)
                self.assertEqual("too large" in record["reason"], name == "too large", record["reason"])
                self.assertIsNone(record["next"]["command"])

    def test_steamvr_left_stopped_is_reported(self):
        """A command waits for SteamVR to stop and to start, and can be interrupted in between."""
        start = "`sergulath steamvr start`"
        for name, prepare, expected, advised in (
                ("nothing left", lambda: None, ("clear_in_scope", output.OK), True),
                ("interrupted", lambda: self.write(pids=[2 ** 22 + 12345]), ("review", output.NOT_MET), True),
                ("a change to undo", lambda: self.leave("view open"), ("blocked", output.NOT_MET), False),
                ("a driver to check", lambda: self.add_driver("not-for-display"), ("review", output.NOT_MET), False),
                ("a command at work", lambda: self.write(pids=[os.getpid()], starts={
                    str(os.getpid()): lock._process(os.getpid())[1]}), ("blocked", output.NOT_MET), False)):
            with self.subTest(name):
                prepare()
                self.running = {"steam.exe"}
                record, text = self.diagnose(*expected)
                self.assertIs(record["steamvr_running"], False)
                self.assertIn("headset_not_probed", record["limits"])
                self.assertIn("SteamVR: not running", text)
                self.assertEqual(start in text, advised)
                self.running = {"vrserver.exe"}
                record, text = self.diagnose(*expected)
                self.assertIs(record["steamvr_running"], True)
                self.assertIn("SteamVR: running", text)
                self.assertNotIn(start, text)

    def test_the_diagnosis_goes_on_without_a_list_of_processes(self):
        for name, unreadable in (("denied", {"side_effect": OSError("denied")}),
                                 ("no /proc", {"return_value": set()})):
            with self.subTest(name), mock.patch.object(steamvr, "running_processes", **unreadable):
                record, text = self.diagnose("clear_in_scope", output.OK)
                self.assertIsNone(record["steamvr_running"])
                self.assertIn("SteamVR: unknown", text)
                self.assertNotIn("steamvr start", text)

    def test_a_lease_that_keeps_changing_is_an_error(self):
        self.write()
        real, count = lock._process, iter(range(100))

        def process(pid):  # another client replaces the lease during every scan
            self.write(pids=[pid], since=str(next(count)))
            return real(pid)

        self.write(pids=[2 ** 22 + 12345])
        with mock.patch.object(lock, "_process", process):
            code, out, _ = _run(["lock", "diagnose", "--format", "json"])
        self.assertEqual((code, json.loads(out)["status"]), (output.FAILED, "error"))
        self.assertIn("changed", json.loads(out)["reason"])


if __name__ == "__main__":
    unittest.main()
