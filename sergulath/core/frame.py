"""Reach a standalone headset (a Steam Frame) over SSH with a dedicated key. Read-only use:
scripts are fed to the headset's own python3 on stdin, files go to a private temporary folder
there and are removed after they are copied back."""

from __future__ import annotations

import json
import os
import posixpath
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from . import png


def validate_ssh_name(option: str, value: str) -> str | None:
    """Error message when an SSH --host or --user value is blank, starts with '-', or holds whitespace, '@' or control chars."""
    if not value.strip():
        return f"{option} requires a non-empty value"
    if value.startswith("-") or any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F or c == "@" for c in value):
        return f"{option} must not start with '-' or contain whitespace, '@' or control characters"
    return None


@dataclass
class Target:
    host: str = "10.35.78.1"  # the Frame on its USB Wi-Fi link
    user: str = "steamos"  # fixed by Valve for the Steam Frame
    key: Path = Path(os.path.expanduser("~/.ssh/id_ed25519_steamframe"))

    def ssh_base(self, program: str = "ssh") -> list[str]:
        return [program, "-i", str(self.key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=8", "--"]

    @property
    def login(self) -> str:
        return f"{self.user}@{self.host}"


def _run(args: list[str], stdin: str | None = None, timeout: float = 90) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:  # 255 is what ssh and scp return themselves when the connection fails
        return subprocess.CompletedProcess(args, 255, "", f"no answer within {timeout:g} s")
    except FileNotFoundError as e:
        raise RuntimeError(f"`{args[0]}` was not found: the headset is reached with OpenSSH, so install its client") from e


def _reason(done: subprocess.CompletedProcess) -> str:
    """The exit code and the last line of stderr: ssh and scp may print warnings before the error."""
    lines = done.stderr.strip().splitlines()
    return f"exit {done.returncode}" + (f": {lines[-1][:300]}" if lines else "")


def openvr_env() -> list[str]:
    """The environment a probe needs on the headset to load OpenVR, as shell assignments."""
    # Forward only the explicit headset override so a PC-local SERGULATH_OPENVR_LIB never breaks SSH probes.
    openvr_lib = (os.environ.get("SERGULATH_FRAME_OPENVR_LIB") or "").strip()
    parts = [f"SERGULATH_OPENVR_LIB={shlex.quote(openvr_lib)}"] if openvr_lib else []
    ld_dir = posixpath.dirname(openvr_lib) or "/opt/steamvr/bin/linuxarm64"
    return parts + [f"LD_LIBRARY_PATH={shlex.quote(ld_dir)}"]


def overlay_states(target: Target, keys: list[str], save_to: Path | None,
                   on_left: Callable[[str, str], None] | None = None) -> list[dict]:
    """Run the overlay probe on the headset; with `save_to`, copy drawn images back there.

    An image that was not copied has `file` None and the reason in `copy_error`. If the probe stopped
    before it read every overlay, a last record has the reason in `error` and the other keys in `unread`.
    `on_left` is called with the headset's temporary folder and the reason if it could not be removed."""
    script = resources.files(__package__).joinpath("frame_probe.py").read_text(encoding="utf-8")
    remote_dir = ""
    if save_to:
        made = _run(target.ssh_base() + [target.login, "mktemp -d /tmp/sergulath.XXXXXX"])
        if made.returncode:
            raise RuntimeError(f"ssh failed: {made.stderr.strip()}")
        remote_dir = made.stdout.strip()
    keys_env = (f"SERGULATH_KEYS_JSON={shlex.quote(json.dumps(keys))}" if any("," in k for k in keys)
                else f"SERGULATH_KEYS={shlex.quote(','.join(keys))}")
    env_parts = [
        keys_env,
        f"SERGULATH_SAVE_DIR={shlex.quote(remote_dir)}",
    ]
    env_parts += openvr_env()
    command = " ".join(env_parts) + " timeout 60 python3 -"
    try:
        done = _run(target.ssh_base() + [target.login, command], stdin=script)
        records = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        if done.returncode and not records:
            raise RuntimeError(f"probe failed on the headset: {(done.stderr or done.stdout).strip()[:300]}")
        answered = {rec.get("key") for rec in records}
        unread = [key for key in keys if key not in answered]
        # The probe's own errors (`init_error`, `interface_error`) have no key and explain themselves.
        if done.returncode and unread and None not in answered:
            timed_out = done.returncode == 124  # from `timeout` above
            records.append({"error": "no answer within 60 s" if timed_out else _reason(done), "unread": unread})
        if save_to:
            save_to.mkdir(parents=True, exist_ok=True)
            for rec in records:
                if rec.get("remote_file"):
                    local = save_to / png.file_name(rec["key"])
                    copied = _run(target.ssh_base("scp") + [f"{target.login}:{rec['remote_file']}", str(local)])
                    rec["file"] = str(local) if copied.returncode == 0 else None
                    if copied.returncode:
                        rec["copy_error"] = _reason(copied)
        return records
    finally:
        if remote_dir:
            removed = _run(target.ssh_base() + [target.login, f"rm -rf {shlex.quote(remote_dir)}"])
            if removed.returncode and on_left:
                on_left(remote_dir, _reason(removed))
