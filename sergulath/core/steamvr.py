"""Connecting to a running SteamVR as a read-only background client."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import sys
from contextlib import contextmanager
from pathlib import Path

from . import host

# Connecting an OpenVR client while the compositor is down makes SteamVR start it again,
# so the tools connect only when both of these already run. (Linux lists them under the same
# names: see `host.normalize`.)
REQUIRED_PROCESSES = ("vrserver.exe", "vrcompositor.exe")

# System SteamVR locations outside a user's Steam folder (e.g. Steam Frame's on-device runtime).
_LINUX_SYSTEM_RUNTIMES = (Path("/opt/steamvr"),)


def running_processes() -> set[str]:
    """Names of the running processes, lower case, in the Windows spelling (`host.normalize`)."""
    return host.running_names()


def missing_processes(running: set[str] | None = None) -> list[str]:
    running = running_processes() if running is None else running
    return [name for name in REQUIRED_PROCESSES if name not in running]


class SteamVRNotRunning(RuntimeError):
    pass


class ClientRefused(RuntimeError):
    """SteamVR's processes run, but it takes no client: for a few seconds while it starts, or for good."""


def _linux_arch_dir(machine: str | None = None) -> str | None:
    """SteamVR's bin/ subfolder for this Linux CPU architecture, or None when unknown."""
    arch = (machine or platform.machine()).lower()
    if arch in ("aarch64", "arm64"):
        return "linuxarm64"
    if arch in ("x86_64", "amd64"):
        return "linux64"
    return None


def _default_vrpath(env: dict[str, str] | None = None, home: Path | None = None) -> Path:
    """Resolve openvrpaths.vrpath in OpenVR SDK precedence order."""
    env = os.environ if env is None else env
    override = (env.get("VR_PATHREG_OVERRIDE") or "").strip()
    if override:
        return Path(override)
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    if xdg:
        return Path(xdg) / "openvr" / "openvrpaths.vrpath"
    return (home or Path.home()) / ".config" / "openvr" / "openvrpaths.vrpath"


def read_path_registry(path: Path) -> dict:
    """SteamVR's openvrpaths.vrpath: its folders and the drivers added to it, each list possibly null.
    SteamVR's own vrpathreg takes a byte order mark, which some editors on Windows add."""
    try:
        paths = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(paths, dict):
            raise ValueError("not a JSON object")
        for name in ("config", "external_drivers", "runtime"):
            folders = paths.get(name)
            if folders is not None and not (isinstance(folders, list) and all(isinstance(f, str) for f in folders)):
                raise ValueError(f"{name} is not a list of folders")
    except ValueError as e:
        raise RuntimeError(f"cannot read SteamVR's list of folders and drivers {path} ({e}). Try again. If it stays, "
                           "repair the file or put back a good copy. `vrpathreg` would write a new one without the "
                           "folders and drivers it listed") from e
    return paths


def _openvr_runtimes(
    vrpath: Path | None = None,
    *,
    env: dict[str, str] | None = None,
    home: Path | None = None,
) -> list[Path]:
    """Runtime folders listed in openvrpaths.vrpath."""
    path = vrpath if vrpath is not None else _default_vrpath(env=env, home=home)
    try:
        data = read_path_registry(path)
    except (OSError, RuntimeError):
        return []
    return [Path(p) for p in (data.get("runtime") or []) if p]


def openvr_library_candidates(
    *,
    machine: str | None = None,
    env: dict[str, str] | None = None,
    home: Path | None = None,
    vrpath: Path | None = None,
    system_runtimes: tuple[Path, ...] = _LINUX_SYSTEM_RUNTIMES,
) -> list[Path]:
    """Candidate paths for SteamVR's native `libopenvr_api.so` on Linux, in priority order.

    1. `SERGULATH_OPENVR_LIB` when set.
    2. Runtimes recorded in `openvrpaths.vrpath` (covers `/opt/steamvr` on Steam Frame and custom
       Steam library locations).
    3. Standard Steam install folders (`host.linux_steam_roots`) under `steamapps/common/SteamVR`.
    4. Known system SteamVR locations (`/opt/steamvr`).
    """
    env = os.environ if env is None else env
    found: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = os.path.normpath(str(path))
        if key not in seen:
            seen.add(key)
            found.append(path)

    override = (env.get("SERGULATH_OPENVR_LIB") or "").strip()
    if override:
        add(Path(override))

    arch_dir = _linux_arch_dir(machine)
    if arch_dir:
        for runtime in _openvr_runtimes(vrpath, env=env, home=home):
            add(runtime / "bin" / arch_dir / "libopenvr_api.so")
        for root in host.linux_steam_roots(home):
            add(root / "steamapps" / "common" / "SteamVR" / "bin" / arch_dir / "libopenvr_api.so")
        for runtime in system_runtimes:
            add(runtime / "bin" / arch_dir / "libopenvr_api.so")

    return found


def find_openvr_library(**kwargs) -> Path | None:
    """The first existing candidate `libopenvr_api.so`, or None."""
    for candidate in openvr_library_candidates(**kwargs):
        if candidate.is_file():
            return candidate
    return None


def _is_bundled_openvr(name: object) -> bool:
    return "openvr_api" in os.path.basename(str(name)).lower()


def _load_fallback_library(loader, candidates: list[Path] | None = None) -> tuple[Path, object] | None:
    for candidate in (openvr_library_candidates() if candidates is None else candidates):
        if not candidate.is_file():
            continue
        try:
            absolute = candidate.absolute()
            return absolute, loader(str(absolute))
        except OSError:
            continue
    return None


def import_openvr():
    """Import `openvr`, falling back to SteamVR's own `libopenvr_api.so` on Linux when
    pyopenvr's bundled library cannot be loaded (e.g. an x86-64 wheel on ARM64 Linux)."""
    try:
        import openvr  # imported here so the rest of the package works without it
        return openvr
    except OSError:
        if not host.LINUX:
            raise
        real_load = ctypes.cdll.LoadLibrary
        loaded = _load_fallback_library(real_load)
        if loaded is None:
            raise
        fallback_path, fallback_lib = loaded

        def _load_library(name):
            try:
                return real_load(name)
            except OSError:
                if _is_bundled_openvr(name):
                    return fallback_lib
                raise

        for mod in [name for name in sys.modules if name == "openvr" or name.startswith("openvr.")]:
            sys.modules.pop(mod, None)
        had_attr = "LoadLibrary" in ctypes.cdll.__dict__
        previous = ctypes.cdll.__dict__.get("LoadLibrary")
        ctypes.cdll.LoadLibrary = _load_library
        try:
            import openvr
        finally:
            if had_attr:
                ctypes.cdll.LoadLibrary = previous
            else:
                ctypes.cdll.__dict__.pop("LoadLibrary", None)
        openvr._openvr_lib_path = str(fallback_path)
        return openvr


@contextmanager
def background_client():
    """Yield the `openvr` module after `VR_Init` as a background application; shut down after.

    A background application cannot start SteamVR and changes nothing; the callers only read.
    """
    missing = missing_processes()
    if missing:
        raise SteamVRNotRunning("SteamVR is not running (missing: " + ", ".join(missing) + ")")
    openvr = import_openvr()

    try:
        openvr.init(openvr.VRApplication_Background)
    except openvr.OpenVRError as e:  # its message is empty; the class names the error
        raise ClientRefused(f"SteamVR runs but takes no client ({type(e).__name__}); it may still be starting") from e
    try:
        yield openvr
    finally:
        openvr.shutdown()
