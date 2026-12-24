"""`watch --csv` and `soak --csv` replace an earlier record once there is a new one, and never the profile."""

import csv
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import soak, steamvr, watch
from tests.test_cli import _run

PROFILE = b'[overlays]\nA = "first"\n'
EARLIER = b"earlier\n" * 100
COMMANDS = {"watch": (["watch", "--count", "1"], watch.FIELDS),
            "soak": (["soak", "--pid", "42", "--duration", "0"], soak.CSV_FIELDS)}


class CsvFilesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.root / "p.toml"
        self.profile.write_bytes(PROFILE)
        self.earlier = self.root / "earlier.csv"
        self.earlier.write_bytes(EARLIER)
        self.client = self.enterContext(mock.patch.object(steamvr, "background_client", lambda: nullcontext()))
        memory = soak.ProcessMemory(42, True, 1, 1.0, 1.0, 1.0, 1.0)
        self.sample = self.enterContext(mock.patch.object(soak, "sample_process_tree", return_value=memory))
        device = watch.DeviceSample("t", 0, 0, "hmd", "-", True, True, "ok", "")
        self.devices = self.enterContext(mock.patch.object(watch, "sample_devices", return_value=[device]))

    def rows(self, path):
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.reader(stream))

    def test_the_profile_is_never_the_record(self):
        link = self.root / "link.csv"
        link.hardlink_to(self.profile)
        for name, (argv, _) in COMMANDS.items():
            for path in (self.profile, link):
                with self.subTest(name, path=path.name):
                    code, out, err = _run([*argv, "--profile", str(self.profile), "--csv", str(path)])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn("--csv", err)
                    self.assertEqual(self.profile.read_bytes(), PROFILE)

    def test_an_earlier_record_stays_when_steamvr_is_not_running(self):
        with mock.patch.object(steamvr, "background_client", side_effect=steamvr.SteamVRNotRunning("stopped")):
            for name, (argv, _) in COMMANDS.items():
                with self.subTest(name):
                    code, _, _ = _run([*argv, "--overlay", "A", "--csv", str(self.earlier)])
                    self.assertEqual(code, output.STEAMVR_NOT_RUNNING)
                    self.assertEqual(self.earlier.read_bytes(), EARLIER)

    def test_an_earlier_record_is_replaced_by_the_first_sample(self):
        for name, (argv, fields) in COMMANDS.items():
            with self.subTest(name):
                self.earlier.write_bytes(EARLIER)
                code, _, err = _run([*argv, "--csv", str(self.earlier)])
                self.assertEqual(code, output.OK, err)
                rows = self.rows(self.earlier)
                self.assertEqual((rows[0], len(rows)), (fields, 2))

    def test_a_place_that_takes_no_file_is_named_before_sampling(self):
        for name, (argv, _) in COMMANDS.items():
            with self.subTest(name):
                code, out, err = _run([*argv, "--csv", str(self.root)])
                self.assertEqual((code, out), (output.FAILED, ""), err)
        self.sample.assert_not_called()
        self.devices.assert_not_called()

    def test_every_sample_is_added(self):
        with mock.patch("time.sleep"):
            code, _, err = _run(["soak", "--pid", "42", "--duration", "2", "--interval", "1", "--csv", str(self.earlier)])
        self.assertEqual(code, output.OK, err)
        self.assertEqual(len(self.rows(self.earlier)), 4)
