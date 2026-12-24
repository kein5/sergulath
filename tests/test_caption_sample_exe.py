"""`caption sample start` starts only the executable it was given (SERGULATH_APP_EXE).

On 2026-12-04 the command, run against a ZIP build of ASTAROT with SERGULATH_APP_EXE unset,
started the installed ASTAROT from the profile's path to bring the main window up; that app ran a
few seconds on its own settings folder and rewrote its config.json.
"""

import contextlib
import io
import json
import os
import tempfile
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

    def test_stopped_app_is_not_launched_even_with_an_explicit_executable(self):
        with mock.patch.object(uia, "require_supported"), mock.patch.object(app_core, "running_pid_for", return_value=None), \
                mock.patch.object(host, "spawn") as spawn, mock.patch.object(uia, "press") as press, \
                mock.patch.dict(os.environ, SERGULATH_APP_EXE="test.exe"), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["caption", "sample", "start"]), output.FAILED)
        self.assertIn("start the app first", err.getvalue())
        spawn.assert_not_called()
        press.assert_not_called()

    def test_failed_multi_line_sample_reports_unmet_and_checks_the_stop_control(self):
        from sergulath import profiles

        labels = profiles.load("astarot")["ui"]["ja"]
        with mock.patch.object(uia, "require_supported"), mock.patch.object(app_core, "show_main_window", return_value=42), \
                mock.patch.object(uia, "press", return_value={"ok": False, "error": "missing"}) as press, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(["caption", "sample", "start", "--line", "multi"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("missing", out.getvalue())
        steps = press.call_args.args[2]
        self.assertEqual([s.name for s in steps[-3:]], [labels["tab_multi"], labels["sample_start"], labels["sample_stop"]])
        self.assertTrue(steps[-1].check_only)

    def _stop(self, *shown, options=()):
        """`caption sample stop` while the app's windows have only these controls of [ui.ja]."""
        from sergulath import profiles

        labels = profiles.load("astarot")["ui"]["ja"]

        def press(pid, windows, steps):
            done = [{"name": s.name, "ok": s.optional or s.name in names, "done": "invoke" if s.name in names else "not found"}
                    for s in steps]
            return {"ok": all(step["ok"] for step in done), "steps": done}

        names = [labels[key] for key in shown]
        with mock.patch.object(uia, "require_supported"), mock.patch.object(app_core, "show_main_window", return_value=42), \
                mock.patch.object(uia, "press", press), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["caption", "sample", "stop", *options])
        return code, out.getvalue().strip(), err.getvalue()

    def test_stop_says_whether_a_sample_was_being_sent(self):
        shown = ("close_settings", "open_settings")
        self.assertEqual(self._stop("sample_stop", *shown), (output.OK, "sample stopped", ""))
        self.assertEqual(self._stop(*shown), (output.OK, "no sample was being sent", ""))
        for keys, sending in ((("sample_stop", *shown), True), (shown, False)):
            code, out, _ = self._stop(*keys, options=("--format", "json"))
            self.assertEqual((code, json.loads(out)["was_sending"]), (output.OK, sending))

    def test_stop_fails_when_the_main_page_is_not_reached(self):
        """In another UI language no control is found, and the sample may still be sent."""
        code, out, err = self._stop()
        self.assertEqual(code, output.NOT_MET)
        self.assertNotIn("stopped", out)
        self.assertIn("[ui.ja]", err)
        code, out, err = self._stop("sample_stop")
        self.assertEqual((code, err), (output.NOT_MET, ""))
        self.assertIn("not back on the main page", out)

    def _assert_no_labels(self, options, lang):
        for state in ("start", "stop"):
            with self.subTest(options=options, state=state):
                code, started, pressed, out, err = _run(["caption", *options, "sample", state],
                                                        {"SERGULATH_APP_EXE": "test.exe"})
                self.assertEqual((code, started, pressed, out), (output.USAGE, [], [], ""))
                self.assertIn(f"[ui.{lang}]", err)

    def test_a_language_missing_from_the_profile_is_a_usage_error(self):
        self._assert_no_labels(["--lang", "no-such-lang"], "no-such-lang")

    def test_a_profile_without_a_ui_language_table_is_a_usage_error(self):
        for ui in ("", '[ui.ja]\n', 'ui = "ja"\n', '[ui]\nja = "labels"\n'):
            with self.subTest(ui=ui), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "app.toml"
                path.write_text(ui + '[app]\nprocess = "test"\nmain_window_title = "Test"\n', encoding="utf-8")
                self._assert_no_labels(["--profile", str(path)], "ja")


if __name__ == "__main__":
    unittest.main()
