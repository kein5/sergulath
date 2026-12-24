"""Compare the public examples and conventions with the real CLI, without SteamVR."""

import argparse
import contextlib
import io
import re
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli
from sergulath.commands import COMMANDS
from sergulath.commands import driver as driver_command
from sergulath.commands import hmd, view
from sergulath.core import chaperone, driver, host, settings, steamvr, steamvr_status
from tests.test_cli import _run

ROOT = Path(__file__).resolve().parents[1]
READMES = (ROOT / "README.md", ROOT / "docs/README.ja.md")


def shell_examples(path):
    # Prose and tables also contain partial command names and proposed interfaces.
    shell = False
    continued = ""
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if line.startswith("```"):
            shell = line in ("```sh", "```bash", "```shell")
            continue
        if not shell:
            continue
        if not continued:
            first = number
        if line.endswith("\\"):
            continued += line[:-1]
            continue
        words = shlex.split(continued + line, comments=True)
        continued = ""
        while words and re.match(r"^[A-Za-z_]\w*=", words[0]):
            words.pop(0)
        if words[:3] in (["python", "-m", "sergulath"], ["python3", "-m", "sergulath"]):
            words = words[2:]
        if words[:1] == ["sergulath"]:
            for op in ("|", ">", ">>"):
                if op in words:
                    words = words[:words.index(op)]
            yield first, words[1:]


