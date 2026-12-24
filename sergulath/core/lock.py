"""One SteamVR, one user of it at a time: a lease shared by every sergulath on this PC.

Commands that start, quit or restart SteamVR, or switch its headset or drivers, run inside
`steamvr(...)`. The lease lives in a per-user state folder, not in the checkout, so two sessions
working from different checkouts see each other. It belongs to an *owner*, the working
folder (or SERGULATH_OWNER): child commands of a suite, or the `hmd off` that follows an `hmd on`
from the same folder, share it; another folder is refused with exit code 4 and who holds it.

While a suite is running, its child commands inherit its suite ID. Independent commands
cannot share that lease even in the same folder. The restriction expires with the live pids.

A lease is kept while either
- a process of the owner is inside a locked command (its pid is alive), or
- the owner left SteamVR changed on purpose (`hold`): `hmd on`, `view open`, `chaperone apply`,
  `settings set` and `sleep run` hold it until `hmd off`, `view close`, `chaperone restore` or
  `settings restore`. A hold names its snapshot file; once that snapshot is restored (renamed)
  or gone, the hold no longer counts.

A lease left by a session that ended without undoing its change can be released with
`sergulath lock release --force` after checking the other session is really gone.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path

from . import host

LEASE_NAME = "steamvr-lease.json"
GUARD_WAIT_S = 5.0
GUARD_STALE_S = 30.0


def sleep_snapshot(lease: dict | None) -> Path | None:
    """The only snapshot eligible for recovery while a sleep hold exists."""
    return next((Path(h["snapshot"]) for h in (lease or {}).get("holds", []) if h["label"] == "sleep"), None)


def hold_kind(label: str) -> str | None:
    """Which change a hold stands for. `settings` names its file, and a suite prefixes `hmd` with its token."""
    if label.startswith("settings "):
        return "settings"
    if label.endswith("-hmd"):
        return "hmd"
    return label if label in ("hmd", "view", "chaperone", "sleep") else None


def undo_command(hold: dict) -> str | None:
    """What the owner runs to undo a held change. A sleep trial has its own verified recovery."""
    kind = hold_kind(hold["label"])
    if kind == "settings":
        return f'sergulath settings restore --snapshot "{hold["snapshot"]}"'
    return {"hmd": "sergulath hmd off", "view": "sergulath view close",
            "chaperone": "sergulath chaperone restore"}.get(kind)


def describe_pids(lease: dict) -> str:
    uncertain = lease.get("unverified_pids", [])
    running = [p for p in lease.get("pids", []) if p not in uncertain]
    text = f"running pids {running or 'none'}"
    if uncertain:
        text += f", unverified pids {uncertain} (check process identity before releasing)"
    return text


class Busy(RuntimeError):
    """Another owner is using SteamVR."""

    def __init__(self, lease: dict):
        self.lease = lease
        saved = sleep_snapshot(lease)
        if saved:
            super().__init__(
                f"SteamVR reserved by sleep trial (owner {lease.get('owner')}, {describe_pids(lease)}). "
                f'After it ends, if still pending, run in the original folder: '
                f'sergulath settings restore --snapshot "{saved}" --restart')
            return
        holds = ", ".join(h["label"] for h in lease.get("holds", [])) or "none"
        commands = filter(None, map(undo_command, reversed(lease.get("holds", []))))
        undo = ", then ".join(f"`{command}`" for command in commands)
        super().__init__(
            f"SteamVR is in use by another sergulath (owner {lease.get('owner')}, command "
            f"{lease.get('command')!r} since {lease.get('since')}, {describe_pids(lease)}, "
            f"holds {holds}); nothing was changed. Wait for it"
            + (f", or undo its change there ({undo})" if undo else "")
            + "; if that session is gone, check `sergulath lock status` before "
            "`sergulath lock release --force --lease-id ID`")


def state_dir() -> Path:
    if os.environ.get("SERGULATH_STATE_DIR"):
        return Path(os.environ["SERGULATH_STATE_DIR"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "sergulath"
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "sergulath"


def lease_file() -> Path:
    return state_dir() / LEASE_NAME


def owner() -> str:
    return os.environ.get("SERGULATH_OWNER") or os.path.normcase(str(Path.cwd().resolve()))


def _process(pid: int) -> tuple[bool, str | None]:
    """Liveness and creation identity. Unknown identity alone never evicts a holder."""
    if pid <= 0:
        return False, None
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5, None  # access denied
        handle = ctypes.c_void_p(handle)
        try:
            code = ctypes.c_uint32()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True, None
            if code.value != 259:
                return False, None
            times = [ctypes.c_uint64() for _ in range(4)]
            if kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return True, str(times[0].value)
            return True, None
        finally:
            kernel32.CloseHandle(handle)
    if host.LINUX:
        state, ticks = host.linux_process_state(Path("/proc") / str(pid))
        if state in ("Z", "X", "x"):
            return False, None
        if ticks:
            try:
                boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
            except OSError:
                return True, None
            return True, f"{boot}:{ticks}"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        pass
    return True, None


def alive(pid: int) -> bool:
    return _process(pid)[0]


def created(pid: int) -> str:
    """Tells a process from a later one with the same PID; "" when this system does not say."""
    return _process(pid)[1] or ""


def read() -> dict | None:
    """The lease, or None without a file. One that cannot be read may still hold a change, so it is an error."""
    path = lease_file()
    try:
        lease = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(lease, dict):
            raise ValueError("not a JSON object")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise RuntimeError(
            f"cannot read the SteamVR lease {path} ({type(e).__name__}: {e}). Try again. If it stays, close all "
            "sergulath clients, move the file away, then undo any change still pending in the folder that made it"
        ) from e
    if isinstance(lease.get("owner"), dict) and "sleep_owner" in lease["owner"]:
        lease["owner"] = lease["owner"]["sleep_owner"]
    return lease


def _try_lock(file) -> bool:
    """Nonblocking exclusive lock, released by closing the file or process exit."""
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            raise
        return False


def _command_file(token: str) -> Path:
    return state_dir() / f"command-{uuid.UUID(hex=token).hex}.lock"


def _command_active(token: str) -> bool | None:
    """A reused PID cannot inherit the previous command's OS lock."""
    try:
        with _command_file(token).open("r+b") as file:
            return not _try_lock(file)
    except (OSError, ValueError):
        return None


