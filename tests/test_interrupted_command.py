"""Ctrl+C while `hmd run`, `driver run`, `frame worn run`, `audio check` or a suite step runs a command: the command
got it too, and has the time to undo what it did before SERGULATH goes on with its own undoing."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import output
from sergulath.commands import _run as run_commands
from sergulath.core import audio, host, suite
from tests.test_cli import _run

UNDOES = "import sys, time; open('began', 'w'); time.sleep({}); open('undone', 'w')"


class InterruptedCommandTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(os.chdir, "/")  # Windows removes no folder in use
        self.interrupts, communicate = 1, subprocess.Popen.communicate

        def interrupted(process, *args, **kwargs):
            """The first waits end with Ctrl+C, once the command has begun."""
            if not self.interrupts:
                return communicate(process, *args, **kwargs)
            self.interrupts, self.process = self.interrupts - 1, process
            deadline = time.monotonic() + 20
            while not Path("began").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.interrupted_at = time.monotonic()
            raise KeyboardInterrupt

        self.enterContext(mock.patch.object(subprocess.Popen, "communicate", interrupted))

    def with_recovery(self, undo_s):
        found = []
        args = SimpleNamespace(command=[sys.executable, "-c", UNDOES.format(undo_s)], strict_restore=False)
        with mock.patch.object(output, "note") as note, self.assertRaises(KeyboardInterrupt):
            run_commands.with_recovery(args, lambda: None, lambda _: found.append(Path("undone").exists()), "")
        return found, time.monotonic() - self.interrupted_at, [call.args[0] for call in note.call_args_list]

    def test_the_command_undoes_its_change_first(self):
        self.assertEqual(self.with_recovery(0.8)[::2], ([True], []))

    def test_a_long_wait_is_said(self):
        with mock.patch.object(host, "SAY_AFTER_S", 0.1):
            found, _, said = self.with_recovery(0.8)
        self.assertEqual(found, [True])
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], "waiting.*Ctrl\\+C again")

    def test_a_command_that_does_not_end_is_killed(self):
        with mock.patch.multiple(host, INTERRUPTED_S=0.3, SAY_AFTER_S=0.1):
            self.assert_killed()

    def assert_killed(self):
        found, seconds, _ = self.with_recovery(30)
        self.assertEqual(found, [False])
        self.process.wait(timeout=5)
        self.assertLess(seconds, 15)

    def test_a_suite_waits_longer_than_its_step(self):
        """The step has its own change to undo after the wait, and the suite kills it after CLEANUP_S."""
        self.assertLessEqual(host.INTERRUPTED_S, host.CLEANUP_S / 2)

    def test_another_ctrl_c_ends_the_wait(self):
        self.interrupts = 2
        self.assert_killed()

    def test_a_suite_step_undoes_its_change_too(self):
        code = UNDOES.format(0.8).replace("time.sleep", "print('x' * 200_000); time.sleep")  # more than a pipe holds
        with self.assertRaises(KeyboardInterrupt):
            suite.run_step(suite.Step(run=[sys.executable, "-c", code], timeout=60))
        self.assertTrue(Path("undone").exists())

    def test_the_command_of_an_audio_check_undoes_its_change_too(self):
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        with mock.patch.object(audio, "find", return_value=device), \
                mock.patch.object(audio, "check", side_effect=lambda *args: args[-1]()):
            code, _, err = _run(["audio", "check", "--device", "Cable", "--", sys.executable, "-c", UNDOES.format(0.8)])
        self.assertEqual(code, output.FAILED, err)
        self.assertTrue(Path("undone").exists())

    @unittest.skipIf(host.WINDOWS, "Windows: closing the output waits for the program that holds it")
    def test_a_program_that_keeps_the_output_open_is_not_waited_for(self):
        holder = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(18)']); "
        with self.assertRaises(KeyboardInterrupt):
            suite.run_step(suite.Step(run=[sys.executable, "-c", holder + UNDOES.format(0.8)], timeout=60))
        self.assertTrue(Path("undone").exists())
        self.assertLess(time.monotonic() - self.interrupted_at, 10)

    def test_without_ctrl_c_the_exit_code_is_the_commands(self):
        self.interrupts = 0
        self.assertEqual(host.run_attached([sys.executable, "-c", "raise SystemExit(7)"]), 7)


@unittest.skipIf(host.WINDOWS, "one process group's Ctrl+C is POSIX")
class CtrlCInATerminalTest(unittest.TestCase):
    def setUp(self):
        # A shell starts `python -m unittest &` with SIGINT ignored, and children inherit that.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))

    def test_a_suite_in_a_suite_does_its_whole_teardown(self):
        """Real processes. The inner suite was killed a quarter of a second after Ctrl+C."""
        with tempfile.TemporaryDirectory() as folder:
            root, python = Path(folder), f'"{sys.executable}", "-c"'
            (root / "inner.toml").write_text(
                f'[suite]\nname = "i"\nteardown = [[{python}, "import time; time.sleep(0.6)"], [{python}, "open(\'undone\', \'w\')"]]\n'
                f'[[case]]\nid = "A"\ntitle = "a"\nsteps = [{{ run = [{python}, "open(\'began\', \'w\'); import time; time.sleep(30)"] }}]\n')
            (root / "outer.toml").write_text('[suite]\nname = "o"\n[[case]]\nid = "A"\ntitle = "a"\n'
                                             'steps = [{ run = ["sergulath", "suite", "run", "--cases", "inner.toml"] }]\n')
            env = {**os.environ, "SERGULATH_STATE_DIR": str(root / "state"), "PYTHONPATH": str(Path(host.__file__).parents[2])}
            suite_run = self.enterContext(subprocess.Popen(
                [sys.executable, "-m", "sergulath", "suite", "run", "--cases", "outer.toml"], cwd=root, env=env,
                start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            deadline = time.monotonic() + 20
            while not (root / "began").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            os.killpg(suite_run.pid, signal.SIGINT)
            self.assertEqual(suite_run.wait(timeout=30), output.FAILED)
            self.assertTrue((root / "undone").exists())
