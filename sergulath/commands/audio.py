"""sergulath audio: what comes out of an audio device (Windows: WASAPI; Linux: PulseAudio or
PipeWire through pactl and parec).

  audio devices                          Playback devices (read through their loopback) and
                                         recording devices.
  audio check --device NAME [--seconds 5] [--threshold -50] [--min-active 300]
              [--expect sound|silence] [--save FILE.wav] [--allow-input] [-- COMMAND ...]
                                         Listen for SECONDS and report the level (RMS and peak,
                                         dBFS) and how long it was above THRESHOLD in 20 ms frames.
                                         "Sound" is at least MIN-ACTIVE ms above it, so SECONDS
                                         must be that long unless there is a COMMAND. Exit 0 when
                                         what was heard is what --expect says (default sound),
                                         1 when not. A COMMAND after -- runs once listening
                                         has begun (to make the sound being checked). SECONDS
                                         then count from its end, however long it takes, and
                                         what was heard while it ran counts too. One that cannot
                                         start is refused (exit 2) before that. If COMMAND
                                         fails, so does the check (exit 4), whatever was heard.
                                         On Linux it also exits 4 if the recording stopped before
                                         SECONDS were heard, such as when the device went away.
                                         A FILE.wav that cannot be written is refused (exit 4)
                                         before COMMAND runs. If the disk is full at the end, the
                                         answer is still printed, and the exit code is 4.

A playback device (such as a virtual cable's input, "CABLE Input") is read through its loopback,
which needs no microphone permission. A recording device ("CABLE Output", a microphone) is
microphone use: it is refused unless --allow-input says the user agreed (ground rule 5). For a
virtual cable both ends carry the same signal: check its input. Needs `pip install sergulath[audio]`
on Windows. On Linux a playback device is a sink, read through its monitor; --device also takes
its own name (such as vrct.managed.tts, ASTAROT's TTS input).
"""

from __future__ import annotations

import math
from pathlib import Path

from .. import output
from ..core import audio, host
from ._run import cannot_start

NAME = "audio"
HELP = "what comes out of an audio device: level and whether there was sound"


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    listing = sub.add_parser("devices", help="list the devices")
    output.add_format(listing)
    check = sub.add_parser("check", help="listen to a device and measure it")
    check.add_argument("--device", required=True, help="device name, or a part of it that fits only one device (on Linux also the sink's or source's own name)")
    check.add_argument("--seconds", type=float, default=5.0, help="finite non-negative seconds to listen, after COMMAND if there is one, else at least --min-active (default 5)")
    check.add_argument("--threshold", type=float, default=-50.0, help="dBFS a 20 ms frame must exceed, at least -120 and below 0 (default -50)")
    check.add_argument("--min-active", type=int, default=300, help="ms above the threshold that count as sound (0 or more, default 300)")
    check.add_argument("--expect", choices=("sound", "silence"), default="sound", help="what passes (default sound)")
    check.add_argument("--save", metavar="FILE", help="also write what was heard as a WAV file")
    check.add_argument("--allow-input", action="store_true",
                       help="allow a recording device (microphone use; only with the user's consent)")
    check.add_argument("during", nargs="*", metavar="-- COMMAND",
                       help="a command to run once listening has begun, such as one that makes the app speak")
    output.add_format(check)


def input_refusal(args) -> str:
    if args.action == "devices":
        return ""
    if not math.isfinite(args.seconds * 1000) or args.seconds < 0:
        return "--seconds must be finite and non-negative in milliseconds"
    if not audio.SILENT_DBFS <= args.threshold < 0:  # outside it, the answer is the same whatever is heard
        return f"--threshold must be at least {audio.SILENT_DBFS:g} and below 0 (dBFS)"
    if args.min_active < 0:
        return "--min-active must be 0 or more"
    if not args.during and round(args.seconds * 1000) < args.min_active:  # the answer would always be silence
        return (f"--seconds {args.seconds:g} is shorter than the {args.min_active} ms that count as sound "
                "(--min-active): listen longer, or give a command after --")
    if args.save == "" or (host.WINDOWS and args.save and not args.save.strip(" ")):
        return "--save requires a non-empty path"
    if not args.device:
        return "audio device name must not be empty"
    return ""


def run(args) -> int:
    if args.action == "devices":
        for d in audio.devices():
            output.emit(d.to_dict(), f"{d.kind:<6} {d.rate} Hz {d.channels} ch  {d.name}", args.format)
        return output.OK
    if why := input_refusal(args):
        output.note(why)
        return output.USAGE
    if args.during and (why := cannot_start(args.during)):
        output.note(f"the command after -- cannot start, so nothing was checked: {why}")
        return output.USAGE
    try:
        device = audio.find(args.device, args.allow_input)
    except PermissionError as e:
        output.note(str(e))
        return output.USAGE
    except (LookupError, ValueError) as e:
        output.note(str(e))
        return output.USAGE
    during = None
    if args.during:
        import sys

        command = [sys.executable, "-m", "sergulath", *args.during[1:]] if args.during[0] == "sergulath" else args.during

        def during() -> None:
            done = host.run_within(command, timeout=None)
            if done.returncode:  # then silence says nothing about the app, and sound came from something else
                last = (done.stderr.strip().splitlines() or done.stdout.strip().splitlines() or [""])[-1]
                raise RuntimeError(f"the command after -- exited {done.returncode}, so nothing was checked"
                                   + (f": {last}" if last else ""))
    level = audio.check(device, args.seconds, args.threshold, args.min_active, Path(args.save) if args.save else None,
                        during)
    heard = "sound" if level.sound else "silence"
    output.emit({**level.to_dict(), "heard": heard, "expected": args.expect},
                f"{level.device} ({level.kind}): {heard}; RMS {level.rms_dbfs} dBFS, peak {level.peak_dbfs} dBFS, "
                f"{level.active_ms} ms above {level.threshold_dbfs} dBFS (longest {level.longest_active_ms} ms) in "
                f"{level.seconds:g} s", args.format)
    if level.save_error:
        output.note(f"could not save {args.save} ({level.save_error})")
        return output.FAILED
    return output.OK if heard == args.expect else output.NOT_MET
