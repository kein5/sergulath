"""On a PC without Rust, OpenSSH or SteamVR, the command that needs it says what is missing and what to do."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import chaperone, driver
from tests.test_cli import _run


class MissingProgramsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.registry = self.root / "openvrpaths.vrpath"
        self.enterContext(mock.patch.dict(os.environ, VR_PATHREG_OVERRIDE=str(self.registry),
                                          SERGULATH_STATE_DIR=str(self.root / "state")))

    def fails(self, argv, *said):
        code, out, err = _run(argv)
        self.assertEqual((code, out), (output.FAILED, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        for text in said:
            self.assertIn(text, err)
        self.assertNotIn("FileNotFoundError", err)

    def test_a_program_that_is_not_installed_is_named(self):
        """On Windows, Python's own error does not even name it."""
        gone = FileNotFoundError(2, "The system cannot find the file specified")
        with mock.patch.object(subprocess, "run", side_effect=gone), mock.patch.object(driver, "require_supported"), \
                mock.patch.object(driver, "steamvr_holds", return_value=False), \
                mock.patch.object(driver, "SOURCE", self.root):
            self.fails(["driver", "build"], "`cargo` was not found", "Rust", "--cargo")
            self.fails(["driver", "build", "--cargo", "/opt/cargo"], "`/opt/cargo` was not found")
            for argv in (["frame", "overlays"], ["frame", "worn", "status"]):
                with self.subTest(argv):
                    self.fails(argv, "`ssh` was not found", "OpenSSH")

    def test_a_pc_where_steamvr_never_ran_is_told_to_start_it(self):
        for content, why in ((None, "does not exist"), ({}, "lists no config folder"), ({"config": []}, "lists no config folder")):
            with self.subTest(content=content):
                if content is not None:
                    self.registry.write_text(json.dumps(content))
                self.fails(["settings", "show"], str(self.registry), why, "start it once")
                with self.assertRaisesRegex(RuntimeError, why):
                    chaperone.chaperone_file()

    def test_the_first_config_folder_is_the_one_in_use(self):
        self.registry.write_text(json.dumps({"config": [str(self.root / "a"), str(self.root / "b")]}))
        self.assertEqual(driver.config_folder(), self.root / "a")
        self.assertEqual(chaperone.chaperone_file(), self.root / "a" / "chaperone_info.vrchap")
