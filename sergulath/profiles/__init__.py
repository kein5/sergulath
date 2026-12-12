"""App profiles: per-app facts such as overlay keys.

A table can hold what differs per operating system in a `windows` or `linux` subtable, such as
`[app.linux]`: `load` puts the running system's values over the table's own and drops both
subtables, so callers read one `profile["app"]["exe"]` on either system.
"""

from __future__ import annotations

import sys
import tomllib
from importlib import resources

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
            chosen = value.get(system) if isinstance(value.get(system), dict) else {}
            for name in PLATFORMS:
                value.pop(name, None)
            value.update(chosen)
        result[key] = value
    return result


def names() -> list[str]:
    """The bundled profiles, by name."""
    return sorted(p.name[: -len(".toml")] for p in resources.files(__package__).iterdir() if p.name.endswith(".toml"))


class UnknownProfile(FileNotFoundError):
    """The selection matches neither a regular file nor a bundled name."""


def load(name: str) -> dict:
    """Load a profile: a bundled profile by name, such as "astarot", or a TOML file by path.

    A path is anything that names an existing file (for example `--profile ./myapp.toml` or
    `--profile profiles/myapp.toml`); see docs/profiles.md for the schema. A name that is
    neither a bundled profile nor an existing file raises UnknownProfile.
    """
    import errno
    import stat
    from pathlib import Path

    candidate = Path(name)
    try:
        is_file = stat.S_ISREG(candidate.stat().st_mode)
    except OSError as e:
        # A missing path or symlink loop cannot select a local file. Keep real I/O errors.
        if e.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EBADF):
            raise
        is_file = False
    if is_file:
        text = candidate.read_text(encoding="utf-8")
    else:
        bundled = names()
        if name not in bundled and not any(key.casefold() == name.casefold() for key in bundled):
            raise UnknownProfile(name)
        # Let the resource store decide whether a case variant actually resolves.
        resource = resources.files(__package__).joinpath(f"{name}.toml")
        if name not in bundled and not resource.is_file():
            raise UnknownProfile(name)
        text = resource.read_text(encoding="utf-8")
    return for_platform(tomllib.loads(text))


def overlay_keys(profile: dict, legacy: bool = False) -> list[str]:
    table = profile.get("legacy_overlays" if legacy else "overlays", {})
    return list(table)
