"""What differs between Windows and Linux: the process list, Steam's folders, starting Steam and
ending processes. The rest of the package asks here instead of the system's own calls or the registry.

Process names keep the Windows spelling on both systems (lower case, ending in `.exe`), so
callers compare one name: on Linux `vrserver` is listed as `vrserver.exe`.

Features that are unavailable on the current operating system (for example outside Windows and
Linux, or when a Linux desktop lacks `DISPLAY`) raise `NotSupportedHere` (helpers may also call
`require_windows` for Windows-only paths). Missing Linux AT-SPI Python bindings raise
`RuntimeError` instead. The command line turns `NotSupportedHere` into a one-line message and exit
code 1, with `"status": "unsupported"` in JSON output.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

WINDOWS = sys.platform == "win32"
LINUX = sys.platform.startswith("linux")
CLEANUP_S = 180.0  # an interrupted command may have to restart SteamVR to undo what it did
# After Ctrl+C. Less than CLEANUP_S: who waits here may be a suite's step, and has its own change to undo after this.
INTERRUPTED_S = CLEANUP_S / 2
SAY_AFTER_S = 2.0  # how long that goes on without a word


def system_name() -> str:
    if WINDOWS:
        return "Windows"
    if sys.platform.startswith("linux"):
        return "Linux"
    return sys.platform


class NotSupportedHere(RuntimeError):
    """A feature this operating system does not have."""

    def __init__(self, feature: str, why: str):
        self.feature = feature
        self.why = why
        super().__init__(f"{feature} is not available on {system_name()}: {why}")


def require_windows(feature: str, why: str) -> None:
    if not WINDOWS:
        raise NotSupportedHere(feature, why)


# ---- paths -----------------------------------------------------------------------------------

_XDG_DEFAULTS = {"XDG_CONFIG_HOME": ".config", "XDG_DATA_HOME": ".local/share", "XDG_STATE_HOME": ".local/state",
                 "XDG_CACHE_HOME": ".cache"}


def expand_path(text: str) -> Path:
    """A profile's path with its variables filled in: `%LOCALAPPDATA%` on Windows; `~` and
    `${XDG_CONFIG_HOME}` and the other XDG folders on Linux, with their defaults when unset."""
    if not WINDOWS:
        home = Path.home()
        for name, default in _XDG_DEFAULTS.items():
            value = os.environ.get(name) or str(home / default)
            text = text.replace("${" + name + "}", value).replace("$" + name, value)
    return Path(os.path.expanduser(os.path.expandvars(text)))


# ---- processes -----------------------------------------------------------------------------

def program_found(name: str) -> bool:
    """Whether `subprocess.run([name, ...])` finds a program to start."""
    if not WINDOWS:
        return shutil.which(name) is not None
    # Not `shutil.which`: it also finds npm.cmd for `npm`, which CreateProcess does not, and it does
    # not look in the folders that CreateProcess searches besides PATH.
    import ctypes
    from ctypes import wintypes

    search = ctypes.WinDLL("kernel32").SearchPathW
    search.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPWSTR, ctypes.c_void_p]
    search.restype = wintypes.DWORD
    found = ctypes.create_unicode_buffer(32768)  # room for the longest path
    return search(None, name, ".exe", len(found), found, None) != 0 and not os.path.isdir(found.value)


def normalize(name: str) -> str:
    """A process name in the form the package compares: lower case, ending in `.exe`."""
    name = name.strip().lower()
    return name if name.endswith(".exe") else name + ".exe"


def windows_processes() -> list[tuple[str, int, int]]:
    """(name, pid, parent pid) of every process on Windows, from the system itself: `tasklist` writes "?" for each
    letter of a name that its code page lacks."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        found, entry = [], Entry(dwSize=ctypes.sizeof(Entry))
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found.append((entry.szExeFile, entry.th32ProcessID, entry.th32ParentProcessID))
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return found
    finally:
        kernel32.CloseHandle(snapshot)


