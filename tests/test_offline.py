"""Tests that run without SteamVR."""

import struct
import unittest
import zlib
from unittest import mock

from sergulath import profiles
from sergulath.core import png, steamvr, watch
from sergulath.profiles.check import TARGETS, requirements


class PngTest(unittest.TestCase):
    def test_encodes_rgba_rows_with_filter_bytes(self):
        data = png.encode_rgba(2, 1, bytes([1, 2, 3, 4, 5, 6, 7, 8]))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (2, 1))
        idat_len = struct.unpack(">I", data[33:37])[0]
        raw = zlib.decompress(data[41:41 + idat_len])
        self.assertEqual(raw, b"\x00" + bytes([1, 2, 3, 4, 5, 6, 7, 8]))

    def test_refuses_a_buffer_of_the_wrong_size(self):
        with self.assertRaises(ValueError):
            png.encode_rgba(2, 2, b"\x00" * 4)

    def test_refuses_non_positive_or_oversized_dimensions(self):
        for width, height, data in (
            (0, 0, b""),
            (0, 2, b""),
            (2, 0, b""),
            (-1, 0, b""),
            (-2, -2, b"\x00" * 16),
            (2 ** 31, 1, b""),
            (1, 2 ** 31, b""),
        ):
            with self.subTest(width=width, height=height), self.assertRaisesRegex(ValueError, "PNG dimensions"):
                png.encode_rgba(width, height, data)


class BlankCaptureTest(unittest.TestCase):
    def test_one_colour_is_blank_and_two_are_not(self):
        from sergulath.core import window_capture

        black = bytes([0, 0, 0, 255]) * 1000
        self.assertTrue(window_capture.is_blank(black))
        mixed = bytearray(black)
        mixed[0:3] = b"\xff\x00\x00"
        self.assertFalse(window_capture.is_blank(bytes(mixed)))

    def test_every_pixel_counts_when_asked(self):
        from sergulath.core import window_capture

        width, height = 90, 6
        black = bytes([0, 0, 0, 255]) * (width * height)
        self.assertTrue(window_capture.is_blank(black, every_pixel=True))
        for i in range(width * height):
            one = bytearray(black)
            one[4 * i:4 * i + 3] = b"\xff\xff\xff"
            self.assertFalse(window_capture.is_blank(bytes(one), every_pixel=True), f"pixel {i}")


class SteamVRStatusTest(unittest.TestCase):
    def test_version_is_the_last_startup_line(self):
        from sergulath.core import steamvr_status

        log = ("Sun Nov 22 2026 09:20:08 [Info] - vrserver 2.19.3 startup with PID=1\n"
               "Sun Nov 22 2026 10:42:06 [Info] - vrserver 2.19.4 startup with PID=2\n")
        self.assertEqual(steamvr_status.version_from_log(log), "2.19.4")
        self.assertIsNone(steamvr_status.version_from_log("nothing here"))

    def test_logs_folder_is_found_above_the_executable(self):
        import tempfile
        from pathlib import Path

        from sergulath.core import steamvr_status

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "logs").mkdir()
            (root / "logs" / "vrserver.txt").write_text("", encoding="utf-8")
            exe = root / "steamapps" / "common" / "SteamVR" / "bin" / "win64" / "vrserver.exe"
            self.assertEqual(steamvr_status.logs_folder(exe), root / "logs")

    def test_logs_folder_ignores_non_file_and_read_status_survives_unreadable_log(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from sergulath.core import steamvr_status

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "logs" / "vrserver.txt").mkdir(parents=True)
            exe = root / "steamapps" / "common" / "SteamVR" / "bin" / "win64" / "vrserver.exe"
            self.assertIsNone(steamvr_status.logs_folder(exe))
            with mock.patch.object(steamvr_status.host, "steam_root", return_value=root), \
                    mock.patch.object(steamvr_status, "process_pids",
                                      return_value={n: None for n in steamvr_status.PROCESSES}):
                self.assertIsNone(steamvr_status.steam_logs_folder())
                status = steamvr_status.read_status()
                self.assertIsNone(status.log)
                self.assertIsNone(status.version)

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "logs").mkdir()
            log = root / "logs" / "vrserver.txt"
            log.write_text("vrserver 2.19.6 startup\n", encoding="utf-8")
            with mock.patch.object(steamvr_status.host, "steam_root", return_value=root), \
                    mock.patch.object(steamvr_status, "process_pids",
                                      return_value={n: None for n in steamvr_status.PROCESSES}), \
                    mock.patch.object(Path, "open", side_effect=PermissionError("locked")):
                status = steamvr_status.read_status()
                self.assertEqual(status.log, str(log))
                self.assertIsNone(status.version)

    def test_version_from_file_handles_chunk_boundaries_and_early_startup(self):
        import tempfile
        from pathlib import Path

        from sergulath.core import steamvr_status

        with tempfile.TemporaryDirectory() as root:
            log = Path(root) / "vrserver.txt"
            # Startup line straddling the 128-byte tail boundary.
            padding = "x" * 115 + "\n"
            log.write_text("vrserver 2.19.1 startup\n" + padding + "vrserver 2.19.6 startup\n" + ("y" * 110 + "\n"),
                           encoding="utf-8")
            self.assertEqual(steamvr_status._version_from_file(log, chunk_bytes=128), "2.19.6")
            # Only an early startup line well before the last chunk.
            log.write_text("vrserver 2.19.1 startup\n" + ("z" * 90 + "\n") * 12, encoding="utf-8")
            self.assertEqual(steamvr_status._version_from_file(log, chunk_bytes=128), "2.19.1")


