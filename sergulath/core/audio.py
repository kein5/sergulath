"""Listen to an audio device for a few seconds and measure what came out (Windows: WASAPI;
Linux: PulseAudio or PipeWire through pipewire-pulse).

A playback device (speakers, a virtual cable's input such as "CABLE Input") is read through its
loopback: what the PC plays into it. That needs no microphone permission. Reading a recording
device (a microphone, a cable's output such as "CABLE Output") is microphone use: Windows asks
for permission per app, and the user's consent comes first (ground rule 5), so it has to be
asked for by name (`allow_input`). For a virtual cable the two ends carry the same signal, so the
loopback of its input is the way to check what reaches the virtual microphone.

Windows needs PyAudioWPatch (a PortAudio build with WASAPI loopback): `pip install sergulath[audio]`.
A WASAPI loopback stream delivers nothing while nothing plays; the time it did not deliver counts
as silence.

Linux needs no Python package: `pactl` lists the devices and `parec` records (both come with
libpulse, and talk to PipeWire through pipewire-pulse). A playback device is a sink, read through
its monitor source (`<sink>.monitor`); a recording device is a source that is not a monitor. A
virtual microphone made of a sink and a source (ASTAROT's "VRCT Managed TTS Input" and "VRCT
Managed Virtual Microphone") is checked through the sink, like a cable's input on Windows.
"""

from __future__ import annotations

import array
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import host

FRAME_MS = 20
SILENT_DBFS = -120.0  # the level given to a frame without any sound; the loudest frame has 0
LATE_S = 5.0  # how much later than due parec may deliver


@dataclass
class Device:
    index: int
    name: str
    kind: str  # "output" (read through its loopback) or "input"
    channels: int
    rate: int
    source: str = ""  # Linux: the source that is recorded (a sink's monitor, or the source itself)
    id: str = ""  # Linux: the sink's or source's own name, such as vrct.managed.tts

    def to_dict(self) -> dict:
        data = asdict(self)
        for key in ("source", "id"):
            if not data[key]:
                data.pop(key)
        return data


@dataclass
class Level:
    device: str
    kind: str
    seconds: float
    rate: int
    rms_dbfs: float
    peak_dbfs: float
    active_ms: int  # 20 ms frames above the threshold
    longest_active_ms: int
    threshold_dbfs: float
    sound: bool
    frames: list[float] = field(default_factory=list, repr=False)  # per-frame dBFS (not in to_dict)
    save_error: str = ""  # why the WAV file was not written (in to_dict only then)

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("frames")
        if not self.save_error:
            data.pop("save_error")
        return data


UNSUPPORTED = "it captures through WASAPI loopback (Windows) or PulseAudio/PipeWire monitors (Linux)"


def _require_supported() -> None:
    if not (host.WINDOWS or host.LINUX):
        raise host.NotSupportedHere("audio", UNSUPPORTED)


def _pyaudio():
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as e:
        raise RuntimeError("audio needs PyAudioWPatch (Windows): pip install sergulath[audio]") from e
    return pyaudio


# ---- Linux: pactl and parec -------------------------------------------------------------------

_SPEC = re.compile(r"(\d+)ch (\d+)Hz")


def _pulse_tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"audio on Linux needs `{name}` (libpulse, or pulseaudio-utils) talking to PulseAudio "
                           "or PipeWire's pipewire-pulse")
    return found


def _pactl_list(kind: str) -> list[dict]:
    done = subprocess.run([_pulse_tool("pactl"), "-f", "json", "list", kind], capture_output=True, text=True,
                          timeout=15)
    if done.returncode != 0:
        raise RuntimeError(f"pactl list {kind} failed: {(done.stderr or done.stdout).strip()[:200]}")
    return json.loads(done.stdout or "[]")


def _spec(entry: dict) -> tuple[int, int]:
    """(channels, rate) from pactl's "float32le 2ch 48000Hz"."""
    found = _SPEC.search(str(entry.get("sample_specification", "")))
    return (int(found.group(1)), int(found.group(2))) if found else (2, 48000)


