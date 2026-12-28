"""Commands that act on the app refuse a profile they cannot use before they end, start or press anything."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import app as app_core
from sergulath.core import host, soak, uia
from tests.test_lock import _run

PROCESS = 'process = "myapp.exe"\n'
TITLE = 'main_window_title = "My App"\n'
NAMES = ("open_settings", "page", "details_prefix", "tab_one", "tab_multi", "sample_start", "sample_stop", "back")
STOP, SOAK = ["app", "stop"], ["soak"]
PRESS, TYPE = ["app", "press", "OK"], ["app", "type", "--field", "F", "--text", "x"]
HOME = ["app", "home", "--lang", "en"]
START, END = (["caption", "--lang", "en", "sample", state] for state in ("start", "stop"))


def labels(*without):
    return "[ui.en]\n" + "".join(f'{name} = "{name}"\n' for name in NAMES if name not in without)


class AppProfileFieldsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.profile = Path(folder.name) / "app.toml"
        self.acted = mock.Mock()
        self.acted.press.return_value = {"ok": True}
        self.acted.soak.return_value = ([], soak.SoakSummary(True, True, True, True, 7, 1, 1.0))
        # Every process name is running, so a wrong name would be acted on.
        self.enterContext(mock.patch.object(host, "process_table", lambda: [(f"{c}.exe", 7) for c in "myapp old".split()]))
        self.enterContext(mock.patch.object(host, "end", self.acted.end))
        self.enterContext(mock.patch.object(host, "spawn", self.acted.spawn))
        self.enterContext(mock.patch.object(uia, "press", self.acted.press))
        self.enterContext(mock.patch.object(soak, "run_soak", self.acted.soak))
        self.enterContext(mock.patch.object(uia, "require_supported"))
        self.enterContext(mock.patch.object(app_core, "main_window_shown", lambda pid, title: self.acted.spawn.called))
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_APP_EXE="myapp.exe"))

    def run_with(self, text, command):
        self.acted.reset_mock()
        self.profile.write_text(text, encoding="utf-8")
        return _run([command[0], "--profile", str(self.profile), *command[1:]])

    def test_profile_before_or_after_each_action_preserves_explicit_selection(self):
        implicit = object()
        parser = cli.build_parser(default_profile=implicit)
        for command in (["app", "status"], ["app", "start"], STOP, PRESS, HOME, TYPE):
            with self.subTest(command=command):
                self.assertIs(parser.parse_args(command).profile, implicit)
                option = ["--profile", str(self.profile)]
                for argv in (["app", *option, *command[1:]], [*command, *option]):
                    self.assertEqual(parser.parse_args(argv).profile, str(self.profile))

    def test_status_after_action_uses_the_custom_process(self):
        self.profile.write_text("[app]\n" + PROCESS, encoding="utf-8")
        code, out, err = _run(["app", "status", "--profile", str(self.profile), "--format", "json"])
        self.assertEqual(code, output.OK, err)
        self.assertEqual(json.loads(out)["process"], "myapp.exe")

    def test_status_lists_each_process_once_across_equivalent_names(self):
        profile = '[app]\nprocess = "MyApp"\nlegacy_process = ["myapp.exe", "Old.exe", "OLD"]\n'
        processes = [("old.exe", 9), ("myapp.exe", 7), ("myapp.exe", 8)]
        for table, name, pids in ((processes, "MyApp", [7, 8, 9]), (processes[:1], "Old.exe", [9])):
            with self.subTest(name=name), mock.patch.object(host, "process_table", return_value=table):
                code, out, err = self.run_with(profile, ["app", "status", "--format", "json"])
                self.assertEqual(code, output.OK, err)
                status = json.loads(out)
                self.assertEqual((status["process"], status["pids"]), (name, pids))

    def test_process_check_needs_no_executable_or_process_lookup(self):
        command = ["profiles", "check", "--for", "app-process", "--profile", str(self.profile)]
        with mock.patch.dict(os.environ), mock.patch.object(host, "process_table") as lookup:
            del os.environ["SERGULATH_APP_EXE"]
            for fields, problem in (
                    (PROCESS, None),
                    (PROCESS + 'legacy_process = ["old.exe"]', None),
                    ('legacy_process = ["old.exe"]', "missing: app.process"),
                    ('process = " "', "invalid: app.process"),
                    (PROCESS + 'legacy_process = [""]', "invalid: app.legacy_process")):
                with self.subTest(fields=fields):
                    self.profile.write_text("[app]\n" + fields, encoding="utf-8")
                    code, out, err = _run(command)
                    self.assertEqual(code, output.NOT_MET if problem else output.OK, err)
                    if problem:
                        self.assertIn(problem, out)
            lookup.assert_not_called()
            self.assertEqual(self.acted.mock_calls, [])

    def test_window_check_needs_no_caption_labels_and_never_controls_the_app(self):
        command = ["profiles", "check", "--for", "app-window"]
        for fields, problem in (
                (PROCESS + TITLE, None),
                (PROCESS, "missing: app.main_window_title"),
                (TITLE, "missing: app.process"),
                (PROCESS + TITLE + '[app.other_windows]\nsettings = ["Settings", "Preferences"]', None),
                (PROCESS + TITLE + '[app.other_windows]\nsettings = [""]', "invalid: app.other_windows.settings")):
            with self.subTest(fields=fields):
                self.profile.write_text("[app]\n" + fields, encoding="utf-8")
                code, out, err = _run([*command, "--profile", str(self.profile)])
                self.assertEqual(code, output.NOT_MET if problem else output.OK, err)
                if problem:
                    self.assertIn(problem, out)
                self.assertEqual(self.acted.mock_calls, [])

    def test_home_check_only_needs_labels_used_to_return_to_the_main_page(self):
        command = ["profiles", "check", "--for", "app-home", "--lang", "en", "--format", "json"]
        base = "[app]\n" + PROCESS + TITLE + labels("page", "details_prefix", "tab_one", "tab_multi", "sample_start")
        for text, problem in ((base, None), (base + 'close_settings = ""\n', "ui.en.close_settings"),
                              (base.replace('back = "back"\n', ''), "ui.en.back")):
            with self.subTest(problem=problem):
                self.profile.write_text(text, encoding="utf-8")
                code, out, err = _run([*command, "--profile", str(self.profile)])
                self.assertEqual(code, output.NOT_MET if problem else output.OK, err)
                report = json.loads(out)
                self.assertEqual(report["lang"], "en")
                self.assertNotIn("line", report)
                if problem:
                    self.assertIn(problem, [i["path"] for i in report["items"] if i["status"] != "ok"])
                self.assertEqual(self.acted.mock_calls, [])

    def test_an_unusable_field_stops_the_command_before_it_acts(self):
        every = (STOP, SOAK, PRESS, TYPE, HOME, START, END)
        window = (PRESS, TYPE, HOME, START, END)
        cases = (
            ("app", '[overlays]\nMYAPP0 = "main"\n' + labels(), every),
            ("app", 'app = "myapp.exe"\n' + labels(), every),
            ("app.process", "[app]\n" + TITLE + labels(), every),
            ("app.process", "[app]\nprocess = 3\n" + TITLE + labels(), every),
            ("app.legacy_process", "[app]\n" + PROCESS + TITLE + 'legacy_process = "old.exe"\n' + labels(), every),
            ("app.main_window_title", "[app]\n" + PROCESS + labels(), window),
            ("app.other_windows.settings", "[app]\n" + PROCESS + TITLE + "other_windows = {settings = 3}\n" + labels(), window),
            ("ui.en.sample_stop", "[app]\n" + PROCESS + TITLE + labels("sample_stop"), (HOME, START, END)),
            ("ui.en.back", "[app]\n" + PROCESS + TITLE + labels("back"), (HOME, END)),
            ("ui.en.open_settings", "[app]\n" + PROCESS + TITLE + labels("open_settings"), (HOME, START, END)),
            ("ui.en.tab_one", "[app]\n" + PROCESS + TITLE + labels("tab_one"), (START,)),
            ("ui", 'ui = "en"\n[app]\n' + PROCESS + TITLE, (HOME, START, END)),
        )
        for field, text, commands in cases:
            for command in commands:
                with self.subTest(field=field, command=" ".join(command)):
                    code, out, err = self.run_with(text, command)
                    self.assertEqual((code, out, self.acted.mock_calls), (output.USAGE, "", []), err)
                    self.assertIn(field, err)

    def test_status_needs_an_executable_to_report(self):
        text = "[app]\n" + PROCESS
        with mock.patch.dict(os.environ):
            del os.environ["SERGULATH_APP_EXE"]
            code, out, err = self.run_with(text, ["app", "status"])
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("app.exe", err)
        self.assertNotEqual(self.run_with(text, ["app", "status"])[0], output.USAGE)  # the variable replaces it

    def test_a_hidden_window_without_an_executable_says_what_to_set(self):
        with mock.patch.dict(os.environ):
            del os.environ["SERGULATH_APP_EXE"]
            code, _, err = self.run_with("[app]\n" + PROCESS + TITLE, PRESS)
        self.assertEqual((code, self.acted.mock_calls), (output.FAILED, []))
        self.assertIn("SERGULATH_APP_EXE", err)

    def test_a_field_the_command_does_not_read_does_not_stop_it(self):
        app = "[app]\n" + PROCESS
        for command, text, acts in (
            (SOAK, app, "soak"),
            (PRESS, app + TITLE, "press"),
            (TYPE, app + TITLE + labels("back"), "press"),
            (HOME, app + TITLE + labels("page", "tab_one", "tab_multi", "sample_start", "details_prefix"), "press"),
            (START, app + TITLE + labels("tab_multi", "back"), "press"),
            (END, app + TITLE + labels("page", "tab_one", "tab_multi", "sample_start"), "press"),
        ):
            with self.subTest(" ".join(command)):
                _, _, err = self.run_with(text, command)
                getattr(self.acted, acts).assert_called_once()
                self.assertEqual(err, "")

    def test_stop_reports_only_processes_that_disappeared(self):
        for fmt in ("json", "text"):
            running = [("myapp.exe", 7), ("myapp.exe", 8)]

            def partial_stop(names, **options):
                running[:] = [("myapp.exe", 8), ("myapp.exe", 9)]
                return [7, 8]

            self.acted.end.side_effect = partial_stop
            with self.subTest(fmt=fmt), mock.patch.object(host, "process_table", lambda: running), \
                    mock.patch("sergulath.commands.app.time") as clock:
                clock.monotonic.side_effect = [0, 11]
                code, out, err = self.run_with("[app]\n" + PROCESS, [*STOP, "--format", fmt])
                self.assertEqual(code, output.FAILED, err)
                if fmt == "json":
                    self.assertEqual(json.loads(out), {"stopped": [7], "running": [8, 9]})
                else:
                    self.assertEqual(out.strip(), "stopped 1; still running [8, 9]")

    def test_stop_ends_only_the_named_processes(self):
        running = {"myapp.exe": 7, "old.exe": 8, "o.exe": 9}
        self.acted.end.side_effect = lambda names, **options: [running.pop(host.normalize(n)) for n in names]
        with mock.patch.object(host, "process_table", lambda: list(running.items())):
            code, _, err = self.run_with("[app]\n" + PROCESS + 'legacy_process = ["old.exe"]\n', STOP)
        self.assertEqual((code, running), (output.OK, {"o.exe": 9}), err)


if __name__ == "__main__":
    unittest.main()