class ExamplesTest(unittest.TestCase):
    def assertParses(self, parser, argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                parser.parse_args(argv)
            except SystemExit as exc:  # --help and --version exit successfully
                self.assertEqual(exc.code, 0, err.getvalue())

    def test_public_examples_parse(self):
        parser = cli.build_parser()
        sources = set()
        for path in [READMES[0], *sorted((ROOT / "docs").rglob("*.md"))]:
            for line, argv in shell_examples(path):
                sources.add(path)
                with self.subTest(file=path.relative_to(ROOT), line=line, argv=argv):
                    self.assertParses(parser, argv)
                    if "--" in argv:
                        child = argv[argv.index("--") + 1:]
                        if child[:1] == ["sergulath"]:
                            self.assertParses(parser, child[1:])
        self.assertTrue(set(READMES) <= sources)
        self.assertTrue(any(path.parent.name == "checks" for path in sources))

    def test_dashboard_close_option_in_both_languages(self):
        command = "sergulath controller dashboard close --require-input"
        args = cli.build_parser().parse_args(command.split()[1:])
        self.assertTrue(args.require_input)
        for readme, suffix in zip(READMES, ("", ".ja")):
            for path in (readme, ROOT / f"docs/troubleshooting{suffix}.md"):
                with self.subTest(path=path):
                    self.assertIn(command, path.read_text(encoding="utf-8"))

    def test_standby_is_internal_udp_only(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            cli.build_parser().parse_args(["standby", "block"])
        self.assertEqual(error.exception.code, 2)
        for path, pattern in zip(READMES, (
            r"internal UDP [^.]*`standby block`[^.]*no public CLI",
            r"`standby block`[^。]*内部の UDP[^。]*公開 CLI にはありません",
        )):
            with self.subTest(path=path):
                paragraphs = path.read_text(encoding="utf-8").split("\n\n")
                paragraph = next((p for p in paragraphs if "`standby block`" in p), "")
                self.assertRegex(" ".join(paragraph.split()), pattern)


def outline(path):
    """The levels of the headings and the languages of the code blocks, in order."""
    found, code = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            code = not code
            if code:
                found.append(line)
        elif not code and re.match(r"#+ ", line):
            found.append(line.split()[0])
    return found


class HelpTest(unittest.TestCase):
    """`sergulath COMMAND --help` prints the module's notes and then argparse's own list."""

    def setUp(self):
        self.actions = []  # (notes, the words that call it, its parser)
        for command in COMMANDS:
            parser = argparse.ArgumentParser()
            command.add_arguments(parser)
            self._collect(" ".join(command.__doc__.split()), [command.NAME], parser)

    def _collect(self, notes, words, parser):
        subs = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
        if subs is None or not subs.required:
            self.actions.append((notes, words, parser))
        for name, child in subs.choices.items() if subs else ():
            self._collect(notes, [*words, name], child)

    def test_the_notes_name_every_action(self):
        for notes, words, _ in self.actions:
            with self.subTest(action=" ".join(words)):  # also as `chaperone show | save`
                self.assertRegex(notes, rf"\b{' '.join(words[:-1])} ?(?:[\w-]+ ?\| ?)*{words[-1]}(?![\w-])")

    def test_the_notes_name_what_an_action_cannot_do_without(self):
        for notes, words, parser in self.actions:
            needed = [a for a in parser._actions if a.required and a.option_strings]
            needed += [a for group in parser._mutually_exclusive_groups if group.required for a in group._group_actions]
            for option in needed:
                with self.subTest(action=" ".join(words), option=option.option_strings[-1]):
                    self.assertRegex(notes, rf"{option.option_strings[-1]}(?![\w-])")

    def test_every_option_and_argument_is_explained(self):
        for _, words, parser in self.actions:
            for option in parser._actions:
                if not isinstance(option, argparse._SubParsersAction):
                    with self.subTest(action=" ".join(words), option=option.option_strings or option.dest):
                        self.assertTrue(option.help)


class TranslationsTest(unittest.TestCase):
    def test_each_japanese_document_has_the_sections_and_examples_of_the_english_one(self):
        translations = sorted((ROOT / "docs").glob("*.ja.md"))
        self.assertIn(READMES[1], translations)
        for path in translations:
            english = READMES[0] if path == READMES[1] else path.with_name(path.name.replace(".ja.md", ".md"))
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertEqual(outline(path), outline(english))


# Public numbers are independent of sergulath.output. Keep both translations together.
EXIT_CODES = (
    (0, "for success", "が完了"),
    (1, "for an unmet check or unavailable feature", "が条件未達または機能を利用できない場合"),
    (2, "for usage errors", "が使い方の誤り"),
    (3, "when SteamVR is unavailable", "が SteamVR を利用できない場合"),
    (4, "for failure", "が失敗"),
)
CHILD_CODES = {"driver run": 7, "hmd run": 5}


class ExitCodesTest(unittest.TestCase):
    def test_exit_lists(self):
        en = [f"`{code}` {english}" for code, english, _ in EXIT_CODES]
        ja = [f"`{code}` {japanese}" for code, _, japanese in EXIT_CODES]
        children = [f"`{name}`" for name in CHILD_CODES]
        english = ("Exit codes are " + ", ".join(en[:-1]) + " and " + en[-1] + ". "
                   + " and ".join(children) + " pass through the child command’s exit code by default.")
        japanese = ("終了コードは " + "、".join(ja) + "です。"
                    + " と ".join(children) + " は既定で子コマンドの終了コードを返します。")
        for readme, suffix, expected in zip(READMES, ("", ".ja"), (english, japanese)):
            for path in (readme, ROOT / f"docs/troubleshooting{suffix}.md"):
                with self.subTest(path=path):
                    paragraphs = path.read_text(encoding="utf-8").split("\n\n")
                    paragraph = next((" ".join(p.split()) for p in paragraphs if expected in " ".join(p.split())), "")
                    self.assertIn(expected, paragraph)
                    self.assertIn("`--strict-restore`", paragraph)
                    self.assertIn("`child_exit`", paragraph)

    def test_public_codes(self):
        self.assertEqual(_run(["profiles"])[0], 0)
        self.assertEqual(_run(["watch", "--count", "0"])[0], 2)
        with mock.patch.object(view.window_capture, "require_supported",
                               side_effect=host.NotSupportedHere("capture", "no desktop")):
            self.assertEqual(_run(["view", "save", "--out", "unused.png"])[0], 1)
        with mock.patch.object(steamvr_status, "read_status", side_effect=RuntimeError("failed")):
            self.assertEqual(_run(["steamvr", "status"])[0], 4)


class SteamVRLaunchTest(unittest.TestCase):
    def setUp(self):
        # Leave restart_steamvr intact so its start is counted too.
        self.start = self.enterContext(mock.patch.object(driver, "start_steamvr"))
        self.enterContext(mock.patch.object(driver, "quit_steamvr"))
        self.enterContext(mock.patch.object(steamvr, "running_processes", return_value=set()))
        self.enterContext(mock.patch.object(cli.lock, "steamvr"))
        self.enterContext(mock.patch.object(cli.lock, "read", return_value=None))
        self.enterContext(mock.patch.object(cli.lock, "unhold"))
        self.snapshot = mock.Mock()
        self.snapshot.name = "test-hmd.json"
        self.enterContext(mock.patch.object(settings, "settings_file"))
        self.enterContext(mock.patch.object(settings, "apply", return_value=([], self.snapshot)))
        self.enterContext(mock.patch.object(settings, "restore", return_value=[]))
        self.latest = self.enterContext(mock.patch.object(settings, "latest_snapshot", return_value=None))
        self.child = self.enterContext(mock.patch("subprocess.run"))

    def test_help_lists_launches(self):
        help_text = cli.build_parser().format_help()
        self.assertIn("Read-only commands never start SteamVR.", help_text)
        self.assertIn("These commands can start SteamVR through Steam:\n  " + ", ".join(cli.STEAMVR_STARTS)
                      + "\nOnly with --restart:\n  " + ", ".join(cli.STEAMVR_RESTARTS), help_text)
        self.assertNotIn("the tools never start it", help_text)

    def test_stopped_steamvr(self):
        stopped = steamvr_status.Status(processes={name: None for name in steamvr_status.PROCESSES})
        with mock.patch.object(steamvr_status, "read_status", return_value=stopped):
            self.assertEqual(_run(["steamvr", "status"])[0], 1)
        self.assertEqual(_run(["steamvr", "wait", "--timeout", "0"])[0], 1)
        code, _, err = _run(["overlay"])
        self.assertEqual(code, 3)
        self.assertIn("sergulath steamvr start", err)
        self.assertNotIn("the tools do not start it", err)
        self.start.assert_not_called()
        with mock.patch.object(settings, "pending", return_value=[]), mock.patch.object(steamvr, "background_client"):
            self.assertEqual(_run(["steamvr", "start"])[0], 0)
        self.start.assert_called_once_with(90.0)

    def test_direct_launches_and_child_codes(self):
        self.assertCountEqual(cli.STEAMVR_STARTS, [
            "steamvr start", "hmd on", "hmd off", "hmd run", "view open", "view close", "chaperone restore",
        ])
        self.snapshot.read_text.return_value = '{"file": "area", "content": null}'
        self.enterContext(mock.patch.object(settings, "read", return_value={}))
        headset = {"headset": "null", "universe": None, "calibration": None}
        self.enterContext(mock.patch.object(hmd, "_headset", return_value=headset))
        self.enterContext(mock.patch.object(chaperone, "read_file"))
        self.enterContext(mock.patch.object(chaperone, "ensure_universe"))
        self.enterContext(mock.patch.object(chaperone, "universe_pending", return_value=[]))
        self.enterContext(mock.patch.object(driver, "is_registered", return_value=False))
        self.enterContext(mock.patch.object(view.window_capture, "require_supported"))
        self.enterContext(mock.patch.object(view, "_find_vr_view", return_value=None))
        self.enterContext(mock.patch.object(view, "_wait_window"))
        self.enterContext(mock.patch.object(chaperone, "pending", return_value=[self.snapshot]))
        self.enterContext(mock.patch.object(chaperone, "write_back", return_value=mock.Mock(is_file=lambda: False)))
        self.enterContext(mock.patch.object(chaperone, "mark_restored"))
        self.child.return_value.returncode = CHILD_CODES["hmd run"]
        for command in cli.STEAMVR_STARTS:
            if command == "steamvr start":
                continue  # covered with the stopped read-only commands above
            with self.subTest(command=command):
                self.latest.return_value = self.snapshot if command == "view close" else None
                if command == "hmd run":
                    self.latest.side_effect = [None, None, self.snapshot]
                    self.enterContext(mock.patch.object(settings, "check_restorable"))
                else:
                    self.latest.side_effect = None
                self.start.reset_mock()
                argv = command.split() + (["--", sys.executable] if command == "hmd run" else [])
                code, _, err = _run(argv)
                self.assertEqual(code, CHILD_CODES.get(command, 0), err)
                self.assertEqual(self.start.call_count, 2 if command == "hmd run" else 1)

    def test_restart_flag_and_driver_child_code(self):
        self.assertCountEqual(cli.STEAMVR_RESTARTS, [
            "settings set", "settings restore", "driver register", "driver unregister", "driver run", "sleep run",
        ])
        self.enterContext(mock.patch.object(driver, "register"))
        self.enterContext(mock.patch.object(driver, "wait_loaded"))
        self.enterContext(mock.patch.object(driver, "is_registered", side_effect=[False, True] * 2))
        self.enterContext(mock.patch.object(driver, "unregister"))
        self.enterContext(mock.patch.object(driver_command, "_status_record", return_value={}))
        self.enterContext(mock.patch.object(driver_command, "_status_text", return_value=""))
        self.latest.return_value = self.snapshot
        self.enterContext(mock.patch.object(settings, "is_sleep_trial", return_value=False))
        self.enterContext(mock.patch.object(settings, "check_restorable"))
        self.child.return_value.returncode = CHILD_CODES["driver run"]
        for command in cli.STEAMVR_RESTARTS:
            if command == "sleep run":
                continue  # required flag and both verified restarts covered in test_sleep
            for restart in (False, True):
                with self.subTest(command=command, restart=restart):
                    argv = command.split() + (["--restart"] if restart else [])
                    if command == "settings set":
                        argv.append("power.turnOffScreensTimeout=1800")
                    if command == "driver run":
                        argv.extend(["--", sys.executable])
                    self.start.reset_mock()
                    code, _, err = _run(argv)
                    self.assertEqual(code, CHILD_CODES.get(command, 0), err)
                    launches = 2 if command == "driver run" else 1
                    self.assertEqual(self.start.call_count, launches if restart else 0)