def _linux_name(proc: Path) -> str | None:
    """The program's file name: from /proc/PID/exe when readable, else argv[0], else comm (which
    the kernel cuts to 15 characters)."""
    try:
        target = os.readlink(proc / "exe")
        return os.path.basename(target.removesuffix(" (deleted)"))
    except OSError:
        pass
    try:
        argv0 = (proc / "cmdline").read_bytes().split(b"\0", 1)[0].decode("utf-8", "replace")
        if argv0:
            return os.path.basename(argv0.split(" ", 1)[0])
    except OSError:
        pass
    try:
        return (proc / "comm").read_text(encoding="utf-8", errors="replace").strip() or None
    except OSError:
        return None


def _stat_fields(path: Path) -> list[bytes]:
    """Fields after the parenthesized command name in Linux /proc/PID/stat, or [] if malformed."""
    _, sep, after = path.read_bytes().rpartition(b")")
    return after.split() if sep else []


def linux_process_state(proc: Path) -> tuple[str | None, str | None]:
    """State and start ticks from /proc/PID/stat (fields 3 and 22)."""
    try:
        fields = _stat_fields(proc / "stat")
    except OSError:
        return None, None
    state = fields[0].decode("ascii", "replace") if fields else None
    ticks = fields[19].decode("ascii") if len(fields) > 19 and fields[19].isdigit() else None
    return state, ticks


def _proc_table(root: Path = Path("/proc")) -> list[tuple[str, int]]:
    found = []
    try:
        entries = list(os.scandir(root))
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        proc = Path(entry.path)
        name = _linux_name(proc)
        if name and linux_process_state(proc)[0] not in ("Z", "X", "x"):
            found.append((normalize(name), int(entry.name)))
    return found


def process_table() -> list[tuple[str, int]]:
    """(name, pid) of every running process, names normalized (see `normalize`)."""
    return [(name.lower(), pid) for name, pid, _ in windows_processes()] if WINDOWS else _proc_table()


def running_names() -> set[str]:
    return {name for name, _ in process_table()}


def pids(name: str) -> list[int]:
    want = normalize(name)
    return [pid for found, pid in process_table() if found == want]


def parent_map(root: Path = Path("/proc")) -> dict[int, int]:
    """pid -> parent pid on Linux, read from /proc/PID/stat."""
    parents = {}
    try:
        entries = list(os.scandir(root))
    except OSError:
        return parents
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            rest = _stat_fields(Path(entry.path) / "stat")
        except OSError:
            continue
        if len(rest) > 1 and rest[1].isdigit():
            parents[int(entry.name)] = int(rest[1])
    return parents


def tree(root_pid: int, parents: dict[int, int]) -> list[int]:
    """[root_pid, ...descendants] from a pid -> parent map, or [] when root_pid is not in it."""
    if root_pid not in parents:
        return []
    children: dict[int, list[int]] = {}
    for pid, ppid in parents.items():
        children.setdefault(ppid, []).append(pid)
    found, stack = [root_pid], [root_pid]
    while stack:
        for child in children.get(stack.pop(), ()):
            if child not in found:
                found.append(child)
                stack.append(child)
    return found


def process_path(pid: int) -> Path | None:
    """The executable of a running process, or None when it cannot be read."""
    if WINDOWS:
        from . import window_capture

        name = window_capture.full_process_path(pid)
        return Path(name) if name else None
    try:
        return Path(os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)"))
    except OSError:
        return None


def maps_file(pid: int, path: Path) -> bool:
    """Whether a Linux process has this file mapped (a loaded shared library), from /proc/PID/maps.

    A process in the Steam Linux Runtime sees the home folder at the same path, so the path it
    maps is the host's path."""
    want = os.path.realpath(path)
    try:
        with open(f"/proc/{pid}/maps", encoding="utf-8", errors="replace") as maps:
            return any(line.rstrip("\n").endswith(" " + want) or line.rstrip("\n").endswith(" " + want + " (deleted)")
                       for line in maps)
    except OSError:
        return False


TASKKILL_TIMEOUT_S = 15


