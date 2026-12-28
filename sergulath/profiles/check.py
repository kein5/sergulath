"""Offline requirements for the selected command, after platform overrides."""

from __future__ import annotations

import math
from pathlib import PurePosixPath, PureWindowsPath

from ..core import app, upgrade

TARGETS = ("overlay", "overlay-press", "app-process", "app-status", "app-window", "app-home", "caption-sample", "upgrade", "logs")
WINDOW_TARGETS = ("caption-sample", "app-window", "app-home")
HOME_LABELS = ("sample_stop", "close_settings", "back", "open_settings")
# What commands read from [app] to find the app's process, and to work in its windows.
PROCESS_FIELDS = ("app.process", "app.legacy_process")
WINDOW_FIELDS = (*PROCESS_FIELDS, "app.main_window_title", "app.other_windows", "app.exe", "app.legacy_exe")
# The keys of the format (docs/profiles.md): a table of known keys, or None where the value is not a table or
# the profile makes up the keys, such as overlays and buttons. "*" is any key: a language or an overlay.
SCHEMA = {
    "name": None,
    "app": {**dict.fromkeys(("process", "legacy_process", "exe", "legacy_exe", "main_window_title", "log", "legacy_log",
                             "other_windows", "check_settings")), "isolation": dict.fromkeys(("format", "env"))},
    "overlays": None,
    "legacy_overlays": None,
    "captions": dict.fromkeys(("one", "multi")),
    "ui": {"*": dict.fromkeys(("open_settings", "page", "details_prefix", "tab_one", "tab_multi", "sample_start",
                               "sample_stop", "back", "close_settings"))},
    "overlay_pixels": {"bgra": None},
    "laser": {"pitch_up_deg": None},
    "buttons": None,
    "button_bounds": None,
    "target_versions": {"*": dict.fromkeys(("buttons", "button_bounds"))},
    "holders": None,
    "upgrade": dict.fromkeys(("repository", "package_asset", "legacy_package_assets", "stable_manifest", "beta_manifest",
                              "models_dir", "registry_keys", "base_version", "sentinel_settings")),
}


def _is_point(value) -> bool:
    """A spot on an overlay, as `overlay press --button` takes it."""
    return isinstance(value, list) and len(value) == 2 and all(type(x) in (int, float) and 0 <= x <= 1 for x in value)


def _surrounds(value, point) -> bool:
    if not (isinstance(value, list) and _is_point(value[:2]) and _is_point(value[2:])):
        return False
    left, top, right, bottom = value
    return left <= point[0] <= right and top <= point[1] <= bottom


def _is_inside(value) -> bool:
    """A folder below another one. A path that leaves it would have `upgrade check` write elsewhere."""
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        return False
    for cls in (PurePosixPath, PureWindowsPath):
        path = cls(value)
        if not path.parts or path.anchor or ".." in path.parts:
            return False
    return True


def _are_registry_keys(value) -> bool:
    """Keys below HKEY_CURRENT_USER. One that names the root is not found there, so nothing would put it back."""
    return isinstance(value, list) and all(
        isinstance(key, str) and key.strip() and not key.upper().startswith(("\\", "HKEY_", "HKCU\\", "HKLM\\"))
        for key in value)


def _is_address(value) -> bool:
    """A web address, or "" for none."""
    return isinstance(value, str) and (not value or value.startswith(("https://", "http://")))


def _is_version(value) -> bool:
    try:
        return isinstance(value, str) and bool(upgrade.parse_semver(value))
    except ValueError:
        return False


