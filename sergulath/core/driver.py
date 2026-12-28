"""SERGULATH's virtual controller driver: build it, register it with SteamVR, talk to it.

The driver (driver/ in this repository) is registered with SteamVR's own `vrpathreg` for a check.
Manual registrations persist until explicitly removed. SteamVR loads drivers when
it starts, so registering or removing takes effect at the next start; `restart_steamvr` quits
SteamVR through its status window and starts it again through Steam.

The driver is a DLL in `bin/win64` on Windows and a shared library in `bin/linux64` (x86-64) or
`bin/linuxarm64` (ARM64) on Linux, built from the same sources. On Linux SteamVR runs inside the
Steam Linux Runtime (a container that shares the home folder), so the staged folder has to be under
the home folder.

Even while registered, the driver adds no device until asked (`connect`).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import socket
import stat
import subprocess
import threading
import time
from contextlib import suppress
from pathlib import Path

from . import host, steamvr, steamvr_status

PORT = 39581
NAME = "sergulath"


def _checkout() -> Path:
    """Where the driver's sources and its build are: the checkout that this package is part of or, after
    `pip install .`, the one that the command runs in."""
    own = Path(__file__).resolve().parents[2]
    try:
        for folder in (own, Path.cwd()):
            if (folder / "driver" / NAME / "driver.vrdrivermanifest").is_file():
                return folder
    except OSError:  # the working folder is gone or closed to us
        pass
    return own


REPO = _checkout()
SOURCE = REPO / "driver"
STAGE = REPO / "build" / "driver" / NAME
TARGET = REPO / "build" / "driver-target"
STEAMVR_APP_ID = "250820"


def platform_folder(machine: str | None = None) -> str:
    """SteamVR's bin/ subfolder for this host (win64, linux64, or linuxarm64)."""
    if host.WINDOWS:
        return "win64"
    return steamvr._linux_arch_dir(machine) or "linux64"


# Where SteamVR looks for a driver's binary in its folder, and what cargo names it.
PLATFORM_FOLDER = platform_folder()
if host.WINDOWS:
    DLL_NAME, CARGO_OUTPUT = "driver_sergulath.dll", "driver_sergulath.dll"
else:
    DLL_NAME, CARGO_OUTPUT = "driver_sergulath.so", "libdriver_sergulath.so"


def binary(folder: Path = STAGE) -> Path:
    """The driver's binary inside a staged driver folder (bin/win64, bin/linux64, or bin/linuxarm64)."""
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


def click(hand: str, button: str, hold: float) -> float:
    """Return the time of the first release attempt, before any UDP retries."""
    # A lost acknowledgement may mean the down already took effect.
    try:
        send(f"button {hand} {button} 1", attempts=1)
        time.sleep(hold)
    finally:
        released = time.monotonic()
        send(f"button {hand} {button} 0")
    return released


def state() -> dict:
    reply = send("state")
    try:
        record = json.loads(reply)
    except (ValueError, RecursionError) as exc:
        raise DriverError("invalid JSON in driver state reply") from exc
    if not isinstance(record, dict):
        raise DriverError("expected a JSON object in driver state reply")
    return record


def hold_worn(on: bool, timeout: float = 3.0) -> None:
    """Hold the headset's proximity input on this PC at true, or let go of it; wait until SteamVR took it."""
    if not on:
        send("worn release")
        return
    try:
        send("worn hold")
        deadline = time.monotonic() + timeout
        while True:
            error = state().get("worn_error")
            if error is not None and type(error) is not int:
                raise DriverError("invalid worn_error in driver state reply")
            if error == 0:
                return
            if time.monotonic() >= deadline:
                reason = f"input error {error}" if error is not None else "no answer in time"
                raise DriverError(f"SteamVR did not take the headset's proximity input ({reason})")
            time.sleep(0.1)
    except BaseException:
        send("worn release")
        raise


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