def end(names: list[str], force: bool = False, with_children: bool = False) -> None:
    """Ask processes to end by name (Windows: taskkill; Linux: SIGTERM, or SIGKILL with force)."""
    if WINDOWS:
        for name in names:
            subprocess.run(["taskkill", *(["/F"] if force else []), *(["/T"] if with_children else []), "/IM", name],
                           capture_output=True, timeout=TASKKILL_TIMEOUT_S,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    wanted = {normalize(n) for n in names}
    targets = [pid for name, pid in _proc_table() if name in wanted]
    if with_children and targets:
        parents = parent_map()
        targets = list(dict.fromkeys(p for root in targets for p in tree(root, parents) or [root]))
    for pid in targets:
        try:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


def spawn(command: list[str], cwd: str | None = None, env: dict | None = None) -> subprocess.Popen:
    """Start a program that outlives this command and does not write to its output (an app under
    check, Steam): detached on Windows; on Linux in a session of its own (its process group is
    `end_group`'s), with its standard streams on /dev/null so stdout keeps only this command's data."""
    if WINDOWS:
        return subprocess.Popen(command, cwd=cwd, env=env, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


def end_group(proc: subprocess.Popen, force: bool = False) -> None:
    """End a program started by `spawn` with everything it started (Windows: taskkill /T; Linux:
    its process group, which its helpers share unless they made sessions of their own)."""
    if WINDOWS:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           timeout=TASKKILL_TIMEOUT_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (subprocess.TimeoutExpired, OSError):
            with suppress(OSError):
                proc.kill()
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL if force else signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def _communicate(process: subprocess.Popen, timeout: float | None = None, waiting=None) -> tuple[str | None, str | None]:
    """`process.communicate`, but Ctrl+C, which the command got too, leaves it INTERRUPTED_S to undo what it did.
    `waiting` is called when that takes a while. Another Ctrl+C ends the wait."""
    try:
        return process.communicate(timeout=timeout)
    except KeyboardInterrupt:
        interrupted = time.monotonic()
        while process.poll() is None and (waited := time.monotonic() - interrupted) < INTERRUPTED_S:
            if waiting and waited > SAY_AFTER_S:
                waiting()
                waiting = None
            with suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=0.1)  # a full pipe would stop its cleanup
        raise


def run_attached(command: list[str], waiting=None) -> int:
    """`subprocess.run(command).returncode`, but the command can undo what it did after Ctrl+C: see `_communicate`."""
    with subprocess.Popen(command) as process:
        try:
            _communicate(process, waiting=waiting)
        except BaseException:
            process.kill()
            raise
    return process.returncode


def run_within(command: list[str], *, timeout: float | None, env: dict | None = None) -> subprocess.CompletedProcess:
    """`subprocess.run` with the output captured as text; after `timeout` seconds, TimeoutExpired
    with what the command printed (on Windows None while a program that it started keeps it open).
    After Ctrl+C the command can undo what it did: see `_communicate`.

    On Linux a command whose time is up is first interrupted as by Ctrl+C, together with what it
    started, so that it can undo what it did (`frame worn run`). What is left after CLEANUP_S is
    killed. A program with a session of its own (`spawn`) is left alone. Windows has no such
    interruption for one command: it is killed at once, and what it started goes on, also when
    that keeps the command's output open."""
    # A shell starts `command &` with SIGINT ignored. Children inherit that, and could not be interrupted.
    ignored = (LINUX and threading.current_thread() is threading.main_thread()
               and signal.getsignal(signal.SIGINT) is signal.SIG_IGN)
    if ignored:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", errors="replace")
    finally:
        if ignored:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
    with process:
        try:
            stdout, stderr = _communicate(process, timeout)
        except subprocess.TimeoutExpired as expired:
            if LINUX:
                _end_overdue(process)
            process.kill()
            try:
                expired.output, expired.stderr = process.communicate(timeout=1)
            except subprocess.TimeoutExpired as held:  # something that it started holds its output open
                expired.output, expired.stderr = _so_far(held.output), _so_far(held.stderr)
                if WINDOWS:
                    # To read on or to close the pipes would wait for that program, so they are left
                    # to the reader threads, which end with it.
                    process.stdout = process.stderr = None
            raise
        except BaseException:
            process.kill()
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _so_far(printed: bytes | None) -> str | None:
    """As text, what TimeoutExpired has of an output: bytes, and None on Windows or when nothing was printed."""
    if printed is None:
        return None if WINDOWS else ""
    return printed.decode("utf-8", "replace").replace("\r\n", "\n")


def _end_overdue(process: subprocess.Popen) -> None:
    group = os.getpgrp()  # a terminal's Ctrl+C reaches this group too
    started = _running_in(group, tree(process.pid, parent_map()))
    deadline = time.monotonic() + CLEANUP_S
    try:
        _signal(started, signal.SIGINT)
        while _running_in(group, started) and time.monotonic() < deadline:
            with suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=0.1)  # a full pipe would stop its cleanup
            time.sleep(0.05)
    finally:
        _signal(_running_in(group, dict.fromkeys([*started, *tree(process.pid, parent_map())])), signal.SIGKILL)