def requirements(profile: dict, target: str, lang: str = "ja", line: str = "one") -> list[dict]:
    """Report each applicable field once. A malformed table blocks checks below it."""
    items = []

    def record(path, expected, status):
        items.append({"path": path, "expected": expected, "status": status})

    def table(parent, key, path, *, optional=False):
        if key not in parent:
            if optional:
                return {}
            record(path, "table", "missing")
        elif not isinstance(parent[key], dict):
            record(path, "table", "invalid")
        else:
            return parent[key]
        return None

    def valid_overlay_key(section, key):
        if key.strip() and "\0" not in key:
            return True
        # Keep an invalid key distinct from a valid press target containing literal quotes.
        path = f"{section}[{key!r}]" if target == "overlay-press" else f"{section}.{key!r}"
        record(path, "non-blank overlay key without NUL", "invalid")
        return False

    def string(parent, key, prefix, *, optional=False):
        path = f"{prefix}.{key}"
        if key not in parent:
            if not optional:
                record(path, "non-empty string", "missing")
            return
        value = parent[key]
        valid = isinstance(value, str) and value.strip()
        record(path, "non-empty string", "ok" if valid else "invalid")

    def strings(value, path):
        valid = isinstance(value, list) and all(isinstance(s, str) and s.strip() for s in value)
        record(path, "list of strings", "ok" if valid else "invalid")

    # A profile can mix releases across overlays and between points and bounds.
    measured = {}
    spots = {}  # section -> overlay -> its table, None where malformed
    for section in ("buttons", "button_bounds"):
        overlays = table(profile, section, section, optional=True)
        spots[section] = None if overlays is None else {
            key: table(overlays, key, f"{section}.{key}") for key in overlays
            if target != "overlay-press" or valid_overlay_key(section, key)}
        for key, values in (spots[section] or {}).items():
            if values:
                measured.setdefault(key, []).append(section)
    if measured:
        versions = table(profile, "target_versions", "target_versions", optional=True)
        if versions is not None:
            for key, sections in measured.items():
                prefix = f"target_versions.{key}"
                entry = table(versions, key, prefix, optional=True)
                if entry is None:
                    continue
                for section in sections:
                    string(entry, section, prefix)

    if target == "overlay":
        pixels = table(profile, "overlay_pixels", "overlay_pixels", optional=True)
        if pixels and "bgra" in pixels:
            strings(pixels["bgra"], "overlay_pixels.bgra")
        for section in ("overlays", "legacy_overlays"):
            overlays = table(profile, section, section, optional=section == "legacy_overlays")
            if section == "overlays" and overlays == {}:
                record(section, "at least one overlay", "missing")
            for key in overlays or {}:
                if valid_overlay_key(section, key):
                    string(overlays, key, section)
        return items

    if target == "overlay-press":
        def valid_button_name(section, key, name):
            if "\0" not in name:
                return True
            record(f"{section}.{key}[{name!r}]", "button name without NUL", "invalid")
            return False

        points = spots["buttons"]
        if points is not None and not any(names is None or names for names in points.values()):
            record("buttons", "at least one button", "missing")
        for key, names in (points or {}).items():
            for name, point in (names or {}).items():
                if not valid_button_name("buttons", key, name):
                    continue
                record(f"buttons.{key}.{name}", "[u, v] from 0 to 1", "ok" if _is_point(point) else "invalid")
        for key, names in (spots["button_bounds"] or {}).items():
            known = None if points is None else points.get(key, {})
            if known is None:
                continue
            for name, rectangle in (names or {}).items():
                if not valid_button_name("button_bounds", key, name):
                    continue
                path = f"{key}.{name}"
                if name not in known:  # `overlay press` would ignore the rectangle
                    record(f"buttons.{path}", f"[u, v] inside button_bounds.{path}", "missing")
                elif _is_point(known[name]):
                    record(f"button_bounds.{path}", "[left, top, right, bottom] from 0 to 1 around the point",
                           "ok" if _surrounds(rectangle, known[name]) else "invalid")
        laser = table(profile, "laser", "laser", optional=True)
        if laser and "pitch_up_deg" in laser:
            pitch = laser["pitch_up_deg"]
            record("laser.pitch_up_deg", "finite number",
                   "ok" if type(pitch) in (int, float) and math.isfinite(pitch) else "invalid")
        for key, hand in (table(profile, "holders", "holders", optional=True) or {}).items():
            if valid_overlay_key("holders", key):
                record(f"holders.{key}", "left or right", "ok" if hand in ("left", "right") else "invalid")
        return items

    if target not in TARGETS:
        raise ValueError(f"unknown profile check: {target}")
    if target == "upgrade":
        facts = table(profile, "upgrade", "upgrade", optional=True) or {}  # ASTAROT's stand in for what is left out
        for key in ("repository", "package_asset"):
            string(facts, key, "upgrade", optional=True)
        if "legacy_package_assets" in facts:
            strings(facts["legacy_package_assets"], "upgrade.legacy_package_assets")
        table(facts, "sentinel_settings", "upgrade.sentinel_settings", optional=True)
        for key, expected, fits in (
                ("base_version", "version such as 1.2.0", _is_version),
                ("stable_manifest", "http(s) address", _is_address), ("beta_manifest", "http(s) address", _is_address),
                ("models_dir", "folder inside the app's folder", _is_inside),
                ("registry_keys", "list of keys below HKEY_CURRENT_USER, such as Software\\MyApp", _are_registry_keys)):
            if key in facts:
                record(f"upgrade.{key}", expected, "ok" if fits(facts[key]) else "invalid")
    info = table(profile, "app", "app")
    if target == "logs":
        if info is not None:
            string(info, "log", "app")
            if "legacy_log" in info:
                strings(info["legacy_log"], "app.legacy_log")
        return items
    if info is not None:
        string(info, "process", "app")
        if "legacy_process" in info:
            strings(info["legacy_process"], "app.legacy_process")
        if target == "app-process":
            return items
        # Window actions need the executable only when the main window is hidden.
        if target != "upgrade" and app.given_executable() is None:
            string(info, "exe", "app", optional=target in WINDOW_TARGETS)
            if "legacy_exe" in info:
                strings(info["legacy_exe"], "app.legacy_exe")
        if target in WINDOW_TARGETS or target == "upgrade":
            string(info, "main_window_title", "app")
        if target == "upgrade":
            table(info, "check_settings", "app.check_settings", optional=True)
        if target in WINDOW_TARGETS:
            windows = table(info, "other_windows", "app.other_windows", optional=True)
            for role, titles in (windows or {}).items():
                if isinstance(titles, str):
                    string(windows, role, "app.other_windows")
                else:
                    strings(titles, f"app.other_windows.{role}")

    if target in ("caption-sample", "app-home"):
        ui = table(profile, "ui", "ui")
        prefix = f"ui.{lang}"
        labels = table(ui, lang, prefix) if ui is not None else None
        if labels is not None:
            keys = HOME_LABELS if target == "app-home" else (
                "open_settings", "page", "details_prefix", f"tab_{line}", "sample_start", "sample_stop", "back", "close_settings")
            for key in keys:
                string(labels, key, prefix, optional=key == "close_settings")
    return items


def unknown_keys(profile: dict) -> list[dict]:
    """Keys that are not part of the format. Commands ignore them, so a misspelled optional key goes unnoticed."""
    found = []

    def visit(table, schema, prefix):
        for key, value in table.items():
            if key not in schema and "*" not in schema:
                found.append({"path": prefix + key, "expected": f"one of {', '.join(schema)}", "status": "unknown"})
            elif isinstance(value, dict) and (inner := schema.get(key, schema.get("*"))):
                visit(value, inner, f"{prefix}{key}.")

    visit(profile, SCHEMA, "")
    return found


def unusable(profile: dict, target: str, *fields: str, lang: str = "ja", line: str = "one") -> list[str]:
    """What stops a command from reading these fields, under the rules of `target`.

    A problem counts when it is at a field, inside it, or in a table around it."""
    def concerns(path):
        return any(f"{path}.".startswith(f"{field}.") or f"{field}.".startswith(f"{path}.") for field in fields)

    return [f"{item['path']}: expected {item['expected']}" for item in requirements(profile, target, lang, line)
            if item["status"] != "ok" and concerns(item["path"])]