def read_pose(openvr, hand: str, *, expected_index: int | None = None):
    """The virtual controller's pose as apps see it (standing), or None without a valid pose. A real
    controller that has the hand's role is not taken for it."""
    from .placement import to_rows

    system = openvr.VRSystem()
    role = openvr.TrackedControllerRole_LeftHand if hand == "left" else openvr.TrackedControllerRole_RightHand
    index = system.getTrackedDeviceIndexForControllerRole(role)
    if (index >= openvr.k_unMaxTrackedDeviceCount or expected_index not in (None, index)
            or not system.isTrackedDeviceConnected(index)):
        return None
    if system.getStringTrackedDeviceProperty(index, openvr.Prop_SerialNumber_String) != f"SERGULATH-{hand.upper()}":
        return None
    pose = system.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, openvr.k_unMaxTrackedDeviceCount)[index]
    if not pose.bPoseIsValid:
        return None
    matrix = to_rows(pose.mDeviceToAbsoluteTracking)
    return matrix if all(math.isfinite(value) for row in matrix for value in row) else None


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
    override = (os.environ.get("VR_PATHREG_OVERRIDE") or "").strip()
    if override:
        return Path(override)
    if host.WINDOWS:
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "openvr" / "openvrpaths.vrpath"
        return Path.home() / ".config" / "openvr" / "openvrpaths.vrpath"
    return steamvr._default_vrpath()


def openvr_paths() -> dict:
    path = openvr_paths_file()
    return steamvr.read_path_registry(path) if path.is_file() else {}


def config_folder() -> Path:
    """Where SteamVR keeps its settings and play areas. SteamVR writes the list that names it."""
    configs = openvr_paths().get("config") or []
    if configs:
        return Path(configs[0])
    path = openvr_paths_file()
    why = f"{path} lists no config folder" if path.is_file() else f"{path} does not exist"
    raise RuntimeError(f"SteamVR's settings folder is not known: {why}. Install SteamVR if this PC does not have it, and start it once")


def replace_file(path: Path, text: str) -> None:
    """Write a file of SteamVR's, or a snapshot, in one go: when that fails, the file is as it was and nothing is
    left beside it. A link stays a link, and the permissions stay."""
    real = path.resolve() if path.is_symlink() else path
    temporary = real.with_name(f".{real.name}.{os.getpid()}.{os.urandom(8).hex()}.sergulath-tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        if not host.WINDOWS:  # there it is only "read-only"
            with suppress(OSError):  # there was no file, or the disk has no permissions
                shutil.copymode(real, temporary)
        temporary.replace(real)
    except OSError as e:
        raise RuntimeError(f"cannot write {path} ({e.strerror or e})") from e
    finally:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)


def registered_folders(paths: dict | None = None) -> list[str]:
    paths = openvr_paths() if paths is None else paths
    return list(paths.get("external_drivers") or [])


def is_registered(folder: Path = STAGE, paths: dict | None = None) -> bool:
    want = os.path.normcase(os.path.normpath(str(folder)))
    return any(os.path.normcase(os.path.normpath(f)) == want for f in registered_folders(paths))


def vrpathreg(machine: str | None = None) -> Path:
    folder = platform_folder(machine)
    name = "vrpathreg.exe" if host.WINDOWS else "vrpathreg"
    candidates: list[Path] = [Path(r) for r in (openvr_paths().get("runtime") or []) if r]
    if host.LINUX:
        seen = {os.path.normpath(str(p)) for p in candidates}
        for runtime in steamvr._LINUX_SYSTEM_RUNTIMES:
            key = os.path.normpath(str(runtime))
            if key not in seen:
                candidates.append(runtime)
                seen.add(key)
    for runtime in candidates:
        exe = runtime / "bin" / folder / name
        if exe.is_file():
            return exe
    raise DriverError(f"SteamVR's vrpathreg was not found (looked under bin/{folder})")


UNSUPPORTED = ("the virtual controller driver is built only as a Windows DLL (bin/win64) or a Linux library "
               "(bin/linux64 or bin/linuxarm64)")


