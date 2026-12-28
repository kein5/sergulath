"""What the UI Automation script looks for and how it presses (the script itself runs on Windows)."""

import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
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
        self.real_run = subprocess.run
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
                self.assertEqual(kwargs["timeout"], 62.5)

    def test_unicode_separators_in_control_names_preserve_the_press_result(self):
        name = "設定\u2028画面\u2029詳細\u0085表示"
        reply = {"ok": True, "steps": [{"name": name, "ok": True}]}
        lines = "diagnostic\r\n" + json.dumps(reply, ensure_ascii=False) + "\r\n\r\n"
        self.run.return_value = subprocess.CompletedProcess([], 0, lines, "")
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                self.assertEqual(uia.press(42, "App", [uia.Step(name)]), reply)

    def test_an_app_that_never_answers_fails_the_press_on_both_backends(self):
        self.run.side_effect = subprocess.TimeoutExpired("helper", 68)
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                result = uia.press(42, "App", [uia.Step("Start", timeout=8)])
                self.assertFalse(result["ok"])
                self.assertIn("did not answer within 68 s", result["error"])

    def test_a_very_long_wait_is_one_that_python_accepts(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, '{"ok": true}')
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                self.assertEqual(uia.press(42, "App", [uia.Step("Start", timeout=1e10)]), {"ok": True})
                limit = self.run.call_args.kwargs["timeout"]
                self.assertGreater(limit, 86400)
                self.real_run([sys.executable, "-c", ""], capture_output=True, timeout=limit, check=True)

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

    def test_press_requires_a_boolean_result_on_both_backends(self):
        for windows, backend in ((True, "UI Automation"), (False, "AT-SPI")):
            with mock.patch.object(uia.host, "WINDOWS", windows), mock.patch.object(uia, "_PYTHON", "python"):
                for reply in ({}, {"ok": "false"}, {"ok": 1}, {"ok": None}, {"ok": []}):
                    with self.subTest(windows=windows, reply=reply):
                        self.run.return_value = subprocess.CompletedProcess([], 0, json.dumps(reply), "")
                        result = uia.press(42, "App", [])
                        self.assertIs(result["ok"], False)
                        self.assertIn(backend, result["error"])
                        self.assertIn("boolean ok", result["error"])
                failure = {"ok": False, "error": "window not found"}
                self.run.return_value = subprocess.CompletedProcess([], 0, json.dumps(failure), "")
                self.assertEqual(uia.press(42, "App", []), failure)

    def test_malformed_or_non_object_json_returns_error_on_both_backends(self):
        for windows, backend in ((True, "UI Automation"), (False, "AT-SPI")):
            with self.subTest(windows=windows), mock.patch.object(uia.host, "WINDOWS", windows), \
                    mock.patch.object(uia, "_PYTHON", "python"):
                self.run.return_value = subprocess.CompletedProcess([], 0, "warning: not json\n", "")
                bad = uia.press(42, "App", [])
                self.assertFalse(bad["ok"])
                self.assertIn(backend, bad["error"])
                self.assertIn("invalid JSON", bad["error"])

                for payload in ("null\n", "[1, 2]\n", "123\n"):
                    self.run.return_value = subprocess.CompletedProcess([], 0, payload, "")
                    non_obj = uia.press(42, "App", [])
                    self.assertFalse(non_obj["ok"])
                    self.assertIn(backend, non_obj["error"])
                    self.assertIn("unexpected JSON", non_obj["error"])

        with mock.patch.object(uia, "_PYTHON", "python"):
            self.run.return_value = subprocess.CompletedProcess([], 0, "not json\n", "")
            self.assertEqual(uia.top_windows(42), [])
            self.run.return_value = subprocess.CompletedProcess([], 0, "null\n", "")
            self.assertEqual(uia.top_windows(42), [])


