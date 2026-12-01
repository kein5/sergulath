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


def isolated_env(folder: Path) -> dict[str, str]:
    """Environment variables that give the app a settings folder of its own (ground rule 4).

    ASTAROT_CONFIG_DIR holds config.json, logs and models (VRCT_CONFIG_DIR up to 0.6.x). On Linux
    the release builds keep other data in a data folder of their own (ASTAROT_DATA_DIR, by default
    ~/.local/share/astarot), so that goes inside the folder too; WebView2 (Windows) likewise."""
    folder = Path(folder).resolve()
    return {
        "ASTAROT_CONFIG_DIR": str(folder),
        "VRCT_CONFIG_DIR": str(folder),
        "ASTAROT_DATA_DIR": str(folder / "data"),
        "VRCT_DATA_DIR": str(folder / "data"),
        "WEBVIEW2_USER_DATA_FOLDER": str(folder / "webview"),
    }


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
    names = [profile_app["process"]]
    for legacy in profile_app.get("legacy_process", []):
        if legacy not in names:
            names.append(legacy)
    return names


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
    override = os.environ.get("SERGULATH_APP_EXE", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    primary = host.expand_path(profile_app["exe"])
    if primary.is_file():
        return primary
    for raw in profile_app.get("legacy_exe", []):
        candidate = host.expand_path(raw)
        if candidate.is_file():
            return candidate
    return primary


def main_window_shown(pid: int, title: str) -> bool:
    if not host.WINDOWS:  # Linux: the app's windows on the accessibility bus (also under Wayland)
        from . import uia

        return any(w["title"] == title and w["showing"] and not w["minimized"] for w in uia.top_windows(pid))
    return any(w.pid == pid and w.title == title and w.visible and not w.minimized for w in window_capture.windows())


def show_main_window(profile_app: dict, wait_s: float = 10.0) -> int:
    """Bring the running app's main window up; return its pid. Raises if the app does not run."""
    pid = running_pid_for(profile_app)
    if pid is None:
        names = " or ".join(process_names(profile_app))
        raise RuntimeError(f"{names} is not running; start the app first")
    title = profile_app["main_window_title"]
    if main_window_shown(pid, title):
        return pid
    exe = executable(profile_app)
    host.spawn([str(exe)], cwd=str(exe.parent), env=launch_env())
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if main_window_shown(pid, title):
            return pid
        time.sleep(0.3)
    raise RuntimeError(f"the main window '{title}' did not appear within {wait_s:.0f} s")
