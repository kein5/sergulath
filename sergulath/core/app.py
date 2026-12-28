"""The app under check: find its process and bring its main window up.

A tray-resident app (ASTAROT with the tray companion on) has no main window to press buttons in.
Starting its executable a second time hands over to the running instance, which shows its
main window; it does not start a second app.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from . import host, window_capture


# Approved variable/destination pairs. Never take arbitrary paths or environment
# names from a profile. Keep older releases and both platforms covered together.
ASTAROT_DIRS = {
    "ASTAROT_CONFIG_DIR": "settings",
    "VRCT_CONFIG_DIR": "settings",
    "ASTAROT_DATA_DIR": "data",
    "VRCT_DATA_DIR": "data",
    "WEBVIEW2_USER_DATA_FOLDER": "webview",
}


def isolation_settings(info: dict) -> tuple[dict[str, str], str]:
    """Return the validated environment mapping and config format, including legacy defaults."""
    if "isolation" not in info:
        return ASTAROT_DIRS, "astarot-json"
    spec = info["isolation"]
    if not isinstance(spec, dict) or spec.keys() - {"env", "format"}:
        raise ValueError("expected [app.isolation] with env and optional format")
    config_format = spec.get("format", "env-only")
    if config_format not in ("env-only", "astarot-json"):
        raise ValueError("unsupported app.isolation.format")
    mapping = spec.get("env")
    if mapping != ASTAROT_DIRS:
        raise ValueError("app.isolation.env must match the complete approved ASTAROT mapping")
    return mapping, config_format


def isolated_env(folder: Path, mapping: dict[str, str] = ASTAROT_DIRS) -> dict[str, str]:
    """Build child environment overrides for a validated mapping (upgrade uses ASTAROT)."""
    folder = Path(folder).resolve()
    paths = {"settings": folder, "data": folder / "data", "webview": folder / "webview"}
    return {name: str(paths[target]) for name, target in mapping.items()}


def launch_env(env: dict | None = None) -> dict[str, str]:
    """The environment to start the app under check with. On Linux the app's buttons are pressed
    through AT-SPI, which a GTK app joins only without NO_AT_BRIDGE: an environment that sets it
    (some terminals and agent hosts do) would leave nothing to press."""
    env = dict(os.environ if env is None else env)
    if host.LINUX:
        env.pop("NO_AT_BRIDGE", None)
    return env


def process_names(profile_app: dict) -> list[str]:
    """Current process name first, followed by any older names (0.6.x: vrct-vox.exe)."""
    names = {}
    for name in (profile_app["process"], *profile_app.get("legacy_process", [])):
        names.setdefault(host.normalize(name), name)
    return list(names.values())


def running_pid(process: str) -> int | None:
    found = host.pids(process)
    return found[0] if found else None


def running_pid_for(profile_app: dict) -> int | None:
    """Return the first running PID for the app under its current or legacy process names."""
    for name in process_names(profile_app):
        pid = running_pid(name)
        if pid is not None:
            return pid
    return None


def executable(profile_app: dict) -> Path:
    """The app's executable: SERGULATH_APP_EXE when set (an AppImage or an unpacked tar.gz on
    Linux, a ZIP build on Windows), else the profile's install path, falling back to an existing
    legacy path when 0.6.x is installed."""
    given = given_executable()
    if given:
        return given
    if "exe" not in profile_app:
        raise RuntimeError("the profile has no app.exe; set SERGULATH_APP_EXE to the app's executable")
    primary = host.expand_path(profile_app["exe"])
    if primary.is_file():
        return primary
    for raw in profile_app.get("legacy_exe", []):
        candidate = host.expand_path(raw)
        if candidate.is_file():
            return candidate
    return primary


class ExecutableNotGiven(RuntimeError):
    """Bringing the main window up needs the app's executable started again, and none was given."""


def given_executable() -> Path | None:
    """SERGULATH_APP_EXE when set, else None (never the profile's install path)."""
    override = os.environ.get("SERGULATH_APP_EXE", "").strip()
    return Path(override).expanduser().resolve() if override else None


def main_window_shown(pid: int, title: str) -> bool:
    if not host.WINDOWS:  # Linux: the app's windows on the accessibility bus (also under Wayland)
        from . import uia

        return any(w["title"] == title and w["showing"] and not w["minimized"] for w in uia.top_windows(pid))
    return any(w.pid == pid and w.title == title and w.visible and not w.minimized for w in window_capture.windows())


def show_main_window(profile_app: dict, wait_s: float = 10.0, require_given_exe: bool = False) -> int:
    """Bring the running app's main window up; return its pid. Raises if the app does not run.

    With `require_given_exe`, the executable started to bring the window up must be the one in
    SERGULATH_APP_EXE: without it, ExecutableNotGiven is raised and nothing is started. The
    profile's install path may be another build than the one running (an installed ASTAROT
    beside a ZIP build under check), and starting it would run that app on its own settings."""
    pid = running_pid_for(profile_app)
    if pid is None:
        names = " or ".join(process_names(profile_app))
        raise RuntimeError(f"{names} is not running; start the app first")
    title = profile_app["main_window_title"]
    if main_window_shown(pid, title):
        return pid
    exe = given_executable() if require_given_exe else executable(profile_app)
    if exe is None:
        raise ExecutableNotGiven(
            f"the main window '{title}' is not shown, and bringing it up starts the app's executable again; "
            "set SERGULATH_APP_EXE to the executable of the app under check (nothing was started)")
    host.spawn([str(exe)], cwd=str(exe.parent), env=launch_env())
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if main_window_shown(pid, title):
            return pid
        time.sleep(0.3)
    raise RuntimeError(f"the main window '{title}' did not appear within {wait_s:.0f} s")