class ProfileTest(unittest.TestCase):
    def test_astarot_lists_current_and_legacy_overlay_keys(self):
        profile = profiles.load("astarot")
        self.assertEqual(profiles.overlay_keys(profile), [f"ASTAROT{i}" for i in range(5)])
        self.assertEqual(profiles.overlay_keys(profile, legacy=True), [f"VRCT{i}" for i in range(5)])

    def test_load_reads_a_profile_from_a_file_path(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "myapp.toml"
            path.write_text(
                'name = "My App"\n\n[app]\nprocess = "myapp.exe"\nexe = "myapp.exe"\n'
                'main_window_title = "My App"\n\n[overlays]\nMYAPP0 = "main overlay"\n',
                encoding="utf-8")
            profile = profiles.load(str(path))
        self.assertEqual(profile["name"], "My App")
        self.assertEqual(profiles.overlay_keys(profile), ["MYAPP0"])

    def test_load_accepts_a_utf8_bom_at_the_start_of_a_profile(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "myapp.toml"
            path.write_text('[overlays]\nMYAPP0 = "main overlay"\n', encoding="utf-8-sig")
            self.assertEqual(profiles.load(str(path))["overlays"], {"MYAPP0": "main overlay"})

    def test_symlink_loop_does_not_hide_a_bundled_profile(self):
        import errno
        from pathlib import Path

        original = Path.stat

        def stat(path, *args, **kwargs):
            if path == Path("astarot"):
                raise OSError(errno.ELOOP, "symlink loop")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "stat", stat):
            self.assertIn("ASTAROT0", profiles.load("astarot")["overlays"])

    def test_a_program_named_like_a_bundled_profile_does_not_hide_it(self):
        """The folder of an unpacked ASTAROT on Linux holds its executable as ./astarot."""
        import contextlib
        import tempfile
        from pathlib import Path

        for program in (b"\x7fELF\x02\x01\x01\x00\xff", b"#!/bin/sh\nexec sleep 1\n"):
            with self.subTest(program=program), tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
                for name in ("astarot", "other"):
                    Path(name).write_bytes(program)
                profile, source = profiles.load_with_source("astarot")
                self.assertIn("ASTAROT0", profile["overlays"])
                self.assertEqual(source[0].name, "astarot.toml")  # what `watch --csv` must not overwrite
                # A path, or a name that is not a bundled one, can only mean the file.
                for name in ("./astarot", str(Path("astarot").resolve()), "other"):
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        profiles.load(name)

    def test_a_profile_file_named_like_a_bundled_one_is_read(self):
        import contextlib
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            mine = {"name": "MINE"}
            for text, expected in (('name = "MINE"\n', mine), ('# a comment\nname = "MINE"\n', mine), ("", {})):
                with self.subTest(text=text):
                    Path("astarot").write_text(text, encoding="utf-8")
                    self.assertEqual(profiles.load("astarot"), expected)
            Path("astarot").write_text("name = \n", encoding="utf-8")
            with self.assertRaises(profiles.InvalidProfile):  # reported, not replaced by the bundled one
                profiles.load("astarot")

    def test_known_profile_needs_no_directory_listing(self):
        with mock.patch.object(profiles, "names", side_effect=PermissionError("cannot list")):
            self.assertIn("ASTAROT0", profiles.load("astarot")["overlays"])

    def test_bundled_names_follow_resource_case_rules(self):
        with mock.patch.object(profiles.resources, "files") as files:
            resource = files.return_value.joinpath.return_value
            resource.is_file.return_value = False
            with self.assertRaises(profiles.UnknownProfile):
                profiles.load("ASTAROT")
            resource.read_text.assert_not_called()
            resource.is_file.return_value = True
            resource.read_text.return_value = 'name = "Example"'
            self.assertEqual(profiles.load("ASTAROT")["name"], "Example")
            files.return_value.joinpath.assert_called_with("ASTAROT.toml")
            with self.assertRaises(profiles.UnknownProfile):
                profiles.load("../ASTAROT")
            files.return_value.joinpath.reset_mock()
            with self.assertRaises(profiles.UnknownProfile):
                profiles.load("ASTAROT\x00")
            files.return_value.joinpath.assert_not_called()

    def test_invalid_path_names_raise_unknown_profile(self):
        import contextlib
        import errno
        import io
        from pathlib import Path
        from sergulath import cli, output

        for name in ("astarot\x00", "bad\x00path", "a" * 500):
            with self.subTest(name=name[:20]), self.assertRaises(profiles.UnknownProfile):
                profiles.load(name)

        original = Path.stat
        for err_no, name in ((errno.ENAMETOOLONG, "too-long-name"), (errno.EINVAL, "bad<name>")):
            def fail_stat(path, *args, _err=err_no, _name=name, **kwargs):
                if path == Path(_name):
                    raise OSError(_err, "invalid path")
                return original(path, *args, **kwargs)

            with self.subTest(errno=err_no), mock.patch.object(Path, "stat", fail_stat):
                with self.assertRaises(profiles.UnknownProfile):
                    profiles.load(name)

        def denied_stat(path, *args, **kwargs):
            if path == Path("unreadable"):
                raise PermissionError(errno.EACCES, "denied")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "stat", denied_stat):
            with self.assertRaises(PermissionError):
                profiles.load("unreadable")

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["profiles", "check", "--profile", "astarot\x00", "--for", "overlay"])
        self.assertEqual(code, output.USAGE)
        self.assertIn("unknown profile or file", err.getvalue())

    def test_only_normal_overlay_keys_are_required(self):
        items = requirements({"overlays": {"KEY": "main"}, "app": False}, "overlay")
        self.assertEqual([(i["path"], i["status"]) for i in items], [("overlays.KEY", "ok")])
        for value, status in (({}, "missing"), ([], "invalid"), ({"KEY": 1}, "invalid")):
            with self.subTest(value=value):
                self.assertEqual(requirements({"overlays": value}, "overlay")[0]["status"], status)

    def test_bundled_measurements_have_target_versions(self):
        for name in profiles.names():
            with self.subTest(name=name):
                profile = profiles.load_bundled(name)
                for section in ("buttons", "button_bounds"):
                    for key, values in profile.get(section, {}).items():
                        if values:
                            version = profile["target_versions"][key][section]
                            self.assertIsInstance(version, str)
                            self.assertTrue(version.strip(), (key, section))

    def test_measurement_versions_use_platform_overrides_for_all_targets(self):
        profile = {"buttons": {"linux": {"A": {"go": [0.5, 0.5]}}},
                   "target_versions": {"A": "wrong type", "windows": {"A": {"buttons": "1"}}}}
        for target in TARGETS:
            with self.subTest(target=target):
                items = requirements(profiles.for_platform(profile, "linux"), target)
                self.assertEqual([i["path"] for i in items if i["status"] == "invalid"], ["target_versions.A"])
                items = requirements(profiles.for_platform(profile, "windows"), target)
                self.assertFalse(any(i["path"].startswith("target_versions") for i in items))

    def test_target_versions_follow_each_measured_table(self):
        profile = {"overlays": {"A": "main", "B": "other"},
                   "buttons": {"A": {"go": [0.5, 0.5]}, "B": {}},
                   "button_bounds": {"A": {"go": [0, 0, 1, 1]}, "B": {"back": [0, 0, 1, 1]}},
                   "target_versions": {"A": {"buttons": "1", "button_bounds": "2"}}}
        items = requirements(profile, "overlay")
        self.assertEqual({i["path"]: i["status"] for i in items if i["path"].startswith("target_versions")},
                         {"target_versions.A.buttons": "ok", "target_versions.A.button_bounds": "ok",
                          "target_versions.B.button_bounds": "missing"})
        for value in ("", "  ", 3, False, []):
            with self.subTest(value=value):
                profile["target_versions"]["B"] = {"button_bounds": value}
                errors = [i["path"] for i in requirements(profile, "overlay") if i["status"] == "invalid"]
                self.assertEqual(errors, ["target_versions.B.button_bounds"])

    def test_overlay_press_accepts_the_bundled_buttons_and_optional_fields(self):
        for name in profiles.names():
            with self.subTest(name=name):
                profile = profiles.load_bundled(name)
                if name == "trimasel":  # Observation only until its buttons have been measured.
                    continue
                items = requirements(profile, "overlay-press")
                self.assertTrue(items)
                self.assertEqual([i for i in items if i["status"] != "ok"], [])
        profile = {"target_versions": {"A": {"buttons": "1"}}, "buttons": {"A": {"go": [0, 1.0]}, "B": {}}}
        items = requirements(profile, "overlay-press")
        self.assertEqual({i["path"]: i["status"] for i in items},
                         {"target_versions.A.buttons": "ok", "buttons.A.go": "ok"})

    def test_button_names_must_be_passable_as_command_arguments(self):
        bad = "left\0confirm"
        profile = {"buttons": {"panel": {bad: [0.5, 0.5], "left.confirm": [0.2, 0.3]}},
                   "button_bounds": {"panel": {bad: [0, 0, 1, 1]}},
                   "target_versions": {"panel": {"buttons": "1", "button_bounds": "1"}}}
        items = requirements(profile, "overlay-press")
        self.assertCountEqual([item["path"] for item in items if item["status"] == "invalid"],
                              [f"buttons.panel[{bad!r}]", f"button_bounds.panel[{bad!r}]"])
        self.assertIn("buttons.panel.left.confirm", [i["path"] for i in items if i["status"] == "ok"])

    def test_press_tables_need_overlay_keys_the_cli_can_address(self):
        for key in ("", "  ", "bad\0key", "panel.left"):
            with self.subTest(key=key):
                profile = {"buttons": {key: {"go": [0.5, 0.5]}},
                           "button_bounds": {key: {"go": [0, 0, 1, 1]}},
                           "holders": {key: "left"},
                           "target_versions": {key: {"buttons": "1", "button_bounds": "1"}}}
                items = requirements(profile, "overlay-press")
                invalid = [item["path"] for item in items if item["status"] == "invalid"]
                expected = [] if key == "panel.left" else [f"{section}[{key!r}]" for section in
                                                          ("buttons", "button_bounds", "holders")]
                self.assertCountEqual(invalid, expected)

    def test_overlay_press_reports_malformed_values_and_unmatched_rectangles(self):
        def problems(**changes):
            profile = {"target_versions": {"A": {"buttons": "1", "button_bounds": "1"}},
                       "buttons": {"A": {"go": [0.5, 0.5]}}, "button_bounds": {"A": {"go": [0.4, 0.4, 0.6, 0.6]}},
                       "laser": {"pitch_up_deg": 12}, "holders": {"A": "left"}, **changes}
            return {i["path"]: i["status"] for i in requirements(profile, "overlay-press") if i["status"] != "ok"}

        self.assertEqual(problems(), {})
        for changes, expected in (
            ({"buttons": {}, "button_bounds": {}}, {"buttons": "missing"}),
            ({"buttons": {"A": {}}, "button_bounds": {}}, {"buttons": "missing"}),
            ({"buttons": 3}, {"buttons": "invalid"}),
            ({"buttons": {"A": 3}}, {"buttons.A": "invalid"}),
            ({"buttons": {"A": {"go": [50, 90]}}}, {"buttons.A.go": "invalid"}),
            ({"buttons": {"A": {"go": [True, 0.5]}}}, {"buttons.A.go": "invalid"}),
            ({"buttons": {"A": {"go": [0.5]}}}, {"buttons.A.go": "invalid"}),
            ({"button_bounds": {"A": {"og": [0.4, 0.4, 0.6, 0.6]}}}, {"buttons.A.og": "missing"}),
            ({"button_bounds": {"A": {"go": [0.4, 0.6]}}}, {"button_bounds.A.go": "invalid"}),
            ({"button_bounds": {"A": {"go": [0.6, 0.6, 0.4, 0.4]}}}, {"button_bounds.A.go": "invalid"}),
            ({"button_bounds": {"A": {"go": [0.1, 0.1, 0.2, 0.2]}}}, {"button_bounds.A.go": "invalid"}),
            ({"button_bounds": {"A": {"go": [0.4, 0.4, 0.6, 1.1]}}}, {"button_bounds.A.go": "invalid"}),
            ({"laser": {"pitch_up_deg": "12"}}, {"laser.pitch_up_deg": "invalid"}),
            ({"laser": {"pitch_up_deg": float("nan")}}, {"laser.pitch_up_deg": "invalid"}),
            ({"laser": 12}, {"laser": "invalid"}),
            ({"holders": {"A": "Left"}}, {"holders.A": "invalid"}),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(problems(**changes), expected)

    def test_upgrade_models_dir_rejects_windows_and_cross_platform_escapes(self):
        base = profiles.load_bundled("astarot")
        for bad in (r"..\outside", r"a\..\..\outside", r"\outside", "C:models", r"C:\models", "../outside", "/outside", ".", "", "   ", "models\x00bad"):
            with self.subTest(models_dir=bad):
                profile = {**base, "upgrade": {**base["upgrade"], "models_dir": bad}}
                statuses = {i["path"]: i["status"] for i in requirements(profile, "upgrade")}
                self.assertEqual(statuses["upgrade.models_dir"], "invalid")
        for good in ("models", "data/models", r"data\models"):
            with self.subTest(good=good):
                profile = {**base, "upgrade": {**base["upgrade"], "models_dir": good}}
                statuses = {i["path"]: i["status"] for i in requirements(profile, "upgrade")}
                self.assertEqual(statuses["upgrade.models_dir"], "ok")

    def test_status_needs_an_executable_unless_overridden(self):
        profile = {"app": {"process": "example.exe"}}
        with mock.patch.dict("os.environ", SERGULATH_APP_EXE=" "):
            items = requirements(profile, "app-status")
            self.assertEqual([i["path"] for i in items if i["status"] == "missing"], ["app.exe"])
        with mock.patch.dict("os.environ", SERGULATH_APP_EXE="example.exe"):
            self.assertEqual([i["path"] for i in requirements(profile, "app-status")], ["app.process"])

    def test_caption_needs_only_the_selected_tab_and_both_sample_actions(self):
        labels = {key: key for key in ("open_settings", "page", "details_prefix", "tab_multi",
                                       "sample_start", "sample_stop", "back")}
        profile = {"app": {"process": "test", "main_window_title": "Test"}, "ui": {"en": labels}}
        items = requirements(profile, "caption-sample", "en", "multi")
        self.assertTrue(all(i["status"] == "ok" for i in items), items)
        del labels["back"]
        labels["sample_stop"] = False
        items = requirements(profile, "caption-sample", "en", "one")
        self.assertEqual({i["path"]: i["status"] for i in items if i["status"] != "ok"},
                         {"ui.en.tab_one": "missing", "ui.en.back": "missing", "ui.en.sample_stop": "invalid"})

    def test_caption_reports_bad_tables_and_optional_fields(self):
        profile = {"app": {"other_windows": {"settings": [1]}}, "ui": {"en": 1}}
        items = requirements(profile, "caption-sample", "en")
        self.assertEqual([i["path"] for i in items if i["status"] == "invalid"],
                         ["app.other_windows.settings", "ui.en"])

    def test_template_english_example_covers_both_lines(self):
        import tomllib
        from pathlib import Path

        template = Path(__file__).resolve().parent.parent / "examples" / "myapp-profile.toml"
        text = template.read_text(encoding="utf-8")
        start = text.index("# [ui.en]")
        end = text.index("\n\n", start)
        labels = "\n".join(row.removeprefix("# ") for row in text[start:end].splitlines())
        profile = profiles.for_platform(tomllib.loads(text[:start] + labels))
        for line in ("one", "multi"):
            items = requirements(profile, "caption-sample", "en", line)
            self.assertTrue(all(item["status"] == "ok" for item in items), items)

    def test_the_template_profile_loads(self):
        from pathlib import Path

        template = Path(__file__).resolve().parent.parent / "examples" / "myapp-profile.toml"
        profile = profiles.load(str(template))
        self.assertEqual(profile["app"]["process"], "myapp.exe")
        self.assertEqual(profiles.overlay_keys(profile), ["MYAPP0", "MYAPP1"])


class PlacementTest(unittest.TestCase):
    IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]

    def test_composing_puts_the_offset_in_the_device_frame(self):
        from sergulath.core import placement

        # A device at (1, 1, 0) turned 90 degrees about y; the overlay 0.1 m along its -z.
        device = [[0.0, 0.0, 1.0, 1.0], [0.0, 1.0, 0.0, 1.0], [-1.0, 0.0, 0.0, 0.0]]
        offset = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, -0.1]]
        world = placement.multiply(device, offset)
        self.assertEqual([round(v, 6) for v in placement.translation(world)], [0.9, 1.0, 0.0])
        self.assertEqual(placement.yaw_pitch_roll(device)[0], 90.0)

    def test_a_hand_overlay_without_a_hand_pose_has_no_world_position(self):
        from types import SimpleNamespace

        from sergulath.core import placement

        def pose(valid, at):
            m = [row[:] for row in self.IDENTITY]
            for r in range(3):
                m[r][3] = at[r]
            return SimpleNamespace(bPoseIsValid=valid, mDeviceToAbsoluteTracking=m)

        poses = [pose(True, [0.0, 1.6, 0.0]), pose(False, [0.0, 0.0, 0.0]), pose(True, [0.2, 1.0, -0.3])]

        class System:
            def getTrackedDeviceClass(self, index):
                return 1 if index == 0 else 2

            def getControllerRoleForTrackedDeviceIndex(self, index):
                return index

        class OpenVR:
            k_unTrackedDeviceIndex_Hmd = 0

            @staticmethod
            def VRSystem():
                return System()

        offset = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.05], [0.0, 0.0, 1.0, 0.0]]

        class Overlay:
            def __init__(self, device):
                self.device = device

            def getOverlayTransformType(self, handle):
                return 1

            def getOverlayTransformTrackedDeviceRelative(self, handle):
                return self.device, offset

            def getOverlayTextureBounds(self, handle):
                return SimpleNamespace(uMin=0.0, vMin=0.5, uMax=1.0, vMax=1.0)

        left = placement.read(OpenVR, Overlay(1), "h", poses)
        self.assertEqual((left.device, left.device_pose_valid, left.world_m), ("controller/left", False, None))
        right = placement.read(OpenVR, Overlay(2), "h", poses)
        self.assertEqual(right.world_m, [0.2, 1.05, -0.3])
        self.assertEqual(right.texture_bounds, [0.0, 0.5, 1.0, 1.0])
        self.assertAlmostEqual(right.head_distance_m, round((0.2 ** 2 + 0.55 ** 2 + 0.3 ** 2) ** 0.5, 3))
        self.assertIn("world unknown (no pose)", placement.describe(left))

    def test_nonfinite_placement_data_stays_out_of_json(self):
        import json
        from types import SimpleNamespace

        from sergulath.core import placement

        vr = mock.Mock(k_unTrackedDeviceIndex_Hmd=0)
        overlay = mock.Mock()
        overlay.getOverlayTransformType.return_value = 0
        overlay.getOverlayTextureBounds.return_value = SimpleNamespace(uMin=0, vMin=0, uMax=float("inf"), vMax=1)
        head = [row[:] for row in self.IDENTITY]
        head[0][3] = float("nan")
        poses = [SimpleNamespace(bPoseIsValid=True, mDeviceToAbsoluteTracking=head)]
        overlay.getOverlayTransformAbsolute.return_value = 1, self.IDENTITY
        place = placement.read(vr, overlay, "h", poses)
        self.assertEqual(place.world_m, [0, 0, 0])
        self.assertEqual(place.texture_bounds, [])
        self.assertIsNone(place.head_distance_m)
        json.dumps(place.to_dict(), allow_nan=False)

        for column, value in ((2, float("nan")), (3, float("inf"))):
            transform = [row[:] for row in self.IDENTITY]
            transform[1][column] = value
            overlay.getOverlayTransformAbsolute.return_value = 1, transform
            place = placement.read(vr, overlay, "h", poses)
            self.assertIn("nonfinite", place.error)
            self.assertIsNone(place.world_m)
            self.assertEqual(place.rotation_deg, [])
            json.dumps(place.to_dict(), allow_nan=False)

        overlay.getOverlayTransformType.return_value = 1
        overlay.getOverlayTransformTrackedDeviceRelative.return_value = 0, self.IDENTITY
        vr.VRSystem.return_value.getTrackedDeviceClass.return_value = 1
        place = placement.read(vr, overlay, "h", poses)
        self.assertIn("nonfinite", place.error)
        self.assertIsNone(place.world_m)
        json.dumps(place.to_dict(), allow_nan=False)

    def test_an_absolute_overlay_in_the_standing_space_is_where_it_says(self):
        from types import SimpleNamespace

        from sergulath.core import placement

        class OpenVR:
            k_unTrackedDeviceIndex_Hmd = 0

            @staticmethod
            def VRSystem():
                return None

        class Overlay:
            def getOverlayTransformType(self, handle):
                return 0

            def getOverlayTransformAbsolute(self, handle):
                return 1, PlacementTest.IDENTITY

        poses = [SimpleNamespace(bPoseIsValid=False, mDeviceToAbsoluteTracking=self.IDENTITY)]
        place = placement.read(OpenVR, Overlay(), "h", poses)
        self.assertEqual((place.transform, place.universe, place.world_m), ("absolute", "standing", [0.0, 0.0, 0.0]))

    def test_negative_device_index_does_not_wrap_to_last_pose(self):
        from types import SimpleNamespace

        from sergulath.core import placement

        class System:
            def getTrackedDeviceClass(self, index):
                raise AssertionError(f"unexpected device lookup for {index}")

        class OpenVR:
            k_unTrackedDeviceIndex_Hmd = 0

            @staticmethod
            def VRSystem():
                return System()

        class Overlay:
            def getOverlayTransformType(self, handle):
                return 1

            def getOverlayTransformTrackedDeviceRelative(self, handle):
                return -1, PlacementTest.IDENTITY

            def getOverlayTextureBounds(self, handle):
                return SimpleNamespace(uMin=0.0, vMin=0.0, uMax=1.0, vMax=1.0)

        valid_last = SimpleNamespace(
            bPoseIsValid=True,
            mDeviceToAbsoluteTracking=[[1, 0, 0, 9.0], [0, 1, 0, 8.0], [0, 0, 1, 7.0]],
        )
        poses = [SimpleNamespace(bPoseIsValid=False, mDeviceToAbsoluteTracking=self.IDENTITY), valid_last]
        place = placement.read(OpenVR, Overlay(), "h", poses)
        self.assertEqual((place.device_index, place.device, place.device_pose_valid, place.world_m),
                         (None, "none", False, None))
        self.assertIsNone(placement.world_matrix(OpenVR, Overlay(), "h", poses))


class SteamVRGuardTest(unittest.TestCase):
    def test_both_server_and_compositor_are_required(self):
        self.assertEqual(steamvr.missing_processes({"vrserver.exe", "vrcompositor.exe"}), [])
        self.assertEqual(steamvr.missing_processes({"vrserver.exe"}), ["vrcompositor.exe"])
        self.assertEqual(steamvr.missing_processes(set()), ["vrserver.exe", "vrcompositor.exe"])


class WatchSummaryTest(unittest.TestCase):
    def test_summary_names_role_and_headset_activity(self):
        samples = [
            watch.DeviceSample("t", 0, 0, "hmd", "-", True, False, "calibrating_out_of_range", "idle"),
            watch.DeviceSample("t", 0, 1, "controller", "right", True, True, "running_ok", ""),
        ]
        text = watch.summary(samples)
        self.assertIn("hmd#0 connected=True pose=False tracking=calibrating_out_of_range activity=idle", text)
        self.assertIn("controller/right#1 connected=True pose=True tracking=running_ok", text)
        self.assertEqual(watch.summary([]), "no headset or controllers")


if __name__ == "__main__":
    unittest.main()