def require_supported() -> None:
    """Require Windows or Linux (driver build and staging target win64, linux64, and linuxarm64)."""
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
        raise DriverError(f"no driver sources at {SOURCE}: run this in the folder of the cloned repository")
    if steamvr_holds(STAGE):
        raise DriverError("SteamVR has the staged driver loaded; quit SteamVR (or `driver unregister --restart`) first")
    command = [cargo] + ([f"+{toolchain}"] if toolchain else []) + [
        "build", "--release", "--lib", "--manifest-path", str(SOURCE / "Cargo.toml")]
    target = Path(target_dir or os.environ.get("CARGO_TARGET_DIR") or TARGET)
    try:
        subprocess.run(command, check=True, env=dict(os.environ, CARGO_TARGET_DIR=str(target)))
    except FileNotFoundError as e:
        raise DriverError(f"`{cargo}` was not found: building the driver needs Rust (https://rustup.rs). "
                          "If it is installed, give the path of its cargo with --cargo") from e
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


# The logs in Steam's logs folder that say why a start failed: vrstartup.txt has vrstartup's
# VR_Init error; on Linux, vrstartup-linux.txt has the Steam Linux Runtime's own output and
# vrcompositor.txt the compositor's error, which vrstartup.txt shows only as a failed connection.
STARTUP_LOGS = ("vrstartup.txt", "vrstartup-linux.txt", "vrcompositor.txt")
# The most read from each log after a failed start: the signs are its last lines, and a start
# writes far less than this.
MAX_LOG_READ = 1 << 20
# How long reading those logs may take, before the start and after a failed one.
LOG_READ_S = 5.0


def best_effort(fn, default, seconds: float = LOG_READ_S):
    """fn() when it returns within `seconds` without raising, else `default`. The startup logs only
    explain a failure: reading them must neither stop nor hold up a start or the report of its
    failure, so the read runs in a daemon thread that is left behind if it stalls."""
    result = []

    def run():
        try:
            result.append(fn())
        except Exception:  # noqa: BLE001 - any failure means "no diagnostics"
            pass

    worker = threading.Thread(target=run, name="sergulath-startup-logs", daemon=True)
    try:
        worker.start()
    except RuntimeError:  # no thread to be had (resource limits): go on without diagnostics
        return default
    worker.join(seconds)
    return result[0] if result else default


def startup_logs_folder() -> Path | None:
    """Steam's logs folder, where SteamVR writes its startup logs (None when not found). Before
    SteamVR has written vrserver.txt (a first start), it is the logs folder under Steam's own folder."""
    folder = steamvr_status.steam_logs_folder()
    if folder is None:
        steam = host.steam_root()
        folder = steam / "logs" if steam else None
    return folder


Mark = tuple[int, tuple[int, int] | None]  # a log's size, and which file it is (None: unknown)


def _identity(info: os.stat_result) -> tuple[int, int] | None:
    return (info.st_dev, info.st_ino) if info.st_ino else None


def log_marks(folder: Path | None) -> dict[str, Mark]:
    """How long each startup log is now and which file it is, so that what a start adds can be read
    afterwards."""
    marks: dict[str, Mark] = {}
    for name in STARTUP_LOGS if folder else ():
        try:
            info = (folder / name).stat()
            marks[name] = (info.st_size, _identity(info))
        except OSError:
            marks[name] = (0, None)
    return marks


def written_since(folder: Path | None, marks: dict[str, Mark]) -> dict[str, str]:
    """What each startup log gained since `log_marks`, and at most its last MAX_LOG_READ bytes. A
    log started anew (another file, or a shorter one) is read from its start. Anything but a plain
    file is left unread: it is opened without waiting (a pipe would wait for a writer) and checked
    as the file that was opened."""
    texts: dict[str, str] = {}
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    for name in STARTUP_LOGS if folder else ():
        try:
            fd = os.open(folder / name, flags)
        except OSError:
            continue
        try:
            with os.fdopen(fd, "rb") as f:
                info = os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode):
                    continue
                size, identity = marks.get(name, (0, None))
                current = _identity(info)
                same = identity is None or current is None or identity == current
                start = size if same and info.st_size >= size else 0
                f.seek(max(start, info.st_size - MAX_LOG_READ))
                texts[name] = f.read(MAX_LOG_READ).decode("utf-8", "replace")
        except OSError:
            continue
    return texts


