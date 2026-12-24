"""`kill` and a closed terminal while a command has a change to undo: it is undone first, as after Ctrl+C."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import host

SSH = """#!{python}
import json, os, shlex, sys, time
state, now = os.environ["HEADSET"], open(os.environ["HEADSET"]).read()
ask = json.loads(next(w.split("=", 1)[1] for w in shlex.split(sys.argv[-1]) if w.startswith("SERGULATH_WORN=")))
value = lambda v: dict(section="power", key="turnOffScreensTimeout", value=float(v), stored=False, stored_value=None)
time.sleep(0.5)
new = "5.0" if ask["set"] and ask["set"][0][2] is None else str(ask["set"][0][2]) if ask["set"] else now
open(state, "w").write(new)
print(json.dumps(dict(before=[value(now)], after=[value(new)], saved=True, awake=True, activity=1, pose_valid=True)))
"""


@unittest.skipIf(host.WINDOWS, "Windows has no such signals")
class SignalsTest(unittest.TestCase):
    def setUp(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):  # whatever started the tests may ignore some
            usual = signal.default_int_handler if number == signal.SIGINT else signal.SIG_DFL
            self.addCleanup(signal.signal, number, signal.signal(number, usual))

    def told(self, first, *later):
        """The signals that come while the change is being undone, up to the one that stops that."""
        came = []
        with host.undone_when_told_to_end():
            try:
                os.kill(os.getpid(), first)
                self.fail("nothing told the command to end")
            except KeyboardInterrupt:
                with self.subTest(first=first.name, later=[n.name for n in later]):
                    try:
                        for number in later:
                            os.kill(os.getpid(), number)
                            came.append(number)
                    except KeyboardInterrupt:
                        came.append("stopped")
        return came

    def test_the_first_one_is_as_ctrl_c_and_more_of_them_do_not_stop_the_undoing(self):
        ends = [signal.SIGTERM, signal.SIGHUP]
        for first in (*ends, signal.SIGINT):
            self.assertEqual(self.told(first, *ends, *ends), [*ends, *ends])

    def test_ctrl_c_still_stops_the_undoing(self):
        for first in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            self.assertEqual(self.told(first, signal.SIGINT), ["stopped"])

    def test_what_is_ignored_stays_ignored(self):
        """`nohup sergulath ...` and `sergulath ... &`."""
        for number in (signal.SIGHUP, signal.SIGINT):
            with self.subTest(number.name):
                usual = signal.signal(number, signal.SIG_IGN)
                with host.undone_when_told_to_end():
                    self.assertEqual(signal.getsignal(number), signal.SIG_IGN)
                    os.kill(os.getpid(), number)
                self.assertEqual(signal.signal(number, usual), signal.SIG_IGN)

    def test_afterwards_they_end_the_process_again(self):
        self.told(signal.SIGHUP)
        self.assertEqual([signal.getsignal(n) for n in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)],
                         [signal.SIG_DFL, signal.SIG_DFL, signal.default_int_handler])

    def test_a_thread_can_run_a_command(self):
        """Python takes signal handlers only from the main thread."""
        with ThreadPoolExecutor() as pool, mock.patch.object(cli, "_answer", lambda _: signal.getsignal(signal.SIGTERM)):
            self.assertEqual(pool.submit(cli.main, ["hmd", "off"]).result(), signal.SIG_DFL)

    def test_only_commands_with_something_to_undo_wait_for_it(self):
        """The others end on the spot, also when a call into OpenVR hangs: Python runs no handler during one."""
        for words, waits in (("hmd on", True), ("suite run --cases x.toml", True), ("sleep run --duration 1 --restart", True),
                             ("overlay press --overlay x --button x", True), ("frame worn run -- x", True), ("frame overlays", True),
                             ("upgrade check --work-dir x", True), ("audio check --device x -- y", True),
                             ("watch", False), ("profiles", False), ("steamvr status", False), ("hmd status", False)):
            with self.subTest(words), mock.patch.object(cli, "_answer", lambda _: signal.getsignal(signal.SIGTERM) != signal.SIG_DFL):
                self.assertEqual(cli.main(words.split()), waits)


@unittest.skipIf(host.WINDOWS, "Windows has no such signals")
class RealProcessTest(unittest.TestCase):
    """`frame worn run` with a stand-in for ssh, which takes a while, and a command that would go on for long."""

    def ended_by(self, tell):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "ssh").write_text(SSH.format(python=sys.executable))
        (root / "ssh").chmod(0o755)
        (root / "headset").write_text("5.0")
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "HEADSET": str(root / "headset"), "HOME": str(root),
               "SERGULATH_STATE_DIR": str(root / "state"), "PYTHONPATH": str(Path(host.__file__).parents[2])}
        code = ("import os, signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: (open('told', 'w'), sys.exit()))\n"
                "open('pid', 'w').write(str(os.getpid())); os.rename('pid', 'began'); time.sleep(30)")
        run = self.enterContext(subprocess.Popen(
            [sys.executable, "-m", "sergulath", "frame", "worn", "run", "--", sys.executable, "-c", code], cwd=root, env=env,
            start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True))
        self.addCleanup(run.kill)
        deadline = time.monotonic() + 20
        while not (root / "began").exists() and time.monotonic() < deadline and run.poll() is None:
            time.sleep(0.05)
        self.assertNotEqual((root / "headset").read_text(), "5.0")
        tell(run.pid)
        self.assertEqual((run.communicate(timeout=20)[1].splitlines()[-1:], run.returncode), (["sergulath: interrupted"], output.FAILED))
        self.assertEqual((root / "headset").read_text(), "5.0")
        with self.assertRaises(ProcessLookupError):
            os.kill(int((root / "began").read_text()), 0)
        return root

    def test_kill_ends_the_command_too_and_puts_the_headset_back(self):
        self.assertTrue((self.ended_by(lambda pid: os.kill(pid, signal.SIGTERM)) / "told").exists())

    def test_a_closed_terminal_sends_two_signals_and_the_second_does_not_stop_ssh(self):
        def close(pid):
            os.killpg(pid, signal.SIGHUP)  # the shell's own
            time.sleep(0.3)
            os.killpg(pid, signal.SIGHUP)  # the system's, when the shell has ended

        self.ended_by(close)


if __name__ == "__main__":
    unittest.main()
