"""App profiles: per-app facts such as overlay keys.

A table can hold what differs per operating system in a `windows` or `linux` subtable, such as
`[app.linux]`: `load` puts the running system's values over the table's own and drops both
subtables, so callers read one `profile["app"]["exe"]` on either system.
"""

from __future__ import annotations

import os
import sys
import tomllib
from importlib import resources
from pathlib import Path

PLATFORMS = ("windows", "linux")


def platform() -> str:
    return "windows" if sys.platform == "win32" else "linux" if sys.platform.startswith("linux") else sys.platform


def for_platform(profile: dict, system: str | None = None) -> dict:
    """The profile with each table's `windows`/`linux` subtable applied for `system` (default: this one)."""
    system = system or platform()
    result = {}
    for key, value in profile.items():
        if isinstance(value, dict) and any(name in value for name in PLATFORMS):
            value = dict(value)
            chosen = {}
            for name in PLATFORMS:
                if isinstance(value.get(name), dict):
                    override = value.pop(name)
                    if name == system:
                        chosen = override
            value.update(chosen)
        result[key] = value
    return result


def names() -> list[str]:
    """The bundled profiles, by name."""
    return sorted(p.name[: -len(".toml")] for p in resources.files(__package__).iterdir() if p.name.endswith(".toml"))


def load_bundled(name: str) -> dict:
    """Load a profile from names(), even if the working directory has a file of that name."""
    text = resources.files(__package__).joinpath(f"{name}.toml").read_text(encoding="utf-8")
    return for_platform(tomllib.loads(text))


class UnknownProfile(FileNotFoundError):
    """The selection matches neither a regular file nor a bundled name."""


class InvalidProfile(ValueError):
    """The selected file is not TOML in UTF-8."""


def load(name: str) -> dict:
    """Load a profile: a bundled profile by name, such as "astarot", or a TOML file by path.

    A path is anything that names an existing file (for example `--profile ./myapp.toml` or
    `--profile profiles/myapp.toml`); see docs/profiles.md for the schema. A program does not
    count when its name is also a bundled one: an unpacked ASTAROT on Linux holds `./astarot`. A
    name that is neither a bundled profile nor an existing file raises UnknownProfile, and a file
    that is not TOML in UTF-8 raises InvalidProfile. Both messages name it, and the command line
    exits 2 with them.
    """
    return load_with_source(name)[0]


def load_with_source(name: str) -> tuple[dict, tuple[Path, os.stat_result] | None]:
    """Return the profile and, for files, the path and identity of the file actually read."""
    import errno
    import stat

    def regular_file(path: Path) -> bool:
        try:
            return stat.S_ISREG(path.stat().st_mode)
        except ValueError:
            return False
        except OSError as e:
            # Missing paths, invalid names and symlink loops cannot select a file. Keep real I/O errors.
            if e.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EBADF, errno.ENAMETOOLONG, errno.EINVAL):
                return False
            raise

    def program(path: Path) -> bool:
        with path.open("rb") as stream:
            return stream.read(4).startswith((b"\x7fELF", b"#!"))

    def bundled():
        # Only a single resource name may fall back to the package. Direct lookup
        # preserves the store's case rules and requires no directory listing.
        if name in ("", ".", "..") or any(c in name for c in ("/", "\\", ":", "\x00")):
            return None
        resource = resources.files(__package__).joinpath(f"{name}.toml")
        found = regular_file(resource) if isinstance(resource, Path) else resource.is_file()
        return resource if found else None

    candidate = Path(name)
    if regular_file(candidate) and not (program(candidate) and bundled()):
        resource = candidate
    else:
        resource = bundled()
        if resource is None:
            raise UnknownProfile(f"unknown profile or file: {name!r}")
    source = None
    try:
        if isinstance(resource, Path):
            with resource.open(encoding="utf-8-sig") as stream:
                source = (resource, os.fstat(stream.fileno()))
                text = stream.read()
        else:
            text = resource.read_text(encoding="utf-8")
        profile = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise InvalidProfile(f"{name!r}: {e}") from e
    return for_platform(profile), source


def overlay_keys(profile: dict, legacy: bool = False) -> list[str]:
    table = profile.get("legacy_overlays" if legacy else "overlays", {})
    return list(table)


def bgra_keys(profile: dict) -> set[str]:
    """The overlays whose pixels SteamVR hands back as BGRA."""
    return set(profile.get("overlay_pixels", {}).get("bgra", []))