def pulse_devices(sinks: list[dict], sources: list[dict]) -> list[Device]:
    """Sinks (read through their monitors) and the sources that are not monitors."""
    found = []
    for sink in sinks:
        channels, rate = _spec(sink)
        found.append(Device(int(sink["index"]), sink.get("description") or sink["name"], "output", channels, rate,
                            sink.get("monitor_source") or sink["name"] + ".monitor", sink["name"]))
    for source in sources:
        monitor = (source.get("properties") or {}).get("device.class") == "monitor" or source["name"].endswith(".monitor")
        if monitor:
            continue
        channels, rate = _spec(source)
        found.append(Device(int(source["index"]), source.get("description") or source["name"], "input", channels,
                            rate, source["name"], source["name"]))
    return found


def _run_during(seconds: float, during) -> float:
    """Run `during`, if any, and return how long to listen in all. What it sets off can start when
    it ends, so `seconds` count from there: a slow command leaves as much time to hear it."""
    if not during:
        return seconds
    started = time.monotonic()
    during()
    return round(time.monotonic() - started + seconds, 2)


def _record_pulse(device: Device, seconds: float, during=None) -> tuple[bytes, float]:
    """16-bit audio from the device's source, and how many seconds of it: see `_run_during`.
    PulseAudio and PipeWire deliver a monitor's silence too, so the clock starts with the first
    data and stops after that much. Getting less means that the recording stopped, not that it
    was silent."""
    def size(length: float) -> int:
        return int(length * device.rate) * device.channels * 2

    want = math.inf if during else size(seconds)
    command = [_pulse_tool("parec"), f"--device={device.source}", "--raw", "--format=s16le",
               f"--rate={device.rate}", f"--channels={device.channels}", "--latency-msec=20"]
    chunks: list[bytes] = []
    got = 0
    first = threading.Event()

    def pump() -> None:
        nonlocal got
        while got < want:
            data = proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
            if not data:
                break
            chunks.append(data)
            got += len(data)
            first.set()
        first.set()

    def last_words() -> str:
        try:
            proc.wait(timeout=1)  # its output closes a moment before it exits
        except subprocess.TimeoutExpired:
            return ""
        error = "; ".join(proc.stderr.read().decode("utf-8", "replace").strip().splitlines())
        return f": {error[:200]}" if error else ""

    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        reader = threading.Thread(target=pump, daemon=True)
        try:
            reader.start()
            if not first.wait(LATE_S) or (not chunks and proc.poll() is not None):
                raise RuntimeError(f"parec delivered nothing from {device.source}" + last_words())
            total = _run_during(seconds, during)
            want = size(total)
            reader.join(seconds + LATE_S)
            if got < want:
                heard = got / (device.rate * device.channels * 2)
                raise RuntimeError(f"the recording of {device.source} stopped after {heard:.3g} of {total:g} s" + last_words())
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            # EOF releases a pending read before Popen closes both pipes.
            if reader.ident is not None:
                reader.join()
    return b"".join(chunks)[:want], total


def devices() -> list[Device]:
    """Playback devices (by their loopbacks) and recording devices: WASAPI on Windows, PulseAudio
    or PipeWire on Linux."""
    _require_supported()
    if not host.WINDOWS:
        return pulse_devices(_pactl_list("sinks"), _pactl_list("sources"))
    pyaudio = _pyaudio()
    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)["index"]
        found = []
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if d["hostApi"] != wasapi:
                continue
            if d.get("isLoopbackDevice"):
                found.append(Device(i, d["name"].removesuffix(" [Loopback]"), "output", int(d["maxInputChannels"]),
                                    int(d["defaultSampleRate"])))
            elif d["maxInputChannels"] > 0:
                found.append(Device(i, d["name"], "input", int(d["maxInputChannels"]), int(d["defaultSampleRate"])))
        return found
    finally:
        pa.terminate()


def find(name: str, allow_input: bool = False, found: list[Device] | None = None) -> Device:
    """The device whose name (or, on Linux, its own id such as vrct.managed.tts) contains `name`
    (case-insensitive); an exact name wins, and a playback device goes before a recording device.
    ValueError when several are left: none of them is known to be the one meant."""
    if not name:
        raise ValueError("audio device name must not be empty")
    want = name.lower()
    found = devices() if found is None else found
    candidates = [d for d in found if want in d.name.lower() or (d.id and want in d.id.lower())]
    exact = [d for d in candidates if d.name.lower() == want or d.id.lower() == want]
    pick = exact or candidates
    pick = [d for d in pick if d.kind == "output"] or pick
    if not pick:
        raise LookupError(f"no audio device matches {name!r}")
    if pick[0].kind == "input" and not allow_input:
        raise PermissionError(f"{pick[0].name!r} is a recording device: reading it is microphone use and needs "
                              "the user's consent (--allow-input); for a virtual cable, read its input's loopback")
    if len(pick) > 1:
        raise ValueError(f"{name!r} matches several devices: "
                         + ", ".join(f"{d.name} ({d.id})" if d.id else d.name for d in pick))
    return pick[0]


