"""When nobody takes the output any more (`| head`, a full disk), a command ends with a documented exit code and one line that says so."""

import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import lock, steamvr

CLOSED = "sergulath: the reader of the output has gone, so the command stopped there"
NO_STDOUT = "sergulath: there is no output to write to, so the command stopped there"


class LostOutputTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.file = self.root / "steamvr.vrsettings"
        self.file.write_text(json.dumps({"a": {"b": 1}}))
        registry = self.root / "openvrpaths.vrpath"
        registry.write_text(json.dumps({"config": [str(self.root)]}))
        self.env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "SERGULATH_OWNER": "A",
                    "SERGULATH_STATE_DIR": str(self.root / "state"), "VR_PATHREG_OVERRIDE": str(registry)}

    def lose(self, *command, both=False, to=None):
        """The exit code and stderr of a real command whose stdout, or `both` outputs, cannot be written."""
        if to is None:
            reader, writer = os.pipe()
            os.close(reader)
        else:
            writer = os.open(to, os.O_WRONLY)
        try:
            done = subprocess.run([sys.executable, "-m", "sergulath", *command], cwd=self.root, env=self.env, stdout=writer,
                                  stderr=writer if both else subprocess.PIPE, text=True, encoding="utf-8", timeout=60)
        finally:
            os.close(writer)
        return done.returncode, (done.stderr or "").strip()

    def test_a_reader_that_has_gone_ends_the_command_with_one_line(self):
        for command in (["settings", "show"], ["settings", "show", "--format", "json"]):
            with self.subTest(command):
                self.assertEqual(self.lose(*command), (output.FAILED, CLOSED))
                self.assertEqual(self.lose(*command, both=True), (output.FAILED, ""))

    def test_a_change_still_names_its_undo(self):
        if "vrserver.exe" in steamvr.running_processes():
            self.skipTest("SteamVR is running")
        code, err = self.lose("settings", "set", "a.b=2")
        self.assertEqual((code, err.splitlines()[0]), (output.FAILED, CLOSED))
        self.assertIn("`sergulath settings restore --snapshot ", err)
        self.assertEqual(json.loads(self.file.read_text()), {"a": {"b": 2}})

    def test_an_answer_that_was_not_on_stdout_keeps_its_exit_code(self):
        for both in (False, True):
            with self.subTest(both=both):
                self.assertEqual(self.lose("settings", "set", "x", both=both)[0], output.USAGE)
                self.assertEqual(self.lose("settings", "nonsense", both=both)[0], output.USAGE)
                self.assertEqual(self.lose("--help", both=both), (output.OK, ""))

    def test_a_refusal_in_json_that_nobody_takes(self):
        """It is written after the command has ended with an error of its own."""
        state = self.root / "state"
        state.mkdir()
        (state / lock.LEASE_NAME).write_text(json.dumps({
            "owner": "another", "command": "hmd on", "since": "t", "holds": [], "pids": [os.getpid()],
            "starts": {str(os.getpid()): lock._process(os.getpid())[1]}}))
        code, err = self.lose("settings", "set", "a.b=2", "--format", "json")
        self.assertEqual((code, err.splitlines()[-1]), (output.FAILED, CLOSED))
        self.assertIn("in use by another sergulath", err.splitlines()[0])
        self.assertEqual(len(err.splitlines()), 2)

    @unittest.skipUnless(Path("/dev/full").exists(), "needs /dev/full")
    def test_a_full_disk_is_named(self):
        self.assertEqual(self.lose("settings", "show", to="/dev/full"),
                         (output.FAILED, "sergulath: cannot write the output (No space left on device), so the command stopped there"))
        self.assertEqual(self.lose("settings", "show", to="/dev/full", both=True), (output.FAILED, ""))

    def test_windows_reports_a_closed_pipe_as_an_invalid_argument(self):
        stream = mock.Mock(spec=io.TextIOWrapper, flush=mock.Mock(side_effect=OSError(errno.EINVAL, "Invalid argument")))
        stream.fileno.side_effect = io.UnsupportedOperation
        for fmt in output.FORMATS:
            with self.subTest(fmt), self.assertRaises(output.Lost) as raised:
                output.emit({}, "", fmt, stream)
            self.assertEqual(f"sergulath: {raised.exception}", CLOSED)

    def test_what_is_printed_while_a_command_undoes_its_change_does_not_stop_it(self):
        reader, writer = os.pipe()
        os.close(reader)
        with open(writer, "w", encoding="utf-8") as stream:
            with self.assertRaises(output.Lost):
                output.emit({}, "applied", "text", stream)
            output.emit({}, "restored", "text", stream)

    def test_a_note_that_nobody_reads_does_not_stop_a_command(self):
        reader, writer = os.pipe()
        os.close(reader)
        with open(writer, "w", encoding="utf-8", buffering=1) as stream, mock.patch.object(sys, "stderr", stream):
            output.note("restarting SteamVR")
            output.note("SteamVR runs")

    def test_a_process_without_outputs(self):
        """pythonw has none."""
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            output.drop_unwritten()
            output.note("restarting SteamVR")
            for fmt in output.FORMATS:
                with self.subTest(fmt), mock.patch.object(sys, "stdout", None):
                    with self.assertRaises(output.Lost) as raised:
                        output.emit({}, "applied", fmt)
                    self.assertEqual(f"sergulath: {raised.exception}", NO_STDOUT)
                    self.addCleanup(sys.stdout.close)
                    output.emit({}, "restored", fmt)  # while the command undoes its change

    @unittest.skipIf(os.name == "nt", "a POSIX shell closes them")
    def test_closed_outputs_keep_the_exit_code(self):
        """`2>&-`: every answer that was said on stderr ended with exit 1, as if something had not been found."""
        def closed(how, *command):
            done = subprocess.run(["sh", "-c", f'exec "$@" {how}', "sh", sys.executable, "-m", "sergulath", *command], cwd=self.root,
                                  env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=60)
            return done.returncode, done.stderr.strip()

        for how, said in ((">&-", NO_STDOUT), (">&- 2>&-", "")):
            with self.subTest(how):
                self.assertEqual(closed(how, "settings", "show"), (output.FAILED, said))
        self.assertEqual(closed("2>&-", "settings", "show"), (output.OK, ""))
        self.assertEqual(closed("2>&-", "settings", "set", "x"), (output.USAGE, ""))
        (self.root / "openvrpaths.vrpath").unlink()  # where SteamVR keeps its settings is not known now
        self.assertEqual(closed("2>&-", "settings", "show"), (output.FAILED, ""))

    def test_note_escapes_only_what_stderr_cannot_encode(self):
        from sergulath import cli

        for encoding, expected in (("cp1252", r"sergulath: café \u30ad\u30fc"), ("utf-8", "sergulath: café キー")):
            with self.subTest(encoding=encoding), \
                    io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict") as err:
                with mock.patch.object(sys, "stderr", err):
                    output.note("café キー")
                err.seek(0)
                self.assertEqual(err.read(), f"{expected}\n")

        with io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict") as err:
            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
                code = cli.main(["profiles", "check", "--profile", "存在しない", "--for", "overlay"])
            self.assertEqual(code, output.USAGE)
            err.seek(0)
            self.assertIn(r"\u5b58\u5728\u3057\u306a\u3044", err.read())

        class NarrowStream:
            encoding = None

            def __init__(self):
                self.written = []

            def write(self, text):
                text.encode("ascii")
                self.written.append(text)
                return len(text)

        narrow = NarrowStream()
        with mock.patch.object(sys, "stderr", narrow):
            output.note("キー")
        self.assertEqual(narrow.written, ["sergulath: \\u30ad\\u30fc\n"])

        class BrokenAfterFallback:
            encoding = "ascii"

            def write(self, text):
                text.encode("ascii")
                raise BrokenPipeError("gone")

        broken = BrokenAfterFallback()
        with mock.patch.object(sys, "stderr", broken), mock.patch.object(output, "_drop") as drop:
            output.note("キー")
        drop.assert_called_once_with(broken)


if __name__ == "__main__":
    unittest.main()
