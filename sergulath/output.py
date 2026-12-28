"""Shared command-line conventions: output formats and exit codes.

- Data goes to stdout; progress, warnings and errors go to stderr.
- `--format text` (default) is for people; `--format json` prints JSON Lines, one object per
  record, so commands compose with `jq` and with each other.
- Commands never prompt.
- When stdout can take no more, the command stops there with exit code 4. Nobody reading stderr stops nothing.
"""

from __future__ import annotations

import errno
import json
import os
import sys
from contextlib import suppress
from typing import Any

# Exit codes. argparse already uses 2 for usage errors.
OK = 0
NOT_MET = 1  # the command ran, but what it looked for was not there (or this OS lacks the feature)
USAGE = 2
STEAMVR_NOT_RUNNING = 3
FAILED = 4

FORMATS = ("text", "json")


class Lost(OSError):
    """stdout could not be written: its reader has gone (such as `| head`), its disk is full, or there is none."""


def _drop(stream) -> None:
    """Send the rest of a stream that cannot be written nowhere. Python keeps it, tries again at the exit and then
    exits with 120, whatever the command returned."""
    nowhere = os.open(os.devnull, os.O_WRONLY)
    try:
        with suppress(OSError):  # a stream without a file
            os.dup2(nowhere, stream.fileno())
    finally:
        os.close(nowhere)


def drop_unwritten() -> None:
    """Before the exit: what argparse printed is not flushed yet, on either stream."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream:  # None when it is closed, and under pythonw
                stream.flush()
        except OSError:
            _drop(stream)


def help_text(text: str, fallback: str) -> str:
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        try:
            text.encode(encoding)
        except UnicodeEncodeError:
            return fallback
    return text


def add_format(parser, *, default="text") -> None:
    parser.add_argument("--format", choices=FORMATS, default=default,
                        help="text for people (default) or json (JSON Lines, one object per record)")


def one_line(text: str) -> str:
    """Keep control characters from changing the terminal or adding apparent records."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def emit(record: dict[str, Any], text: str, fmt: str, stream=None, *, ensure_ascii: bool = False) -> None:
    stream = stream or sys.stdout
    if stream is None:  # closed by `>&-`, or pythonw
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # the command may still print while it undoes what it did
        raise Lost("there is no output to write to, so the command stopped there")
    try:
        if fmt == "json":
            try:
                stream.write(json.dumps(record, ensure_ascii=ensure_ascii) + "\n")
            except UnicodeEncodeError:
                stream.write(json.dumps(record, ensure_ascii=True) + "\n")
        else:
            try:
                stream.write(text + "\n")
            except UnicodeEncodeError:
                encoding = stream.encoding
                stream.write(text.encode(encoding, "backslashreplace").decode(encoding) + "\n")
        stream.flush()
    except OSError as e:
        _drop(stream)  # the command may still print while it undoes what it did
        gone = isinstance(e, BrokenPipeError) or e.errno == errno.EINVAL  # EINVAL: a closed pipe on Windows
        raise Lost(("the reader of the output has gone" if gone else f"cannot write the output ({e.strerror or e})")
                   + ", so the command stopped there") from e


def note(message: str) -> None:
    if sys.stderr is None:  # closed by `2>&-`, or pythonw
        return
    line = f"sergulath: {message}\n"
    try:
        try:
            sys.stderr.write(line)
        except UnicodeEncodeError as e:
            encoding = getattr(sys.stderr, "encoding", None) or e.encoding
            sys.stderr.write(line.encode(encoding, "backslashreplace").decode(encoding))
    except OSError:
        _drop(sys.stderr)