def live(lease: dict | None) -> dict | None:
    """The lease with dead pids and spent holds dropped, or None when nothing is left."""
    if not lease:
        return None
    pids = []
    uncertain = []
    tokens = lease.get("tokens", {})
    starts = lease.get("starts", {})
    for pid in lease.get("pids", []):
        running, start = _process(int(pid))
        recorded = starts.get(str(pid))
        if not running or (recorded and start and recorded != start):
            continue
        if not recorded or not start:
            token = tokens.get(str(pid))
            active = _command_active(token) if token else None
            if active is False:
                continue
            if active is None:
                uncertain.append(pid)
        pids.append(pid)
    holds = [h for h in lease.get("holds", []) if h.get("snapshot") and Path(h["snapshot"]).is_file()]
    if not pids and not holds:
        return None
    lease = {**lease, "pids": pids, "holds": holds, "unverified_pids": uncertain,
            "tokens": {str(pid): tokens[str(pid)] for pid in pids if str(pid) in tokens},
            "starts": {str(pid): starts[str(pid)] for pid in pids if str(pid) in starts}}
    if lease.get("hmd_wrapper_pid") not in pids:
        lease.pop("hmd_wrapper_pid", None)
        lease.pop("hmd_wrapper_snapshot", None)
    if lease.get("registration_pid") not in pids:
        lease.pop("registration_pid", None)
    if lease.get("input_pid") not in pids:
        lease.pop("input_pid", None)
    if not set(pids).difference(lease.get("suite_parents", [])):
        lease.pop("suite_id", None)
        lease.pop("suite_parents", None)
    return lease


