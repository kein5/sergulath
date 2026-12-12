"""What the UI Automation script looks for and how it presses (the script itself runs on Windows)."""

import base64
import json
import os
import subprocess
import unittest
from unittest import mock

from sergulath import profiles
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


if __name__ == "__main__":
    unittest.main()
