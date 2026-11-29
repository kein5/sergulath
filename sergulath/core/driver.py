"""SERGULATH's virtual controller driver: build it, register it with SteamVR, talk to it.

The driver (driver/ in this repository) is registered with SteamVR's own `vrpathreg` for a check
and removed afterwards, so it never stays in an ordinary VR session. SteamVR loads drivers when
it starts, so registering or removing takes effect at the next start; `restart_steamvr` quits
SteamVR through its status window and starts it again through Steam.

The driver is a DLL in `bin/win64` on Windows and a shared library in `bin/linux64` on Linux,
built from the same sources. On Linux SteamVR runs inside the Steam Linux Runtime (a container
that shares the home folder), so the staged folder has to be under the home folder.

Even while registered, the driver adds no device until asked (`connect`).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import host, steamvr

PORT = 39581
NAME = "sergulath"
REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "driver"
STAGE = REPO / "build" / "driver" / NAME
TARGET = REPO / "build" / "driver-target"
STEAMVR_APP_ID = "250820"

# Where SteamVR looks for a driver's binary in its folder, and what cargo names it.
if host.WINDOWS:
    PLATFORM_FOLDER, DLL_NAME, CARGO_OUTPUT = "win64", "driver_sergulath.dll", "driver_sergulath.dll"
else:
    PLATFORM_FOLDER, DLL_NAME, CARGO_OUTPUT = "linux64", "driver_sergulath.so", "libdriver_sergulath.so"


def binary(folder: Path = STAGE) -> Path:
    """The driver's binary inside a staged driver folder (bin/win64 or bin/linux64)."""
    return folder / "bin" / PLATFORM_FOLDER / DLL_NAME


class DriverNotLoaded(RuntimeError):
    pass


class DriverError(RuntimeError):
    pass


# ---- talking to the loaded driver --------------------------------------------------------------

def send(line: str, timeout: float = 1.0, attempts: int = 3) -> str:
    """Send one command and return the reply's text after "ok" (see driver/src/control.rs).

    UDP may drop a datagram, and the driver answers from vrserver's process, which can be busy
    for a moment; every command is idempotent, so a lost one is simply sent again."""
    reply = None
    for _ in range(attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(line.encode("utf-8"), ("127.0.0.1", PORT))
            try:
                reply = s.recv(65536).decode("utf-8", "replace").strip()
                break
            except (TimeoutError, ConnectionResetError, socket.timeout):
                continue
    if reply is None:
        raise DriverNotLoaded("the virtual controller driver does not answer: is it registered and "
                              "SteamVR restarted? (`sergulath driver register --restart`)")
    if reply == "ok" or reply.startswith("ok "):
        return reply[3:]
    raise DriverError(reply.removeprefix("error ").strip() or reply)


def state() -> dict:
    return json.loads(send("state"))


def set_pose(openvr, hand: str, standing) -> list[float]:
    """Put a controller at a pose given in the standing universe (what apps read).

    The driver's space is SteamVR's raw tracking space; the standing universe sits above it by the
    play area's calibration (`GetRawZeroPoseToStandingAbsoluteTrackingPose`)."""
    from . import aim
    from .placement import multiply, to_rows

    raw_to_standing = to_rows(openvr.VRSystem().getRawZeroPoseToStandingAbsoluteTrackingPose())
    raw = multiply(aim.inverse(raw_to_standing), standing)
    q = aim.quaternion(raw)
    position = [raw[0][3], raw[1][3], raw[2][3]]
    send("pose %s %s" % (hand, " ".join(f"{v:.6f}" for v in [*position, *q])))
    return position


def read_pose(openvr, hand: str):
    """The controller's pose as apps see it (standing), or None without a valid pose."""
    from .placement import to_rows

    system = openvr.VRSystem()
    role = openvr.TrackedControllerRole_LeftHand if hand == "left" else openvr.TrackedControllerRole_RightHand
    index = system.getTrackedDeviceIndexForControllerRole(role)
    if index >= openvr.k_unMaxTrackedDeviceCount:
        return None
    pose = system.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, openvr.k_unMaxTrackedDeviceCount)[index]
    return to_rows(pose.mDeviceToAbsoluteTracking) if pose.bPoseIsValid else None


def wait_loaded(timeout: float = 30.0) -> None:
    """Wait until a freshly started SteamVR has loaded the driver and its listener answers."""
    if not _wait(loaded, timeout):
        raise DriverNotLoaded("SteamVR started, but the virtual controller driver does not answer")


def loaded() -> bool:
    try:
        send("hello", timeout=0.5)
        return True
    except (DriverNotLoaded, DriverError):
        return False


# ---- SteamVR's driver registry -----------------------------------------------------------------

def openvr_paths_file() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and base:
        return Path(base) / "openvr" / "openvrpaths.vrpath"
    return Path.home() / ".config" / "openvr" / "openvrpaths.vrpath"


def openvr_paths() -> dict:
    path = openvr_paths_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def registered_folders(paths: dict | None = None) -> list[str]:
    paths = openvr_paths() if paths is None else paths
    return list(paths.get("external_drivers") or [])


def is_registered(folder: Path = STAGE, paths: dict | None = None) -> bool:
    want = os.path.normcase(os.path.normpath(str(folder)))
    return any(os.path.normcase(os.path.normpath(f)) == want for f in registered_folders(paths))