def _write(lease: dict | None) -> None:
    path = lease_file()
    if lease is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    lease = {k: v for k, v in lease.items() if k != "unverified_pids"}
    lease["generation"] = uuid.uuid4().hex
    # Older clients share leases whenever the on-disk owner equals their string
    # owner. A tagged owner keeps those clients out until verified recovery.
    if sleep_snapshot(lease) or (lease.get("pids") and lease.get("command") in ("sleep run", "sleep restore")):
        lease = {**lease, "owner": {"sleep_owner": lease["owner"]}}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(lease, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _wait_for_guard(deadline: float, doing: str = "updating the lease") -> None:
    if time.monotonic() >= deadline:
        raise Busy({"owner": f"(another sergulath is {doing})", "command": "?", "since": "?"})
    time.sleep(0.05)


@contextmanager
def changing_settings():
    """From reading SteamVR's settings file to writing it, for one process at a time: commands of one owner share
    the lease. Taken before `_guard`, never inside it."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + GUARD_WAIT_S
    with (folder / "steamvr-settings.lock").open("a+b") as mutex:  # kept, like the lease's
        mutex.seek(0)
        while not _try_lock(mutex):
            _wait_for_guard(deadline, "changing SteamVR's settings")
        yield


@contextmanager
def _guard():
    """Serialize even stale-guard recovery. The OS releases the lock on process exit."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + GUARD_WAIT_S
    # Never unlink the OS lock file: waiters must all lock the same file.
    with (folder / (LEASE_NAME + ".lock")).open("a+b") as mutex:
        mutex.seek(0)
        while not _try_lock(mutex):
            _wait_for_guard(deadline)
        with _legacy_guard(folder / (LEASE_NAME + ".guard"), deadline):
            yield


@contextmanager
def _legacy_guard(guard: Path, deadline: float):
    """Block old O_EXCL clients with a marker their delayed unlink cannot remove."""
    while True:
        try:
            guard.mkdir()
            break
        except FileExistsError:
            # The OS lock proves any existing directory was abandoned by a new
            # client. Reuse it without exposing a gap to old clients.
            if guard.is_dir() and not guard.is_symlink():
                break
            try:
                if time.time() - guard.stat().st_mtime > GUARD_STALE_S:
                    raise RuntimeError(
                        f"legacy lease marker {guard}: close all sergulath clients, then remove "
                        "the file if abandoned and retry")
            except FileNotFoundError:
                pass
            _wait_for_guard(deadline)
    try:
        yield
    finally:
        guard.rmdir()


def acquire(command: str, token: str | None = None) -> dict:
    me = owner()
    with _guard():
        previous = read()
        lease = live(previous)
        # A pending trial reserves the runtime for a single recovery, even within one folder.
        # Keep recovery exclusive through the rename, when the hold itself disappears.
        if lease:
            if lease.get("owner") != me:
                raise Busy(lease)
            if sleep_snapshot(lease):
                if command != "settings restore" or lease["pids"]:
                    raise Busy(lease)
                command = "sleep restore"
            exclusive = ("sleep run", "sleep restore")
            if lease["pids"] and (command in exclusive or lease.get("command") in exclusive):
                raise Busy(lease)
        if lease is None:
            lease = {"owner": me, "command": command, "since": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     "pids": [], "holds": []}
        # Ordinary same-folder invocations are not part of a running suite.
        # Claim the entire run under the guard so a concurrent HMD switch
        # cannot interleave between a snapshot check and restoration.
        if lease.get("suite_id"):
            if lease["suite_id"] != os.environ.get("SERGULATH_SUITE_ID"):
                raise Busy(lease)
        elif command == "suite run":
            # A synchronous run wrapper waits for its child. Require every
            # existing process to be an inherited wrapper, never a sibling.
            parents = os.environ.get("SERGULATH_RUN_TOKENS", "").split()
            if any(lease.get("tokens", {}).get(str(pid)) not in parents for pid in lease["pids"]):
                raise Busy(lease)
            lease["suite_parents"] = lease["pids"].copy()
            lease["suite_id"] = uuid.uuid4().hex
        # Same-folder lease sharing must not race a registration check or cleanup.
        if command in ("driver register", "driver unregister", "driver run", "hmd on", "hmd off",
                       "hmd run", "hmd run --with-driver"):
            if lease.get("registration_pid") is not None:
                raise Busy(lease)
            wrapper = lease.get("hmd_wrapper_pid")
            if wrapper is not None:
                # Only inherited driver commands may change registration inside a driver-free HMD run.
                parents = os.environ.get("SERGULATH_RUN_TOKENS", "").split()
                if not command.startswith("driver ") or lease["tokens"].get(str(wrapper)) not in parents:
                    raise Busy(lease)
            key = "hmd_wrapper_pid" if command == "hmd run" else "registration_pid"
            lease[key] = os.getpid()
        # Holding the same lease does not make it safe to interleave a down
        # with another click's state check and finally-up.
        if command.startswith("controller ") or command == "overlay press":
            if lease.get("input_pid") is not None:
                raise Busy(lease)
            lease["input_pid"] = os.getpid()
        pid = os.getpid()
        lease["pids"] = [*lease["pids"], pid]
        lease.setdefault("starts", {})[str(pid)] = _process(pid)[1]
        if token:
            lease.setdefault("tokens", {})[str(pid)] = token
        lease["command"] = command
        _write(lease)
        # Commands killed without cleanup leave an unlocked marker. Retire it
        # only after its token has been removed from the persisted lease.
        old = set((previous or {}).get("tokens", {}).values())
        for stale in old.difference(lease.get("tokens", {}).values()):
            with suppress(OSError, ValueError):
                if _command_active(stale) is False:
                    _command_file(stale).unlink()
        return lease


def release() -> None:
    me = owner()
    with _guard():
        lease = read()
        if not lease or lease.get("owner") != me:
            return
        lease["pids"] = [p for p in lease.get("pids", []) if int(p) != os.getpid()]
        _write(live(lease))


@contextmanager
def steamvr(command: str):
    """Hold the lease while a command changes SteamVR; raises Busy when another owner has it."""
    token = uuid.uuid4().hex
    path = _command_file(token)
    path.parent.mkdir(parents=True, exist_ok=True)
    file = path.open("x+b")
    try:
        with file:
            if not _try_lock(file):
                raise RuntimeError("cannot lock command marker")
            lease = acquire(command, token)
            key = "SERGULATH_SUITE_ID" if command == "suite run" else "SERGULATH_RUN_TOKENS"
            previous = os.environ.get(key)
            try:
                if command == "suite run":
                    os.environ[key] = lease["suite_id"]
                elif command in ("driver run", "hmd run", "hmd run --with-driver"):
                    os.environ[key] = f"{previous or ''} {token}".strip()
                yield
            finally:
                if command in ("suite run", "driver run", "hmd run", "hmd run --with-driver"):
                    if previous is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = previous
                release()
    finally:
        with suppress(OSError):
            path.unlink()


def _hold_record(label: str, snapshot: Path) -> dict:
    return {"label": label, "snapshot": str(snapshot.resolve()), "since": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def reserve_recovery(snapshot: Path) -> None:
    """Recreate a verified trial's lost hold before attempting a restart."""
    with _guard():
        lease = live(read())
        if not lease or lease.get("owner") != owner() or lease["pids"] != [os.getpid()] or lease["holds"]:
            raise Busy(lease or {})
        if not snapshot.is_file():
            raise FileNotFoundError(snapshot)
        lease["command"] = "sleep restore"
        lease["holds"] = [_hold_record("sleep", snapshot)]
        _write(lease)


@contextmanager
def reserving(label: str, snapshot: Path):
    """Keep other lease writers from pruning the hold before its snapshot is visible."""
    me = owner()
    with _guard():
        lease = read() or {"owner": me, "command": label, "since": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                           "pids": [], "holds": []}
        if lease.get("owner") != me:
            raise Busy(lease)
        lease["holds"] = [h for h in lease.get("holds", []) if h.get("label") != label]
        hold = _hold_record(label, snapshot)
        lease["holds"].append(hold)
        if lease.get("hmd_wrapper_pid") == os.getpid() and (label == "hmd" or label.endswith("-hmd")):
            # A settings-only restore spends the hold before the wrapper exits.
            # Keep its identity for nested driver recovery until the PID leaves.
            lease["hmd_wrapper_snapshot"] = hold["snapshot"]
        _write(lease)
        yield


def hold(label: str, snapshot: Path) -> None:
    """Keep the lease after this command until the snapshot is restored."""
    with reserving(label, snapshot):
        pass


def unhold(label: str) -> None:
    me = owner()
    with _guard():
        lease = read()
        if not lease or lease.get("owner") != me:
            return
        lease["holds"] = [h for h in lease.get("holds", []) if h.get("label") != label]
        _write(live(lease))


def lease_id(lease: dict | None) -> str | None:
    """Identify the exact observed generation and surviving claims, including legacy leases."""
    if not lease:
        return None
    return hashlib.sha256(json.dumps(lease, sort_keys=True).encode()).hexdigest()[:24]


def force_release(expected: str | None = None) -> tuple[dict | None, Path | None]:
    """Return the released claims and any sleep reservation that must survive."""
    with _guard():
        lease = read()
        current = live(lease)
        if expected is not None and expected != lease_id(current):
            raise RuntimeError("lease changed; check sergulath lock status again")
        # A delayed operator action must not evict any successor command.
        if current and any(pid not in current["unverified_pids"] or str(pid) in current["tokens"]
                           for pid in current["pids"]):
            raise Busy(current)
        saved = sleep_snapshot(current)
        if saved:
            if not current["pids"]:
                raise Busy(current)
            # Never expose an unreserved interval between clearing stale PIDs
            # and retrying the verified restore, even for the original owner.
            _write({**current, "pids": [], "starts": {}, "tokens": {}})
            return {**current, "holds": []}, saved
        if current and current["holds"] and expected is None:
            raise RuntimeError("pending changes: check sergulath lock status, then use --force --lease-id ID")
        _write(None)
        return lease, None
