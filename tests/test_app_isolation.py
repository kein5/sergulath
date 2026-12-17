"""Offline launch checks. No executable, desktop or SteamVR required."""

import io
import json
import os
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from sergulath import cli
from sergulath.core import host

APP = """[app]
process = "test.exe"
[app.check_settings]
original = true
"""
DECLARATION = """[app.isolation]
format = "astarot-json"
[app.isolation.env]
ASTAROT_CONFIG_DIR = "settings"
VRCT_CONFIG_DIR = "settings"
ASTAROT_DATA_DIR = "data"
VRCT_DATA_DIR = "data"
WEBVIEW2_USER_DATA_FOLDER = "webview"
"""


class AppIsolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.profile = root / "app.toml"
        self.exe = root / "test.exe"
        self.exe.touch()
        self.folder = root / "private-settings"
        self.directory = ["--settings-dir", str(self.folder)]
        self.spawn = self.enterContext(patch.object(host, "spawn"))
        self.spawn.return_value.pid = 42
        self.pids = self.enterContext(patch.object(host, "pids", return_value=[42]))
        self.enterContext(patch("sergulath.cli.lock.steamvr", side_effect=AssertionError))
        self.enterContext(patch.dict(os.environ, ASTAROT_CONFIG_DIR="parent-secret", NO_AT_BRIDGE="1"))
        self.parent = dict(os.environ)

    def start(self, *args, before=False):
        profile = ["--profile", str(self.profile)]
        command = ["app", *profile, "start"] if before else ["app", "start", *profile]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main([*command, "--exe", str(self.exe), "--wait", "0", *args])
        self.assertEqual(dict(os.environ), self.parent)
        for secret in ("parent-secret", str(self.folder.name)):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        return code, out.getvalue()

    def test_verify_requires_new_shell_and_core_evidence(self):
        self.profile.write_text(APP + DECLARATION)
        stale = self.folder / "logs"
        stale.mkdir(parents=True)
        (stale / "startup.log").write_text("ASTAROT startup began")
        (stale / "process.log").write_text("old")
        for shell, core in ((False, False), (True, False), (False, True), (True, True)):
            def spawn(*args, env, **kwargs):
                settings = Path(env["ASTAROT_CONFIG_DIR"])
                self.assertEqual(settings.parent, self.folder)
                self.assertTrue((settings / "config.json").exists())
                logs = settings / "logs"
                logs.mkdir()
                if shell:
                    (logs / "startup.log").write_text("[123] ASTAROT startup began")
                if core:
                    (logs / "process.log").write_text("private contents")
                return self.spawn.return_value

            self.spawn.side_effect = spawn
            code, out = self.start(*self.directory, "--fresh", "--require-isolation",
                                   "--verify-isolation", "--format", "json")
            self.assertEqual(code, 0 if shell and core else 4)
            self.assertEqual(json.loads(out)["isolation"]["verified"], shell and core)
            self.assertNotIn("private contents", out)

    def test_profile_and_legacy_seed_the_same_config_and_child_environment(self):
        expected = {
            "ASTAROT_CONFIG_DIR": self.folder, "VRCT_CONFIG_DIR": self.folder,
            "ASTAROT_DATA_DIR": self.folder / "data", "VRCT_DATA_DIR": self.folder / "data",
            "WEBVIEW2_USER_DATA_FOLDER": self.folder / "webview",
        }
        for method, declaration, flags in (("legacy", "", []), ("profile", DECLARATION, ["--require-isolation"])):
            with self.subTest(method=method):
                self.profile.write_text(APP + declaration)
                code, out = self.start(*self.directory, *flags, "--fresh", "--set", "extra=3",
                                       "--format", "json", before=not flags)
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out)["isolation"], {"method": method, "variables": list(expected)})
                env = self.spawn.call_args.kwargs["env"]
                for key, path in expected.items():
                    self.assertEqual(env[key], str(path))
                if host.LINUX:
                    self.assertNotIn("NO_AT_BRIDGE", env)
                config = self.folder / "config.json"
                self.assertEqual(json.loads(config.read_bytes()), {"original": True, "extra": 3})
                config.unlink()

    def test_rejections_precede_all_effects(self):
        env_only = DECLARATION.replace('format = "astarot-json"', '')
        cases = [
            (1, "", ["--require-isolation", "--fresh"]),
            (2, "[app.isolation]", []),
            (2, DECLARATION.replace("VRCT_CONFIG_DIR", "PATH"), []),
            (2, DECLARATION.replace('"data"', '"../escape"'), []),
            (2, DECLARATION.replace('"data"', '1'), []),
            (2, DECLARATION.replace('VRCT_DATA_DIR = "data"', ''), []),
            (2, DECLARATION.replace("astarot-json", "custom"), []),
            (2, DECLARATION + 'HOME = "settings"', []),
            (2, env_only, ["--fresh"]),
            (2, env_only, ["--set", "x=true"]),
            (2, DECLARATION, ["--fresh", "--set", "bad"]),
            (2, DECLARATION, ["--wait", "nan"]),
            (2, "[broken", []),
        ]
        for expected, declaration, flags in cases:
            with self.subTest(declaration=declaration, flags=flags):
                self.profile.write_text(APP + declaration)
                with patch.object(Path, "mkdir", side_effect=AssertionError):
                    self.assertEqual(self.start(*self.directory, *flags)[0], expected)
                self.assertFalse(self.folder.exists())
        self.assertEqual(self.start("--require-isolation")[0], 2)
        self.spawn.assert_not_called()
        self.pids.assert_not_called()

    def test_env_only_preserves_existing_config_and_reports_names(self):
        self.profile.write_text(APP + DECLARATION.replace("astarot-json", "env-only"))
        self.folder.mkdir()
        config = self.folder / "config.json"
        config.write_bytes(b"keep")
        self.assertEqual(self.start(*self.directory, "--fresh")[0], 2)
        self.spawn.assert_not_called()
        code, out = self.start(*self.directory, "--require-isolation")
        self.assertEqual(code, 0)
        self.assertIn("profile", out)
        self.assertIn("VRCT_DATA_DIR", out)
        self.assertEqual(config.read_bytes(), b"keep")

    def test_no_directory_and_launch_failures(self):
        self.profile.write_text(APP + DECLARATION)
        self.assertEqual(self.start("--require-isolation")[0], 2)
        code, out = self.start("--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["isolation"], {"method": "none", "variables": []})
        self.spawn.assert_not_called()
        self.pids.return_value = []
        self.assertEqual(self.start(*self.directory)[0], 4)
        self.spawn.side_effect = OSError("cannot launch")
        self.assertEqual(self.start(*self.directory)[0], 4)
        self.exe.unlink()
        self.assertEqual(self.start(*self.directory, "--fresh")[0], 4)
        self.assertFalse((self.folder / "config.json").exists())

    def test_space_only_executable_is_a_usage_error_on_windows(self):
        self.profile.write_text(APP)
        self.enterContext(chdir(self.exe.parent))
        spaces = 2 if host.WINDOWS else 0  # Windows resolves " " to the current folder; POSIX can name a file " "
        for value, expected in (("", 2), (" ", spaces), ("   ", spaces), ("my app.exe", 0)):
            with self.subTest(value=value):
                if expected == 0:
                    Path(value).touch()
                self.spawn.reset_mock()
                self.assertEqual(self.start(*self.directory, "--exe", value)[0], expected)
                self.assertEqual(self.spawn.called, expected == 0)

    def test_shared_config_is_never_overwritten(self):
        self.profile.write_text(APP + DECLARATION)
        self.folder.mkdir()
        original = self.folder.parent / "normal.json"
        original.write_bytes(b"normal")
        (self.folder / "config.json").hardlink_to(original)
        self.assertEqual(self.start(*self.directory, "--fresh")[0], 2)
        self.spawn.assert_not_called()
        self.assertEqual(original.read_bytes(), b"normal")

    def test_invalid_config_overrides_leave_existing_settings_untouched(self):
        self.profile.write_text(APP + DECLARATION)
        self.folder.mkdir()
        config = self.folder / "config.json"
        config.write_bytes(b"keep")
        for flags in [["--set", "x=1"], ["--fresh", "--set", " =1"], ["--fresh", "--set", "x=NaN"]]:
            with self.subTest(flags=flags):
                self.assertEqual(self.start(*self.directory, *flags)[0], 2)
                self.assertEqual(config.read_bytes(), b"keep")
        self.spawn.assert_not_called()

    def test_space_only_directory_never_overwrites_the_current_folder(self):
        self.profile.write_text(APP)
        self.enterContext(chdir(self.exe.parent))
        config = Path("config.json")
        spaces = 2 if host.WINDOWS else 0  # Windows resolves " " to the current folder; POSIX can name a folder " "
        for value, expected in ((" ", spaces), ("   ", spaces), ("my settings", 0)):
            with self.subTest(value=value):
                config.write_bytes(b"keep")
                self.spawn.reset_mock()
                code, _ = self.start("--settings-dir", value, "--fresh")
                self.assertEqual(config.read_bytes(), b"keep")
                self.assertEqual(code, expected)
                self.assertEqual(self.spawn.called, expected == 0)
        self.assertEqual(self.start("--settings-dir", ".", "--fresh")[0], 0)
        self.assertEqual(json.loads(config.read_bytes()), {"original": True})

    def test_file_in_place_of_data_directory_blocks_fresh_config(self):
        self.profile.write_text(APP + DECLARATION)
        self.folder.mkdir()
        data = self.folder / "data"
        data.write_bytes(b"keep")
        self.assertEqual(self.start(*self.directory, "--fresh")[0], 2)
        self.assertEqual(data.read_bytes(), b"keep")
        self.assertFalse((self.folder / "config.json").exists())
        self.spawn.assert_not_called()
