"""sergulath tts: a stand-in speech.cpp server for an app that reads text aloud.

  tts serve [--port N] [--seconds 3] [--wav FILE] [--duration S]

Answers GET /health, GET /v1/models and POST /v1/audio/speech with response_format "pcm":
signed 16-bit mono PCM at 48 kHz (header X-Sample-Rate), as speech.cpp's server does and as
ASTAROT's TTS client asks (native/tts/src/client.rs). No model runs: each request gets a 440 Hz
tone whose loudness steps up and down (SECONDS long), or the given WAV file (16-bit mono 48 kHz).
The first stdout line is the address; each request answered is a line after it. A request that it
cannot use gets a 400, and a line on stderr says why.

ASTAROT: VOICE_SETTINGS "japanese_server": "external", "japanese_url": the address.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import output
from ..core import host

NAME = "tts"
HELP = "a stand-in speech.cpp server that answers text to speech with a tone or a WAV file"
MAX_SECONDS = 300.0  # 5 minutes (~28.8 MiB PCM): enough for any test, prevents OOM on huge values
MAX_BODY_BYTES = 2 ** 20  # 1 MiB JSON request cap


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    serve = sub.add_parser("serve", help="serve speech requests")
    serve.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free one)")
    serve.add_argument("--seconds", type=float, default=3.0,
                       help=f"length of the tone, 0 to {int(MAX_SECONDS)} (default 3)")
    serve.add_argument("--wav", metavar="FILE", help="answer with this WAV (16-bit mono 48 kHz) instead of a tone")
    serve.add_argument("--duration", type=float, default=0.0, help="stop after this many seconds (default: never)")
    output.add_format(serve)


def tone(seconds: float, rate: int = 48000) -> bytes:
    pcm = bytearray()
    for i in range(int(rate * seconds)):
        t = i / rate
        amp = (0, .5, .2, .8, .1, .6, .3)[int(t * 7) % 7]
        pcm.extend(struct.pack("<h", round(12000 * amp * math.sin(2 * math.pi * 440 * t))))
    return bytes(pcm)


def read_wav(path: str) -> bytes:
    with wave.open(path, "rb") as source:
        if (source.getsampwidth(), source.getnchannels(), source.getframerate()) != (2, 1, 48000):
            raise ValueError("the WAV must be 16-bit mono at 48 kHz")
        pcm = source.readframes(source.getnframes())
        if len(pcm) < source.getnframes() * 2:
            raise ValueError("the WAV is truncated: it holds less audio than its header declares")
        return pcm


def make_server(pcm: bytes, port: int, on_request) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _json(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._json(200, {"status": "ok"} if self.path == "/health" else {"data": []})

        def _refuse(self, why: str) -> None:
            output.note(f"refused a request: {why}")
            self._json(400, {"error": why})

        def do_POST(self):
            length = self.headers.get("Content-Length", "0")
            if not (length.isascii() and length.isdecimal()):
                self.close_connection = True  # nothing says where its body ends and the next request starts
                return self._refuse(f"its Content-Length is {length!r}")
            size = int(length)
            if size > MAX_BODY_BYTES:
                self.close_connection = True  # do not read an oversized body just to keep the socket alive
                return self._refuse(f"its body is {size} bytes, above the {MAX_BODY_BYTES} byte limit")
            try:
                data = json.loads(self.rfile.read(size) or b"{}")
            except ValueError as error:
                return self._refuse(f"its body is not JSON: {error}")
            if not isinstance(data, dict):
                return self._refuse("its body is not a JSON object")
            if self.path != "/v1/audio/speech" or data.get("response_format") != "pcm":
                return self._refuse("only POST /v1/audio/speech with response_format 'pcm' is answered, "
                                    f"not {self.path} with {data.get('response_format')!r}")
            on_request(data)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "audio/pcm")
                self.send_header("X-Sample-Rate", "48000")
                self.send_header("Content-Length", str(len(pcm)))
                self.end_headers()
                self.wfile.write(pcm)
            except (OSError, ConnectionError):
                pass  # the app stopped reading (a stop or a mute)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        allow_reuse_address = not host.WINDOWS  # there it would share a port in use, not only reuse a closed one

        def handle_error(self, request, client_address):
            if not isinstance(sys.exception(), ConnectionError):  # the app went away, or closed with audio unread
                super().handle_error(request, client_address)

    return Server(("127.0.0.1", port), Handler)


def run(args) -> int:
    if not 0 <= args.port <= 65535:
        output.note("--port must be between 0 and 65535")
        return output.USAGE
    if args.wav == "" or (host.WINDOWS and args.wav and not args.wav.strip(" ")):
        output.note("--wav requires a non-empty path")
        return output.USAGE
    if not args.wav and (not math.isfinite(args.seconds) or args.seconds < 0 or args.seconds > MAX_SECONDS):
        output.note(f"--seconds must be finite and between 0 and {int(MAX_SECONDS)}")
        return output.USAGE
    if not math.isfinite(args.duration) or args.duration < 0:
        output.note("--duration must be finite and 0 or more")
        return output.USAGE
    pcm = read_wav(args.wav) if args.wav else tone(args.seconds)
    requests: list[dict] = []
    server = make_server(pcm, args.port, requests.append)
    url = f"http://127.0.0.1:{server.server_port}"
    output.emit({"base_url": url, "seconds": round(len(pcm) / 2 / 48000, 2)},
                f"serving {url} ({len(pcm) / 2 / 48000:.1f} s of {'the WAV' if args.wav else 'tone'} per request)", args.format)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    shown = 0

    def show_new():
        nonlocal shown
        while shown < len(requests):
            r = requests[shown]
            output.emit({"time": time.strftime("%H:%M:%S"), "input": r.get("input"), "voice": r.get("voice")},
                        f"{time.strftime('%H:%M:%S')} speak {r.get('input')!r}", args.format)
            shown += 1

    deadline = time.monotonic() + args.duration if args.duration > 0 else None
    try:
        while deadline is None or time.monotonic() < deadline:
            time.sleep(0.2)
            show_new()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        show_new()  # Ctrl+C cuts the last wait short
    return output.OK
