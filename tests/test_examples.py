"""The scripts in `examples/` answer with the exit codes that README lists: `hmd run` hands them on."""

import contextlib
import io
import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output, profiles
from sergulath.core import suite
from sergulath.core.steamvr import ClientRefused, SteamVRNotRunning
from tests.test_cli import _run

EXAMPLES = Path(__file__).parents[1] / "examples"


def run(script: str, *args: str) -> tuple[int, str, str]:
    """Run an example as `python examples/SCRIPT ARGS` does, in this process; exit code, stdout, stderr."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("sys.argv", [script, *args]), mock.patch("time.sleep"), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            runpy.run_path(str(EXAMPLES / script), run_name="__main__")
            code = 0
        except SystemExit as e:
            code = e.code
            if isinstance(code, str):  # what Python does with a message
                err.write(code)
                code = 1
    return code or 0, out.getvalue(), err.getvalue()


class Commands:
    """Answers the `sergulath` commands of the launcher script; `fails` maps the first words of one to its exit code."""

    def __init__(self, *, fails: dict[str, int] | None = None):
        self.fails, self.ran, self.shown = fails or {}, [], False

    def __call__(self, argv, **_kwargs):
        command = " ".join(argv[3:])
        self.ran.append(command)
        for start, code in self.fails.items():
            if command.startswith(start):
                return subprocess.CompletedProcess(argv, code, "", "why it failed\n")
        if command.startswith("overlay press"):
            self.shown = not self.shown
            answer = {"hit_uv": [0.5, 0.5]}
        else:
            answer = {"visible": self.shown}
        return subprocess.CompletedProcess(argv, 0, json.dumps(answer) + "\n", "")


class LauncherExample(unittest.TestCase):
    def press(self, *args, **commands):
        stand_in = Commands(**commands)
        with mock.patch("subprocess.run", stand_in):
            return *run("astarot_launcher_e2e.py", *args), stand_in.ran

    def test_unavailable_input_stops_before_aiming_or_pressing(self):
        check = "controller dashboard close --require-input"
        code, out, err, ran = self.press("1", fails={check: 1})
        self.assertEqual((code, out), (1, ""))
        self.assertIn(check, err)
        self.assertFalse(any(c.startswith(("controller pose", "overlay press")) for c in ran))

    def test_late_transition_does_not_authorize_another_press(self):
        with mock.patch("time.monotonic", side_effect=[0, 3.1]):
            code, out, _, ran = self.press("3")
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual((report["presses"], report["toggled"]), (1, 0))
        self.assertTrue(report["steps"][0]["after"])
        self.assertEqual(sum(c.startswith("overlay press") for c in ran), 1)

    def test_presses_as_often_as_asked(self):
        code, out, _err, ran = self.press("3")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["toggled"], 3)
        self.assertEqual(sum(c.startswith("overlay press") for c in ran), 3)

    def test_a_count_that_presses_nothing_is_a_usage_error_not_a_pass(self):
        for count in ("0", "-3", "six", ""):
            with self.subTest(count=count):
                code, out, err, ran = self.press(count)
                self.assertEqual((code, out, ran), (2, "", []))
                self.assertIn("PRESSES", err)

    def test_help_runs_nothing(self):
        code, out, _err, ran = self.press("--help")
        self.assertEqual((code, ran), (0, []))
        self.assertIn("hmd run --with-driver", out)

    def test_a_command_that_fails_passes_on_its_exit_code(self):
        for start, expected in (("steamvr wait", 3), ("controller pose", 4), ("overlay press", 4), ("overlay --key", 1)):
            with self.subTest(start):
                code, _out, err, _ran = self.press("1", fails={start: expected})
                self.assertEqual(code, expected)
                self.assertIn(f"sergulath {start}", err)
                self.assertIn("why it failed", err)


class ListOverlaysExample(unittest.TestCase):
    def test_a_profile_it_cannot_use_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as d:
            broken, empty = Path(d, "broken.toml"), Path(d, "empty.toml")
            broken.write_text("[overlays\n", encoding="utf-8")
            empty.write_text('name = "x"\n', encoding="utf-8")
            for profile, reason in (("no-such-profile", "no-such-profile"), (broken, "broken.toml"), (empty, "overlays")):
                with self.subTest(profile=profile):
                    code, _out, err = run("list_overlays.py", str(profile))
                    self.assertEqual(code, 2)
                    self.assertIn(reason, err)

    def test_says_why_it_cannot_ask_steamvr(self):
        for error, expected in ((SteamVRNotRunning("SteamVR is not running"), 3), (ClientRefused("it takes no client"), 4)):
            with self.subTest(expected=expected), \
                    mock.patch("sergulath.core.steamvr.background_client", side_effect=error):
                code, _out, err = run("list_overlays.py", str(EXAMPLES / "myapp-profile.toml"))
                self.assertEqual(code, expected)
                self.assertIn(str(error), err)

    def test_help_is_no_profile(self):
        code, out, _err = run("list_overlays.py", "--help")
        self.assertEqual(code, 0)
        self.assertIn("myapp-profile.toml", out)


class StarterSuite(unittest.TestCase):
    """`myapp-suite.toml` goes with `myapp-profile.toml`, which docs/profiles.md copies to ./myapp.toml."""

    def setUp(self):
        self.path = EXAMPLES / "myapp-suite.toml"
        self.suite = suite.load(self.path)
        commands = [*self.suite.setup, *self.suite.teardown, *self.suite.reset, *(s.run for c in self.suite.cases for s in c.steps)]
        self.commands = [(argv, cli.build_parser().parse_args(argv[1:])) for argv in commands]

    def test_it_can_be_planned_as_it_is(self):
        code, out, err = _run(["suite", "plan", "--cases", str(self.path), "--format", "json"])
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(json.loads(out.splitlines()[-1]),
                         {"source": "summary", "selected": 6, "planned": 4, "skipped": 1, "manual": 1, "unsupported": 0})

    def test_no_command_acts_on_astarot(self):
        named = [args.profile for _argv, args in self.commands if hasattr(args, "profile")]
        self.assertEqual(set(named), {"./myapp.toml"})

    def test_its_commands_only_read(self):
        self.assertEqual({(args.command, getattr(args, "action", None)) for _argv, args in self.commands},
                         {("steamvr", "status"), ("app", "status"), ("overlay", None), ("soak", None)})

    def test_its_overlays_are_those_of_the_starter_profile(self):
        keys = profiles.load(str(EXAMPLES / "myapp-profile.toml"))["overlays"]
        used = {key for _argv, args in self.commands for key in [*(getattr(args, "key", None) or []), *(getattr(args, "overlay", None) or [])]}
        self.assertEqual(used - set(keys), set())
        self.assertTrue(used)


class AimSuiteTest(unittest.TestCase):
    def test_aiming_requires_a_visible_overlay_and_never_pulls_the_trigger(self):
        path = EXAMPLES / "myapp-aim-suite.toml"
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            Path("myapp.toml").write_text('[overlays]\nMYAPP0 = "main"\n[buttons.MYAPP0]\n'
                                         'confirm = [0.5, 0.9]\n[target_versions.MYAPP0]\nbuttons = "1.2.0"\n',
                                         encoding="utf-8")
            code, _, err = _run(["suite", "plan", "--cases", str(path), "--require-profile"])
            self.assertEqual(code, output.OK, err)
        case, = suite.load(path).cases
        check, driver, visible, aim = case.steps
        self.assertEqual(driver.run, ["sergulath", "driver", "status", "--require-loaded", "--format", "json"])
        for registered, loaded in ((True, True), (True, False), (False, True), (False, False)):
            reply = json.dumps({"registered": registered, "loaded": loaded})
            self.assertEqual(suite.json_matches(reply, driver.json), registered and loaded)
        self.assertIn("overlay-press", check.run)
        self.assertIs(visible.json["visible"], True)
        args = cli.build_parser().parse_args(aim.run[1:])
        self.assertTrue(args.dry_run and args.require_on_target)
        panel = dict(key="MYAPP0", found=True, visible=True)
        for alpha, ok in ((0.98, False), (0.99, True), (1.0, True), (1.01, False)):
            with self.subTest(alpha=alpha):
                self.assertEqual(suite.json_matches(json.dumps(dict(panel, alpha=alpha)), visible.json), ok)
        hit = dict(key=args.overlay, button=args.button, on_target=True, pressed=False)
        self.assertTrue(suite.json_matches(json.dumps(hit), aim.json))
        for change in ({"key": "other"}, {"button": "other"}, {"on_target": False}, {"pressed": True}):
            with self.subTest(change=change):
                self.assertFalse(suite.json_matches(json.dumps({**hit, **change}), aim.json))


class OfflineWatchSuiteTest(unittest.TestCase):
    def test_transition_final_state_and_continuous_presence_are_independent(self):
        path = EXAMPLES / "myapp-watch-suite.toml"
        recording = (EXAMPLES / "myapp-watch.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(line) for line in recording.splitlines()]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "changed.jsonl"
            changed = Path(folder) / "changed.toml"
            changed.write_text(path.read_text(encoding="utf-8").replace(
                '"examples/myapp-watch.jsonl"', json.dumps(str(target))), encoding="utf-8")
            for patch, final, presence in (({}, suite.PASS, suite.PASS),
                                           ({"visible": False}, suite.FAIL, suite.PASS),
                                           ({"sample": 3}, suite.PASS, suite.FAIL)):
                with self.subTest(patch=patch):
                    cases = changed if patch else path
                    modified = [*rows[:-1], {**rows[-1], **patch}]
                    target.write_text("\n".join(map(json.dumps, modified)), encoding="utf-8")
                    code, out, err = _run(["suite", "run", "--cases", str(cases), "--format", "json"])
                    self.assertEqual(code, output.OK if cases == path else output.NOT_MET, err)
                    results = {r["id"]: r["status"] for r in map(json.loads, out.splitlines()) if r["source"] == "case"}
                    self.assertEqual(results, {"W-01": suite.PASS, "W-02": final, "W-03": presence})


if __name__ == "__main__":
    unittest.main()
