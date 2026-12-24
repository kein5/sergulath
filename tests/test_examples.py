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

from sergulath.core.steamvr import ClientRefused, SteamVRNotRunning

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


if __name__ == "__main__":
    unittest.main()
