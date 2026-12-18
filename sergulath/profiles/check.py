"""Offline requirements for the selected command, after platform overrides."""

from __future__ import annotations

from ..core import app

TARGETS = ("overlay", "app-status", "caption-sample")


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
    for section in ("buttons", "button_bounds"):
        overlays = table(profile, section, section, optional=True)
        for key in overlays or {}:
            if table(overlays, key, f"{section}.{key}"):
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
        overlays = table(profile, "overlays", "overlays")
        if overlays == {}:
            record("overlays", "at least one overlay", "missing")
        elif overlays:
            for key in overlays:
                if key.strip():
                    string(overlays, key, "overlays")
                else:
                    record(f"overlays.{key!r}", "non-empty overlay key", "invalid")
        return items

    if target not in TARGETS:
        raise ValueError(f"unknown profile check: {target}")
    info = table(profile, "app", "app")
    if info is not None:
        string(info, "process", "app")
        if "legacy_process" in info:
            strings(info["legacy_process"], "app.legacy_process")
        # Status always resolves the executable. Sample stop only needs this fallback
        # when the main window is hidden, and start requires an explicit override then.
        if app.given_executable() is None:
            string(info, "exe", "app", optional=target == "caption-sample")
            if "legacy_exe" in info:
                strings(info["legacy_exe"], "app.legacy_exe")
        if target == "caption-sample":
            string(info, "main_window_title", "app")
            windows = table(info, "other_windows", "app.other_windows", optional=True)
            for role, titles in (windows or {}).items():
                if isinstance(titles, str):
                    string(windows, role, "app.other_windows")
                else:
                    strings(titles, f"app.other_windows.{role}")

    if target == "caption-sample":
        ui = table(profile, "ui", "ui")
        prefix = f"ui.{lang}"
        labels = table(ui, lang, prefix) if ui is not None else None
        if labels is not None:
            for key in ("open_settings", "page", "details_prefix", f"tab_{line}", "sample_start", "sample_stop", "back"):
                string(labels, key, prefix)
            string(labels, "close_settings", prefix, optional=True)
    return items