def vrpathreg() -> Path:
    runtimes = openvr_paths().get("runtime") or []
    for runtime in runtimes:
        exe = Path(runtime) / "bin" / ("win64/vrpathreg.exe" if sys.platform == "win32" else "linux64/vrpathreg")
        if exe.is_file():
            return exe
    raise DriverError("SteamVR's vrpathreg was not found (no runtime in openvrpaths.vrpath)")


UNSUPPORTED = "the virtual controller driver is built only as a Windows DLL (bin/win64) or a Linux library (bin/linux64)"


def require_supported() -> None:
    """The driver exists for Windows and Linux on x86-64 only (SteamVR's win64 and linux64)."""
    if not (host.WINDOWS or host.LINUX):
        raise host.NotSupportedHere("the virtual controller driver", UNSUPPORTED)


def register(folder: Path = STAGE) -> None:
    require_supported()
    if not binary(folder).is_file():
        raise DriverError(f"no driver at {folder}: run `sergulath driver build` first")
    subprocess.run([str(vrpathreg()), "adddriver", str(folder)], check=True, capture_output=True, timeout=30)
    if not is_registered(folder):
        raise DriverError("vrpathreg did not record the driver")


def unregister(folder: Path = STAGE) -> None:
    subprocess.run([str(vrpathreg()), "removedriver", str(folder)], check=True, capture_output=True, timeout=30)
    if is_registered(folder):
        raise DriverError("vrpathreg did not remove the driver")


# ---- building ------------------------------------------------------------------------------------

def build(cargo: str = "cargo", toolchain: str | None = None, target_dir: Path | None = None) -> Path:
    """Build the driver with cargo and stage the driver folder SteamVR loads (build/driver).

    `target_dir` is cargo's build folder (default build/driver-target, or CARGO_TARGET_DIR)."""
    require_supported()
    if not SOURCE.is_dir():
        raise DriverError(f"no driver sources at {SOURCE}: run from a checkout of the repository")
    if steamvr_holds(STAGE):
        raise DriverError("SteamVR has the staged driver loaded; quit SteamVR (or `driver unregister --restart`) first")
    command = [cargo] + ([f"+{toolchain}"] if toolchain else []) + [
        "build", "--release", "--lib", "--manifest-path", str(SOURCE / "Cargo.toml")]
    target = Path(target_dir or os.environ.get("CARGO_TARGET_DIR") or TARGET)
    subprocess.run(command, check=True, env=dict(os.environ, CARGO_TARGET_DIR=str(target)))
    built = target / "release" / CARGO_OUTPUT
    if not built.is_file():
        raise DriverError(f"cargo did not produce {built}")
    # A new folder (new files), never written over: a loaded library must not change under vrserver.
    if STAGE.exists():
        shutil.rmtree(STAGE)
    shutil.copytree(SOURCE / NAME, STAGE)
    binary(STAGE).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, binary(STAGE))
    return STAGE


def steamvr_holds(folder: Path) -> bool:
    """Whether a running vrserver has this driver loaded (Windows: the DLL cannot be replaced then;
    Linux: it is in vrserver's memory maps, and a new build would not reach the running SteamVR)."""
    dll = binary(folder)
    if not dll.is_file() or "vrserver.exe" not in steamvr.running_processes():
        return False
    if not host.WINDOWS:
        return any(host.maps_file(pid, dll) for pid in host.pids("vrserver.exe"))
    try:
        with dll.open("r+b"):
            return False
    except PermissionError:
        return True


# ---- restarting SteamVR ----------------------------------------------------------------------

def _wait(predicate, timeout: float, step: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


def quit_steamvr(timeout: float = 30.0) -> None:
    """Quit SteamVR the way closing its status window does; force it only if that hangs."""
    running = steamvr.running_processes
    if "vrserver.exe" not in running():
        return
    host.end(["vrmonitor.exe"])
    if _wait(lambda: "vrserver.exe" not in running(), timeout):
        return
    host.end(["vrmonitor.exe", "vrcompositor.exe", "vrdashboard.exe", "vrwebhelper.exe", "vrserver.exe"], force=True)
    if not _wait(lambda: "vrserver.exe" not in running(), 10):
        raise DriverError("SteamVR did not quit")


def start_steamvr(timeout: float = 90.0, attempts: int = 2) -> None:
    """Start SteamVR through Steam (so it runs as Steam's child, as it normally does).

    A wireless headset (a Steam Frame over Steam Link) sometimes does not come back to a SteamVR
    started moments after the previous one quit: vrserver runs, but the compositor never starts
    (vrserver.txt: VRInitError_Driver_WirelessHmdNotConnected). Quitting and starting once more
    brought it back (2026-11-23), so a start that times out is tried again.
    """
    launcher = host.steam_launcher()
    if launcher is None:
        raise DriverError(f"Steam was not found ({host.steam_not_found_hint()})")
    for attempt in range(1, attempts + 1):
        subprocess.Popen([*launcher, "-applaunch", STEAMVR_APP_ID], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if _wait(lambda: not steamvr.missing_processes(), timeout):
            break
        if attempt == attempts:
            hint = "" if host.WINDOWS else (
                "; on Linux, Steam has to be running and signed in: SteamVR starts its compositor through "
                "Steam's runtime launcher service (vrstartup-linux.txt: 'is steam-runtime-launcher-service running?')")
            raise DriverError("SteamVR did not start within %d s (%d attempts)%s" % (timeout, attempts, hint))
        quit_steamvr()
        time.sleep(5)
    # The server takes a few seconds more before clients and drivers are ready.
    time.sleep(8)


def restart_steamvr() -> None:
    quit_steamvr()
    start_steamvr()