def start_failure_hint(texts: dict[str, str], folder: Path | None) -> str:
    """Why SteamVR did not start, from what its startup logs gained during the start (`texts`: log
    name -> text). The signs are the ones measured on Linux on 2026-11-29 and 2026-12-01."""
    def shows(name: str, sign: str) -> bool:
        return sign in texts.get(name, "")

    if shows("vrstartup-linux.txt", "is steam-runtime-launcher-service running?"):
        return ("SteamVR could not reach Steam's runtime launcher service (vrstartup-linux.txt: 'is "
                "steam-runtime-launcher-service running?'): on Linux, Steam has to be running and signed in, since "
                "SteamVR starts its compositor through that service")
    if shows("vrcompositor.txt", "CannotDRMLeaseDisplay"):
        return ("the compositor could not lease a display for the headset (vrcompositor.txt: "
                "VRInitError_Compositor_CannotDRMLeaseDisplay): on Linux under Wayland, SteamVR's compositor needs "
                "direct mode, a headset display the desktop hands over by DRM lease, and found none")
    if shows("vrstartup.txt", "Hmd Not Found (108)"):
        return ("no headset was found (vrstartup.txt: 'Hmd Not Found (108)'): connect the headset and turn it on, "
                "or start SteamVR with the virtual headset (`sergulath hmd on`)")
    if folder is None:
        return ("Steam's logs folder was not found or could not be read, so SteamVR's startup log (vrstartup.txt) "
                "was not read")
    return f"see SteamVR's log {folder / 'vrstartup.txt'} for why"


def _up() -> bool:
    """Whether SteamVR runs, and still does after the few seconds more that the server takes before
    clients and drivers are ready: a compositor that fails can quit in that time."""
    if steamvr.missing_processes():
        return False
    time.sleep(8)
    return not steamvr.missing_processes()


def start_steamvr(timeout: float = 90.0, attempts: int = 2) -> None:
    """Start SteamVR through Steam (so it runs as Steam's child, as it normally does).

    A wireless headset (a Steam Frame over Steam Link) sometimes does not come back to a SteamVR
    started moments after the previous one quit: vrserver runs, but the compositor never starts
    (vrserver.txt: VRInitError_Driver_WirelessHmdNotConnected). Quitting and starting once more
    brought it back (2026-11-23), so a start that times out is tried again. When the last try
    fails too, the error says what SteamVR's startup logs gained during the start.
    """
    launcher = host.steam_launcher()
    if launcher is None:
        raise DriverError(f"Steam was not found ({host.steam_not_found_hint()})")
    def snapshot():
        folder = startup_logs_folder()
        return folder, log_marks(folder)

    logs, marks = best_effort(snapshot, (None, {}))
    for attempt in range(1, attempts + 1):
        subprocess.Popen([*launcher, "-applaunch", STEAMVR_APP_ID], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if _wait(_up, timeout):
            return
        if attempt == attempts:
            hint = start_failure_hint(best_effort(lambda: written_since(logs, marks), {}), logs)
            raise DriverError("SteamVR did not start within %d s (%d attempts); %s" % (timeout, attempts, hint))
        quit_steamvr()
        time.sleep(5)


def restart_steamvr() -> None:
    quit_steamvr()
    start_steamvr()


def undo_stop(cause: BaseException) -> None:
    """Start SteamVR again when `cause` prevented the change that it was stopped for."""
    try:
        if "vrserver.exe" in steamvr.running_processes():  # the stop was interrupted, and SteamVR may still go down
            quit_steamvr()
        start_steamvr()
    except Exception as e:
        raise DriverError(f"{str(cause) or type(cause).__name__}. Nothing was changed, but SteamVR could not be "
                          f"started again ({e})") from cause