def dbfs(value: float) -> float:
    return round(20 * math.log10(value), 1) if value > 0 else SILENT_DBFS


def measure(samples: array.array, channels: int, rate: int, expected_frames: int, threshold_dbfs: float,
            min_active_ms: int) -> tuple[float, float, list[float]]:
    """Overall RMS and peak (dBFS) and per-20-ms-frame dBFS, padding undelivered time with silence."""
    per_frame = max(1, rate * FRAME_MS // 1000) * channels
    levels = []
    total = 0.0
    peak = 0
    for start in range(0, len(samples), per_frame):
        chunk = samples[start:start + per_frame]
        if not chunk:
            break
        square = sum(v * v for v in chunk)
        total += square
        peak = max(peak, max(abs(v) for v in chunk))
        levels.append(dbfs(math.sqrt(square / len(chunk)) / 32768))
    levels += [SILENT_DBFS] * max(0, expected_frames - len(levels))
    count = max(1, len(levels) * per_frame)
    return dbfs(math.sqrt(total / count) / 32768), dbfs(peak / 32768), levels


def _require_writable(path: Path) -> None:
    """OSError when `path` cannot take a file. An earlier file there is not changed, and no new one stays."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not os.path.lexists(path)
    if path.exists() and not (path.is_file() or path.is_dir()):
        return  # a pipe: its reader would take the close below for the end
    path.open("ab").close()
    if new:
        path.unlink()


def check(device: Device, seconds: float, threshold_dbfs: float = -50.0, min_active_ms: int = 300,
          save: Path | None = None, during=None) -> Level:
    """Listen for `seconds`. `during`, when given, is called once listening has begun (to make
    the sound being checked, such as sending a message to be read aloud); then the seconds count
    from its end, and what was heard while it ran counts too. A `save` that cannot be written is
    an OSError before any of that; if writing fails later, `save_error` says why."""
    _require_supported()
    if save:
        _require_writable(save)
    if not host.WINDOWS:
        raw, total = _record_pulse(device, seconds, during)
        return level_of(device, raw, total, threshold_dbfs, min_active_ms, save)
    pyaudio = _pyaudio()
    pa = pyaudio.PyAudio()
    chunks: list[bytes] = []
    try:
        stream = None
        started = False
        try:
            stream = pa.open(format=pyaudio.paInt16, channels=device.channels, rate=device.rate, input=True,
                             input_device_index=device.index, frames_per_buffer=device.rate // 50,
                             stream_callback=lambda data, *_: (chunks.append(data), (None, pyaudio.paContinue))[1])
            stream.start_stream()
            started = True
            total = _run_during(seconds, during)
            time.sleep(seconds)
        finally:
            if stream is not None:
                try:
                    if started:
                        stream.stop_stream()
                finally:
                    stream.close()
    finally:
        pa.terminate()
    return level_of(device, b"".join(chunks), total, threshold_dbfs, min_active_ms, save)


def level_of(device: Device, raw: bytes, seconds: float, threshold_dbfs: float, min_active_ms: int,
             save: Path | None) -> Level:
    """Measure 16-bit little-endian PCM heard from `device` (and write it as WAV with `save`)."""
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    expected = int(seconds * 1000 // FRAME_MS)
    rms, peak, levels = measure(samples, device.channels, device.rate, expected, threshold_dbfs, min_active_ms)
    active = [level > threshold_dbfs for level in levels]
    longest = run = 0
    for on in active:
        run = run + 1 if on else 0
        longest = max(longest, run)
    save_error = ""
    if save:
        try:
            save.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(save), "wb") as out:
                out.setnchannels(device.channels)
                out.setsampwidth(2)
                out.setframerate(device.rate)
                out.writeframes(raw)
        except OSError as e:  # such as a full disk: the measured level is still an answer
            save_error = e.strerror or str(e)
    active_ms = sum(active) * FRAME_MS
    return Level(device.name, device.kind, seconds, device.rate, rms, peak, active_ms, longest * FRAME_MS,
                 threshold_dbfs, active_ms >= min_active_ms, levels, save_error)
