"""A `sergulath` command in a case file that its own parser refuses: found before anything runs."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from sergulath import cli, output, profiles
from sergulath.commands import suite as command
from sergulath.core import suite
from tests.test_cli import _run

TYPO = ["sergulath", "overlay", "pres", "--overlay", "secret"]


def case(name, *steps, **fields):
    lines = [f"[[case]]\nid = {name!r}\ntitle = 't'", *(f"{key} = {json.dumps(value)}" for key, value in fields.items())]
    return "\n".join([*lines, f"steps = [{', '.join(steps)}]\n"])


def step(argv, extra=""):
    return f"{{ run = {json.dumps(argv)}{extra} }}"


class RefusedCommandTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.changed = self.root / "changed"
        self.setup_hook = [sys.executable, "-c", f"open({str(self.changed)!r}, 'w').close()"]

    def suite(self, action, *cases, head="", options=()):
        path = self.root / "cases.toml"
        path.write_text(f"[suite]\nname = 's'\nsetup = [{json.dumps(self.setup_hook)}]\n{head}\n" + "\n".join(cases), encoding="utf-8")
        return _run(["suite", action, "--cases", str(path), *options])

    def test_nothing_runs_and_every_mistake_is_named(self):
        good = step(["sergulath", "profiles"])
        code, out, err = self.suite("run", case("A", good), case("B", good, step(TYPO)), case("C", step(["sergulath", "overlai"])))
        self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False))
        first, second, *more = err.splitlines()
        self.assertRegex(first, r"bad case file: case B, step 2: .*invalid choice: 'pres'")
        self.assertRegex(second, r"bad case file: case C, step 1: .*invalid choice: 'overlai'")
        self.assertEqual(more, [])

    def test_require_visible_without_an_overlay_key_stops_before_setup(self):
        argv = ["sergulath", "watch", "summary", "--input", "future.jsonl", "--require-visible"]
        code, out, err = self.suite("run", case("A", step(argv)))
        self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
        self.assertIn("--overlay-key", err)

    def test_watch_summary_checks_the_key_before_setup_without_opening_the_recording(self):
        argv = ["sergulath", "watch", "summary", "--input", "future.jsonl", "--overlay-key"]
        blank = argv + [" "]
        for action in ("plan", "run"):
            code, out, err = self.suite(action, case("A", step(blank)))
            self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
            if action == "run":
                self.assertIn("--overlay-key", err)
        text = case("A", step(argv + ["panel"]), step(blank, ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_setup_teardown_and_reset_are_looked_at_too(self):
        typo = json.dumps([["sergulath", "profiles"], TYPO])
        head = f"teardown = {typo}\nreset = {typo}\n[phase.quiet]\nsetup = {typo}\nteardown = {typo}\n[phase.unused]\nsetup = {typo}"
        code, _, err = self.suite("run", case("A", step(["sergulath", "profiles"]), phase="quiet"), head=head)
        self.assertEqual(code, output.USAGE)
        self.assertEqual([line.split(": ")[2] for line in err.splitlines()],
                         ["suite.teardown, command 2", "suite.reset, command 2", "phase.quiet.setup, command 2",
                          "phase.quiet.teardown, command 2"])

    def test_the_command_after_dashes_is_looked_at_too(self):
        for words in (["hmd", "run"], ["driver", "run"], ["frame", "worn", "run"], ["audio", "check", "--device", "x"]):
            with self.subTest(words):
                code, _, err = self.suite("run", case("A", step(["sergulath", *words, "--", *TYPO])))
                self.assertEqual((code, self.changed.exists()), (output.USAGE, False), err)
                self.assertIn("'pres'", err)

    def test_require_profile_rejects_implicit_targets_before_setup(self):
        nested = ["sergulath", "hmd", "run", "--", "sergulath", "app", "status"]
        text = case("A", step(nested), step(["sergulath", "overlay", "--key", "PRIVATE"], ", exit = [2]"))
        head = 'teardown = [["sergulath", "app", "stop"]]'
        self.assertEqual(self.suite("plan", text, head=head)[0], output.OK)
        for action in ("plan", "run"):
            with self.subTest(action=action):
                code, out, err = self.suite(action, text, head=head, options=("--require-profile",))
                self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False))
                for where in ("suite.teardown", "case A, step 1", "case A, step 2"):
                    self.assertIn(where, err)
                self.assertIn("--profile", err)
                self.assertNotIn("PRIVATE", err)

    def test_log_filters_are_checked_before_setup_without_opening_future_files(self):
        logs = ["sergulath", "logs", "--profile", str(self.root / "PRIVATE.toml")]
        for option, value in (("--minutes", "-1"), ("--minutes", "inf"), ("--minutes", "nan"),
                              ("--minutes", "1e30"), ("--grep", " ")):
            for action in ("plan", "run"):
                with self.subTest(option=option, value=value, action=action):
                    code, out, err = self.suite(action, case("A", step(logs + [option, value])))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(option, err)
        text = case("A", step(logs + ["--minutes", "0", "--grep", "ready"]),
                    step(logs + ["--grep", ""], ", exit = [2]"))
        code, _, err = self.suite("plan", text, options=("--require-profile",))
        self.assertEqual(code, output.OK, err)

    def test_require_profile_checks_even_steamvr_only_logs_before_setup(self):
        logs = ["sergulath", "logs", "--source", "vrserver", "--source", "vrcompositor"]
        text = case("A", step(logs))
        options = ("--require-profile",)
        self.assertEqual(self.suite("plan", text)[0], output.OK)
        for action in ("plan", "run"):
            with self.subTest(action=action):
                code, out, err = self.suite(action, text, options=options)
                self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False))
                self.assertIn("--profile", err)
        explicit = case("A", step([*logs, "--profile", str(self.root / "missing.toml")]))
        self.assertEqual(self.suite("plan", explicit, options=options)[0], output.OK)

    def test_require_profile_allows_explicit_choices_and_ignores_unplanned_steps(self):
        text = case("A", step(["sergulath", "app", "--profile=astarot", "status"]),
                    step(["sergulath", "overlay", "press", "--profile", "future.toml", "--overlay", "X", "--at", "0", "1"]),
                    step(["sergulath", "watch", "--count", "1"]), step(["external", "app", "stop"]))
        text += case("B", step(["sergulath", "app", "stop"]), slow=True)
        code, _, err = self.suite("plan", text, options=("--require-profile",))
        self.assertEqual(code, output.OK, err)
        self.assertEqual(self.suite("plan", text, options=("--require-profile", "--slow"))[0], output.USAGE)

    def test_a_plan_says_where_but_shows_no_arguments(self):
        code, out, err = self.suite("plan", case("B", step(TYPO)))
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("case B, step 1: `sergulath overlay` does not take these arguments", err)
        self.assertNotIn("pres", err)
        self.assertNotIn("secret", err)

    def test_what_may_be_meant_or_does_not_run_is_let_through(self):
        good = case("B", step(["sergulath", "profiles"]))
        for name, text, options in (
                ("exit 2 is wanted", case("A", step(TYPO, ", exit = [2]")), ()),
                ("help", case("A", step(["sergulath", "overlay", "--help"])), ()),
                ("a program that setup may make", case("A", step(["made-by-setup"], ", exit = [0]")), ()),
                ("manual", case("A", step(TYPO), manual="needs a person") + good, ()),
                ("unsupported", case("A", step(TYPO), unsupported="no such command yet") + good, ()),
                ("long", case("A", step(TYPO), slow=True) + good, ()),
                ("not selected", case("A", step(TYPO)) + good, ("--only", "B"))):
            with self.subTest(name):
                self.assertEqual(self.suite("plan", text, options=options)[0], output.OK)
                self.changed.unlink(missing_ok=True)
                _, _, err = self.suite("run", text, options=options)
                self.assertNotIn("bad case file", err)
                self.assertTrue(self.changed.exists())

    def test_controller_options_are_checked_before_setup(self):
        pose = ["sergulath", "controller", "pose", "--hand", "left"]
        button = ["sergulath", "controller", "button", "--hand", "right", "--button", "trigger"]
        for argv, reason in (
                (pose + ["--show", " "], "--show"),
                (pose + ["--show", "PRIVATE", "--distance", "0"], "--distance"),
                (pose + ["--show", "PRIVATE", "--look-at", "0", "1", "0"], "--look-at"),
                (pose + ["--position", "0", "nan", "0"], "--position"),
                (pose + ["--position", "0", "1", "0", "--distance", "0.45"], "--distance"),
                (pose + ["--position", "0", "1", "0", "--below", "0"], "--below"),
                (pose + ["--position", "0", "1", "0", "--rotation", "0", "0", "0", "0"], "--rotation"),
                (button + ["--hold", "inf"], "--hold"),
                (["sergulath", "controller", "dashboard", "status", "--require-input"], "--require-input")):
            for action in ("plan", "run"):
                with self.subTest(argv=argv, action=action):
                    code, out, err = self.suite(action, case("A", step(argv)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)
        text = case("A", step(button + ["--hold", "0"]), step(button + ["--hold", "-1"], ", exit = [2]"),
                    step(pose + ["--show", "panel", "--below", "-1"]))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_watch_checks_sampling_options_before_setup_but_summary_reads_a_file(self):
        watch = ["sergulath", "watch", "--profile", str(self.root / "future.toml"), "--overlay", "PRIVATE"]
        for options, reason in (
                (["--count", "0"], "--count"),
                (["--interval", "nan"], "--interval"),
                (["--interval", "-1"], "--interval"),
                (["--overlay", " "], "--overlay"),
                (["--csv", ""], "--csv"),
                (["--frame", "--frame-host", "bad host"], "--frame-host")):
            with self.subTest(options=options):
                text = case("A", step(watch + options))
                for action in ("plan", "run"):
                    code, out, err = self.suite(action, text)
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)

        text = case("A", step(watch + ["--interval", "0", "--count", "1"]),
                    step(watch + ["--count", "0"], ", exit = [2]"),
                    step(["sergulath", "watch", "--count", "0", "summary", "--input", "future.jsonl"]))
        code, _, err = self.suite("plan", text, options=("--require-profile",))
        self.assertEqual(code, output.OK, err)

    def test_soak_options_are_checked_before_setup_only_for_selected_steps(self):
        soak = ["sergulath", "soak", "--profile", str(self.root / "future.toml"), "--overlay", "PRIVATE"]
        for options, reason in (
                (["--interval", "0"], "--interval"),
                (["--duration", "1e308", "--interval", "1e-308"], "--duration / --interval"),
                (["--warmup", "nan"], "--warmup"),
                (["--min-alpha", "1.1"], "--min-alpha"),
                (["--overlay", " "], "--overlay"),
                (["--csv", ""], "--csv")):
            with self.subTest(options=options):
                text = case("A", step(soak + options), slow=True)
                self.assertEqual(self.suite("plan", text)[0], output.OK)
                for action in ("plan", "run"):
                    code, out, err = self.suite(action, text, options=("--slow",))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)

        text = case("A", step(soak + ["--interval", "0"], ", exit = [2]"),
                    step(soak + ["--duration", "0", "--min-alpha", "1"]))
        code, _, err = self.suite("plan", text, options=("--require-profile",))
        self.assertEqual(code, output.OK, err)

    def test_a_run_changes_nothing_when_no_case_will_run(self):
        good = step(["sergulath", "profiles"])
        idle = [case("L", good, slow=True), case("M", good, manual="needs a person"), case("U", good, unsupported="no means yet")]
        for name, cases, options, runs in (
                ("nothing that runs", idle, (), False), ("one long case", [*idle, case("G", good)], ("--only", "L"), False),
                ("no cases", [], (), False), ("the long case is asked for", idle, ("--only", "L", "--slow"), True),
                ("one that runs is among them", [*idle, case("G", good)], (), True)):
            with self.subTest(name):
                self.changed.unlink(missing_ok=True)
                code, out, err = self.suite("run", *cases, options=(*options, "--format", "json"),
                                            head=f"teardown = [{json.dumps(self.setup_hook)}]")
                self.assertEqual((code, self.changed.exists()), (output.OK if runs else output.NOT_MET, runs))
                self.assertEqual(json.loads(out.splitlines()[-1])["pass"], int(runs))
                self.assertEqual("no case was run" in err, not runs)
                self.assertEqual(len(out.splitlines()) - 1, 1 if options else len(cases))
                code, out, err = self.suite("plan", *cases, options=(*options, "--format", "json"))
                self.assertEqual(code, output.OK)
                self.assertEqual('"source": "setup"' in out, runs)
                self.assertEqual("no case will run" in err, not runs)
                self.assertEqual("exit 1" in err, not runs)

    def test_a_case_that_found_the_feature_missing_was_run(self):
        lacking = step([sys.executable, "-c", "print('{\"status\": \"unsupported\", \"unsupported_on\": \"this system\"}'); raise SystemExit(1)"])
        code, out, err = self.suite("run", case("G", lacking), options=("--format", "json"))
        self.assertEqual((code, json.loads(out.splitlines()[-1])["unsupported"]), (output.OK, 1))
        self.assertNotIn("no case was run", err)

    def test_the_list_still_shows_the_cases(self):
        self.assertEqual(self.suite("list", case("B", step(TYPO)))[0], output.OK)

    def test_the_bundled_suites_have_no_such_command(self):
        for path in Path("suites").glob("*.toml"):
            with self.subTest(path.name):
                loaded = suite.load(path)
                self.assertEqual(list(command.refused(loaded, suite.select(loaded, None, True))), [])

    def test_the_bundled_suites_press_buttons_that_their_profile_has(self):
        parser, pressed = cli.build_parser(), []
        for path in Path("suites").glob("*.toml"):
            for item in suite.select(suite.load(path), None, True):
                for number, step in enumerate(item.case.steps, 1):
                    if item.state == suite.PLANNED and step.run[:3] == ["sergulath", "overlay", "press"]:
                        args = parser.parse_args(step.run[1:])
                        with self.subTest(path.name, case=item.case.id, step=number):
                            self.assertIn(args.button, profiles.load(args.profile)["buttons"][args.overlay])
                        pressed.append(args.button)
        self.assertTrue(pressed)

    def test_overlay_press_with_a_missing_or_invalid_button_is_refused_before_anything_runs(self):
        missing = ["sergulath", "overlay", "press", "--overlay", "ASTAROT3", "--button", "secret_btn"]
        custom = self.root / "custom.toml"
        custom.write_text("[buttons.APP]\nok = [0.5, 0.5]\n", encoding="utf-8")
        bad_coords = self.root / "bad_coords.toml"
        bad_coords.write_text("[buttons.APP]\nwide = [1.5, 0.5]\n", encoding="utf-8")
        broken = self.root / "broken.toml"
        broken.write_text("[buttons\n", encoding="utf-8")
        for name, argv, expected, hidden in (
                ("bundled profile", missing, "no button 'secret_btn' for ASTAROT3 in profile astarot", ("ASTAROT3", "secret_btn")),
                ("after dashes", ["sergulath", "hmd", "run", "--", *missing], "no button 'secret_btn'", ("ASTAROT3", "secret_btn")),
                ("custom profile", ["sergulath", "overlay", "press", "--profile", str(custom), "--overlay", "APP", "--button", "nope"],
                 "no button 'nope' for APP", ("APP", "nope", str(custom))),
                ("invalid button coords", ["sergulath", "overlay", "press", "--profile", str(bad_coords), "--overlay", "APP", "--button", "wide"],
                 "buttons.APP.wide", ("APP", "wide", str(bad_coords))),
                ("broken profile TOML", ["sergulath", "overlay", "press", "--profile", str(broken), "--overlay", "APP", "--button", "ok"],
                 "bad profile", ("APP", str(broken))),
                ("blank overlay", ["sergulath", "overlay", "press", "--overlay", " ", "--button", "log"],
                 "--overlay must not be blank", ("log",)),
        ):
            with self.subTest(name):
                self.changed.unlink(missing_ok=True)
                code, out, err = self.suite("run", case("B", step(argv)))
                self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False))
                self.assertIn("bad case file: case B, step 1:", err)
                self.assertIn(expected, err)
                code, out, err = self.suite("plan", case("B", step(argv)))
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("bad case file: case B, step 1:", err)
                for secret in hidden:
                    self.assertNotIn(secret, err)

    def test_start_options_are_checked_before_setup_without_reading_future_files(self):
        start = ["sergulath", "app", "start", "--profile", str(self.root / "future.toml")]
        directory = ["--settings-dir", str(self.root / "settings")]
        for args, reason in (
                (["--verify-isolation", *directory, "--fresh"], "--require-isolation"),
                (["--require-isolation"], "--settings-dir"),
                (["--fresh"], "--settings-dir"),
                ([*directory, "--set", "key=SECRET"], "--fresh"),
                (["--wait", "inf"], "--wait"),
                (["--wait", "-1"], "--wait"),
                (["--exe", ""], "non-empty")):
            with self.subTest(args=args):
                argv = start + args
                for action in ("plan", "run"):
                    code, out, err = self.suite(action, case("A", step(argv)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("SECRET", err)
                    if action == "run":
                        self.assertIn(reason, err)
                self.assertEqual(self.suite("plan", case("A", step(argv, ", exit = [2]")))[0], output.OK)

        valid = start + directory + ["--verify-isolation", "--require-isolation", "--fresh", "--wait", "0"]
        code, _, err = self.suite("plan", case("A", step(valid)), options=("--require-profile",))
        self.assertEqual(code, output.OK, err)
        self.assertFalse((self.root / "settings").exists())

    def test_asr_options_are_checked_before_setup_without_starting_a_server(self):
        serve = ["sergulath", "asr", "serve", "--text", "PRIVATE", "--speaker", "A"]
        for option, value in (("--port", "65536"), ("--every", "nan"), ("--duration", "-1"),
                              ("--model", " "), ("--text", " "), ("--speaker", "")):
            for action in ("plan", "run"):
                with self.subTest(option=option, action=action):
                    code, out, err = self.suite(action, case("A", step(serve + [option, value])))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(option, err)
        text = case("A", step(serve + ["--port", "0", "--every", "0", "--duration", "1"]),
                    step(serve + ["--model", ""], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)
        self.assertFalse(self.changed.exists())

    def test_tts_options_are_checked_before_setup_without_opening_a_wav(self):
        serve = ["sergulath", "tts", "serve"]
        for option, value in (("--port", "-1"), ("--port", "65536"), ("--wav", ""),
                              ("--seconds", "301"), ("--seconds", "nan"), ("--duration", "inf")):
            for action in ("plan", "run"):
                with self.subTest(option=option, value=value, action=action):
                    code, out, err = self.suite(action, case("A", step(serve + [option, value])))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    if action == "run":
                        self.assertIn(option, err)
        text = case("A", step(serve + ["--wav", "future.wav", "--seconds", "301"]),
                    step(serve + ["--port", "0", "--seconds", "300", "--duration", "1"]),
                    step(serve + ["--port", "-1"], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)
        self.assertFalse(self.changed.exists())

    def test_invalid_settings_stop_before_setup_without_echoing_values(self):
        settings = ["sergulath", "settings"]
        for words in (["show", "steamvr.enabled", "PRIVATE"], ["set", "PRIVATE"],
                      ["set", "PRIVATE=true"], ["set", "steamvr.enabled=true", "app.PRIVATE=1e999"]):
            for action in ("plan", "run"):
                with self.subTest(words=words, action=action):
                    code, out, err = self.suite(action, case("A", step(settings + words)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
        text = case("A", step(settings + ["show", "trackers./devices/example"]),
                    step(settings + ["set", "app.name.value=hello"]),
                    step(settings + ["set", "bad"], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)
        self.assertFalse(self.changed.exists())

    def test_restore_options_are_checked_before_setup_without_loading_snapshots(self):
        restore = ["sergulath", "settings", "restore"]
        for options in (["--snapshot", ""], ["--timeout", "2"], ["--restart", "--timeout", "0"],
                        ["--restart", "--timeout", "nan"]):
            for action in ("plan", "run"):
                with self.subTest(options=options, action=action):
                    code, out, err = self.suite(action, case("A", step(restore + options)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    if action == "run":
                        self.assertIn(options[-2], err)
        text = case("A", step(restore + ["--snapshot", "future.json", "--restart", "--timeout", "2"]),
                    step(restore), step(["sergulath", "settings", "pending"]),
                    step(restore + ["--snapshot", ""], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)
        self.assertFalse(self.changed.exists())

    def test_sleep_trial_needs_a_setting_before_setup(self):
        trial = ["sergulath", "sleep", "run", "--duration", "1", "--restart"]
        for action in ("plan", "run"):
            with self.subTest(action=action):
                code, out, err = self.suite(action, case("A", step(trial)))
                self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                if action == "run":
                    self.assertIn("--screen-timeout", err)
                    self.assertIn("--keep-rendering", err)
        text = case("A", step(trial + ["--screen-timeout", "5"]), step(trial + ["--keep-rendering"]),
                    step(["sergulath", "sleep", "status"]), step(["sergulath", "sleep", "wait", "--timeout", "1"]),
                    step(trial, ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)
        self.assertFalse(self.changed.exists())

    def test_audio_options_are_checked_before_setup_without_listening(self):
        audio = ["sergulath", "audio", "check", "--device"]
        for options in ([""], ["PRIVATE", "--seconds", "1e308"], ["PRIVATE", "--seconds", "0.1"],
                        ["PRIVATE", "--threshold", "0"], ["PRIVATE", "--min-active", "-1"],
                        ["PRIVATE", "--save", "", "--", "future-command"]):
            for action in ("plan", "run"):
                with self.subTest(options=options, action=action):
                    code, out, err = self.suite(action, case("A", step(audio + options)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
        text = case("A", step(["sergulath", "audio", "devices"]),
                    step(audio + ["future", "--seconds", "0", "--", "future-command"]),
                    step(audio + [""], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_frame_overlay_options_are_checked_before_setup(self):
        frame = ["sergulath", "frame"]
        for options, reason in (
                (["--host", "PRIVATE host", "overlays"], "--host"),
                (["--user", "PRIVATE@host", "overlays"], "--user"),
                (["--identity", "", "overlays"], "--identity"),
                (["overlays", "--key", "PRIVATE", "--key", " "], "--key"),
                (["overlays", "--save", ""], "--save")):
            for action in ("plan", "run"):
                with self.subTest(options=options, action=action):
                    code, out, err = self.suite(action, case("A", step(frame + options)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)
        text = case("A", step(frame + ["--identity", "future.key", "overlays", "--key", "panel"]),
                    step(frame + ["overlays", "--save", ""], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_view_options_are_checked_before_setup_without_capturing(self):
        save = ["sergulath", "view", "save", "--out", "PRIVATE.png"]
        shot = ["sergulath", "view", "screenshot", "--dir", "PRIVATE"]
        for argv, reason in (
                (["sergulath", "view", "open", "--timeout", "nan"], "--timeout"),
                (save + ["--overlay", "PRIVATE"], "--headset"),
                (save + ["--title", " "], "--title"),
                (["sergulath", "view", "save", "--out", ""], "--out"),
                (shot + ["--name", "../PRIVATE"], "--name"),
                (["sergulath", "view", "screenshot", "--dir", ""], "--dir")):
            for action in ("plan", "run"):
                with self.subTest(argv=argv, action=action):
                    code, out, err = self.suite(action, case("A", step(argv)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)
        text = case("A", step(save + ["--headset", "--overlay", "panel"]), step(shot),
                    step(save + ["--overlay", "panel"], ", exit = [2]"))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_bad_window_input_stops_before_setup_without_printing_text(self):
        for args, reason in (
                (["press", "OK", ""], "non-empty NAME"),
                (["press", "OK", "--timeout", "nan"], "--timeout"),
                (["press", "OK", "--timeout", "-1"], "--timeout"),
                (["type", "--field", "", "--text", "SECRET"], "--field"),
                (["type", "--field", "Message", "--text", "SECRET", "--then", ""], "--then")):
            argv = ["sergulath", "app", *args]
            with self.subTest(args=args):
                for action in ("plan", "run"):
                    code, out, err = self.suite(action, case("A", step(argv)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("SECRET", err)
                    if action == "run":
                        self.assertIn(reason, err)
                self.assertEqual(self.suite("plan", case("A", step(argv, ", exit = [2]")))[0], output.OK)

    def test_empty_text_and_zero_wait_are_valid_window_inputs(self):
        text = case("A", step(["sergulath", "app", "type", "--field", "Message", "--text", ""]),
                    step(["sergulath", "app", "press", "OK", "--timeout", "0"]))
        code, _, err = self.suite("plan", text)
        self.assertEqual(code, output.OK, err)

    def test_overlay_listing_is_checked_before_setup_without_loading_a_future_profile(self):
        listing = ["sergulath", "overlay", "--profile", str(self.root / "future.toml"), "--key", "PRIVATE"]
        for option, value in (("--key", " "), ("--save", "")):
            invalid = listing + [option, value]
            for action in ("plan", "run"):
                with self.subTest(option=option, action=action):
                    code, out, err = self.suite(action, case("A", step(invalid)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(option, err)
            text = case("A", step(listing), step(invalid, ", exit = [2]"))
            code, _, err = self.suite("plan", text, options=("--require-profile",))
            self.assertEqual(code, output.OK, err)

    def test_direct_press_is_checked_before_setup_without_disclosing_arguments_in_plan(self):
        profile = self.root / "private.toml"
        profile.write_text("[laser]\npitch_up_deg = nan\n", encoding="utf-8")
        future = self.root / "future.toml"
        for path, key, u, v, reason in (
                (future, "SECRET", "-0.1", "0", "--at"),
                (future, "SECRET", "1", "1.1", "--at"),
                (future, "SECRET", "nan", "1", "--at"),
                (future, "SECRET", "0", "inf", "--at"),
                (future, " ", "0", "1", "--overlay"),
                (profile, "SECRET", "0", "1", "laser.pitch_up_deg")):
            with self.subTest(key=key, u=u, v=v):
                argv = ["sergulath", "overlay", "press", "--profile", str(path), "--overlay", key, "--at", u, v]
                code, out, err = self.suite("plan", case("A", step(argv)))
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertNotIn("SECRET", err)
                self.assertNotIn(str(path), err)
                code, out, err = self.suite("run", case("A", step(argv)))
                self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False))
                self.assertIn(reason, err)

    def test_listing_key_cannot_be_ignored_by_a_planned_press(self):
        argv = ["sergulath", "overlay", "--key", "OTHER", "press", "--profile", "future.toml",
                "--overlay", "PRIVATE", "--at", "0", "1"]
        for action in ("plan", "run"):
            code, out, err = self.suite(action, case("A", step(argv)))
            self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
            self.assertNotIn("PRIVATE", err)
            if action == "run":
                self.assertIn("--key", err)

    def test_press_options_are_checked_before_setup_even_for_a_future_profile(self):
        press = ["sergulath", "overlay", "press", "--profile", str(self.root / "future.toml"),
                 "--overlay", "PRIVATE", "--at", "0", "1"]
        for options, reason in (
                (["--distance", "0"], "--distance"),
                (["--hold", "nan"], "--hold"),
                (["--hover", "-1"], "--hover"),
                (["--hover", "inf"], "--hover"),
                (["--expect-hidden", " "], "blank"),
                (["--require-on-target"], "--dry-run"),
                (["--dry-run", "--expect-visible", "PRIVATE"], "dry run")):
            for action in ("plan", "run"):
                with self.subTest(options=options, action=action):
                    code, out, err = self.suite(action, case("A", step(press + options)))
                    self.assertEqual((code, out, self.changed.exists()), (output.USAGE, "", False), err)
                    self.assertNotIn("PRIVATE", err)
                    if action == "run":
                        self.assertIn(reason, err)
        text = case("A", step(press + ["--hover", "0", "--dry-run", "--require-on-target"]),
                    step(press + ["--hold", "0"], ", exit = [2]"))
        code, _, err = self.suite("plan", text, options=("--require-profile",))
        self.assertEqual(code, output.OK, err)

    def test_overlay_press_that_exists_or_may_be_meant_is_let_through(self):
        missing = ["sergulath", "overlay", "press", "--overlay", "ASTAROT3", "--button", "language"]
        custom = self.root / "custom.toml"
        custom.write_text("[buttons.APP]\nok = [0.5, 0.5]\n", encoding="utf-8")
        future = self.root / "made-by-setup.toml"
        good = case("B", step(["sergulath", "profiles"]))
        for name, text, options in (
                ("bundled button exists", case("A", step(["sergulath", "overlay", "press", "--overlay", "ASTAROT3", "--button", "log"])), ()),
                ("custom button exists", case("A", step(["sergulath", "overlay", "press", "--profile", str(custom), "--overlay", "APP", "--button", "ok"])), ()),
                ("profile not created yet", case("A", step(["sergulath", "overlay", "press", "--profile", str(future), "--overlay", "APP", "--button", "ok"])), ()),
                ("corners without a profile yet", case("A", step(["sergulath", "overlay", "press", "--profile", str(future),
                                                                    "--overlay", "APP", "--at", "0", "1"])), ()),
                ("direct coordinates", case("A", step(["sergulath", "overlay", "press", "--overlay", "ASTAROT3", "--at", "0.5", "0.5"])), ()),
                ("exit 2 is wanted", case("A", step(missing, ", exit = [2]")), ()),
                ("manual", case("A", step(missing), manual="needs a person") + good, ()),
                ("unsupported", case("A", step(missing), unsupported="no means yet") + good, ()),
                ("long", case("A", step(missing), slow=True) + good, ()),
                ("not selected", case("A", step(missing)) + good, ("--only", "B")),
        ):
            with self.subTest(name):
                code, _, err = self.suite("plan", text, options=options)
                self.assertEqual(code, output.OK, err)


if __name__ == "__main__":
    unittest.main()
