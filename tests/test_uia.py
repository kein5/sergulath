"""What the UI Automation script looks for and how it presses (the script itself runs on Windows)."""

import base64
import contextlib
import io
import json
import os
import subprocess
import unittest
from unittest import mock

from sergulath import cli, output, profiles
from sergulath.commands import app as app_command
from sergulath.core import uia


class UiaScriptTest(unittest.TestCase):
    def test_radio_buttons_and_tabs_are_found(self):
        # ASTAROT 0.7.0-beta.2's "one line" / "multi-line" caption choice is a radio group.
        for control in ("Button", "CheckBox", "RadioButton", "TabItem", "Edit"):
            self.assertIn(f"[Windows.Automation.ControlType]::{control}", uia._SCRIPT)

    def test_a_selection_item_is_selected_once(self):
        self.assertIn("SelectionItemPattern", uia._SCRIPT)
        self.assertIn("already selected", uia._SCRIPT)

    def test_each_step_says_which_window_it_used(self):
        self.assertIn("window = $role", uia._SCRIPT)


class WindowsTest(unittest.TestCase):
    def test_the_main_window_comes_first_then_the_settings_window(self):
        # ASTAROT 0.7.0-beta.3 shows its settings in a window of their own (#1236).
        windows = uia.windows_for(profiles.load("astarot")["app"])
        self.assertEqual(windows[0], {"title": "ASTAROT", "role": "main"})
        self.assertIn({"title": "ASTAROTの設定", "role": "settings"}, windows[1:])

    def test_a_profile_without_other_windows_has_the_main_one_only(self):
        self.assertEqual(uia.windows_for({"main_window_title": "X"}), [{"title": "X", "role": "main"}])


class HomeStepsTest(unittest.TestCase):
    def test_home_closes_the_settings_window_before_checking_the_main_page(self):
        labels = profiles.load("astarot")["ui"]["ja"]
        names = [step.name for step in app_command.home_steps(labels)]
        self.assertLess(names.index("設定を閉じる"), names.index("設定を開く"))
        self.assertIn("戻る", names)  # still there for 0.7.0-beta.2 and earlier
        self.assertTrue(all(step.optional for step in app_command.home_steps(labels)[:-1]))


class AppPressTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(uia, "require_supported"))
        self.show = self.enterContext(mock.patch.object(app_command.app_core, "show_main_window", return_value=42))
        self.press = self.enterContext(mock.patch.object(uia, "press", return_value={"ok": True}))

    def _run(self, *options):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["app", "press", "Start", *options, "--format", "json"])
        return code, out.getvalue(), err.getvalue()

    def test_empty_prefix_prevents_the_whole_sequence(self):
        code, out, err = self._run("", "--prefix")
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--prefix", err)
        self.show.assert_not_called()
        self.press.assert_not_called()

    def test_empty_exact_name_prevents_the_whole_sequence(self):
        code, out, err = self._run("")
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("NAME", err)
        self.show.assert_not_called()
        self.press.assert_not_called()

    def test_nonempty_prefix_reaches_the_press(self):
        code, _, err = self._run("--prefix")
        self.assertEqual(code, output.OK, err)
        step, = self.press.call_args.args[2]
        self.assertEqual((step.name, step.prefix), ("Start", True))

    def test_invalid_timeout_is_a_usage_error_before_the_app_is_touched(self):
        for timeout in ("-1", "nan", "inf", "-inf", "1e999"):
            with self.subTest(timeout=timeout):
                code, out, err = self._run(f"--timeout={timeout}")
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("--timeout", err)
                self.show.assert_not_called()
                self.press.assert_not_called()

    def test_zero_positive_and_default_timeouts_reach_the_press(self):
        for options, seconds in ((["--timeout=0"], 0), (["--timeout=0.25"], 0.25), ([], 8)):
            with self.subTest(options=options):
                code, out, err = self._run(*options)
                self.assertEqual((code, json.loads(out)), (output.OK, {"ok": True}), err)
                step, = self.press.call_args.args[2]
                self.assertEqual((step.name, step.timeout), ("Start", seconds))


class AppTypeTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(uia, "require_supported"))
        self.show = self.enterContext(mock.patch.object(app_command.app_core, "show_main_window", return_value=42))
        self.press = self.enterContext(mock.patch.object(uia, "press", return_value={"ok": True}))

    def _run(self, field, text):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["app", "type", "--field", field, "--text", text, "--format", "json"])
        return code, out.getvalue(), err.getvalue()

    def test_empty_field_is_a_usage_error_before_the_app_is_touched(self):
        code, out, err = self._run("", "hello")
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--field", err)
        self.show.assert_not_called()
        self.press.assert_not_called()

    def test_whitespace_names_and_empty_text_reach_the_field_unchanged(self):
        for field, text in ((" ", "hello"), (" Name ", "hello"), ("Name", "")):
            with self.subTest(field=field, text=text):
                code, _, err = self._run(field, text)
                self.assertEqual(code, output.OK, err)
                step, = self.press.call_args.args[2]
                self.assertEqual((step.name, step.value), (field, text))


class AccessibilityProcessTest(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(mock.patch.object(subprocess, "run"))
        self.enterContext(mock.patch.object(uia, "require_supported"))
        self.enterContext(mock.patch.object(uia, "_PYTHON", None))

    def test_python_probe_skips_missing_and_timed_out_candidates_then_caches(self):
        self.run.side_effect = [OSError(), subprocess.TimeoutExpired("probe", 20), subprocess.CompletedProcess([], 0)]
        with mock.patch.dict(os.environ, SERGULATH_ATSPI_PYTHON="custom"):
            self.assertEqual(uia.atspi_python(), "/usr/bin/python3")
            self.assertEqual(uia.atspi_python(), "/usr/bin/python3")
        self.assertEqual(self.run.call_count, 3)

    def test_missing_bindings_give_the_override_name(self):
        self.run.return_value.returncode = 1
        with self.assertRaisesRegex(RuntimeError, "SERGULATH_ATSPI_PYTHON"):
            uia.atspi_python()

    def test_both_backends_preserve_unicode_and_parse_only_the_final_line(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, 'diagnostic\n{"ok": true}\n')
        step = uia.Step("名前", value="あ", timeout=2, settle_ms=500)
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                self.assertEqual(uia.press(42, "設定", [step]), {"ok": True})
                kwargs = self.run.call_args.kwargs
                request = json.loads(base64.b64decode(kwargs["env"]["SERGULATH_UIA"]))
                self.assertEqual(request["windows"], [{"title": "設定", "role": "main"}])
                self.assertEqual(request["steps"][0]["value"], "あ")
                if not windows:
                    self.assertEqual(kwargs["timeout"], 62.5)

    def test_atspi_timeout_becomes_a_failed_step(self):
        self.run.side_effect = subprocess.TimeoutExpired("atspi", 30)
        with mock.patch.object(uia, "_PYTHON", "python"):
            result = uia._run_atspi({"pid": 42}, 30)
        self.assertFalse(result["ok"])
        self.assertIn("30 s", result["error"])

    def test_empty_output_and_nonzero_exit_do_not_report_success(self):
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                self.run.side_effect = [subprocess.CompletedProcess([], 0, "", ""),
                                        subprocess.CompletedProcess([], 1, '{"ok": true}', "failed")]
                for error in ("no output", "failed"):
                    self.assertEqual(uia.press(42, "App", []), {"ok": False, "error": error})


class AppTypeThenTest(unittest.TestCase):
    def setUp(self):
        self.supported = self.enterContext(mock.patch.object(uia, "require_supported"))
        self.show = self.enterContext(mock.patch.object(app_command.app_core, "show_main_window", return_value=42))
        self.press = self.enterContext(mock.patch.object(uia, "press", return_value={"ok": True}))

    def _run(self, text, *then):
        out, err = io.StringIO(), io.StringIO()
        options = [option for name in then for option in ("--then", name)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["app", "type", "--field", "Message", "--text", text, *options, "--format", "json"])
        return code, out.getvalue(), err.getvalue()

    def test_an_empty_then_anywhere_prevents_the_whole_sequence(self):
        for then in ([""], ["", "OK"], ["OK", ""], ["OK", "", "Next"]):
            with self.subTest(then=then):
                code, out, err = self._run("test", *then)
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("--then", err)
                self.supported.assert_not_called()
                self.show.assert_not_called()
                self.press.assert_not_called()

    def test_whitespace_then_and_empty_text_are_kept(self):
        for text, then in (("", []), ("", ["OK"]), ("test", [" "]), ("test", [" OK ", "Next"])):
            with self.subTest(text=text, then=then):
                code, _, err = self._run(text, *then)
                self.assertEqual(code, output.OK, err)
                self.assertEqual([(step.name, step.value) for step in self.press.call_args.args[2]],
                                 [("Message", text), *((name, None) for name in then)])


if __name__ == "__main__":
    unittest.main()
