"""Shared command-line conventions: output formats and exit codes.

- Data goes to stdout; progress, warnings and errors go to stderr.
- `--format text` (default) is for people; `--format json` prints JSON Lines, one object per
  record, so commands compose with `jq` and with each other.
- Commands never prompt.
"""

from __future__ import annotations

import json
import sys
from typing import Any

# Exit codes. argparse already uses 2 for usage errors.
OK = 0
NOT_MET = 1  # the command ran, but what it looked for was not there (or this OS lacks the feature)
USAGE = 2
STEAMVR_NOT_RUNNING = 3
FAILED = 4

FORMATS = ("text", "json")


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


def emit(record: dict[str, Any], text: str, fmt: str, stream=None, *, ensure_ascii: bool = False) -> None:
    stream = stream or sys.stdout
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


def note(message: str) -> None:
    sys.stderr.write(f"sergulath: {message}\n")
