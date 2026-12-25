"""The stand-in speech.cpp server, driven by a raw WebSocket client (no SteamVR, no app)."""

import base64
import io
import json
import os
import socket
import struct
import threading
import unittest
import urllib.request
from unittest import mock

from sergulath.commands import asr
from sergulath.core import fake_asr
from sergulath.core.fake_asr import FakeSpeechServer, Script, accept_key, frame, read_frame
from tests.test_cli import _run


def client_frame(payload: bytes, opcode: int = 0x1, final: bool = True) -> bytes:
    """A masked client frame."""
    mask = os.urandom(4)
    n = len(payload)
    head = bytes([0x80 * final | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def read_server_frame(sock):
    def exact(n):
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("the server closed the connection")
            data += chunk
        return data
    b0, b1 = exact(2)
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack(">H", exact(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", exact(8))[0]
    return json.loads(exact(n))


class FakeAsrTest(unittest.TestCase):
    def test_the_accept_key_is_rfc_6455s_example(self):
        self.assertEqual(accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        self.assertEqual(frame(b"x" * 200)[:4], bytes([0x81, 126, 0, 200]))

    def test_models_and_a_diarized_caption(self):
        script = Script(texts=["こんにちは。"], speakers=["B"], every_s=0.1)
        server = FakeSpeechServer(script)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            models = json.loads(urllib.request.urlopen(server.base_url + "/v1/models", timeout=5).read())
            self.assertEqual([m["speech"]["task"] for m in models["data"]], ["recognition", "diarization"])
            sock = socket.create_connection(("127.0.0.1", server.port), timeout=5)
            key = base64.b64encode(os.urandom(16)).decode()
            sock.sendall(("GET /v1/realtime?intent=transcription HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
                          f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += sock.recv(1)
            self.assertIn(accept_key(key).encode(), head)
            self.assertEqual(read_server_frame(sock)["type"], "session.created")
            sock.sendall(client_frame(json.dumps({"type": "session.update", "session": {"audio": {"input": {}}}}).encode()))
            # A large append, as an app sends audio (16-bit length frame).
            sock.sendall(client_frame(json.dumps({"type": "input_audio_buffer.append", "audio": "A" * 2000}).encode()))
            kinds = []
            while not kinds or kinds[-1]["type"] != "conversation.item.input_audio_transcription.completed":
                kinds.append(read_server_frame(sock))
            self.assertEqual(kinds[0]["type"], "session.updated")
            done = kinds[-1]
            self.assertEqual(done["transcript"], "こんにちは。")
            self.assertEqual(done["speakers"][0]["speaker"], "B")
            sock.close()
        finally:
            server.stop()


class ClientMessageTest(unittest.TestCase):
    """A message that the server cannot use costs the app neither its session nor the reason."""

    SETUP = {"type": "session.update", "session": {"audio": {"input": {"language": "ja"}}}}

    def _answers(self, *messages) -> tuple[list[dict], list[str]]:
        """What a session answers to the messages, up to the first caption, and the server's log.
        A tuple holds the frames of one message."""
        log = []
        server = FakeSpeechServer(Script(["one"], [], every_s=0), log=log.append)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.stop)
        with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
            sock.sendall(b"GET /v1/realtime HTTP/1.1\r\nSec-WebSocket-Key: a\r\n\r\n")
            head = b""
            while b"\r\n\r\n" not in head:
                head += sock.recv(1)
            for message in messages:
                if not isinstance(message, tuple):
                    message = (client_frame(message if isinstance(message, bytes) else json.dumps(message).encode()),)
                sock.sendall(b"".join(message))
            answers = []
            while not answers or not answers[-1]["type"].endswith(".completed"):
                answers.append(read_server_frame(sock))
        return answers, log

    def test_a_message_that_cannot_be_read_is_named_and_the_session_goes_on(self):
        for message, reason in (
            (b'{"type":', "Expecting value"), (b"\xff", "decode"), ([1], "not a JSON object"), ("hello", "not a JSON object"),
            ({"type": "session.update", "session": "x"}, "session is not"),
            ({"type": "session.update", "session": {"audio": [1]}}, "audio is not"),
            ({"type": "session.update", "session": {"audio": {"input": 7}}}, "input is not"),
        ):
            with self.subTest(message=message):
                answers, log = self._answers(message, self.SETUP)
                self.assertEqual([a["type"] for a in answers][:2], ["session.created", "session.updated"])
                self.assertEqual(answers[1]["session"], {"audio": {"input": {"language": "ja", "diarization": None}}})
                line, = [entry for entry in log if "cannot read" in entry]
                self.assertIn(reason, line)

    def test_a_null_stands_for_a_part_that_is_left_out(self):
        for session in (None, {"audio": None}, {"audio": {"input": None}}):
            with self.subTest(session=session):
                answers, log = self._answers({"type": "session.update", "session": session})
                self.assertEqual(answers[1]["session"], {"audio": {"input": {"diarization": None}}})
                self.assertFalse([entry for entry in log if "cannot read" in entry])

    def test_a_type_without_an_answer_is_named_once_and_audio_never(self):
        audio = {"type": "input_audio_buffer.append", "audio": "AAAA"}
        _, log = self._answers(audio, {"type": "session.updaet"}, {"type": "session.updaet"}, {}, self.SETUP)
        self.assertEqual([entry for entry in log if "no answer" in entry],
                         ["no answer to a message of the type 'session.updaet'", "no answer to a message of the type None"])

    def test_a_message_split_into_frames_is_read_as_one(self):  # Chromium splits a large one
        setup = {"type": "session.update", "session": {"audio": {"input": {"language": "日本語"}}}}
        whole = json.dumps(setup, ensure_ascii=False).encode()
        inside = whole.index("本".encode()) + 1  # in the middle of a character
        ping = client_frame(b'{"type": "pong"}', 0x9)  # comes back as it is
        for name, cuts, between in (("two", [inside], b""), ("three", [1, inside], b""), ("an empty last one", [len(whole)], b""),
                                    ("a ping in between", [1, inside], ping)):
            with self.subTest(frames=name):
                parts = [whole[a:b] for a, b in zip([0, *cuts], [*cuts, len(whole)])]
                frames = [client_frame(part, 0x0 if i else 0x1, i == len(parts) - 1) for i, part in enumerate(parts)]
                answers, log = self._answers((between.join(frames),))
                kinds = [a["type"] for a in answers if a["type"] != "pong"]
                self.assertEqual(kinds[:2], ["session.created", "session.updated"])
                self.assertEqual(len(answers) - len(kinds), 2 if between else 0)
                updated, = [a for a in answers if a["type"] == "session.updated"]
                self.assertEqual(updated["session"]["audio"]["input"]["language"], "日本語")
                self.assertFalse([entry for entry in log if "cannot read" in entry])

    def test_split_audio_is_not_called_unreadable(self):
        audio = json.dumps({"type": "input_audio_buffer.append", "audio": "A" * 90000}).encode()
        answers, log = self._answers((client_frame(audio[:65000], final=False), client_frame(audio[65000:], 0x0)), self.SETUP)
        self.assertEqual([a["type"] for a in answers][:2], ["session.created", "session.updated"])
        self.assertFalse([entry for entry in log if "cannot read" in entry or "no answer" in entry])

    def test_the_rest_of_a_binary_message_is_not_taken_for_text(self):
        setup = json.dumps(self.SETUP).encode()
        answers, log = self._answers((client_frame(b"\0", 0x2, final=False), client_frame(setup, 0x0)), self.SETUP)
        self.assertEqual([a["type"] for a in answers].count("session.updated"), 1)
        self.assertFalse([entry for entry in log if "cannot read" in entry])

    def test_oversized_http_header_is_refused_with_431(self):
        log = []
        server = FakeSpeechServer(Script(["one"], [], every_s=0), log=log.append)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.stop)
        for kind, raw in (
                ("unterminated", b"GET /v1/models HTTP/1.1\r\nX-Pad: " + b"A" * (fake_asr.MAX_HEADER_BYTES + 1)),
                ("terminated", b"GET /v1/models HTTP/1.1\r\nX-Pad: " + b"A" * (fake_asr.MAX_HEADER_BYTES + 1) + b"\r\n\r\n"),
        ):
            with self.subTest(kind=kind), socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
                sock.settimeout(2)
                sock.sendall(raw)
                answer = sock.recv(4096)
                self.assertTrue(answer.startswith(b"HTTP/1.1 431 "), answer)
        self.assertTrue(any("headers exceed" in entry for entry in log), log)
        models = json.loads(urllib.request.urlopen(server.base_url + "/v1/models", timeout=5).read())
        self.assertIn("data", models)

    def test_oversized_websocket_frame_and_fragmented_message_close_with_1009(self):
        limit = 256
        log = []
        server = FakeSpeechServer(Script(["one"], [], every_s=0), log=log.append)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.stop)
        cases = (
            ("single frame above limit",
             bytes([0x81, 0x80 | 127]) + struct.pack(">Q", 100 * 1024 * 1024) + b"\x00\x00\x00\x00",
             "frame is"),
            ("fragmented message above limit",
             client_frame(b"a" * 150, 0x1, final=False) + client_frame(b"b" * 150, 0x0, final=True),
             "message is"),
        )
        with mock.patch.object(fake_asr, "MAX_MESSAGE_BYTES", limit):
            for name, wire, expected in cases:
                with self.subTest(name=name), socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
                    sock.settimeout(2)
                    sock.sendall(b"GET /v1/realtime HTTP/1.1\r\nSec-WebSocket-Key: a\r\n\r\n")
                    head = b""
                    while b"\r\n\r\n" not in head:
                        head += sock.recv(1)
                    self.assertEqual(read_server_frame(sock)["type"], "session.created")
                    sock.sendall(wire)
                    raw = b""
                    while len(raw) < 4:
                        chunk = sock.recv(4 - len(raw))
                        self.assertTrue(chunk, "closed before sending WebSocket close frame")
                        raw += chunk
                    self.assertEqual(raw[0] & 0x0F, 0x8)
                    self.assertEqual(raw[1] & 0x7F, 2)
                    self.assertEqual(struct.unpack(">H", raw[2:4])[0], 1009)
                self.assertTrue(any(expected in entry for entry in log), log)
            # At the exact limit, a message still goes through.
            prefix = b'{"type":"input_audio_buffer.append","audio":"'
            exact = prefix + b"A" * (limit - len(prefix) - 2) + b'"}'
            self.assertEqual(len(exact), limit)
            answers, exact_log = self._answers(exact, self.SETUP)
            self.assertEqual([a["type"] for a in answers][:2], ["session.created", "session.updated"])
            self.assertFalse([e for e in exact_log if "closed session:" in e])


class FramingTest(unittest.TestCase):
    def test_masked_and_unmasked_length_boundaries(self):
        for size, header in [(0, b"\x00"), (125, b"\x7d"), (126, b"\x7e\x00\x7e"),
                             (65535, b"\x7e\xff\xff"), (65536, b"\x7f" + struct.pack(">Q", 65536))]:
            with self.subTest(size=size):
                payload = b"x" * size
                self.assertEqual(frame(payload), b"\x81" + header + payload)
                for wire in [client_frame(payload), frame(payload)]:
                    sock = mock.Mock(recv=io.BytesIO(wire).read)
                    self.assertEqual(read_frame(sock), (True, 1, payload))

    def test_eof_in_length_mask_or_payload_is_a_connection_error(self):
        for wire in [b"\x81\x7e\0", b"\x81\x80xx", client_frame(b"hi")[:-1]]:
            with self.subTest(wire=wire), self.assertRaises(ConnectionError):
                read_frame(mock.Mock(recv=io.BytesIO(wire).read))

    def test_partial_reads_reassemble_a_ping(self):
        sock = mock.Mock()
        sock.recv.side_effect = [b"\x89", b"\x03", b"a", b"bc"]
        self.assertEqual(read_frame(sock), (True, 9, b"abc"))

    def test_completed_message_resets_reassembly_buffer_and_ignores_stray_continuation(self):
        wire = (
            client_frame(b"first", opcode=0x1, final=True)
            + client_frame(b"stray", opcode=0x0, final=True)
            + client_frame(b"second", opcode=0x1, final=True)
        )
        sock = mock.Mock(recv=io.BytesIO(wire).read)
        stream = fake_asr.messages(sock)
        self.assertEqual(next(stream), (0x1, b"first"))
        self.assertEqual(next(stream), (0x1, b"second"))

    def test_completed_message_size_does_not_count_against_stray_continuation(self):
        wire = (
            client_frame(b"a" * 80, opcode=0x1, final=True)
            + client_frame(b"b" * 40, opcode=0x0, final=True)
            + client_frame(b"ok", opcode=0x1, final=True)
        )
        sock = mock.Mock(recv=io.BytesIO(wire).read)
        with mock.patch.object(fake_asr, "MAX_MESSAGE_BYTES", 100):
            stream = fake_asr.messages(sock)
            self.assertEqual(next(stream), (0x1, b"a" * 80))
            self.assertEqual(next(stream), (0x1, b"ok"))


class ScriptTest(unittest.TestCase):
    def test_speakers_and_text_cycle_independently(self):
        script = Script(["one", "two"], ["A", "B", "C"])
        text, speakers = script.utterance(4)
        self.assertEqual((text, speakers), ("one", [{"speaker": "B", "start_ms": 0, "end_ms": 1500}]))

    def test_no_diarization_omits_the_model_and_speaker_labels(self):
        script = Script(["hello"], [], model="custom", language="en")
        self.assertEqual(script.utterance(0), ("hello", None))
        model, = script.models()["data"]
        self.assertEqual((model["id"], model["speech"]["languages"]), ("custom", ["en"]))

    def test_serve_rejects_invalid_utterance_interval(self):
        for every in ["-1", "nan", "inf", "-inf", "1e999"]:
            with self.subTest(every=every):
                code, out, err = _run(["asr", "serve", f"--every={every}", "--duration", "0.1"])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--every", err)

    def test_serve_rejects_invalid_duration(self):
        for duration in ["-1", "nan", "inf", "-inf", "1e999"]:
            with self.subTest(duration=duration), mock.patch.object(asr.time, "sleep", side_effect=KeyboardInterrupt):
                code, out, err = _run(["asr", "serve", f"--duration={duration}"])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--duration", err)

    def test_serve_rejects_an_empty_model(self):
        for model in [["--model", ""], ["--model="], ["--model", "   "], ["--model", "\t"], ["--model", "\u3000"]]:
            with self.subTest(model=model):
                code, out, err = _run(["asr", "serve", *model, "--duration", "0.1"])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--model", err)

    def test_serve_rejects_blank_text_or_speaker(self):
        for flag in ("--text", "--speaker"):
            for value in ("", "   ", "\t", "\u3000"):
                for extra in ([], ["--text", "hello"] if flag == "--text" else ["--speaker", "A"]):
                    argv = ["asr", "serve", *extra, flag, value, "--duration", "0.1"]
                    with self.subTest(argv=argv), mock.patch.object(asr, "FakeSpeechServer") as server:
                        code, out, err = _run(argv)
                        self.assertEqual(code, 2)
                        self.assertEqual(out, "")
                        self.assertIn(flag, err)
                        server.assert_not_called()

    def test_timed_server_reports_new_utterances_once_then_stops(self):
        with mock.patch.object(asr, "FakeSpeechServer") as server, mock.patch.object(asr, "threading"), \
                mock.patch.object(asr, "time") as clock:
            server.return_value.base_url = "http://127.0.0.1:1234"
            clock.monotonic.side_effect = [0, 0, 0.2, 0.4]
            sent = {"time": "00:00:00", "text": "hello", "speakers": None}

            def tick(seconds):
                script = server.call_args.args[0]
                if not script.sent:
                    script.sent.append(sent)

            clock.sleep.side_effect = tick
            code, out, _ = _run(["asr", "serve", "--duration", "0.4", "--no-diarization", "--format", "json"])
            self.assertEqual(code, 0)
            start, message = map(json.loads, out.splitlines())
            self.assertEqual(start["speakers"], [])
            self.assertEqual(message, sent)
            server.return_value.stop.assert_called_once_with()

    def test_ctrl_c_leaves_no_utterance_out_of_the_output(self):
        def caption(text):
            return {"time": "00:00:00", "text": text, "speakers": None}

        with mock.patch.object(asr, "FakeSpeechServer") as server, mock.patch.object(asr.time, "sleep") as sleep:
            server.return_value.base_url = "http://127.0.0.1:1234"

            def tick(seconds):
                sent = server.call_args.args[0].sent
                sent.append(caption(f"wait {sleep.call_count}"))
                if sleep.call_count == 2:
                    raise KeyboardInterrupt

            sleep.side_effect = tick
            server.return_value.stop.side_effect = lambda: server.call_args.args[0].sent.append(caption("while stopping"))
            code, out, _ = _run(["asr", "serve", "--no-diarization", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(line)["text"] for line in out.splitlines()[1:]], ["wait 1", "wait 2", "while stopping"])

    def test_nothing_is_said_after_the_stop(self):
        script = Script(["late"], [])
        server = FakeSpeechServer(script)
        reads, waiting, stopped = [], threading.Event(), threading.Event()

        def read(sock):
            reads.append(sock)
            if len(reads) == 2:  # the session is set up, and the server waits for the next message
                waiting.set()
            return read_frame(sock)

        with mock.patch.object(fake_asr, "read_frame", read), \
                mock.patch.object(fake_asr.time, "sleep", lambda seconds: stopped.wait(5)):  # the time to the first utterance
            threading.Thread(target=server.serve_forever, daemon=True).start()
            with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
                answer = b""
                sock.sendall(b"GET /v1/realtime HTTP/1.1\r\nSec-WebSocket-Key: a\r\n\r\n")
                while b"session.created" not in answer:
                    answer += sock.recv(4096)
                sock.sendall(client_frame(b'{"type": "session.update"}'))
                self.assertTrue(waiting.wait(5))
                server.stop()
                stopped.set()
                sock.settimeout(0.5)
                try:
                    while chunk := sock.recv(4096):
                        answer += chunk
                except TimeoutError:
                    pass
        self.assertIn(b"session.updated", answer)
        self.assertNotIn(b"late", answer)
        self.assertEqual(script.sent, [])

    def test_serve_rejects_a_port_out_of_range(self):
        for port in ["-1", "65536"]:
            with self.subTest(port=port):
                code, out, err = _run(["asr", "serve", "--port", port, "--duration", "0.1"])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--port", err)


if __name__ == "__main__":
    unittest.main()
