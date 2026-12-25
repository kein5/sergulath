"""The audio level measure and the stand-in TTS server (no sound card needed)."""

import array
import contextlib
import io
import json
import math
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import wave
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import tts
from sergulath.core import audio
from sergulath.core.fake_asr import FakeSpeechServer, Script
from tests.test_cli import _run


class MeasureTest(unittest.TestCase):
    def test_a_tone_then_silence_and_undelivered_time(self):
        rate = 48000
        loud = [round(16384 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(rate // 2)]  # 0.5 s, -9 dBFS RMS
        samples = array.array("h", loud + [0] * (rate // 2))  # mono, 1 s delivered
        rms, peak, levels = audio.measure(samples, 1, rate, expected_frames=100, threshold_dbfs=-50, min_active_ms=300)
        self.assertEqual(len(levels), 100, "the undelivered second counts as silent frames")
        above = sum(level > -50 for level in levels)
        self.assertEqual(above, 25, "half a second of tone is 25 frames of 20 ms")
        self.assertAlmostEqual(peak, -6.0, delta=0.1)
        self.assertLess(rms, -9.0)

    def test_dbfs(self):
        self.assertEqual(audio.dbfs(1.0), 0.0)
        self.assertEqual(audio.dbfs(0.0), -120.0)


class FakeTtsTest(unittest.TestCase):
    def test_pcm_answer_and_the_requests_it_saw(self):
        seen = []
        pcm = tts.tone(0.1)
        self.assertEqual(len(pcm), 4800 * 2)
        server = tts.make_server(pcm, 0, seen.append)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            self.assertEqual(json.loads(urllib.request.urlopen(base + "/health", timeout=5).read()), {"status": "ok"})
            body = json.dumps({"input": "こんにちは", "response_format": "pcm", "voice": "none"}).encode()
            answer = urllib.request.urlopen(urllib.request.Request(base + "/v1/audio/speech", data=body, method="POST"), timeout=5)
            self.assertEqual(answer.headers["X-Sample-Rate"], "48000")
            self.assertEqual(answer.read(), pcm)
            self.assertEqual(seen[0]["input"], "こんにちは")
        finally:
            server.shutdown()
            server.server_close()

    def test_port_out_of_range_is_rejected_before_audio_and_zero_serves(self):
        serve = ["tts", "serve", "--duration", "0.1", "--seconds", "0.01", "--port"]
        with tempfile.TemporaryDirectory() as folder:
            missing = str(Path(folder) / "missing.wav")
            for port in ("-1", "65536"):
                with self.subTest(port=port):
                    code, out, err = _run([*serve, port, "--wav", missing])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--port", err)
        code, out, _ = _run([*serve, "0"])
        self.assertEqual(code, output.OK)
        self.assertIn("serving http://127.0.0.1:", out)

    def test_a_port_that_another_server_uses_is_refused(self):
        # On Windows the second one also started, and the requests went on to the first.
        for first in (tts.make_server(b"", 0, print).socket, FakeSpeechServer(Script(["a"], [])).listener):
            with first:
                port = str(first.getsockname()[1])
                for name in ("tts", "asr"):
                    with self.subTest(name, first=type(first).__name__):
                        code, out, err = _run([name, "serve", "--duration", "0.1", "--port", port])
                        self.assertEqual((code, out), (output.FAILED, ""))
                        self.assertIn("Error: ", err)  # Windows: OSError or PermissionError

    def test_ctrl_c_leaves_no_request_out_of_the_output(self):
        with mock.patch.object(tts, "make_server") as make, mock.patch.object(tts.time, "sleep") as sleep:
            make.return_value.server_port = 1234

            def tick(seconds):
                make.call_args.args[2]({"input": f"wait {sleep.call_count}"})
                if sleep.call_count == 2:
                    raise KeyboardInterrupt

            sleep.side_effect = tick
            make.return_value.server_close.side_effect = lambda: make.call_args.args[2]({"input": "while stopping"})
            code, out, _ = _run(["tts", "serve", "--seconds", "0", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertEqual([json.loads(line)["input"] for line in out.splitlines()[1:]], ["wait 1", "wait 2", "while stopping"])

    def exchange(self, request: bytes, *, reset: bool = False, on_request=print) -> tuple[bytes, str]:
        """What the server answers to these bytes, and what it has written to stderr once it is done with the connection."""
        server = tts.make_server(b"\0" * 9600, 0, on_request)
        done, close = threading.Event(), server.shutdown_request

        def closed(connection):
            close(connection)
            done.set()

        server.shutdown_request = closed
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        answer = b""
        with contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as client:
                    client.sendall(request)
                    if reset:  # as when the app is killed, or stops reading
                        answer = client.recv(1)
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
                    else:
                        client.shutdown(socket.SHUT_WR)
                        while part := client.recv(65536):
                            answer += part
                self.assertTrue(done.wait(5), "the server is still busy with the connection")
            finally:
                server.shutdown()
                server.server_close()
        return answer, err.getvalue()

    def test_a_request_it_cannot_use_is_refused_and_named(self):
        def post(body, path="/v1/audio/speech", length=None):
            return b"POST %s HTTP/1.1\r\nContent-Length: %s\r\n\r\n%s" % (path.encode(), str(len(body) if length is None else length).encode(), body)

        speech = b'{"input": "a", "response_format": "pcm"}'
        for name, request, why in (
                ("cut short", post(speech[:-5]), "JSON"),
                ("not UTF-8", post('{"input": "日本"}'.encode("cp932")), "JSON"),
                ("a list", post(b"[]"), "JSON object"),
                ("no body", post(b""), "response_format"),
                ("another format", post(speech.replace(b"pcm", b"wav")), "'wav'"),
                ("another path", post(speech, path="/v1/speech"), "/v1/speech"),
                ("a length in letters", post(speech, length="abc"), "'abc'"),
                ("a length below 0", post(speech, length=-1), "'-1'")):
            with self.subTest(name):
                seen = []
                answer, err = self.exchange(request, on_request=seen.append)
                self.assertEqual(answer.split(b"\r\n")[0], b"HTTP/1.1 400 Bad Request")
                self.assertEqual(answer.count(b"HTTP/1.1"), 1, "the rest of a refused body is not a request")
                self.assertIn(why, json.loads(answer.partition(b"\r\n\r\n")[2])["error"])
                self.assertRegex(err, r"\Asergulath: refused a request: .*\n\Z")
                self.assertIn(why, err)
                self.assertEqual(seen, [])

    def test_a_refused_request_leaves_the_connection_open(self):
        bad, good = b"[]", b'{"input": "a", "response_format": "pcm"}'
        seen = []
        answer, _ = self.exchange(b"".join(b"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
                                           for body in (bad, good)), on_request=seen.append)
        self.assertEqual([part[:3] for part in answer.split(b"HTTP/1.1 ")[1:]], [b"400", b"200"])
        self.assertEqual([request["input"] for request in seen], ["a"])

    def test_an_app_that_goes_away_is_no_error(self):
        answer, err = self.exchange(b"GET /health HTTP/1.1\r\n\r\n", reset=True)
        self.assertEqual((answer, err), (b"H", ""))

    def test_any_other_error_is_still_shown(self):
        def fail(request):
            raise RuntimeError("a bug of its own")

        body = b'{"response_format": "pcm"}'
        _, err = self.exchange(b"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body), on_request=fail)
        self.assertIn("RuntimeError: a bug of its own", err)

    def test_a_port_can_be_served_again_at_once(self):
        port = 0
        for _ in range(2):
            server = tts.make_server(b"", port, print)
            port = server.server_port
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                    client.sendall(b"GET /health HTTP/1.1\r\nConnection: close\r\n\r\n")
                    while client.recv(4096):  # to the end: the side that closes first keeps the port for a while
                        pass
            finally:
                server.shutdown()
                server.server_close()

    def test_empty_wav_path_does_not_serve_a_tone(self):
        code, out, err = _run(["tts", "serve", "--wav", "", "--duration", "0.1"])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--wav", err)
        with mock.patch.object(tts.host, "WINDOWS", True), mock.patch.object(tts, "read_wav") as read:
            code, out, err = _run(["tts", "serve", "--wav", "   ", "--duration", "0.1"])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--wav", err)
        read.assert_not_called()

    def test_nonfinite_or_negative_tone_seconds_are_rejected(self):
        for seconds in ("nan", "inf", "-inf", "-1", "-0.01"):
            with self.subTest(seconds=seconds):
                code, out, err = _run(["tts", "serve", "--duration", "0.1", f"--seconds={seconds}"])
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("--seconds", err)

    def test_tone_seconds_above_the_limit_are_rejected_and_the_limit_is_accepted(self):
        with mock.patch.object(tts, "tone", return_value=b"") as make_tone:
            for seconds in ("300.01", "1000000", "1e9"):
                with self.subTest(rejected=seconds):
                    code, out, err = _run(["tts", "serve", "--duration", "0.05", f"--seconds={seconds}"])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn("--seconds", err)
                    make_tone.assert_not_called()
            code, out, err = _run(["tts", "serve", "--duration", "0.05", "--seconds=300"])
            self.assertEqual(code, output.OK, err)
            self.assertIn("serving http://127.0.0.1:", out)
            make_tone.assert_called_once_with(300.0)

    def test_oversized_post_body_is_refused_without_reading_it(self):
        for claimed in (tts.MAX_BODY_BYTES + 1, 10**9):
            with self.subTest(claimed=claimed):
                raw = f"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: {claimed}\r\n\r\n".encode()
                answer, err = self.exchange(raw)
                self.assertTrue(answer.startswith(b"HTTP/1.1 400 "), answer)
                self.assertIn("refused a request:", err)
                self.assertIn(str(tts.MAX_BODY_BYTES), err)
        # Keep the client socket open to prove the server closes it rather than waiting for the unread body.
        server = tts.make_server(b"", 0, lambda _: None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as sock:
            sock.settimeout(2)
            sock.sendall(f"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: {tts.MAX_BODY_BYTES + 1}\r\n\r\n".encode())
            chunks = []
            while chunk := sock.recv(4096):
                chunks.append(chunk)
            self.assertTrue(b"".join(chunks).startswith(b"HTTP/1.1 400 "))
        prefix = b'{"response_format":"pcm","input":"'
        body = prefix + b"a" * (tts.MAX_BODY_BYTES - len(prefix) - 2) + b'"}'
        self.assertEqual(len(body), tts.MAX_BODY_BYTES)
        answer, err = self.exchange(f"POST /v1/audio/speech HTTP/1.1\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body,
                                    on_request=lambda _: None)
        self.assertTrue(answer.startswith(b"HTTP/1.1 200 "), answer)
        self.assertEqual(err, "")

    def test_invalid_duration_is_rejected_before_audio_and_zero_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            serve = ["tts", "serve", "--wav", str(Path(folder) / "missing.wav")]
            for duration in ("-1", "nan", "inf", "-inf", "1e999"):
                with self.subTest(duration=duration):
                    code, out, err = _run([*serve, f"--duration={duration}"])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn("--duration", err)
            code, _, err = _run([*serve, "--duration=0"])
            self.assertEqual(code, output.FAILED)
            self.assertIn("missing.wav", err)

    def test_truncated_wav_is_rejected_before_serving_and_a_complete_one_serves(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "speech.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, 48000, 0, "NONE", "NONE"))
                wav.writeframes(bytes(960))
            complete = path.read_bytes()
            serve = ["tts", "serve", "--duration", "0.1", "--wav", str(path)]
            for missing in (1, 2, 960):
                with self.subTest(missing=missing):
                    path.write_bytes(complete[:-missing])
                    code, out, err = _run(serve)
                    self.assertEqual((code, out), (output.FAILED, ""), err)
            path.write_bytes(complete)
            code, out, err = _run(serve)
            self.assertEqual(code, output.OK, err)
            self.assertIn("serving http://127.0.0.1:", out)


class AudioLevelTest(unittest.TestCase):
    device = audio.Device(1, "Cable", "output", 1, 1000)

    def test_threshold_is_strict_and_minimum_counts_separate_bursts(self):
        raw = array.array("h", [16384] * 40 + [0] * 20 + [16384] * 20).tobytes()
        level = audio.level_of(self.device, raw, 0.08, -7, 60, None)
        self.assertEqual((level.active_ms, level.longest_active_ms, level.sound), (60, 40, True))
        self.assertFalse(audio.level_of(self.device, raw, 0.08, -7, 61, None).sound)
        self.assertEqual(audio.level_of(self.device, raw, 0.08, -6, 1, None).active_ms, 0)

    def test_wav_preserves_delivered_stereo_but_metrics_include_missing_time(self):
        device = audio.Device(1, "Cable", "output", 2, 1000)
        raw = array.array("h", [-32768, 0] * 20).tobytes()
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new" / "capture.wav"
        level = audio.level_of(device, raw, 0.04, -50, 20, path)
        self.assertEqual((level.frames, level.rms_dbfs, level.peak_dbfs), ([-3.0, -120.0], -6.0, 0.0))
        with wave.open(str(path)) as wav:
            self.assertEqual(wav.getparams()[:4], (2, 2, 1000, 20))
            self.assertEqual(wav.readframes(20), raw)

    def test_exact_name_wins_and_ambiguous_playback_is_rejected(self):
        other = audio.Device(2, "Cable Two", "output", 1, 1000)
        found = [other, self.device]
        self.assertIs(audio.find("CABLE", found=found), self.device)
        with self.assertRaisesRegex(ValueError, "several devices"):
            audio.find("cab", found=found)

    def test_windows_space_only_save_path_is_refused_before_finding_device(self):
        with mock.patch.object(audio.host, "WINDOWS", True), mock.patch.object(audio, "find") as find:
            code, out, err = _run(["audio", "check", "--device", "Cable", "--save", "   "])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--save", err)
        find.assert_not_called()

    def test_a_name_that_fits_several_recording_devices_picks_none(self):
        """The first one listed is not the microphone the user agreed to."""
        mics = [audio.Device(2, "Mic A", "input", 1, 1000), audio.Device(3, "Mic B", "input", 1, 1000)]
        with self.assertRaisesRegex(ValueError, "several devices: Mic A, Mic B$"):
            audio.find("mic", True, mics)
        self.assertIs(audio.find("mic b", True, mics), mics[1])
        self.assertIs(audio.find("mic", True, mics[1:]), mics[1])
        with self.assertRaisesRegex(PermissionError, "--allow-input"):
            audio.find("mic", False, mics)
        self.assertIs(audio.find("c", True, [*mics, self.device]), self.device)  # a playback device still goes first

    def test_devices_of_one_name_are_told_apart_by_their_own_names(self):
        for kind in ("input", "output"):
            with self.subTest(kind=kind):
                twins = [audio.Device(i, "USB Audio", kind, 1, 1000, f"usb.{i}", f"usb.{i}") for i in (1, 2)]
                with self.assertRaisesRegex(ValueError, r"several devices: USB Audio \(usb\.1\), USB Audio \(usb\.2\)$"):
                    audio.find("USB Audio", True, twins)
                self.assertIs(audio.find("usb.2", True, twins), twins[1])

    def test_empty_name_is_rejected_before_device_lookup_and_whitespace_still_matches(self):
        spaced = audio.Device(2, "Cable Two", "output", 1, 1000)
        with mock.patch.object(audio, "devices", return_value=[self.device]) as devices:
            with self.assertRaisesRegex(ValueError, "empty"):
                audio.find("")
            devices.assert_not_called()
            devices.return_value = [self.device, spaced]
            self.assertIs(audio.find(" "), spaced)


class AudioCommandTest(unittest.TestCase):
    def setUp(self):
        self.device = audio.Device(1, "Cable", "output", 1, 1000)
        self.devices = self.enterContext(mock.patch.object(audio, "devices", return_value=[self.device]))
        self.check = self.enterContext(mock.patch.object(audio, "check"))

    def test_no_match_or_no_consent_never_records(self):
        self.devices.return_value = [audio.Device(2, "Mic", "input", 1, 1000)]
        for name, reason in [("Mic", "--allow-input"), ("unknown", "no audio device")]:
            code, out, err = _run(["audio", "check", "--device", name])
            self.assertEqual((code, out), (output.USAGE, ""))
            self.assertIn(reason, err)
        self.check.assert_not_called()

    def test_negative_seconds_are_rejected_before_device_lookup(self):
        check = ["audio", "check", "--device", "Cable", "--expect", "silence"]
        self.check.return_value = audio.level_of(self.device, b"", 0, -50, 300, None)
        code, out, err = _run([*check, "--seconds=-0.01"])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--seconds", err)
        self.devices.assert_not_called()
        code, _, err = _run([*check, "--seconds=0", "--", sys.executable])
        self.assertEqual(code, output.OK, err)

    def test_listening_for_less_than_a_sound_takes_is_rejected_before_device_lookup(self):
        """`--seconds 0.2 --expect silence` passed whatever was playing: sound is 300 ms by default."""
        self.check.side_effect = lambda device, seconds, threshold, min_active, *_: audio.level_of(
            device, array.array("h", [-32768, 32767] * round(seconds * 500)).tobytes(), seconds, threshold, min_active, None)
        check = ["audio", "check", "--device", "Cable"]
        for options in (["--seconds=0.299"], ["--seconds=0"], ["--seconds=2.299", "--min-active=2300"]):
            for expect in ("sound", "silence"):
                with self.subTest(options=options, expect=expect):
                    code, out, err = _run([*check, *options, "--expect", expect])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn("--min-active", err)
                    self.devices.assert_not_called()
        for options in (["--seconds=0.3"], ["--seconds=2.3", "--min-active=2300"], ["--seconds=0", "--min-active=0"]):
            with self.subTest(options=options):
                code, _, err = _run([*check, *options])
                self.assertEqual(code, output.OK, err)

    def test_nonfinite_options_are_rejected_before_device_lookup(self):
        self.devices.side_effect = RuntimeError("device lookup reached")
        for option in ("--seconds", "--threshold"):
            for value in ("nan", "inf", "-inf", "1e999"):
                with self.subTest(option=option, value=value):
                    code, out, err = _run(["audio", "check", "--device", "Cable", f"{option}={value}"])
                    self.assertEqual((code, out), (output.USAGE, ""), err)
                    self.assertIn(option, err)

    def test_a_threshold_that_no_or_every_sound_exceeds_is_rejected_before_device_lookup(self):
        """`--threshold 50 --expect silence` passed whatever was playing."""
        for value in ("50", "0", "-0.0", "-120.1", "-200"):
            with self.subTest(value=value):
                code, out, err = _run(["audio", "check", "--device", "Cable", f"--threshold={value}"])
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("--threshold", err)
                self.devices.assert_not_called()

    def test_any_accepted_threshold_tells_the_loudest_sound_from_silence(self):
        loudest, nothing = array.array("h", [-32768, 32767] * 500).tobytes(), bytes(2000)
        for value in ("-120", "-50", "-0.1"):
            for raw, heard in ((loudest, "sound"), (nothing, "silence")):
                with self.subTest(value=value, heard=heard):
                    self.check.side_effect = lambda device, seconds, threshold, min_active, *_: audio.level_of(
                        device, raw, 1, threshold, min_active, None)
                    code, _, err = _run(["audio", "check", "--device", "Cable", f"--threshold={value}", "--expect", heard])
                    self.assertEqual(code, output.OK, err)

    def test_negative_min_active_is_rejected_before_device_lookup_and_zero_is_not(self):
        self.check.side_effect = lambda device, seconds, threshold, min_active, *_: audio.level_of(
            device, b"", seconds, threshold, min_active, None)
        check = ["audio", "check", "--device", "Cable"]
        for value in ("-1", "-300"):
            with self.subTest(value=value):
                code, out, err = _run([*check, f"--min-active={value}"])
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("--min-active", err)
                self.devices.assert_not_called()
        code, out, err = _run([*check, "--min-active=0"])
        self.assertEqual(code, output.OK, err)
        self.assertIn(": sound;", out)

    def test_empty_save_path_is_rejected_before_device_lookup(self):
        self.check.return_value = audio.level_of(self.device, b"", 1, -50, 300, None)
        code, out, err = _run(["audio", "check", "--device", "Cable", "--save", "", "--expect", "silence"])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--save", err)
        self.devices.assert_not_called()
        self.check.assert_not_called()

    def test_during_command_is_deferred_until_recording_and_uses_the_same_python(self):
        self.check.return_value = audio.level_of(self.device, b"", 1, -50, 300, None)
        with mock.patch.object(audio.host, "run_within", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            code, _, _ = _run(["audio", "check", "--device", "Cable", "--", "sergulath", "profiles"])
            self.assertEqual(code, output.NOT_MET)
            run.assert_not_called()
            during = self.check.call_args.args[-1]
            during()
            run.assert_called_once()
            self.assertEqual(run.call_args.args, ([sys.executable, "-m", "sergulath", "profiles"],))

    def test_a_command_that_cannot_start_is_refused_before_listening(self):
        check = ["audio", "check", "--device", "Cable", "--expect", "silence", "--"]
        for name, command, reason in (
                ("no such program", ["no-such-program"], "found no program 'no-such-program'"),
                ("a folder", [str(Path(__file__).parent)], "found no program"),
                ("a typo", ["sergulath", "overlay", "pres"], "invalid choice: 'pres'"),
                ("a missing option", ["sergulath", "overlay", "press"], "required: --overlay"),
                ("a typo after its own dashes", ["sergulath", "hmd", "run", "--", "sergulath", "overlai"], "invalid choice: 'overlai'")):
            with self.subTest(name):
                code, out, err = _run([*check, *command])
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertRegex(err, f"the command after -- cannot start, so nothing was checked: .*{reason}")
                self.devices.assert_not_called()
                self.check.assert_not_called()

    def test_the_help_of_a_command_does_not_pass_the_check(self):
        """It starts, and exit 0 here means that what was heard is what was expected."""
        self.check.return_value = audio.level_of(self.device, b"", 1, -50, 300, None)
        code, out, _ = _run(["audio", "check", "--device", "Cable", "--", "sergulath", "overlay", "--help"])
        self.assertEqual(code, output.NOT_MET)
        self.assertNotIn("usage:", out)
        self.check.assert_called_once()

    def test_a_failed_command_never_passes_the_check(self):
        """Silence proves nothing about the app when the command that should make it speak did not work."""
        tone = array.array("h", [16384] * 1000).tobytes()
        for heard, raw in (("silence", b""), ("sound", tone)):
            def listen(device, *args):
                args[-1]()
                return audio.level_of(device, raw, 1, -50, 300, None)

            self.check.side_effect = listen
            check = ["audio", "check", "--device", "Cable", "--expect", heard, "--", sys.executable, "-c"]
            for name, script, reason in (
                    ("last line of stderr", "import sys; print('data'); sys.exit('looking\\nno field x')", "exited 1.*: no field x"),
                    ("stdout when stderr is empty", "print('not here'); raise SystemExit(3)", "exited 3.*: not here"),
                    ("silent", "raise SystemExit(4)", "exited 4")):
                with self.subTest(name, heard=heard):
                    code, out, err = _run([*check, script])
                    self.assertEqual((code, out), (output.FAILED, ""), err)
                    self.assertRegex(err, reason)
                    self.assertEqual(len(err.splitlines()), 1, err)
            with self.subTest("works", heard=heard):
                code, out, err = _run([*check, "print('sent')"])
                self.assertEqual((code, err), (output.OK, ""))
                self.assertIn(f": {heard};", out)

    def test_listing_reports_device_metadata_without_recording(self):
        code, out, _ = _run(["audio", "devices", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertEqual(json.loads(out), {"name": "Cable", "kind": "output", "index": 1, "rate": 1000, "channels": 1})
        self.check.assert_not_called()

    def test_heard_and_expected_determine_exit_code(self):
        self.check.return_value = audio.level_of(self.device, b"", 1, -50, 300, None)
        for expected, status in [("sound", output.NOT_MET), ("silence", output.OK)]:
            code, out, _ = _run(["audio", "check", "--device", "Cable", "--expect", expected, "--format", "json"])
            record = json.loads(out)
            self.assertEqual((code, record["heard"], record["expected"]), (status, "silence", expected))
            self.assertNotIn("frames", record)


class BackendTest(unittest.TestCase):
    def test_parec_pipes_close_on_success_and_callback_failure(self):
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        for fail in (False, True):
            with self.subTest(fail=fail):
                # Keep a reference so garbage collection cannot hide an unclosed pipe.
                command = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes(40))"]
                proc = self.enterContext(subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                with mock.patch.object(audio, "_pulse_tool", return_value="parec"), \
                        mock.patch.object(subprocess, "Popen", return_value=proc):
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "callback failed"):
                            audio._record_pulse(device, 0.02, during=mock.Mock(side_effect=RuntimeError("callback failed")))
                    else:
                        self.assertEqual(audio._record_pulse(device, 0.02), (bytes(40), 0.02))
                self.assertTrue(proc.stdout.closed)
                self.assertTrue(proc.stderr.closed)
                self.assertIsNotNone(proc.returncode)

    def test_a_recording_that_stops_early_is_not_silence(self):
        """parec delivers silence too, so missing audio was never heard. The rate gives 40 bytes for 0.02 s."""
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        write = "import sys, time; sys.stdout.buffer.write(bytes(38)); sys.stdout.flush(); "
        for name, script, reason in (("dies", write + "sys.exit('banner\\nConnection terminated')", ": banner; Connection terminated$"),
                                     ("ends", write, "$"), ("stalls", write + "time.sleep(60)", "$")):
            with self.subTest(name):
                proc = self.enterContext(subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                # Once the first data is there, do not wait long for the rest from one that stalls.
                during = mock.Mock(side_effect=lambda: setattr(audio, "LATE_S", 0.1) if name == "stalls" else None)
                with mock.patch.object(audio, "_pulse_tool", return_value="parec"), \
                        mock.patch.object(audio.host, "WINDOWS", False), mock.patch.object(audio.host, "LINUX", True), \
                        mock.patch.object(audio, "LATE_S", 5.0), mock.patch.object(subprocess, "Popen", return_value=proc), \
                        mock.patch.object(audio.time, "monotonic", return_value=10.0), \
                        self.assertRaisesRegex(RuntimeError, r"cable\.monitor stopped after 0\.019 of 0\.02 s" + reason):
                    audio.check(device, 0.02, during=during)
                during.assert_called_once_with()
                self.assertIsNotNone(proc.returncode)

    def test_parec_hears_what_follows_a_command_that_outlasts_the_seconds(self):
        """The stand-in for parec delivers in real time: silence, and a tone from 0.1 s after the command is done."""
        script = ("import array, pathlib, sys, time\n"
                  "tick = float(sys.argv[2])\n"
                  "started = time.monotonic()\n"
                  "written = 0\n"
                  "done = None\n"
                  "while True:\n"
                  "    now = time.monotonic()\n"
                  "    if done is None and pathlib.Path(sys.argv[1]).exists(): done = now\n"
                  "    target = max(20, int((now - started) * 1000))\n"
                  "    count = target - written\n"
                  "    if count > 0:\n"
                  "        loud = done is not None and now - done > 0.1\n"
                  "        sys.stdout.buffer.write(array.array('h', [16384 * loud] * count).tobytes())\n"
                  "        sys.stdout.buffer.flush()\n"
                  "        written += count\n"
                  "    time.sleep(tick)\n")
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        for tick in (0.02, 0.04):  # 0.04 s simulates Windows' coarse timer resolution
            with self.subTest(tick=tick), tempfile.TemporaryDirectory() as root:
                sent = Path(root) / "sent"

                def during(marker=sent):
                    time.sleep(0.8)
                    marker.touch()

                proc = self.enterContext(subprocess.Popen([sys.executable, "-c", script, str(sent), str(tick)],
                                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                with mock.patch.object(audio, "_pulse_tool", return_value="parec"), \
                        mock.patch.object(audio.host, "WINDOWS", False), mock.patch.object(audio.host, "LINUX", True), \
                        mock.patch.object(subprocess, "Popen", return_value=proc):
                    level = audio.check(device, 0.6, min_active_ms=200, during=during)
                self.assertTrue(level.sound, level)
                self.assertGreaterEqual(level.seconds, 1.4)
                self.assertLess(level.active_ms, 700)

    def test_without_a_command_the_seconds_are_those_asked_for(self):
        device = audio.Device(1, "Cable", "output", 1, 1000, "cable.monitor")
        command = [sys.executable, "-c", "import array, sys; sys.stdout.buffer.write(array.array('h', [16384] * 20 + [0] * 180).tobytes())"]
        proc = self.enterContext(subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        with mock.patch.object(audio, "_pulse_tool", return_value="parec"), \
                mock.patch.object(audio.host, "WINDOWS", False), mock.patch.object(audio.host, "LINUX", True), \
                mock.patch.object(subprocess, "Popen", return_value=proc):
            level = audio.check(device, 0.123)
        self.assertEqual((level.seconds, len(level.frames), level.active_ms), (0.123, 7, 20))

    def test_pactl_failure_reports_the_source_and_stderr(self):
        with mock.patch.object(audio.host, "WINDOWS", False), mock.patch.object(audio.host, "LINUX", True), \
                mock.patch.object(audio, "_pulse_tool", return_value="pactl"), mock.patch.object(subprocess, "run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 0, "[]"), subprocess.CompletedProcess([], 1, "", "offline")]
            with self.assertRaisesRegex(RuntimeError, "sources failed: offline"):
                audio.devices()

    def test_wasapi_ignores_other_apis_and_non_loopback_outputs(self):
        with mock.patch.object(audio.host, "WINDOWS", True), mock.patch.object(audio, "_pyaudio") as api:
            pa = api.return_value.PyAudio.return_value
            pa.get_host_api_info_by_type.return_value = {"index": 3}
            pa.get_device_count.return_value = 4
            pa.get_device_info_by_index.side_effect = [
                {"hostApi": 0}, {"hostApi": 3, "maxInputChannels": 0},
                dict(hostApi=3, name="Cable [Loopback]", isLoopbackDevice=True, maxInputChannels=2, defaultSampleRate=48000),
                dict(hostApi=3, name="Mic", maxInputChannels=1, defaultSampleRate=44100)]
            self.assertEqual(audio.devices(), [audio.Device(2, "Cable", "output", 2, 48000),
                                               audio.Device(3, "Mic", "input", 1, 44100)])
            pa.terminate.assert_called_once_with()

    def test_wasapi_callback_collects_audio_before_the_command_finishes(self):
        with mock.patch.object(audio.host, "WINDOWS", True), mock.patch.object(audio, "_pyaudio") as api, \
                mock.patch.object(audio, "time") as clock:
            clock.monotonic.side_effect = [0, 1]
            pa = api.return_value.PyAudio.return_value
            stream = pa.open.return_value

            def during():
                stream.start_stream.assert_called_once_with()
                pa.open.call_args.kwargs["stream_callback"](array.array("h", [16384] * 20).tobytes())

            level = audio.check(audio.Device(1, "Cable", "output", 1, 1000), 0.02, during=during)
            self.assertEqual(level.active_ms, 20)
            clock.sleep.assert_called_once_with(0.02)  # the command took 1 s: the seconds count from its end
            self.assertEqual(level.seconds, 1.02)
            stream.close.assert_called_once_with()
            pa.terminate.assert_called_once_with()

    def test_wasapi_stops_and_closes_stream_when_during_or_sleep_fails(self):
        device = audio.Device(1, "Cable", "output", 1, 1000)

        # Case 1: during() fails after start_stream() -> stop_stream, close, terminate all run in order.
        with self.subTest("during_fails"), mock.patch.object(audio.host, "WINDOWS", True), \
                mock.patch.object(audio, "_pyaudio") as api:
            events = []
            pa = api.return_value.PyAudio.return_value
            stream = pa.open.return_value
            stream.start_stream.side_effect = lambda: events.append("start")
            stream.stop_stream.side_effect = lambda: events.append("stop")
            stream.close.side_effect = lambda: events.append("close")
            pa.terminate.side_effect = lambda: events.append("terminate")

            with self.assertRaisesRegex(RuntimeError, "boom"):
                audio.check(device, 0.02, during=mock.Mock(side_effect=RuntimeError("boom")))
            self.assertEqual(events, ["start", "stop", "close", "terminate"])

        # Case 2: start_stream() fails -> close and terminate run, stop_stream is not called.
        with self.subTest("start_fails"), mock.patch.object(audio.host, "WINDOWS", True), \
                mock.patch.object(audio, "_pyaudio") as api:
            pa = api.return_value.PyAudio.return_value
            stream = pa.open.return_value
            stream.start_stream.side_effect = OSError("cannot start")

            with self.assertRaisesRegex(OSError, "cannot start"):
                audio.check(device, 0.02)
            stream.stop_stream.assert_not_called()
            stream.close.assert_called_once_with()
            pa.terminate.assert_called_once_with()

        # Case 3: stop_stream() fails -> close and terminate still run.
        with self.subTest("stop_fails"), mock.patch.object(audio.host, "WINDOWS", True), \
                mock.patch.object(audio, "_pyaudio") as api, mock.patch.object(audio, "time"):
            pa = api.return_value.PyAudio.return_value
            stream = pa.open.return_value
            stream.stop_stream.side_effect = OSError("cannot stop")

            with self.assertRaisesRegex(OSError, "cannot stop"):
                audio.check(device, 0.02)
            stream.close.assert_called_once_with()
            pa.terminate.assert_called_once_with()

        # Case 4: close() fails -> terminate still runs.
        with self.subTest("close_fails"), mock.patch.object(audio.host, "WINDOWS", True), \
                mock.patch.object(audio, "_pyaudio") as api, mock.patch.object(audio, "time"):
            pa = api.return_value.PyAudio.return_value
            stream = pa.open.return_value
            stream.close.side_effect = OSError("cannot close")

            with self.assertRaisesRegex(OSError, "cannot close"):
                audio.check(device, 0.02)
            stream.stop_stream.assert_called_once_with()
            pa.terminate.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