def _running_in(group: int, pids, root: Path = Path("/proc")) -> list[int]:
    """Those of these Linux processes that run (are no zombies) and belong to this process group."""
    found = []
    for pid in pids:
        with suppress(OSError):
            fields = _stat_fields(root / str(pid) / "stat")
            if len(fields) >= 3 and fields[0] not in (b"Z", b"X", b"x") and fields[2].isdigit() and int(fields[2]) == group:
                found.append(pid)
    return found


def _signal(pids: list[int], number: int) -> None:
    for pid in pids:
        with suppress(ProcessLookupError, PermissionError):
            os.kill(pid, number)


@contextmanager
def undone_when_told_to_end():
    """On Linux, `kill` and a closed terminal end what runs inside as Ctrl+C does, so that it can undo what it did.
    By default they end a process on the spot. More of them do not stop the undoing. Another Ctrl+C does."""
    told = False

    def tell(number, _frame):
        nonlocal told
        again, told = told, True
        # A closed terminal sends another SIGHUP, also to what the undoing starts, such as ssh. That inherits this.
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        if number != signal.SIGINT:
            if again:
                return
            own = os.getpid()  # `kill` reached only this process, Ctrl+C the ones it runs too
            _signal([pid for pid in _running_in(os.getpgrp(), tree(own, parent_map())) if pid != own], number)
        raise KeyboardInterrupt

    before = {}
    if hasattr(signal, "SIGHUP") and threading.current_thread() is threading.main_thread():  # Windows has none
        # What is ignored stays so: `nohup` does that to SIGHUP, and a shell's `command &` to SIGINT.
        usual = {signal.SIGTERM: signal.SIG_DFL, signal.SIGHUP: signal.SIG_DFL, signal.SIGINT: signal.default_int_handler}
        before = {number: handler for number, handler in usual.items() if signal.getsignal(number) is handler}
    try:
        for number in before:
            signal.signal(number, tell)
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


# ---- Steam -----------------------------------------------------------------------------------

def _registry_value(name: str) -> str | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return winreg.QueryValueEx(key, name)[0] or None
    except (ImportError, OSError):
        return None


def linux_steam_roots(home: Path | None = None) -> list[Path]:
    """Where Steam keeps its folder on Linux, most usual first (native, then Flatpak)."""
    home = home or Path.home()
    return [home / ".steam" / "steam", home / ".local" / "share" / "Steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam"]


def steam_root() -> Path | None:
    """Steam's own folder (holding logs/ and config/), or None when not found."""
    if WINDOWS:
        value = _registry_value("SteamPath")
        return Path(value) if value else None
    for candidate in linux_steam_roots():
        if candidate.is_dir():
            return candidate.resolve()
    return None


def steam_launcher() -> list[str] | None:
    """The command that runs Steam (to hand it `-applaunch`), or None when Steam is not found."""
    if WINDOWS:
        value = _registry_value("SteamExe")
        return [value] if value and Path(value).is_file() else None
    found = shutil.which("steam")
    return [found] if found else None


def steam_not_found_hint() -> str:
    return ("HKCU\\Software\\Valve\\Steam\\SteamExe" if WINDOWS else "`steam` on PATH")
