"""Tests for `sergulath frame worn`: the headset is a stand-in for the script fed over SSH."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import frame, frame_worn
from tests.test_cli import _run

KEY = ("power", "turnOffScreensTimeout")
DEFAULTS = {KEY: 5.0}


class Headset:
    """Valve's defaults, the user's own settings, and standby unless its timeout is long."""

    def __init__(self, stored=None):
        self.stored = dict(stored or {})
        self.writes: list = []
        self.hosts: list[str] = []
        self.stays_asleep = self.keeps_changes = self.dies_after_write = False
        self.init_error = 0

    def values(self):
        return [{"section": s, "key": k, "value": self.stored.get((s, k), default), "stored": (s, k) in self.stored,
                 "stored_value": self.stored.get((s, k))} for (s, k), default in DEFAULTS.items()]

    def run(self, args, stdin=None, timeout=90):
        self.hosts.append(args[-2])
        assert "IVRSettings_003" in stdin
        words = dict(w.split("=", 1) for w in shlex.split(args[-1]) if "=" in w)
        ask = json.loads(words["SERGULATH_WORN"])
        if self.init_error:
            return subprocess.CompletedProcess(args, 3, json.dumps({"init_error": self.init_error}), "")
        records = [{"before": self.values()}]
        if ask["set"]:
            self.writes.append(ask["set"])
            if not (self.keeps_changes and None in [v for _, _, v in ask["set"]]):
                for s, k, v in ask["set"]:
                    self.stored.pop((s, k), None)
                    if v is not None:
                        self.stored[s, k] = v
            if self.dies_after_write:
                self.dies_after_write = False
                return subprocess.CompletedProcess(args, 255, "", "Connection closed")
            records.append({"after": self.values(),
                            "saved": all(self.stored.get((s, k)) == v for s, k, v in ask["set"])})
        awake = self.stored.get(KEY, 5.0) > 3600 and not self.stays_asleep
        records.append({"awake": awake, "activity": 0 if awake else 3, "pose_valid": awake})
        return subprocess.CompletedProcess(args, 0, "\n".join(map(json.dumps, records)), "")


class FrameWornTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)

    def use(self, headset):
        patch = mock.patch.object(frame, "_run", side_effect=headset.run)
        patch.start()
        self.addCleanup(patch.stop)
        return headset

    def pending(self):
        return list(Path("records/frame").glob("*-worn.json"))

    def test_status_only_reads(self):
        headset = self.use(Headset())
        code, out, _ = _run(["frame", "worn", "status", "--format", "json"])
        self.assertEqual((code, headset.writes, self.pending()), (output.NOT_MET, [], []))
        self.assertFalse(json.loads(out)["forced"])

    def test_on_then_off_removes_keys_the_headset_did_not_have(self):
        headset = self.use(Headset())
        code, out, _ = _run(["frame", "worn", "on", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertTrue(json.loads(out)["awake"])
        self.assertEqual(headset.stored, frame_worn.WORN)
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(_run(["frame", "worn", "off"])[0], output.OK)
        self.assertEqual((headset.stored, self.pending()), ({}, []))
        self.assertEqual(_run(["frame", "worn", "off"])[0], output.NOT_MET)

    def test_off_puts_back_the_users_own_value_on_the_headset_it_came_from(self):
        own = {KEY: 60}
        headset = self.use(Headset(own))
        _run(["frame", "--host", "192.0.2.7", "worn", "on"])
        self.assertEqual(_run(["frame", "worn", "off"])[0], output.OK)
        self.assertEqual(headset.stored, own)
        self.assertEqual(set(headset.hosts), {"steamos@192.0.2.7"})

    def test_a_second_on_changes_nothing(self):
        headset = self.use(Headset())
        _run(["frame", "worn", "on"])
        self.assertEqual(_run(["frame", "worn", "on"])[0], output.FAILED)
        self.assertEqual(len(headset.writes), 1)

    def test_on_refuses_a_headset_already_kept_awake_elsewhere(self):
        headset = self.use(Headset({KEY: 86400.0}))
        code, _, err = _run(["frame", "worn", "on"])
        self.assertEqual((code, headset.writes, self.pending()), (output.FAILED, [], []))
        self.assertIn("another folder", err)

    def test_on_says_how_to_undo_when_the_headset_stays_in_standby_or_the_link_drops(self):
        for fault, expected in (("stays_asleep", output.NOT_MET), ("dies_after_write", output.FAILED)):
            with self.subTest(fault):
                headset = self.use(Headset())
                setattr(headset, fault, True)
                code, _, err = _run(["frame", "worn", "on"])
                self.assertEqual(code, expected)
                self.assertIn("sergulath frame worn off", err)
                self.assertEqual(_run(["frame", "worn", "off"])[0], output.OK)
                self.assertEqual(headset.stored, {})

    def test_off_stays_pending_when_the_headset_keeps_the_change(self):
        headset = self.use(Headset())
        _run(["frame", "worn", "on"])
        headset.keeps_changes = True
        self.assertEqual(_run(["frame", "worn", "off"])[0], output.FAILED)
        self.assertEqual(len(self.pending()), 1)

    def test_run_restores_after_a_failing_command_and_keeps_its_exit_code(self):
        headset = self.use(Headset())
        seen = []

        def child(command, *_):
            seen.append(dict(headset.stored))
            return 7

        with mock.patch("sergulath.core.host.run_attached", side_effect=child):
            code, _, _ = _run(["frame", "worn", "run", "--", sys.executable])
        self.assertEqual((code, seen), (7, [frame_worn.WORN]))
        self.assertEqual((headset.stored, self.pending()), ({}, []))

    def test_run_does_not_start_the_command_on_a_headset_in_standby(self):
        headset = self.use(Headset())
        headset.stays_asleep = True
        with mock.patch("sergulath.core.host.run_attached") as child:
            self.assertEqual(_run(["frame", "worn", "run", "--", sys.executable])[0], output.FAILED)
        child.assert_not_called()
        self.assertEqual((headset.stored, self.pending()), ({}, []))

    def test_no_steamvr_on_the_headset_exits_3_and_bad_timeouts_exit_2(self):
        headset = self.use(Headset())
        headset.init_error = 121
        self.assertEqual(_run(["frame", "worn", "status"])[0], output.STEAMVR_NOT_RUNNING)
        for value in ("0", "nan", "601"):
            with self.assertRaises(SystemExit) as stopped:
                _run(["frame", "worn", "on", "--timeout", value])
            self.assertEqual(stopped.exception.code, output.USAGE)
        self.assertEqual(headset.writes, [])

    def test_a_timeout_shorter_than_the_required_10_seconds_awake_exits_2_before_reaching_the_headset(self):
        headset = self.use(Headset())
        for command in (["on", "--timeout", "9.9"], ["run", "--timeout", "5", "--", "check"]):
            with self.subTest(command):
                with self.assertRaises(SystemExit) as stopped:
                    _run(["frame", "worn", *command])
                self.assertEqual(stopped.exception.code, output.USAGE)
        self.assertEqual((headset.hosts, self.pending()), ([], []))
        self.assertEqual(_run(["frame", "worn", "on", "--timeout", "10"])[0], output.OK)

    def test_restore_rejects_invalid_host_or_user_in_snapshot_before_ssh(self):
        headset = self.use(Headset())
        snap_dir = Path("records/frame")
        snap_dir.mkdir(parents=True, exist_ok=True)
        for label, host_val, user_val in (
            ("leading_dash_host", "-oProxyCommand=id", "steamos"),
            ("at_in_user", "10.0.0.1", "user@evil"),
            ("blank_host", "   ", "steamos"),
            ("control_in_user", "10.0.0.1", "steamos\n"),
            ("non_string_host", 123, "steamos"),
            ("non_string_user", "10.0.0.1", None),
        ):
            with self.subTest(label=label):
                snap = snap_dir / f"20261225T000000_{label}-worn.json"
                snap.write_text(json.dumps({
                    "host": host_val, "user": user_val, "taken": "2026-12-25T00:00:00+0000",
                    "before": [{"section": "power", "key": "turnOffScreensTimeout", "value": 5.0,
                                "stored": False, "stored_value": None}],
                }), encoding="utf-8")
                try:
                    with self.assertRaisesRegex(RuntimeError, r"not a `frame worn` snapshot"):
                        frame_worn.restore(frame.Target("10.0.0.1", "steamos"), snap)
                    self.assertEqual(headset.hosts, [])
                    self.assertTrue(snap.exists())
                finally:
                    snap.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()