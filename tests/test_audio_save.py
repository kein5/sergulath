"""`audio check --save`: what cannot be saved is said before anything is heard, or without losing the answer."""

import array
import errno
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import audio
from tests.test_cli import _run

TONE = array.array("h", [16384, -16384] * 500).tobytes()  # 1 s of the device below


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        self.enterContext(mock.patch.object(audio, "devices", return_value=[device]))
        self.enterContext(mock.patch.object(audio.host, "WINDOWS", False))
        self.enterContext(mock.patch.object(audio.host, "LINUX", True))
        self.sent = self.enterContext(mock.patch.object(
            audio.host, "run_within", return_value=subprocess.CompletedProcess([], 0, "", "")))
        self.record = self.enterContext(mock.patch.object(audio, "_record_pulse", side_effect=self.listen))

    def listen(self, device, seconds, during):
        if during:
            during()
        return TONE, 1.0

    def heard_into(self, path, *command, format="text"):
        return _run(["audio", "check", "--device", "Cable", "--seconds", "1", "--save", str(path), "--format", format,
                     *(["--", *command] if command else [])])

    def test_a_place_that_takes_no_file_is_refused_before_the_command_runs(self):
        """The command had sent its message to the app, and what was heard was lost."""
        (self.folder / "file").write_bytes(b"")
        for name, path in (("a folder", self.folder), ("under a file", self.folder / "file" / "heard.wav")):
            with self.subTest(name):
                code, out, err = self.heard_into(path, sys.executable, "type")
                self.assertEqual((code, out), (output.FAILED, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.record.assert_not_called()
                self.sent.assert_not_called()

    def test_a_recording_that_fails_leaves_the_earlier_file_and_no_new_one(self):
        self.record.side_effect = RuntimeError("the recording stopped")
        earlier, new = self.folder / "earlier.wav", self.folder / "new.wav"
        earlier.write_bytes(b"earlier")
        for path in (earlier, new):
            with self.subTest(path.name):
                code, _, err = self.heard_into(path)
                self.assertEqual(code, output.FAILED)
                self.assertIn("the recording stopped", err)
        self.assertEqual(earlier.read_bytes(), b"earlier")
        self.assertFalse(new.exists())

    def test_the_file_holds_what_was_heard(self):
        earlier = self.folder / "earlier.wav"
        earlier.write_bytes(b"earlier" * 1000)
        for path in (earlier, self.folder / "new" / "heard.wav"):
            with self.subTest(path.name):
                code, out, err = self.heard_into(path, format="json")
                self.assertEqual((code, err), (output.OK, ""))
                self.assertNotIn("save_error", json.loads(out))
                with wave.open(str(path)) as wav:
                    self.assertEqual(wav.readframes(2000), TONE)

    def test_a_write_that_fails_at_the_end_keeps_the_answer(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        path = self.folder / "heard.wav"
        with mock.patch.object(audio.wave, "open", side_effect=full):
            code, out, err = self.heard_into(path)
            self.assertEqual(code, output.FAILED)
            self.assertIn("Cable (output): sound;", out)
            self.assertIn(f"could not save {path} (No space left on device)", err)
            code, out, _ = self.heard_into(path, format="json")
            record = json.loads(out)
            self.assertEqual((code, record["heard"], record["save_error"]),
                             (output.FAILED, "sound", "No space left on device"))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes are files on POSIX only")
    def test_a_pipe_is_opened_only_to_write_the_recording(self):
        """Its reader takes the first close for the end of the file."""
        pipe = self.folder / "pipe"
        os.mkfifo(pipe)
        with mock.patch.object(Path, "open", side_effect=AssertionError("opened")), \
                mock.patch.object(audio.wave, "open") as save:
            code, _, err = self.heard_into(pipe)
        self.assertEqual((code, err), (output.OK, ""))
        save.assert_called_once()
