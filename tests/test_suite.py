"""The suite runner with stand-in commands (no SteamVR)."""

import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output
from sergulath.core import host, suite

PY = sys.executable.replace("\\", "\\\\")

CASES = f"""
[suite]
name = "demo"
setup = [["{PY}", "-c", "print('setup')"]]
teardown = [["{PY}", "-c", "open(r'TEARDOWN', 'w').write('done')"]]

[[case]]
id = "A-01"
group = "a"
title = "exit 0 and the JSON matches"
steps = [{{ run = ["{PY}", "-c", "import json; print(json.dumps({{'found': True, 'p': {{'q': 3}}}}))"], json = {{ found = true, "p.q" = 3 }} }}]

[[case]]
id = "A-02"
group = "a"
title = "a wrong exit code fails"
steps = [{{ run = ["{PY}", "-c", "import sys; sys.exit(3)"] }}]

[[case]]
id = "A-03"
group = "a"
title = "exit 1 allowed"
steps = [{{ run = ["{PY}", "-c", "import sys; sys.exit(1)"], exit = [0, 1] }}]

[[case]]
id = "B-01"
group = "b"
title = "needs a person"
manual = "someone lifts the headset"

[[case]]
id = "B-02"
group = "b"
title = "no means yet"
unsupported = "no command reads it"
"""


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class SuiteTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.file = self.root / "cases.toml"
        self.file.write_text(CASES.replace("TEARDOWN", str(self.root / "teardown.txt").replace("\\", "\\\\")), encoding="utf-8")

    def tearDown(self):
        self.dir.cleanup()

    def test_list_accepts_utf8_bom(self):
        self.file.write_text(CASES, encoding="utf-8-sig")
        code, out, err = _run(["suite", "list", "--cases", str(self.file)])
        self.assertEqual(code, 0, err)
        self.assertIn("A-01", out)

    def test_statuses_and_summary(self):
        code, out, _ = _run(["suite", "run", "--cases", str(self.file), "--format", "json",
                             "--record", str(self.root / "logs")])
        records = [json.loads(line) for line in out.splitlines()]
        statuses = {r["id"]: r["status"] for r in records if r["source"] == "case"}
        self.assertEqual(statuses, {"A-01": "pass", "A-02": "fail", "A-03": "pass", "B-01": "manual", "B-02": "unsupported"})
        total = records[-1]
        self.assertEqual((total["pass"], total["fail"], total["manual"], total["unsupported"]), (2, 1, 1, 1))
        self.assertEqual(code, output.NOT_MET)
        self.assertTrue((self.root / "teardown.txt").exists(), "teardown runs")
        self.assertTrue(any((self.root / "logs").iterdir()), "outputs recorded")

    def test_manual_requires_a_string_reason(self):
        for value in ("true", "false", "0", '["check"]', "{}"):
            self.file.write_text(f'[[case]]\nid="a"\ntitle="A"\nmanual={value}\n'
                                 f'steps = [{{ run = ["{PY}", "-V"] }}]\n', encoding="utf-8")
            for command in ("list", "plan", "run"):
                with self.subTest(value=value, command=command):
                    code, out, _ = _run(["suite", command, "--cases", str(self.file)])
                    self.assertEqual((code, out), (2, ""))

    def test_duplicate_json_keys_neither_pass_nor_mark_unsupported(self):
        for stdout, exit_code, want in [
            ('{"ok":false,"ok":true}', 0, "fail"),
            ('{"ok":true,"x":{"a":1,"a":2}}', 0, "fail"),
            ('{"ok":false,"\\u006fk":true}', 0, "fail"),
            ('{"ok":false,"ok":false}\n{"ok":true}', 0, "pass"),
            ('{"status":"fail","status":"unsupported","unsupported_on":"linux"}', 1, "fail"),
        ]:
            with self.subTest(stdout=stdout):
                run = [sys.executable, "-c", f"print({stdout!r}); raise SystemExit({exit_code})"]
                self.file.write_text(f'[[case]]\nid = "D"\ntitle = "dup"\nsteps = [{{ run = {json.dumps(run)}, json = {{ ok = true }} }}]\n',
                                     encoding="utf-8")
                _, out, _ = _run(["suite", "run", "--cases", str(self.file), "--format", "json"])
                self.assertEqual(json.loads(out.splitlines()[0])["status"], want)

    def test_empty_record_directory_stops_before_setup(self):
        for value in (("", " ", "   ") if host.WINDOWS else ("",)):
            with self.subTest(value=value), mock.patch.object(host, "run_within", wraps=host.run_within) as run:
                code, out, err = _run(["suite", "run", "--cases", str(self.file), "--only", "A-01", "--record", value])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")
                self.assertIn("--record", err)
                run.assert_not_called()

    def test_empty_step_command_stops_before_setup(self):
        self.file.write_text('[suite]\nsetup = [["prepare"]]\n[[case]]\nid = "A"\ntitle = "demo"\nsteps = [{run = []}]\n',
                             encoding="utf-8")
        for action in ("list", "plan", "run"):
            with self.subTest(action=action), mock.patch.object(host, "run_within") as run:
                code, out, err = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("bad case file", err)
                run.assert_not_called()

    def test_empty_string_argument_is_kept(self):
        check = "import sys; sys.exit(len(sys.argv) != 2 or bool(sys.argv[1]))"
        self.file.write_text(f'[[case]]\nid = "A"\ntitle = "demo"\n'
                             f'steps = [{{run = ["{PY}", "-c", "{check}", ""]}}]\n', encoding="utf-8")
        for action in ("list", "plan", "run"):
            with self.subTest(action=action):
                code, _, _ = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                self.assertEqual(code, output.OK)

    def test_embedded_nul_in_a_step_stops_every_action_before_setup(self):
        def child(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, "", "")

        for argv in (["to\x00ol"], ["tool", "private\x00value"]):
            self.file.write_text('[suite]\nsetup = [["prepare"]]\n[[case]]\nid = "A"\ntitle = "first"\n'
                                 'steps = [{run = ["check"]}]\n[[case]]\nid = "B"\ntitle = "probe"\n'
                                 f'steps = [{{run = {json.dumps(argv)}}}]\n', encoding="utf-8")
            for action in (["list"], ["plan"], ["run"], ["run", "--only", "A"]):
                with self.subTest(argv=argv, action=action), mock.patch.object(host, "run_within", side_effect=child) as run:
                    code, out, err = _run(["suite", *action, "--cases", str(self.file)])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertNotIn("private", err)
                    run.assert_not_called()

    def test_non_list_step_run_stops_before_setup(self):
        cases = self.file.read_text(encoding="utf-8")
        for run in ('"not-a-command"', "7", "{}"):
            case = f'\n[[case]]\nid = "C"\ntitle = "bad command"\nsteps = [{{ run = {run} }}]\n'
            self.file.write_text(cases + case, encoding="utf-8")
            for args in (["list"], ["run"], ["run", "--only", "A-01"]):
                with self.subTest(run=run, args=args), mock.patch.object(host, "run_within", side_effect=AssertionError) as launched:
                    code, out, _ = _run(["suite", *args, "--cases", str(self.file)])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    launched.assert_not_called()

    def test_empty_cases_file_is_a_usage_error(self):
        for action in ("list", "plan", "run"):
            for value in (("", " ", "   ") if host.WINDOWS else ("",)):
                with self.subTest(action=action, value=value):
                    code, out, err = _run(["suite", action, "--cases", value])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--cases requires a non-empty file path", err)

    def test_suite_name_must_be_a_string(self):
        self.file.write_text('[suite]\nname = 2026-12-17\n[[case]]\nid = "a"\ntitle = "A"\nmanual = "check"\n',
                             encoding="utf-8")
        for action in ("list", "plan", "run"):
            with self.subTest(action=action):
                code, out, err = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("bad case file", err)

    def test_nul_in_setup_teardown_or_reset_prevents_execution(self):
        marker = self.root / "marker"
        touch = json.dumps([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"])
        for field in ("suite.setup", "suite.teardown", "suite.reset", "phase.p.setup", "phase.p.teardown"):
            for bad in (["private\0cmd"], ["cmd", "private\0arg"]):
                setup = "" if field == "suite.setup" else f"suite.setup = [{touch}]"
                self.file.write_text(f"""
{setup}
{field} = [{touch}, {json.dumps(bad)}]
[[case]]
id = "A"
title = "probe"
steps = [{{ run = {touch} }}]
""", encoding="utf-8")
                for action in ("list", "run"):
                    with self.subTest(field=field, bad=bad, action=action):
                        marker.unlink(missing_ok=True)
                        code, out, err = _run(["suite", action, "--cases", str(self.file)])
                        self.assertEqual(code, output.USAGE)
                        self.assertFalse(marker.exists())
                        self.assertNotIn("private", out + err)

    def test_only_and_a_clean_run_exits_0(self):
        code, out, _ = _run(["suite", "run", "--cases", str(self.file), "--only", "A-01", "--only", "B-01"])
        self.assertEqual(code, output.OK)
        self.assertIn("1 passed, 0 failed", out)

    def test_list_rejects_a_bad_group_before_printing_any_cases(self):
        for group in ("[]", "42"):
            with self.subTest(group=group):
                cases = CASES.replace('group = "b"', f"group = {group}")
                self.file.write_text(cases, encoding="utf-8")
                code, out, _ = _run(["suite", "list", "--cases", str(self.file)])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")

    def test_a_hook_command_with_a_non_string_name_or_argument_runs_nothing(self):
        good = f'["{PY}", "-c", "pass"]'
        for table, key in (("suite", "setup"), ("suite", "teardown"), ("suite", "reset"),
                           ("phase.p", "setup"), ("phase.p", "teardown")):
            for bad in (f'["{PY}", "-c", "pass", 7]', "[false]"):
                hooks = {"suite": {"setup": [good]}, "phase.p": {}}
                hooks[table].setdefault(key, []).append(bad)
                text = "".join(f"[{name}]\n" + "".join(f"{k} = [{', '.join(v)}]\n" for k, v in fields.items())
                               for name, fields in hooks.items())
                text += f'[[case]]\nid = "A"\ntitle = "t"\nphase = "p"\nsteps = [{{ run = {good} }}]\n'
                self.file.write_text(text, encoding="utf-8")
                for argv in (["list"], ["plan"], ["run"], ["run", "--only", "A"]):
                    with self.subTest(table=table, key=key, bad=bad, argv=argv), \
                            mock.patch.object(host, "run_within", wraps=host.run_within) as run:
                        code, out, _ = _run(["suite", *argv, "--cases", str(self.file)])
                        self.assertEqual((code, out), (output.USAGE, ""))
                        run.assert_not_called()

    def test_a_failed_setup_marks_every_case_and_still_tears_down(self):
        bad = CASES.replace("print('setup')", "raise SystemExit(5)").replace("TEARDOWN", str(self.root / "t.txt").replace("\\", "\\\\"))
        self.file.write_text(bad, encoding="utf-8")
        results, problem = suite.run_suite(suite.load(self.file))
        self.assertIn("setup", problem)
        self.assertTrue(all(r.status == suite.ERROR for r in results))
        self.assertTrue((self.root / "t.txt").exists())

    def test_non_table_suite_is_a_case_file_error(self):
        self.file.write_text('suite = "sample"\n', encoding="utf-8")
        for action in ("list", "run"):
            with self.subTest(action=action):
                code, out, err = _run(["suite", action, "--cases", str(self.file)])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")
                self.assertIn("suite", err)

    def test_non_string_step_command_stops_before_setup(self):
        cases = self.file.read_text(encoding="utf-8")
        old = f'run = ["{PY}", "-c", "import sys; sys.exit(3)"]'
        for label, run in (("executable", "run = [42]"), ("argument", f'run = ["{PY}", true]')):
            with self.subTest(label), mock.patch.object(host, "run_within", wraps=host.run_within) as spawn:
                self.file.write_text(cases.replace(old, run), encoding="utf-8")
                code, out, err = _run(["suite", "run", "--cases", str(self.file)])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("A-02", err)
                spawn.assert_not_called()

    def run_cleanup(self, exits, *, strict=True, second_case=False):
        cases = """
[suite]
setup = [["prepare"]]
reset = [["recover"]]
teardown = [["restore"]]
[phase.demo]
teardown = [["leave"]]
[[case]]
id = "A"
title = "first"
phase = "demo"
steps = [{run = ["check"]}]
"""
        if second_case:
            cases += """
[[case]]
id = "B"
title = "second"
steps = [{run = ["next"]}]
"""
        self.file.write_text(cases, encoding="utf-8")

        def child(argv, **kwargs):
            return subprocess.CompletedProcess(argv, exits.get(argv[0], 0), "", "")

        argv = ["suite", "run", "--cases", str(self.file), "--format", "json"]
        if strict:
            argv.append("--strict-cleanup")
        with mock.patch.object(host, "run_within", side_effect=child) as run:
            code, out, _ = _run(argv)
        records = [json.loads(line) for line in out.splitlines()]
        return code, records, [call.args[0][0] for call in run.call_args_list]

    def test_a_deeply_nested_output_line_does_not_end_the_json_search(self):
        for key, exit_code, matched in (("json", 0, "pass"), ("unsupported_when", 1, "unsupported")):
            self.file.write_text(f'[[case]]\nid = "A"\ntitle = "deep"\nsteps = [{{run = ["check"], {key} = {{ok = true}}}}]\n',
                                 encoding="utf-8")
            for ok, status, expected in ((True, matched, output.OK), (False, "fail", output.NOT_MET)):
                # Deep enough that json.loads raises RecursionError, not ValueError.
                stdout = "[" * 1_000_000 + "\n" + json.dumps({"ok": ok}) + "\n"
                done = subprocess.CompletedProcess(["check"], exit_code, stdout, "")
                with self.subTest(key=key, ok=ok), mock.patch.object(host, "run_within", return_value=done):
                    code, out, _ = _run(["suite", "run", "--cases", str(self.file), "--format", "json"])
                    self.assertEqual(code, expected)
                    self.assertEqual(json.loads(out.splitlines()[0])["status"], status)

    def test_strict_cleanup_after_passing_cases(self):
        for second in (False, True):
            with self.subTest(second=second):
                code, rows, calls = self.run_cleanup({"leave": 1, "restore": 3}, second_case=second)
                self.assertEqual(code, output.FAILED)
                self.assertEqual(rows[-1]["pass"], 2 if second else 1)
                errors = rows[-1]["cleanup_errors"]
                self.assertEqual([e["kind"] for e in errors], ["phase_teardown", "suite_teardown"])
                self.assertEqual(errors[0]["phase"], "demo")
                self.assertEqual(calls, ["prepare", "check", "leave"] + (["next"] if second else []) + ["restore"])

    def test_non_string_case_ids_are_usage_errors(self):
        for value in ("123", "true"):
            self.file.write_text(f'[[case]]\nid = {value}\ntitle = "demo"\nmanual = "check"\n', encoding="utf-8")
            for command in ("list", "run"):
                with self.subTest(value=value, command=command):
                    code, out, _ = _run(["suite", command, "--cases", str(self.file)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_strict_cleanup_keeps_setup_and_teardown_problems(self):
        code, rows, calls = self.run_cleanup({"prepare": 1, "restore": 1})
        self.assertEqual(calls, ["prepare", "restore"])
        self.assertEqual(code, output.FAILED)
        self.assertEqual(rows[-1]["error"], 1)
        self.assertIn("setup prepare", rows[-1]["problem"])
        self.assertIn("teardown restore", rows[-1]["problem"])
        self.assertEqual([e["kind"] for e in rows[-1]["cleanup_errors"]], ["suite_teardown"])

    def test_manual_case_rejects_non_array_steps(self):
        for steps in ("{}", '""'):
            self.file.write_text(f'[[case]]\nid="A"\ntitle="demo"\nmanual="check"\nsteps={steps}\n', encoding="utf-8")
            for action in ("list", "plan", "run"):
                with self.subTest(steps=steps, action=action):
                    code, out, err = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn("bad case file", err)

    def test_strict_cleanup_reset_overrides_case_failure(self):
        code, rows, calls = self.run_cleanup({"check": 3, "recover": 1})
        self.assertEqual(calls, ["prepare", "check", "recover", "leave", "restore"])
        self.assertEqual(code, output.FAILED)
        self.assertEqual(rows[0]["steps"][0]["exit_code"], 3)
        error, = rows[-1]["cleanup_errors"]
        self.assertEqual((error["kind"], error["case_id"]), ("reset", "A"))
        self.assertIn("recover", error["problem"])

    def test_phase_and_its_entries_must_be_tables(self):
        for phase in ("false", "{demo = 1}"):
            self.file.write_text(f"phase = {phase}\n", encoding="utf-8")
            for action in ("list", "plan", "run"):
                with self.subTest(phase=phase, action=action):
                    code, out, err = _run(["suite", action, "--cases", str(self.file)])
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn("bad case file", err)

    def test_cleanup_without_strict_keeps_case_exit_code(self):
        for check, expected in [(0, output.OK), (3, output.NOT_MET)]:
            with self.subTest(check=check):
                code, rows, _ = self.run_cleanup({"check": check, "restore": 1}, strict=False)
                self.assertEqual(code, expected)
                self.assertEqual(rows[-1]["cleanup_errors"][0]["kind"], "suite_teardown")

    def test_empty_step_executable_stops_before_setup(self):
        self.file.write_text(f"""[suite]
setup = [["{PY}", "-c", "pass"]]
[[case]]
id = "A"
title = "empty executable"
steps = [{{run = ["", "arg"]}}]
""", encoding="utf-8")
        for action in ("list", "run"):
            with self.subTest(action=action), mock.patch.object(host, "run_within", wraps=host.run_within) as run:
                code, out, err = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("bad case file", err)
                run.assert_not_called()

    def test_strict_without_cleanup_failure(self):
        for exits, expected in [({}, output.OK), ({"prepare": 1}, output.NOT_MET), ({"check": 3}, output.NOT_MET)]:
            with self.subTest(exits=exits):
                code, rows, _ = self.run_cleanup(exits)
                self.assertEqual(code, expected)
                self.assertEqual(rows[-1]["cleanup_errors"], [])
        code, _, _ = _run(["suite", "run", "--cases", str(self.file), "--strict-cleanup", "--only", "unknown"])
        self.assertEqual(code, output.USAGE)

    def test_non_string_titles_are_usage_errors(self):
        for title in ("123", "false"):
            self.file.write_text(f'[[case]]\nid = "A"\ntitle = {title}\nmanual = "check"\n', encoding="utf-8")
            for command in ("list", "run"):
                with self.subTest(title=title, command=command):
                    code, out, _ = _run(["suite", command, "--cases", str(self.file)])
                    self.assertEqual((code, out), (output.USAGE, ""))

    def test_bad_files_are_usage_errors(self):
        self.file.write_text('[[case]]\nid = "X"\ntitle = "no steps"\n', encoding="utf-8")
        code, _, err = _run(["suite", "list", "--cases", str(self.file)])
        self.assertEqual(code, output.USAGE)
        self.assertIn("no steps", err)

    def test_case_must_be_an_array_of_tables(self):
        for value in ("{}", '""', '["id title"]', "[1]", '[["id", "title"]]'):
            self.file.write_text(f"case = {value}", encoding="utf-8")
            for action in ("list", "plan", "run"):
                with self.subTest(value=value, action=action):
                    code, out, err = _run(["suite", action, "--cases", str(self.file), "--format", "json"])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("bad case file", err)


class MatchTest(unittest.TestCase):
    def test_json_equality_distinguishes_nested_booleans_from_numbers(self):
        out = '{"items": [{"on": true, "count": 0}]}'
        for other in ([{"on": 1, "count": 0}], [{"on": True, "count": False}],
                      [{"on": True, "total": 0}], [], [{"on": True, "count": 0}, {}]):
            with self.subTest(other=other):
                self.assertFalse(suite.json_matches(out, {"items": other}))
                self.assertFalse(suite.json_matches(out, {"items": {"eq": other}}))
                self.assertTrue(suite.json_matches(out, {"items": {"ne": other}}))
        same = [{"count": 0.0, "on": True}]
        self.assertTrue(suite.json_matches(out, {"items": same}))
        self.assertFalse(suite.json_matches(out, {"items": {"ne": same}}))

    def test_array_ordering_does_not_treat_booleans_as_numbers(self):
        out = '{"a": [[true], 2], "b": [{"x": false}, 3]}'
        for op in ("lt", "le", "gt", "ge"):
            with self.subTest(op=op):
                self.assertFalse(suite.json_matches(out, {"a": {op: [[1], 2]}}))
                self.assertFalse(suite.json_matches(out, {"a": {op: [[0], 1]}}))
                self.assertFalse(suite.json_matches(out, {"b": {op: [{"x": 0}, 4]}}))
        self.assertTrue(suite.json_matches(out, {"a": {"gt": [[True], 1], "le": [[True], 2.0]}}))
        self.assertTrue(suite.json_matches(out, {"a": {"gt": [[True]], "lt": [[True], 2, 3]}}))

    def test_present_only_takes_booleans(self):
        out = json.dumps({"found": 1})
        self.assertTrue(suite.json_matches(out, {"found": {"present": True}}))
        self.assertFalse(suite.json_matches(out, {"found": {"present": False}}))
        self.assertTrue(suite.json_matches(out, {"missing": {"present": False}}))
        self.assertFalse(suite.json_matches(out, {"missing": {"present": True}}))
        for want in ("false", "true", 1, 0):
            for key in ("found", "missing"):
                with self.subTest(want=want, key=key):
                    self.assertFalse(suite.json_matches(out, {key: {"present": want}}))

    def test_comparisons_and_presence(self):
        out = json.dumps({"drawn_px": 5, "placement": {"device": "hmd", "offset_distance_m": 0.27}, "version": None})
        self.assertTrue(suite.json_matches(out, {"drawn_px": {"gt": 0}, "placement.device": "hmd"}))
        self.assertTrue(suite.json_matches(out, {"placement.offset_distance_m": {"lt": 0.3}}))
        flags = json.dumps({"on": True, "off": False, "one": 1, "zero": 0, "name": "hmd"})
        for key, want in (("on", {"gt": 0}), ("off", {"lt": 0.3}), ("one", {"ge": True}), ("zero", {"le": False})):
            with self.subTest(key=key, want=want):
                self.assertFalse(suite.json_matches(flags, {key: want}), "a boolean is not ordered against a number")
        self.assertTrue(suite.json_matches(flags, {"on": {"gt": False}, "one": {"gt": 0}, "off": {"eq": False}}))
        self.assertTrue(suite.json_matches(flags, {"on": True, "zero": {"ne": 1}, "name": {"gt": "a"}}))
        self.assertFalse(suite.json_matches(out, {"drawn_px": {"gt": 5}}))
        self.assertFalse(suite.json_matches(out, {"version": {"present": True}}), "null is not present")
        self.assertTrue(suite.json_matches(out, {"missing": {"present": False}}))
        self.assertFalse(suite.json_matches(out, {"missing.key": 1}))

    def test_unicode_line_separators_stay_inside_a_crlf_json_line(self):
        out = 'noise\r\n{"text": "a\u2028b\u2029c\x85d", "ok": true}\r\n'
        self.assertTrue(suite.json_matches(out, {"text": "a\u2028b\u2029c\x85d", "ok": True}))
        self.assertFalse(suite.json_matches(out, {"ok": False}))

    def test_lines_with_bare_nan_or_infinity_are_skipped(self):
        for line in ('{"ok": true, "x": NaN}', '{"ok": true, "x": Infinity}', '{"ok": true, "x": [-Infinity]}'):
            with self.subTest(line=line):
                self.assertIsNone(suite.json_find(line, {"ok": True}))
        self.assertEqual(suite.json_find('{"ok": true, "x": NaN}\n{"ok": true}', {"ok": True}), {"ok": True})
        self.assertEqual(suite.json_find('{"ok": true, "x": "NaN"}', {"ok": True}), {"ok": True, "x": "NaN"})

    def test_overflowing_json_numbers_cannot_pass_thresholds(self):
        self.assertFalse(suite.json_matches('{"x": 1e999}', {"x": {"gt": 0}}))
        self.assertFalse(suite.json_matches('{"x": -1e999}', {"x": {"lt": 0}}))
        out = '{"ok": true, "x": [1e999]}\n{"ok": true, "x": 1e300}'
        self.assertEqual(suite.json_find(out, {"ok": True}), {"ok": True, "x": 1e300})
        self.assertTrue(suite.json_matches('{"x": "1e999"}', {"x": "1e999"}))

    def test_a_boolean_never_equals_a_number(self):
        out = json.dumps({"on": True, "off": False, "one": 1, "zero": 0, "text": "1", "pair": [1, "a"], "nest": {"k": 1}})
        for key, want in (("on", 1), ("zero", False), ("off", {"eq": 0.0}), ("one", {"ne": 1.0}),
                          ("on", {"ne": True}), ("text", 1), ("missing", {"ne": True})):
            with self.subTest(key=key, want=want):
                self.assertFalse(suite.json_matches(out, {key: want}))
        for key, want in (("one", {"ne": True}), ("zero", {"ne": False}), ("on", {"eq": True, "ne": 1}),
                          ("one", 1.0), ("zero", {"eq": 0.0}), ("on", True), ("pair", [1, "a"]), ("nest", {"k": 1.0})):
            with self.subTest(key=key, want=want):
                self.assertTrue(suite.json_matches(out, {key: want}))


class ConditionNotMetTest(unittest.TestCase):
    """What a step says when its command worked but no JSON line meets the condition."""

    def why(self, wanted, *lines):
        out = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
        with mock.patch.object(host, "run_within", return_value=SimpleNamespace(returncode=0, stdout=out, stderr="")):
            result = suite.run_step(suite.Step(run=["tool"], json=wanted))
        self.assertFalse(result.ok)
        start = f"no output line with {wanted}; "
        self.assertTrue(result.why.startswith(start), result.why)
        return result.why.removeprefix(start)

    def test_it_names_the_values_found_and_only_those_that_differ(self):
        record = {"visible": True, "blank": True, "inside": 0.42, "size": {"w": 3}, "title": "設定"}
        for wanted, found in (
            ({"visible": True, "blank": False}, "the closest line has blank = true"),
            ({"blank": False, "inside": {"gt": 0.9}}, "the closest line has blank = true, inside = 0.42"),
            ({"size.w": 4}, "the closest line has size.w = 3"),
            ({"title": "字幕"}, 'the closest line has title = "設定"'),
            ({"visble": True}, "the closest line has no visble"),
            ({"inside": {"present": False}}, "the closest line has inside = 0.42"),
        ):
            with self.subTest(wanted=wanted):
                self.assertEqual(self.why(wanted, "starting", record, "done"), found)

    def test_the_closest_line_agrees_on_the_first_keys_and_is_the_last_of_those(self):
        lines = [{"key": "A", "visible": True, "alpha": 1.0}, {"key": "B", "visible": False, "alpha": 0.5},
                 {"key": "B", "visible": False, "alpha": 0.25}, {"key": "C", "visible": True, "alpha": 1.0}]
        self.assertEqual(self.why({"key": "B", "visible": True, "alpha": 1.0}, *lines),
                         "the closest line has visible = false, alpha = 0.25")
        self.assertEqual(self.why({"key": "D", "visible": True}, *lines), 'the closest line has key = "C"')

    def test_a_long_value_is_cut(self):
        why = self.why({"items": []}, {"items": list(range(500))})
        self.assertTrue(why.startswith("the closest line has items = [0, 1, 2"), why)
        self.assertTrue(why.endswith("..."), why)
        self.assertLess(len(why), 120)

    def test_output_without_a_json_object_points_to_the_format_option(self):
        for lines in ((), ("overlay ASTAROT0 visible",), ("[1]", "3")):
            with self.subTest(lines=lines):
                self.assertEqual(self.why({"found": True}, *lines),
                                 "the output has no JSON line (sergulath prints JSON with --format json)")


class RunStepTimeoutTest(unittest.TestCase):
    def test_timeout_message_keeps_the_configured_seconds(self):
        cases = [(0.05, "0.05"), (0.125, "0.125"), (1.5, "1.5"), (1234567.5, "1234567.5"), (1.0, "1"), (1, "1")]
        for timeout, shown in cases:
            with self.subTest(timeout=timeout):
                expired = subprocess.TimeoutExpired(["sleep"], timeout)
                with mock.patch.object(host, "run_within", side_effect=expired) as run:
                    result = suite.run_step(suite.Step(run=["sleep"], timeout=timeout))
                self.assertEqual(run.call_args.kwargs["timeout"], timeout)
                self.assertFalse(result.ok)
                self.assertEqual(result.why, f"timed out after {shown} s")


@unittest.skipUnless(host.LINUX, "a command is interrupted before it is killed on Linux only")
class OverdueStepTest(unittest.TestCase):
    """Real processes: what is left of a step whose time is up."""

    BEAT = "import sys, time\nwhile True:\n open(sys.argv[1], 'a').write('.'); time.sleep(0.02)"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.beat = self.root / "beat"
        self.child = f"subprocess.run([sys.executable, '-c', {self.BEAT!r}, {str(self.beat)!r}])"

    def overrun(self, code, cleanup=20.0):
        with mock.patch.object(host, "CLEANUP_S", cleanup):
            result = suite.run_step(suite.Step(run=[sys.executable, "-c", "import signal, subprocess, sys, time\n" + code], timeout=1.0))
        self.assertEqual((result.ok, result.why), (False, "timed out after 1 s"))
        return result.seconds

    def assert_beat(self, running):
        self.assertTrue(self.beat.exists())
        before = self.beat.stat().st_size
        time.sleep(0.2)
        self.assertEqual(self.beat.stat().st_size > before, running)

    def test_the_log_has_what_the_step_printed_to_its_end(self):
        logged = []
        code = ("import signal, sys, time\ntry:\n print('trying ü', flush=True); print('no headset', file=sys.stderr, flush=True); time.sleep(60)\n"
                "finally: print('undone')")
        result = suite.run_step(suite.Step(run=[sys.executable, "-X", "utf8", "-c", code], timeout=1.0), lambda argv, done: logged.append((argv, done)))
        [(argv, done)] = logged
        self.assertEqual((argv, done.returncode, done.stdout), (result.run, None, "trying ü\nundone\n"))
        self.assertTrue(done.stderr.startswith("no headset\nTraceback"), done.stderr)

    def test_the_log_has_the_output_that_a_program_left_running_keeps_open(self):
        logged, pid = [], self.root / "pid"
        code = (f"import subprocess, sys, time\np = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(18)'], start_new_session=True)\n"
                f"open({str(pid)!r}, 'w').write(str(p.pid)); print('started', flush=True); time.sleep(60)")
        result = suite.run_step(suite.Step(run=[sys.executable, "-c", code], timeout=1.0), lambda argv, done: logged.append(done))
        self.addCleanup(os.kill, int(pid.read_text()), signal.SIGKILL)
        self.assertEqual(logged[0].stdout, "started\n")
        self.assertLess(result.seconds, 10)

    def test_what_the_step_started_ends_with_it(self):
        self.overrun(self.child)
        self.assert_beat(running=False)

    def test_the_step_can_undo_what_it_did(self):
        undone = self.root / "undone"
        self.overrun(f"try: {self.child}\nfinally: time.sleep(0.5); open({str(undone)!r}, 'w').close()")
        self.assertTrue(undone.exists())
        self.assert_beat(running=False)

    def test_a_helper_finishes_its_cleanup_when_the_step_itself_is_gone(self):
        undone = self.root / "undone"
        helper = f"import time\ntry: time.sleep(60)\nfinally: time.sleep(0.5); open({str(undone)!r}, 'w').close()"
        self.overrun(f"subprocess.Popen([sys.executable, '-c', {helper!r}]); signal.signal(signal.SIGINT, signal.SIG_DFL); time.sleep(60)")
        self.assertTrue(undone.exists())

    def test_what_does_not_end_is_killed(self):
        seconds = self.overrun(f"signal.signal(signal.SIGINT, signal.SIG_IGN); {self.child}", cleanup=0.5)
        self.assertLess(seconds, 10)
        self.assert_beat(running=False)

    def test_a_program_with_a_session_of_its_own_is_left_alone(self):
        pid = self.root / "pid"
        self.overrun(f"p = subprocess.Popen([sys.executable, '-c', {self.BEAT!r}, {str(self.beat)!r}], stdout=subprocess.DEVNULL,"
                     f" stderr=subprocess.DEVNULL, start_new_session=True); open({str(pid)!r}, 'w').write(str(p.pid)); time.sleep(60)")
        self.addCleanup(os.kill, int(pid.read_text()), signal.SIGKILL)
        self.assert_beat(running=True)

    def test_a_suite_started_in_the_background_can_interrupt_its_steps(self):
        """A shell starts `sergulath suite run &` with SIGINT ignored, and children inherit that."""
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.SIG_IGN))
        self.test_the_step_can_undo_what_it_did()
        self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)


class HeldOutputTest(unittest.TestCase):
    """Real processes: a step whose time is up has started a program that keeps the step's output open."""

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cases, self.pid = root / "cases.toml", root / "pid"
        # The program ends by itself, so that waiting for it fails a test and does not hang it.
        self.step = [sys.executable, "-c", "import subprocess, sys, time\n"
                     "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(18)'])\n"
                     f"open({str(self.pid)!r}, 'w').write(str(p.pid)); print('started', flush=True); time.sleep(60)"]
        self.addCleanup(self.end_program)

    def end_program(self):
        with contextlib.suppress(OSError):
            os.kill(int(self.pid.read_text()), signal.SIGTERM)

    def test_the_step_does_not_wait_for_that_program(self):
        with mock.patch.multiple(host, WINDOWS=True, LINUX=False):  # Linux ends the program, and would not show it
            result = suite.run_step(suite.Step(run=self.step, timeout=3.0))
        self.assertEqual((result.ok, result.why), (False, "timed out after 3 s"))
        self.assertTrue(self.pid.exists())
        self.assertLess(result.seconds, 12)

    def test_the_suite_goes_on_and_ends_with_its_own_exit_code(self):
        ok = [sys.executable, "-c", ""]
        self.cases.write_text("".join(f'[[case]]\nid = "{name}"\ntitle = "{name}"\nsteps = [{{ run = {json.dumps(run)}, timeout = 3 }}]\n'
                                      for name, run in (("H-1", self.step), ("H-2", ok))), encoding="utf-8")
        started = time.monotonic()
        record = self.cases.parent / "record"
        done = subprocess.run([sys.executable, "-m", "sergulath", "suite", "run", "--cases", str(self.cases), "--format", "json",
                               "--record", str(record)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        seconds = time.monotonic() - started
        self.assertEqual(done.returncode, output.NOT_MET, done.stderr)
        self.assertTrue(self.pid.exists())
        ended = [(r["id"], r["status"]) for r in map(json.loads, done.stdout.splitlines()) if r["source"] == "case"]
        self.assertEqual(ended, [("H-1", suite.FAIL), ("H-2", suite.PASS)])
        self.assertLess(seconds, 15)
        first, second = (path.read_text(encoding="utf-8").split("\n", 1) for path in sorted(record.iterdir()))
        self.assertIn("exit 0\n", second[-1])
        # Windows gives no part of an output that is still open.
        printed = "(not known: a program that the command started keeps it open)" if host.WINDOWS else "started\n"
        self.assertIn(f"timed out\n--- stdout\n{printed}\n--- stderr\n", first[-1])


class TimedOutLogTest(unittest.TestCase):
    def test_a_step_that_hangs_leaves_its_output_in_the_record(self):
        """The real command, on Windows too, where the step is killed at once."""
        with tempfile.TemporaryDirectory() as root:
            cases, record = Path(root) / "cases.toml", Path(root) / "record"
            code = "import sys, time; print('waiting', flush=True); print('no headset', file=sys.stderr, flush=True); time.sleep(60)"
            cases.write_text(f'[[case]]\nid = "T"\ntitle = "T"\nsteps = [{{ run = {json.dumps([sys.executable, "-c", code])}, timeout = 2 }}]\n',
                             encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "sergulath", "suite", "run", "--cases", str(cases), "--record", str(record)],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(done.returncode, output.NOT_MET, done.stderr)
            self.assertIn("timed out after 2 s", done.stdout)
            [log] = record.iterdir()
            self.assertIn("\ntimed out\n--- stdout\nwaiting\n\n--- stderr\nno headset\n", log.read_text(encoding="utf-8"))


class PhaseTest(unittest.TestCase):
    def test_a_phase_wraps_its_cases_once_and_tears_down_after_a_failure(self):
        with tempfile.TemporaryDirectory() as root:
            log = Path(root) / "log.txt"
            def say(word):
                return f'["{PY}", "-c", "open(r\'{str(log).replace(chr(92), chr(92) * 2)}\', \'a\').write(\'{word} \')"]'
            text = f"""
[suite]
name = "phases"
setup = [{say("setup")}]
teardown = [{say("teardown")}]

[phase.v]
setup = [{say("v-on")}]
teardown = [{say("v-off")}]

[[case]]
id = "R1"
title = "real"
steps = [{{ run = {say("R1")} }}]

[[case]]
id = "V1"
title = "virtual, fails"
phase = "v"
steps = [{{ run = ["{PY}", "-c", "raise SystemExit(1)"] }}]

[[case]]
id = "V2"
title = "virtual"
phase = "v"
steps = [{{ run = {say("V2")} }}]

[[case]]
id = "S1"
title = "slow"
slow = true
steps = [{{ run = {say("S1")} }}]
"""
            path = Path(root) / "cases.toml"
            path.write_text(text, encoding="utf-8")
            results, problem = suite.run_suite(suite.load(path))
            self.assertEqual([r.status for r in results], ["pass", "fail", "pass", "skipped"])
            self.assertEqual(problem, "")
            self.assertEqual(log.read_text().split(), ["setup", "R1", "v-on", "V2", "v-off", "teardown"])

    def test_reset_runs_after_a_failed_case_only(self):
        with tempfile.TemporaryDirectory() as root:
            log = Path(root) / "log.txt"
            def say(word):
                return f'["{PY}", "-c", "open(r\'{str(log).replace(chr(92), chr(92) * 2)}\', \'a\').write(\'{word} \')"]'
            text = f"""
[suite]
name = "reset"
reset = [{say("reset")}]

[[case]]
id = "A"
title = "passes"
steps = [{{ run = {say("A")} }}]

[[case]]
id = "B"
title = "fails half-way"
steps = [{{ run = {say("B")} }}, {{ run = ["{PY}", "-c", "raise SystemExit(1)"] }}, {{ run = {say("never")} }}]

[[case]]
id = "C"
title = "runs after the reset"
steps = [{{ run = {say("C")} }}]
"""
            path = Path(root) / "cases.toml"
            path.write_text(text, encoding="utf-8")
            results, problem = suite.run_suite(suite.load(path))
            self.assertEqual([r.status for r in results], ["pass", "fail", "pass"])
            self.assertEqual(problem, "")
            self.assertEqual(log.read_text().split(), ["A", "B", "reset", "C"])

    def test_a_failing_reset_is_reported(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            path.write_text(f'[suite]\nreset = [["{PY}", "-c", "raise SystemExit(1)"]]\n\n[[case]]\nid = "X"\n'
                            f'title = "x"\nsteps = [{{ run = ["{PY}", "-c", "raise SystemExit(2)"] }}]\n', encoding="utf-8")
            results, problem = suite.run_suite(suite.load(path))
            self.assertEqual(results[0].status, "fail")
            self.assertIn("reset after X", problem)

    def test_non_string_phases_are_usage_errors(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for phase in ("false", "[]"):
                path.write_text(f'[[case]]\nid = "X"\ntitle = "x"\nphase = {phase}\nmanual = "m"\n', encoding="utf-8")
                for command in ("list", "run"):
                    with self.subTest(phase=phase, command=command):
                        code, out, _ = _run(["suite", command, "--cases", str(path)])
                        self.assertEqual(code, output.USAGE)
                        self.assertEqual(out, "")

    def test_an_unknown_phase_is_a_bad_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            path.write_text('[[case]]\nid = "X"\ntitle = "x"\nphase = "nowhere"\nmanual = "m"\n', encoding="utf-8")
            with self.assertRaises(suite.CaseFileError):
                suite.load(path)

    def test_a_command_list_that_is_not_an_array_is_a_bad_file(self):
        for table, key in [("suite", "setup"), ("suite", "teardown"), ("suite", "reset"),
                           ("phase.a", "setup"), ("phase.a", "teardown")]:
            with self.subTest(f"{table}.{key}"), tempfile.TemporaryDirectory() as root:
                path = Path(root) / "cases.toml"
                path.write_text(f'[{table}]\n{key} = true\n\n[[case]]\nid = "X"\ntitle = "x"\nmanual = "m"\n',
                                encoding="utf-8")
                with self.assertRaises(suite.CaseFileError):
                    suite.load(path)

    def test_an_empty_hook_command_stops_every_action_before_any_command(self):
        ok = f'["{PY}", "-c", "pass", ""]'
        case = f'\n[[case]]\nid = "X"\ntitle = "x"\nsteps = [{{ run = {ok} }}]\n'
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for table, key in (("suite", "setup"), ("suite", "teardown"), ("suite", "reset"),
                               ("phase.p", "setup"), ("phase.p", "teardown")):
                path.write_text(f"[{table}]\n{key} = [{ok}, []]\n{case}", encoding="utf-8")
                for action in ("run", "list", "plan"):
                    with self.subTest(table=table, key=key, action=action), \
                            mock.patch.object(host, "run_within", wraps=host.run_within) as run, \
                            mock.patch("subprocess.Popen", wraps=subprocess.Popen) as popen:
                        code, out, err = _run(["suite", action, "--cases", str(path)])
                        self.assertEqual((code, out), (output.USAGE, ""))
                        self.assertIn("bad case file", err)
                        run.assert_not_called()
                        popen.assert_not_called()
            path.write_text(f"[suite]\nsetup = []\nteardown = [{ok}]\nreset = []\n\n[phase.p]\nsetup = []\n{case}",
                            encoding="utf-8")
            self.assertEqual(suite.load(path).teardown, [[sys.executable, "-c", "pass", ""]])

    def test_a_misspelled_key_stops_every_action_before_any_command(self):
        """Left out, a teardown would not run, a manual case would, and `[[cases]]` would pass with no case."""
        ok = f'["{PY}", "-c", "pass"]'
        good = (f'[suite]\nname = "demo"\nsetup = [{ok}]\nteardown = [{ok}]\nreset = [{ok}]\n\n[phase.p]\nsetup = [{ok}]\n'
                f'teardown = [{ok}]\n\n[[case]]\nid = "X"\ntitle = "x"\ngroup = "g"\nphase = "p"\nnote = "n"\nslow = false\n'
                f'stop_on_failure = true\nsteps = [{{ run = {ok} }}]\n\n[[case]]\nid = "Y"\ntitle = "y"\nmanual = "m"\n\n'
                '[[case]]\nid = "Z"\ntitle = "z"\nunsupported = "u"\n')
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for old, new, where, known in (
                    ("[suite]", "[suites]", "the file", "suite, phase, case"),
                    ("[[case]]", "[[cases]]", "the file", "suite, phase, case"),
                    ("reset =", "resett =", "[suite]", "name, setup, teardown, reset"),
                    ("teardown = [{ok}]\n\n[[", "teardwon = [{ok}]\n\n[[", "[phase.p]", "setup, teardown"),
                    ("manual =", "manaul =", "case Y", "id, title, group"),
                    ("slow =", "slwo =", "case X", "stop_on_failure")):
                old, new = old.replace("{ok}", ok), new.replace("{ok}", ok)
                self.assertIn(old, good)
                path.write_text(good.replace(old, new), encoding="utf-8")
                for action in ("run", "list", "plan"):
                    with self.subTest(new=new, action=action), \
                            mock.patch.object(host, "run_within", wraps=host.run_within) as run:
                        code, out, err = _run(["suite", action, "--cases", str(path)])
                        self.assertEqual((code, out), (output.USAGE, ""))
                        self.assertIn("bad case file", err)
                        if action != "plan":  # it keeps the file's own text out of its errors
                            self.assertRegex(err, f"{re.escape(where)} has an unknown key .*\\(known: .*{known}")
                        run.assert_not_called()
            path.write_text(good, encoding="utf-8")
            self.assertEqual([case.id for case in suite.load(path).cases], ["X", "Y", "Z"])

    def test_an_empty_hook_executable_is_a_bad_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for key in ("suite.setup", "suite.teardown", "suite.reset", "phase.p.setup", "phase.p.teardown"):
                with self.subTest(key=key):
                    path.write_text(f'{key} = [["tool", ""], ["", "arg"]]', encoding="utf-8")
                    with self.assertRaises(suite.CaseFileError):
                        suite.load(path)
                    path.write_text(f'{key} = [["tool", ""]]', encoding="utf-8")
                    suite.load(path)

    def test_a_hook_command_that_is_not_a_list_is_a_bad_file(self):
        case = '[[case]]\nid = "X"\ntitle = "x"\nphase = "p"\nmanual = "m"\n'
        for table, key in (("suite", "setup"), ("suite", "teardown"), ("suite", "reset"),
                           ("phase.p", "setup"), ("phase.p", "teardown")):
            with self.subTest(table=table, key=key), tempfile.TemporaryDirectory() as root:
                tables = {"suite": "", "phase.p": ""}
                tables[table] = f"{key} = [7]\n"
                path = Path(root) / "cases.toml"
                path.write_text(f"[suite]\n{tables['suite']}\n[phase.p]\n{tables['phase.p']}\n{case}",
                                encoding="utf-8")
                with self.assertRaises(suite.CaseFileError):
                    suite.load(path)


    def test_invalid_step_structure_raises_case_file_error_and_stops_before_setup(self):
        ok = f'["{PY}", "-c", "pass"]'
        bad_steps = [
            ("non-table", 'steps = ["echo"]', "each step to be a table"),
            ("unknown-key", f'steps = [{{ run = {ok}, tiemout = 5 }}]',
             r"case X step has an unknown key 'tiemout' \(known: run, exit, json, unsupported_when, wait, timeout\)"),
            ("private-field", f'steps = [{{ run = {ok}, hmd_token = "x" }}]',
             r"case X step has an unknown key 'hmd_token' \(known: run, exit, json, unsupported_when, wait, timeout\)"),
            ("missing-run", 'steps = [{ exit = [0] }]', "without run"),
        ]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for name, step_line, pattern in bad_steps:
                path.write_text(f'[suite]\nsetup = [{ok}]\n[[case]]\nid = "X"\ntitle = "x"\n{step_line}\n',
                                encoding="utf-8")
                with self.subTest(kind=name, check="load"):
                    with self.assertRaisesRegex(suite.CaseFileError, pattern):
                        suite.load(path)
                for action in ("list", "plan", "run"):
                    with self.subTest(kind=name, action=action), \
                            mock.patch.object(host, "run_within", wraps=host.run_within) as run:
                        code, out, err = _run(["suite", action, "--cases", str(path)])
                        self.assertEqual((code, out), (output.USAGE, ""))
                        self.assertIn("bad case file", err)
                        if action != "plan":
                            self.assertRegex(err, pattern)
                        run.assert_not_called()


class AppStartTest(unittest.TestCase):
    def test_fresh_writes_the_check_settings_and_never_without_a_settings_dir(self):
        from unittest import mock
        from sergulath.commands import app

        with tempfile.TemporaryDirectory() as root:
            started = {}

            class Proc:
                pid = 4242

            def popen(argv, cwd=None, env=None, **kwargs):
                started["env"] = env
                return Proc()

            exe = Path(root) / "bin" / "astarot.exe"  # the profile's install path need not exist on CI
            exe.parent.mkdir()
            exe.write_bytes(b"exe")
            with mock.patch("subprocess.Popen", popen), mock.patch.object(app, "pids", lambda p: [4242]):
                code, _, _ = _run(["app", "start", "--exe", str(exe), "--settings-dir", root, "--fresh",
                                   "--set", "OVERLAY_VR_PANEL=true"])
            self.assertEqual(code, output.OK)
            config = json.loads((Path(root) / "config.json").read_text(encoding="utf-8"))
            self.assertIs(config["OVERLAY_VR_PANEL"], True)
            self.assertEqual(config["OSC_IP_ADDRESS"], "127.0.0.2")
            self.assertEqual(started["env"]["VRCT_CONFIG_DIR"], str(Path(root).resolve()))
            self.assertEqual(started["env"]["ASTAROT_CONFIG_DIR"], str(Path(root).resolve()))
            self.assertEqual(started["env"]["ASTAROT_DATA_DIR"], str(Path(root).resolve() / "data"))
            code, _, err = _run(["app", "start", "--fresh"])
            self.assertEqual(code, output.USAGE)
            self.assertIn("never written", err)

    def test_app_commands_find_and_stop_legacy_and_new_names(self):
        from unittest import mock
        from sergulath.commands import app
        from sergulath.core import app as app_core

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            legacy_bin = root / "vrct-vox.exe"
            legacy_bin.write_bytes(b"exe")
            info = {"process": "astarot.exe", "legacy_process": ["vrct-vox.exe"],
                    "exe": str(root / "astarot.exe"), "legacy_exe": [str(legacy_bin)]}
            self.assertEqual(app_core.executable(info), legacy_bin)
            new_bin = root / "astarot.exe"
            new_bin.write_bytes(b"exe")
            self.assertEqual(app_core.executable(info), new_bin)

        running = {"astarot.exe": [], "vrct-vox.exe": [777]}
        killed = []

        def fake_pids(name):
            return list(running.get(name, []))

        def fake_end(names, force=False, with_children=False):
            for name in names:
                killed.append(name)
                running[name] = []

        with mock.patch.object(app, "pids", fake_pids):
            code, out, _ = _run(["app", "status", "--format", "json"])
            self.assertEqual(code, output.OK)
            self.assertEqual(json.loads(out)["pids"], [777])
            self.assertEqual(json.loads(out)["process"], "vrct-vox.exe")
        with mock.patch.object(app, "pids", fake_pids), mock.patch.object(app.host, "end", fake_end):
            code, _, _ = _run(["app", "stop", "--format", "json"])
            self.assertEqual(code, output.OK)
            self.assertEqual(killed, ["vrct-vox.exe"])

    def test_app_status_rejects_invalid_process_names_before_lookup(self):
        from sergulath.core import host

        app = '[app]\nexe = "probe.exe"\n'
        named = app + 'process = "probe.exe"\n'
        cases = [
            ("", "app.process"),
            ('app = "probe.exe"', "app.process"),
            (app, "app.process"),
            (app + "process = 123", "app.process"),
            (app + 'process = "  "', "app.process"),
            (named + 'legacy_process = "old.exe"', "app.legacy_process"),
            (named + "legacy_process = [false]", "app.legacy_process"),
            (named + 'legacy_process = ["old.exe", ""]', "app.legacy_process"),
        ]
        with tempfile.TemporaryDirectory() as root:
            profile = Path(root) / "app.toml"
            command = ["app", "--profile", str(profile), "status"]
            for text, field in cases:
                with self.subTest(profile=text), mock.patch.object(host, "pids", return_value=[]) as lookup:
                    profile.write_text(text, encoding="utf-8")
                    code, out, err = _run(command)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn(field, err)
                    lookup.assert_not_called()
            with mock.patch.object(host, "pids", return_value=[]) as lookup:
                profile.write_text(named, encoding="utf-8")
                self.assertEqual(_run(command)[0], output.NOT_MET)
                lookup.assert_called_once_with("probe.exe")


class SuitePlanTest(unittest.TestCase):
    command = ["suite", "plan", "--cases", "suites/astarot-e2e.toml"]

    def plan(self, *options):
        code, out, err = _run([*self.command, *options, "--format", "json"])
        self.assertEqual(code, output.OK, err)
        return [json.loads(line) for line in out.splitlines()], err

    def test_rejects_non_string_unsupported_reasons(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for value in ("true", "false", "0", '["reason"]', "{}"):
                path.write_text(f'[[case]]\nid="a"\ntitle="A"\nunsupported={value}\n'
                                f'[[case.steps]]\nrun=["{PY}", "-V"]\n', encoding="utf-8")
                for action in ("list", "plan", "run"):
                    with self.subTest(value=value, action=action):
                        code, out, _ = _run(["suite", action, "--cases", str(path)])
                        self.assertEqual(code, output.USAGE)
                        self.assertEqual(out, "")

    def test_default_plan_is_offline(self):
        with (mock.patch("subprocess.Popen", side_effect=AssertionError),
              mock.patch.object(host, "run_within", side_effect=AssertionError),
              mock.patch("shutil.which", side_effect=AssertionError),
              mock.patch.object(cli.lock, "steamvr", side_effect=AssertionError)):
            rows, err = self.plan()
        self.assertEqual(err, "")
        self.assertEqual(rows[-1], {"source": "summary", "selected": 26, "planned": 20,
                                    "skipped": 3, "manual": 1, "unsupported": 2})
        states = {r["id"]: r["state"] for r in rows if r["source"] == "case"}
        self.assertEqual(states["E26"], "planned")
        self.assertEqual({k for k, v in states.items() if v == "skipped"}, {"E18", "E21", "E25"})

    def test_plan_rejects_non_table_unsupported_when(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bad.toml"
            for value in ('"bad"', 'false'):
                with self.subTest(value=value):
                    path.write_text('[[case]]\nid = "A"\ntitle = "A"\n'
                                    f'steps = [{{run = ["check"], unsupported_when = {value}}}]\n',
                                    encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_soak_needs_slow(self):
        rows, err = self.plan("--only", "E25")
        self.assertIn("no case will run", err)
        self.assertEqual([r["source"] for r in rows], ["case", "summary"])
        self.assertEqual(rows[0]["state"], "skipped")
        self.assertIn("--slow", rows[0]["reason"])
        self.assertEqual(rows[-1]["planned"], 0)
        rows, err = self.plan("--only", "E25", "--slow")
        self.assertEqual(err, "")
        self.assertEqual(rows[0], {"source": "setup", "scope": "suite", "phase": None,
                                   "command": "app", "action": "stop"})
        self.assertTrue(rows[-2]["conditional"])
        self.assertEqual([(r["source"], r.get("action")) for r in rows if r.get("phase") == "soak"],
                         [("setup", "sample start"), ("case", None), ("teardown", "sample stop")])
        self.assertEqual(rows[-1]["planned"], 1)

    def test_rejects_non_boolean_stop_on_failure(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cases.toml"
            for value in ('"false"', "0"):
                with self.subTest(value=value):
                    path.write_text(f"""[[case]]
id = "A"
title = "A"
stop_on_failure = {value}
steps = [{{run = ["example"]}}]
""", encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_file_order_and_one_virtual_phase(self):
        rows, _ = self.plan("--only", "E16", "--only", "E08", "--only", "E08")
        self.assertEqual([r["id"] for r in rows if r["source"] == "case"], ["E08", "E16"])
        self.assertEqual([(r["source"], r["action"]) for r in rows if r.get("command") == "hmd"],
                         [("setup", "on"), ("teardown", "off")])
        self.assertEqual([r["scope"] for r in rows if r["source"] == "teardown"], ["phase", "phase", "phase", "suite", "suite"])

    def test_plan_rejects_invalid_step_timeout(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "timeout.toml"
            for timeout in ("1e100", "true", '"bad"', "false", "nan", "inf", "-1", "0"):
                with self.subTest(timeout=timeout):
                    path.write_text('[[case]]\nid = "X"\ntitle = "x"\n'
                                    f'steps = [{{run = ["check"], timeout = {timeout}}}]\n', encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_rejects_unknown_id_and_record(self):
        self.assertEqual(_run([*self.command, "--only", "missing"])[0], output.USAGE)
        with self.assertRaises(SystemExit) as raised:
            _run([*self.command, "--record", "unused"])
        self.assertEqual(raised.exception.code, output.USAGE)

    def test_plan_rejects_non_boolean_slow(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "slow.toml"
            for value in ('"false"', '0'):
                with self.subTest(value=value):
                    path.write_text(f'[[case]]\nid="A"\ntitle="example"\nslow={value}\n'
                                    'steps = [{run = ["tool"]}]', encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_invalid_file_and_internal_failure(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bad.toml"
            for data in ("[", "[suite]\nsetup = [[]]", '[[case]]\nsteps = [{run = ["private"]}]'):
                path.write_text(data, encoding="utf-8")
                code, out, err = _run(["suite", "plan", "--cases", str(path)])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")
                self.assertNotIn("private", err)
        with mock.patch.object(suite, "select", side_effect=RuntimeError("failed")):
            self.assertEqual(_run(self.command)[0], output.FAILED)

    def test_plan_rejects_embedded_nul_before_emitting_commands(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "nul.toml"
            for argv in (["to\x00ol"], ["tool", "private\x00value"]):
                with self.subTest(argv=argv):
                    path.write_text(f'[suite]\nsetup = [["first"], {json.dumps(argv)}]', encoding="utf-8")
                    code, out, err = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertNotIn("private", err)

    def test_external_operation_uses_host_path_separators(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "paths.toml"
            path.write_text(r"""[suite]
setup = [['bin/tools\check', 'private']]
[[case]]
id = "R"
title = "one that runs"
steps = [{ run = ["true"] }]
""", encoding="utf-8")
            code, out, _ = _run(["suite", "plan", "--cases", str(path), "--format", "json"])
            self.assertEqual(code, output.OK)
            expected = "check" if sys.platform == "win32" else r"tools\check"
            self.assertEqual(json.loads(out.splitlines()[0])["command"], expected)
            self.assertNotIn("private", out)

    def test_plan_requires_a_list_of_integer_exit_codes(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "case.toml"
            for value in ("[false]", "[0, true]", "[0.0]", "0"):
                with self.subTest(value=value):
                    path.write_text(f'''[[case]]
id = "A"
title = "example"
[[case.steps]]
run = ["tool"]
exit = {value}
''', encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_text_plan_escapes_control_characters(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "controls.toml"
            path.write_text(r"""
[suite]
setup = [["tool\nteardown\u001b[2J", "private"]]
[[case]]
id = "A\rB"
title = "example"
manual = "手動\u2028check"
[[case]]
id = "R"
title = "one that runs"
steps = [{ run = ["true"] }]
""", encoding="utf-8")
            code, out, _ = _run(["suite", "plan", "--cases", str(path)])
            self.assertEqual(code, output.OK)
            self.assertEqual(len(out.splitlines()), 4)
            self.assertIn(r"tool\nteardown\x1b[2J", out)
            self.assertIn(r"A\rB", out)
            self.assertIn(r"手動\u2028check", out)
            self.assertNotIn("private", out)

    def test_json_plan_round_trips_unicode_line_breaks_through_suite_matcher(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "lines.toml"
            path.write_text(r"""
[suite]
setup = [["tool\u0085a\u2028b\u2029c"]]
[[case]]
id = "A"
title = "example"
manual = "手動\u2028check"
[[case]]
id = "R"
title = "one that runs"
steps = [{ run = ["true"] }]
""", encoding="utf-8")
            code, out, _ = _run(["suite", "plan", "--cases", str(path), "--format", "json"])
            self.assertEqual(code, output.OK)
            self.assertEqual(len(out.splitlines()), 4)
            self.assertTrue(suite.json_matches(out, {"source": "setup", "command": "tool\x85a\u2028b\u2029c"}))
            self.assertTrue(suite.json_matches(out, {"source": "case", "reason": "手動\u2028check"}))

    def test_plan_requires_a_table_for_step_json(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "case.toml"
            for value in ("false", '["ok"]'):
                with self.subTest(value=value):
                    path.write_text(f'''[[case]]
id = "A"
title = "example"
[[case.steps]]
run = ["tool"]
json = {value}
''', encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_operation_names_follow_parent_options_and_hide_unknown_values(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "operations.toml"
            path.write_text("""
[suite]
setup = [["sergulath", "app", "--profile", "private.toml", "stop"]]
teardown = [["sergulath", "app", "--profile=private.toml", "start"]]
reset = [["sergulath", "app", "--help"]]
[[case]]
id = "R"
title = "one that runs"
steps = [{ run = ["true"] }]
""", encoding="utf-8")
            for fmt in ("json", "text"):
                code, out, err = _run(["suite", "plan", "--cases", str(path), "--format", fmt])
                self.assertEqual(code, output.OK)
                self.assertNotIn("private", out + err)
                self.assertNotIn("usage:", out + err)
                if fmt == "json":
                    rows = [json.loads(line) for line in out.splitlines()]
                    self.assertEqual([r["action"] for r in rows if "action" in r], ["stop", "start", None])
                else:
                    self.assertIn("app stop", out)
                    self.assertIn("app start", out)
            for unknown in ('"app", "private"', '"private"'):
                path.write_text(f'[suite]\nreset = [["sergulath", {unknown}]]', encoding="utf-8")
                code, out, err = _run(["suite", "plan", "--cases", str(path)])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertNotIn("private", err)
                self.assertNotIn("usage:", err)

    def test_plan_rejects_invalid_step_wait(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "case.toml"
            for wait in ("-1", "inf", "nan", "1e20", "false", '"0"'):
                with self.subTest(wait=wait):
                    path.write_text(f'''[[case]]
id = "A"
title = "example"
[[case.steps]]
run = ["tool"]
wait = {wait}
''', encoding="utf-8")
                    code, out, _ = _run(["suite", "plan", "--cases", str(path)])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")

    def test_arguments_are_private_and_slow_takes_precedence(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "demo.toml"
            path.write_text("""
[suite]
setup = [["sergulath", "app", "--profile", "private", "start"], ["other", "private"]]
[[case]]
id = "A"
title = "example"
slow = true
unsupported = "unavailable"
manual = "needs a person"
steps = [{run = ["other", "private"]}]
""", encoding="utf-8")
            for fmt in ("json", "text"):
                args = ["suite", "plan", "--cases", str(path), "--format", fmt]
                code, out, err = _run(args)
                self.assertEqual(code, output.OK)
                self.assertNotIn("private", out + err)
                self.assertIn("skipped", out)
                self.assertNotIn("unavailable", out)
                self.assertIn("unavailable", _run([*args, "--slow"])[1])

    def test_space_only_command_name_in_plan(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "commands.toml"
            command = ["suite", "plan", "--cases", str(path)]
            path.write_text('[suite]\nsetup = [["   ", "private"]]', encoding="utf-8")
            with mock.patch.object(host, "WINDOWS", True):
                code, out, err = _run(command)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertNotIn("private", err)
                path.write_text('[suite]\nsetup = [["tool name", "   "]]', encoding="utf-8")
                self.assertEqual(_run(command)[0], output.OK)
            with mock.patch.object(host, "WINDOWS", False):
                path.write_text('[suite]\nsetup = [["   "]]', encoding="utf-8")
                self.assertEqual(_run(command)[0], output.OK)


class TrimaselOverlaySuiteTest(unittest.TestCase):
    def test_registration_steps_consume_the_overlay_commands_actual_json(self):
        from sergulath import profiles
        from sergulath.core import steamvr
        from tests.test_cli import _FakeOverlay, _fake_client

        labels = profiles.load_bundled("trimasel")["overlays"]
        loaded = suite.load(Path("suites/trimasel-overlays.toml"))
        self.assertCountEqual([case.steps[0].json["key"] for case in loaded.cases], labels)
        registered = {key: (False, 1.0, 0.5) for key in labels}
        del registered["trimasel.keyboard"]
        with mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(_FakeOverlay, "shown", registered):
            for case in loaded.cases:
                step, = case.steps
                key = step.json["key"]
                with self.subTest(key=key):
                    code, out, err = _run(step.run[1:])
                    self.assertEqual(code, output.OK if key in registered else output.NOT_MET, err)
                    row = json.loads(out)
                    self.assertEqual((row["key"], row["label"], row["visible"]), (key, labels[key], False))
                    done = subprocess.CompletedProcess(step.run, code, out, err)
                    with mock.patch.object(host, "run_within", return_value=done):
                        self.assertEqual(suite.run_step(step).ok, key in registered)

    def test_registration_is_read_only_and_independent_of_visibility(self):
        path = Path("suites/trimasel-overlays.toml")
        code, out, err = _run(["suite", "plan", "--cases", str(path), "--require-profile", "--format", "json"])
        self.assertEqual(code, output.OK, err)
        self.assertEqual(json.loads(out.splitlines()[-1])["planned"], 6)
        loaded = suite.load(path)
        self.assertFalse(loaded.setup or loaded.teardown or loaded.reset or loaded.phases)
        expected = {"keyboard", "launcher", "pointer.left", "pointer.right", "beam.left", "beam.right"}
        self.assertCountEqual([c.steps[0].json["key"] for c in loaded.cases],
                              ["trimasel." + part for part in expected])
        for case in loaded.cases:
            step, = case.steps
            key = step.json["key"]
            self.assertEqual(step.run, ["sergulath", "overlay", "--profile", "trimasel",
                                        "--key", key, "--format", "json"])
            for actual, found, ok in ((key, True, True), (key, False, False), ("unrelated", True, False)):
                with self.subTest(key=key, actual=actual, found=found):
                    row = json.dumps({"key": actual, "found": found, "visible": False})
                    done = subprocess.CompletedProcess(step.run, 0, row, "")
                    with mock.patch.object(host, "run_within", return_value=done):
                        self.assertEqual(suite.run_step(step).ok, ok)


class BundledAstarotSuiteTest(unittest.TestCase):
    def test_astarot_e2e_suite_loads_all_26_cases(self):
        loaded = suite.load(Path("suites/astarot-e2e.toml"))
        ids = [c.id for c in loaded.cases]
        self.assertEqual(len(ids), 26)
        self.assertIn("E25", ids)
        self.assertIn("E26", ids)
        by_id = {c.id: c for c in loaded.cases}
        self.assertTrue(by_id["E25"].slow)
        self.assertEqual(by_id["E25"].phase, "soak")
        self.assertEqual(by_id["E26"].phase, "upgrade")
        self.assertTrue(by_id["E26"].steps[0].unsupported_when)
        self.assertEqual(loaded.reset, [["sergulath", "app", "home"]])

if __name__ == "__main__":
    unittest.main()
