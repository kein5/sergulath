"""`hmd run`, `driver run` and `frame worn run`: the command after -- is checked before anything changes for it."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import hmd
from sergulath.core import frame_worn, host, registration, settings
from tests.test_cli import _run

RUNS = (["hmd", "run"], ["hmd", "run", "--with-driver"], ["driver", "run", "--restart"], ["frame", "worn", "run"])


class CommandAfterDashesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(settings, "latest_snapshot", return_value=None))
        self.enterContext(mock.patch.object(frame_worn, "pending", return_value=None))
        self.changes = [self.enterContext(mock.patch.object(where, name, side_effect=RuntimeError("it began")))
                        for where, name in ((hmd, "switch_on"), (registration, "add"), (frame_worn, "apply"))]

    def run_with(self, run, command):
        try:
            return _run([*run, "--", *command])
        except SystemExit as e:
            self.fail(f"left with {e.code} past the lease and the messages of main()")

    def test_a_command_that_cannot_start_changes_nothing(self):
        wrong = (["no-such-program", "overlay"], ["./no-such-program"], ["sergulath", "overlayy"], ["sergulath"],
                 ["sergulath", "overlay", "press", "--buton", "log"], ["sergulath", "watch", "--count", "many"])
        for run in RUNS:
            for command in wrong:
                with self.subTest(run=run, command=command):
                    code, out, err = self.run_with(run, command)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("nothing was changed", err)
                    self.assertIn(command[-1] if command[0] == "sergulath" and len(command) == 2 else command[0], err)
                    for change in self.changes:
                        change.assert_not_called()

    def test_the_help_of_a_sergulath_command_changes_nothing_either(self):
        for run in RUNS:
            with self.subTest(run=run):
                code, out, err = self.run_with(run, ["sergulath", "overlay", "--help"])
                self.assertEqual((code, err), (output.OK, ""))
                self.assertIn("usage: sergulath overlay", out)
                for change in self.changes:
                    change.assert_not_called()

    def test_a_command_that_can_start_is_run(self):
        for run in RUNS:
            for command in ([sys.executable, "-c", ""], ["sergulath", "overlay", "press", "--overlay", "A", "--button", "b"],
                            ["sergulath", "driver", "run", "--", "no-such-program"]):  # that one checks its own
                with self.subTest(run=run, command=command):
                    code, _, err = self.run_with(run, command)
                    self.assertEqual(code, output.FAILED)
                    self.assertIn("it began", err)


class FoundTest(unittest.TestCase):
    """`host.program_found` against what `subprocess` really starts."""

    def starts(self, program, *args):
        try:
            subprocess.run([program, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            return True
        except OSError:
            return False

    def test_it_agrees_with_the_system(self):
        with tempfile.TemporaryDirectory() as folder:
            batch = Path(folder) / "tool.bat"  # Windows starts it, but not as "tool"
            batch.write_text("@exit 0\n", encoding="utf-8")
            python = Path(sys.executable)
            programs = [(str(python), "--version"), (str(python.with_suffix("")), "--version"), (python.name, "--version"),
                        (python.stem, "--version"), ("no-such-program",), (str(Path(folder) / "none"),),
                        (str(batch),), (str(batch.with_suffix("")),), (batch.name,), (batch.stem,)]
            programs += [("cmd", "/c", "exit"), ("cmd.exe", "/c", "exit")] if host.WINDOWS else [("sh", "-c", ""), (folder,)]
            for path in (os.environ["PATH"], folder):  # Windows finds some of them without PATH
                for program in programs:
                    with self.subTest(program=program[0], path=path == folder), mock.patch.dict(os.environ, PATH=path):
                        self.assertEqual(host.program_found(program[0]), self.starts(*program))


if __name__ == "__main__":
    unittest.main()