# Stands in for AT-SPI's bindings: one window with controls of each kind. Like GTK 3, it answers that an
# action was done although a disabled control ignores it, and like GTK 4 it never reports "enabled".
_FAKE_ATSPI = """
import os
from types import SimpleNamespace

ROLES = "PUSH_BUTTON TOGGLE_BUTTON CHECK_BOX RADIO_BUTTON PAGE_TAB ENTRY PASSWORD_TEXT TEXT UNKNOWN FRAME"
Role = SimpleNamespace(**{name: name for name in ROLES.split()})
StateType = SimpleNamespace(**{name: name for name in "SENSITIVE EDITABLE SELECTED CHECKED".split()})
Action = SimpleNamespace(get_name=lambda control, index: "click")


class Control:
    def __init__(self, role, name, *states, children=()):
        self.role, self.name, self.states, self.children = role, name, states, children
    def get_role(self): return self.role
    def get_name(self): return self.name
    def get_process_id(self): return 42
    def get_attributes(self): return {"tag": "summary"}
    def get_child_count(self): return len(self.children)
    def get_child_at_index(self, index): return self.children[index]
    def get_state_set(self): return SimpleNamespace(contains=self.states.__contains__)
    def get_action_iface(self): return self
    def get_n_actions(self): return 1
    def get_editable_text_iface(self): return self if "writable" in self.name else None
    def set_text_contents(self, text): return True
    def do_action(self, index):
        if "refusing" in self.name:
            return False
        if "SENSITIVE" in self.states:
            with open(os.environ["FAKE_PRESSED"], "a") as pressed:
                print(self.name, file=pressed)
        return True


kinds = ("PUSH_BUTTON", "TOGGLE_BUTTON", "CHECK_BOX", "RADIO_BUTTON", "PAGE_TAB", "UNKNOWN")
controls = [Control(kind, kind + " on", "SENSITIVE") for kind in kinds] + [Control(kind, kind + " off") for kind in kinds]
controls.append(Control("RADIO_BUTTON", "chosen off", "CHECKED"))
controls += [Control("ENTRY", name, "SENSITIVE", "EDITABLE") for name in ("writable field", "web field")]
controls += [Control(kind, "refusing " + kind, "SENSITIVE") for kind in ("UNKNOWN", "PUSH_BUTTON")]
app = Control("FRAME", "app", children=[Control("FRAME", "App", children=controls)])
get_desktop = lambda index: Control("FRAME", "desktop", children=[app])
"""


class AtspiScriptTest(unittest.TestCase):
    """The AT-SPI script itself, run by this Python with a stand-in for the bindings."""

    KINDS = ("PUSH_BUTTON", "TOGGLE_BUTTON", "CHECK_BOX", "RADIO_BUTTON", "PAGE_TAB", "UNKNOWN")

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repository = folder / "gi" / "repository"
        repository.mkdir(parents=True)
        (folder / "gi" / "__init__.py").write_text("def require_version(name, version): pass\n", encoding="utf-8")
        (repository / "__init__.py").touch()
        (repository / "Atspi.py").write_text(_FAKE_ATSPI, encoding="utf-8")
        self.log = folder / "pressed"
        self.enterContext(mock.patch.dict(os.environ, PYTHONPATH=str(folder), FAKE_PRESSED=str(self.log)))
        self.enterContext(mock.patch.object(uia, "require_supported"))
        self.enterContext(mock.patch.object(uia.host, "WINDOWS", False))
        self.enterContext(mock.patch.object(uia, "_PYTHON", sys.executable))

    def _press(self, *names, **options):
        self.log.write_text("", encoding="utf-8")
        result = uia.press(42, "App", [uia.Step(name, timeout=0, settle_ms=0, **options) for name in names])
        return result, self.log.read_text(encoding="utf-8").splitlines()

    def test_a_disabled_control_fails_the_step_and_ends_the_run(self):
        """GTK says that the action was done, so `app press` reported a press that never happened."""
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                result, pressed = self._press(f"{kind} off", "PUSH_BUTTON on")
                self.assertEqual(result, {"ok": False, "steps": [
                    {"name": f"{kind} off", "ok": False, "done": "disabled", "window": "main"}]})
                self.assertEqual(pressed, [])

    def test_a_control_that_is_not_disabled_is_pressed(self):
        names = [f"{kind} on" for kind in self.KINDS]
        result, pressed = self._press(*names)
        self.assertTrue(result["ok"], result)
        self.assertEqual([step["done"] for step in result["steps"]], ["invoke", "toggle", "toggle", "select", "select", "invoke"])
        self.assertEqual(pressed, names)

    def test_a_disabled_control_is_found_and_stays_selected(self):
        result, _ = self._press("PUSH_BUTTON off", check_only=True)
        self.assertEqual((result["ok"], result["steps"][0]["done"]), (True, "found"))
        result, pressed = self._press("chosen off")
        self.assertEqual((result["ok"], result["steps"][0]["done"], pressed), (True, "already selected", []))


    def test_a_web_field_says_why_its_text_cannot_be_set(self):
        """WebKitGTK offers no editable text for a page's fields; `no value pattern` alone did not tell that."""
        result, _ = self._press("web field", value="hello")
        step, = result["steps"]
        self.assertEqual((result["ok"], step["ok"], step["done"]), (False, False, "no value pattern"))
        self.assertIn("WebKitGTK", step["reason"])
        result, _ = self._press("writable field", value="hello")
        self.assertEqual(result, {"ok": True, "steps": [{"name": "writable field", "ok": True, "done": "set", "window": "main"}]})

    def test_a_fold_that_was_not_pressed_says_when_it_can_be(self):
        result, _ = self._press("refusing UNKNOWN")
        step, = result["steps"]
        self.assertEqual((result["ok"], step["ok"], step["done"]), (False, False, "no usable pattern"))
        self.assertIn("click handler", step["reason"])
        result, _ = self._press("refusing PUSH_BUTTON")  # nothing is known about why a button refuses
        self.assertEqual(result["steps"], [{"name": "refusing PUSH_BUTTON", "ok": False, "done": "no usable pattern", "window": "main"}])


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
