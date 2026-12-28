"""A minimal RGBA PNG writer, so captures need no image library."""

from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def encode_rgba(width: int, height: int, rgba: bytes) -> bytes:
    if width <= 0 or height <= 0 or width > 0x7FFFFFFF or height > 0x7FFFFFFF:
        raise ValueError(f"PNG dimensions must be between 1 and {0x7FFFFFFF}, got {width}x{height}")
    if len(rgba) != width * height * 4:
        raise ValueError(f"expected {width * height * 4} bytes for {width}x{height} RGBA, got {len(rgba)}")
    stride = width * 4
    raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


_UNSAFE_NAME_CHAR = re.compile(r'[%<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)", re.ASCII | re.IGNORECASE)


def file_name(key: str) -> str:
    """`<key>.png` for an overlay's image. A key is any text: characters that a file name cannot hold on Windows or
    Linux are written as %XX, and so is `%` (plus the first letter of a Windows device name like CON or NUL),
    so that two keys never share a name."""
    safe = _UNSAFE_NAME_CHAR.sub(lambda m: f"%{ord(m[0]):02X}", key)
    if _WINDOWS_RESERVED.match(safe):
        safe = f"%{ord(safe[0]):02X}{safe[1:]}"
    return safe + ".png"


def write_rgba(path: Path, width: int, height: int, rgba: bytes) -> None:
    path.write_bytes(encode_rgba(width, height, rgba))
