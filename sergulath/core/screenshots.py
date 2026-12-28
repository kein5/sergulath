"""SteamVR's screenshot API (IVRScreenshots). It captures the scene app's frame only: overlays
(captions, the dashboard) and the headset's own screens are not in it."""

from __future__ import annotations

import contextlib
import stat
import time
from pathlib import Path


WAIT_S = 10.0


def take_stereo(openvr, folder: Path, name: str, wait_s: float = WAIT_S) -> tuple[list[Path], list[str]]:
    """Ask the compositor for a stereo screenshot: `<name>_preview` and `<name>_vr`. Return the files it wrote, and
    which of the two it did not write within `wait_s`. A file from an earlier shot counts once it is written again."""
    # The compositor writes the files from its own process, so the path must be absolute.
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    wanted = (f"{name}_preview", f"{name}_vr")

    def versions() -> dict[Path, tuple[int, int]]:
        found = {}
        for path in folder.iterdir():
            if path.name.startswith(wanted):
                with contextlib.suppress(FileNotFoundError):  # a temporary file that is gone again
                    info = path.stat()
                    if stat.S_ISREG(info.st_mode) and info.st_size > 0:
                        found[path] = (info.st_mtime_ns, info.st_size)
        return found

    def written() -> list[Path]:
        return sorted(path for path, version in versions().items() if before.get(path) != version)

    def missing(files: list[Path]) -> list[str]:
        return [prefix for prefix in wanted if not any(path.name.startswith(prefix) for path in files)]

    before = versions()
    openvr.VRScreenshots().takeStereoScreenshot(*(str(folder / prefix) for prefix in wanted))
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if not missing(written()):
            time.sleep(0.5)  # let the last file finish writing
            break
        time.sleep(0.2)
    files = written()
    return files, missing(files)


def not_written(folder: Path, missing: list[str], wait_s: float = WAIT_S) -> str:
    """What `take_stereo` did not get: SteamVR took the request but did not write it in time (`folder` as it was
    handed to `take_stereo`)."""
    what = f"{missing[0]} file" if len(missing) == 1 else "file"
    return f"SteamVR took the screenshot request but wrote no {what} to {folder} within {wait_s:.0f} s"
