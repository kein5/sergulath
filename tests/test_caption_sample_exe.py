"""`caption sample start` starts only the executable it was given (SERGULATH_APP_EXE).

On 2026-12-04 the command, run against a ZIP build of ASTAROT with SERGULATH_APP_EXE unset,
started the installed ASTAROT from the profile's path to bring the main window up; that app ran a
few seconds on its own settings folder and rewrote its config.json.
"""

import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import app as app_core
from sergulath.core import host, uia


def _run(argv, env, window_shown=False):
    """Run the CLI with the app 'running' (pid 4242) and record what it starts and presses."""
    started, pressed = [], []
    out, err = io.StringIO(), io.StringIO()
    shown = {"now": window_shown}

    def fake_spawn(cmd, **kwargs):
        started.append(cmd)
        shown["now"] = True  # the running app hands over and shows its window

    def fake_press(pid, windows, steps):
        pressed.append([s.name for s in steps])
        return {"ok": True, "pid": pid, "pressed": [s.name for s in steps]}

    with mock.patch.dict(os.environ, env, clear=False), \
            mock.patch.object(uia, "require_supported", lambda feature: None), \
            mock.patch.object(app_core, "running_pid_for", lambda info: 4242), \
            mock.patch.object(app_core, "main_window_shown", lambda pid, title: shown["now"]), \
            mock.patch.object(host, "spawn", fake_spawn), \
            mock.patch.object(uia, "windows_for", lambda info: []), \
            mock.patch.object(uia, "press", fake_press), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, started, pressed, out.getvalue(), err.getvalue()


class CaptionSampleExeTest(unittest.TestCase):
    def setUp(self):
        saved = os.environ.pop("SERGULATH_APP_EXE", None)
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, "SERGULATH_APP_EXE", saved)

    def test_without_the_variable_nothing_is_started_and_it_stops_with_an_error(self):
        code, started, pressed, out, err = _run(["caption", "sample", "start"], {})
        self.assertEqual(code, output.USAGE)
        self.assertEqual(started, [])  # the installed app is not started
        self.assertEqual(pressed, [])  # and nothing is pressed
        self.assertEqual(out, "")
        self.assertIn("SERGULATH_APP_EXE", err)
        self.assertIn("nothing was started", err)

    def test_an_empty_variable_counts_as_not_given(self):
        code, started, _, _, _ = _run(["caption", "sample", "start"], {"SERGULATH_APP_EXE": "  "})
        self.assertEqual(code, output.USAGE)
        self.assertEqual(started, [])

    def test_with_the_variable_its_executable_is_started_as_before(self):
        exe = Path("C:/builds/astarot-0.8.0-beta.1/astarot.exe") if host.WINDOWS else Path("/opt/build/astarot")
        code, started, pressed, _, _ = _run(["caption", "sample", "start"], {"SERGULATH_APP_EXE": str(exe)})
        self.assertEqual(code, output.OK)
        self.assertEqual(started, [[str(exe.resolve())]])
        self.assertEqual(len(pressed), 1)

    def test_a_main_window_already_shown_needs_no_executable(self):
        code, started, pressed, _, _ = _run(["caption", "sample", "start"], {}, window_shown=True)
        self.assertEqual(code, output.OK)
        self.assertEqual(started, [])
        self.assertEqual(len(pressed), 1)

    def test_sample_stop_is_unchanged(self):
        # stop still falls back to the profile's path (not in this fix's scope)
        code, started, _, _, _ = _run(["caption", "sample", "stop"], {})
        self.assertEqual(code, output.OK)
        self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
