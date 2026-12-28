"""`view open/close`, the VR View's blank check and the chaperone snapshot, without SteamVR."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output
from sergulath.commands import view
from sergulath.core import (chaperone, driver, headset_view, host, placement, screenshots, settings, steamvr,
                            window_capture)


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _window(title="VRビュー"):
    return window_capture.Window(1, 2, "vrmonitor.exe", title, True, False)


class StandingHeightTest(unittest.TestCase):
    def test_moves_only_the_standing_origin_along_its_local_up(self):
        vr = mock.Mock()
        setup = vr.VRChaperoneSetup.return_value
        pose = SimpleNamespace(m=[[0, -1, 0, 2], [1, 0, 0, 3], [0, 0, 1, 4]])
        setup.getWorkingStandingZeroPoseToRawTrackingPose.return_value = True, pose
        self.assertAlmostEqual(chaperone.offset_height(vr, 0.85), 0.85)
        self.assertEqual(pose.m, [[0, -1, 0, 2.85], [1, 0, 0, 3], [0, 0, 1, 4]])
        setup.setWorkingStandingZeroPoseToRawTrackingPose.assert_called_once_with(pose)
        setup.setWorkingSeatedZeroPoseToRawTrackingPose.assert_not_called()
        setup.setWorkingPlayAreaSize.assert_not_called()
        setup.commitWorkingCopy.assert_called_once_with(vr.EChaperoneConfigFile_Temp)

    def test_uncalibrated_origin_is_left_alone(self):
        vr = mock.Mock()
        setup = vr.VRChaperoneSetup.return_value
        setup.getWorkingStandingZeroPoseToRawTrackingPose.return_value = False, None
        with self.assertRaisesRegex(RuntimeError, "calibrated"):
            chaperone.offset_height(vr, -0.2)
        setup.commitWorkingCopy.assert_not_called()


class VrViewBlankTest(unittest.TestCase):
    def test_the_toolbar_does_not_count(self):
        width, height = 100, 100
        grey = bytes([80, 90, 100, 255])
        rows = [bytes([20, 20, 20, 255]) * width if y < 6 else grey * width for y in range(height)]
        rows[2] = bytes([200, 200, 200, 255]) * width  # toolbar text
        rgba = b"".join(rows)
        self.assertFalse(window_capture.is_blank(rgba))
        self.assertTrue(window_capture.vr_view_is_blank(rgba, width, height))

    def test_a_scene_below_the_toolbar_is_not_blank(self):
        width, height = 100, 100
        rgba = bytearray(bytes([0, 0, 0, 255]) * width * height)
        for i in range(4 * width * 50, len(rgba), 4 * 7):
            rgba[i:i + 3] = b"\x10\x40\x90"
        self.assertFalse(window_capture.vr_view_is_blank(bytes(rgba), width, height))


@mock.patch.object(host, "WINDOWS", True)  # the VR View is found through Win32; mocked here
class ViewOpenTest(unittest.TestCase):
    def test_invalid_timeout_is_a_usage_error_even_when_already_open(self):
        with mock.patch.object(view, "_find_vr_view", return_value=_window()):
            for value in ("-1", "nan", "inf", "-inf", "1e999"):
                with self.subTest(timeout=value):
                    code, out, err = _run(["view", "open", f"--timeout={value}"])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn("--timeout", err)

    def test_an_open_window_changes_nothing(self):
        with mock.patch.object(view, "_find_vr_view", lambda *a: _window()), \
                mock.patch.object(settings, "apply", side_effect=AssertionError("no change expected")):
            code, out, _ = _run(["view", "open", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertEqual(json.loads(out)["changed"], False)

    def test_open_then_close_puts_the_setting_back(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            file = root / "steamvr.vrsettings"
            file.write_text(json.dumps({"steamvr": {"mirrorViewEye": 0}}))
            calls, windows = [], [None, _window()]
            with mock.patch.object(settings, "SNAPSHOTS", root / "snapshots"), \
                    mock.patch.object(settings, "settings_file", lambda: file), \
                    mock.patch.object(steamvr, "running_processes", lambda: {"vrserver.exe"}), \
                    mock.patch.object(driver, "quit_steamvr", lambda: calls.append("quit")), \
                    mock.patch.object(driver, "start_steamvr", lambda: calls.append("start")), \
                    mock.patch.object(view, "_find_vr_view", lambda *a: windows.pop(0) if windows else _window()):
                code, _, _ = _run(["view", "open", "--timeout", "0"])
                self.assertEqual(code, output.OK)
                self.assertIs(json.loads(file.read_text())["steamvr"]["showMirrorView"], True)
                code, _, _ = _run(["view", "close"])
                self.assertEqual(code, output.OK)
                self.assertEqual(json.loads(file.read_text()), {"steamvr": {"mirrorViewEye": 0}})
                self.assertEqual(calls, ["quit", "start", "quit", "start"])
                code, _, err = _run(["view", "close"])
                self.assertEqual(code, output.NOT_MET)
                self.assertIn("nothing to undo", err)


@contextlib.contextmanager
def _client():
    yield object()


class ViewSaveBlankTest(unittest.TestCase):
    def _save(self, *extra, window):
        blank = (4, 4, bytes([60, 60, 60, 255]) * 16)  # one flat colour
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(host, "WINDOWS", True), \
                mock.patch.object(view, "_find_vr_view", lambda *a: window), \
                mock.patch.object(view, "_find_headset_window", lambda: window), \
                mock.patch.object(window_capture, "capture_client", lambda hwnd: blank):
            return _run(["view", "save", "--out", str(Path(root) / "view.png"), *extra])

    def test_a_blank_vr_view_names_the_null_driver_too(self):
        code, out, _ = self._save(window=_window())
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("(blank: the headset may have lost tracking or be in standby, or, under the virtual headset "
                      "on SteamVR 2.19.4, the null driver may give the VR View no mirror", out)

    def test_a_blank_headset_window_does_not(self):
        # The virtual headset's own window gets the null headset's frames on 2.19.4 as well.
        code, out, _ = self._save("--headset", window=window_capture.Window(1, 2, "vrcompositor.exe",
                                                                            "Headset Window", True, False))
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("(blank: the headset may have lost tracking or be in standby)", out)
        self.assertNotIn("null driver", out)


class ViewMinimizedTest(unittest.TestCase):
    """A minimized window is open: nothing restarts SteamVR, and the answer says what to do."""

    def _run(self, *argv):
        windows = [window_capture.Window(1, 2, "vrmonitor.exe", "VR View", True, True),
                   window_capture.Window(3, 4, "vrcompositor.exe", "Headset Window", True, True)]
        with mock.patch.object(window_capture, "require_supported"), \
                mock.patch.object(window_capture, "windows", lambda process: [w for w in windows if w.process == process]), \
                mock.patch.object(window_capture, "capture_client", side_effect=AssertionError("no capture expected")), \
                mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("no restart expected")):
            return _run(["view", *argv])

    def test_view_open_changes_nothing(self):
        code, out, _ = self._run("open", "--format", "json")
        self.assertEqual((code, json.loads(out)["changed"]), (output.OK, False))

    def test_view_save_names_the_window_to_restore(self):
        for options, name in (([], "the VR View window"), (["--headset"], "the virtual headset's window")):
            with self.subTest(options=options):
                self.assertEqual(self._run("save", "--out", "view.png", *options),
                                 (output.NOT_MET, "", f"sergulath: {name} is minimized; restore it first\n"))


class ViewSaveOutTest(unittest.TestCase):
    def test_an_empty_path_is_a_usage_error_on_every_platform(self):
        for windows in (True, False):
            for options, message in (([], "--out requires a non-empty path"),
                                     (["--headset"], "--out requires a non-empty path"),
                                     (["--overlay="], "--overlay requires a non-empty key")):
                with self.subTest(windows=windows, options=options), \
                        mock.patch.object(host, "WINDOWS", windows), mock.patch.object(host, "LINUX", False), \
                        mock.patch.object(view, "_find_vr_view", lambda *a: None), \
                        mock.patch.object(view, "_find_headset_window", lambda: None):
                    code, out, err = _run(["view", "save", "--out", "", *options])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn(message, err)


class ViewSaveTitleTest(unittest.TestCase):
    def test_a_blank_title_is_a_usage_error_and_saves_no_window_without_a_title(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(window_capture, "require_supported"), \
                mock.patch.object(window_capture, "windows", lambda process: [_window(""), _window("Mirror")]), \
                mock.patch.object(window_capture, "capture_client", lambda hwnd: (2, 1, bytes(8))), \
                mock.patch.object(window_capture, "vr_view_is_blank", return_value=False):
            png = Path(root, "view.png")
            for titles in ([""], [" "], ["Mirror", ""]):
                with self.subTest(titles=titles):
                    code, out, err = _run(["view", "save", "--out", str(png), *(f"--title={t}" for t in titles)])
                    self.assertEqual((code, out, png.exists()), (output.USAGE, "", False))
                    self.assertIn("--title", err)
            code, out, err = _run(["view", "save", "--out", str(png), "--title=Mirror", "--format", "json"])
            self.assertEqual((code, json.loads(out)["window"], png.exists()), (output.OK, "Mirror", True), err)


class ViewSaveOverlayTest(unittest.TestCase):
    def test_an_empty_key_is_a_usage_error_that_keeps_the_output_file(self):
        scene = (100, 100, bytes(range(250)) * 160)
        for windows in (True, False):
            for options in (["--headset", "--overlay", ""], ["--overlay="]):
                with self.subTest(windows=windows, options=options), tempfile.TemporaryDirectory() as root, \
                        mock.patch.object(host, "WINDOWS", windows), mock.patch.object(host, "LINUX", False), \
                        mock.patch.object(view, "_find_vr_view", lambda *a: _window()), \
                        mock.patch.object(view, "_find_headset_window", _window), \
                        mock.patch.object(window_capture, "capture_client", lambda hwnd: scene):
                    file = Path(root) / "view.png"
                    file.write_bytes(b"original")
                    code, out, err = _run(["view", "save", "--out", str(file), *options])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertEqual(file.read_bytes(), b"original")
                    self.assertIn("--overlay requires a non-empty key", err)

    def test_a_blank_overlay_key_takes_precedence_over_a_missing_headset_window(self):
        with mock.patch.object(host, "WINDOWS", True), mock.patch.object(view, "_find_headset_window", return_value=None):
            for key in ("   ", "\t", "\u3000"):
                with self.subTest(key=key):
                    code, out, err = _run(["view", "save", "--headset", "--out", "view.png", "--overlay", key])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn("--overlay", err)


@mock.patch.object(host, "WINDOWS", True)  # the capture is mocked; Linux without a display stops earlier
class ViewSaveOverlayBlankTest(unittest.TestCase):
    """The one-line caption, 1 m in front, in the 480 x 270 window `hmd on` opens by default: 90 x 6 pixels."""

    def test_invalid_geometry_stops_before_calibration_or_capture(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(view, "_find_headset_window", _window), \
                mock.patch.object(steamvr, "background_client"), \
                mock.patch.object(placement, "world_matrix") as pose, \
                mock.patch.object(headset_view, "overlay_size") as size, \
                mock.patch.object(headset_view, "calibrate") as calibrate, \
                mock.patch.object(window_capture, "capture_client") as capture:
            for x, w, h in ((float("nan"), 1, 1), (0, 0, 1), (0, 1, -1),
                            (0, float("inf"), 1), (0, 1, float("nan"))):
                with self.subTest(x=x, width=w, height=h):
                    pose.return_value = [[1, 0, 0, x], [0, 1, 0, 0], [0, 0, 1, -1]]
                    size.return_value = (w, h)
                    code, out, err = _run(["view", "save", "--headset", "--overlay", "KEY",
                                           "--out", str(Path(root) / "view.png"), "--format", "json"])
                    self.assertEqual((code, out), (output.NOT_MET, ""))
                    self.assertIn("KEY", err)
            calibrate.assert_not_called()
            capture.assert_not_called()
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_replaced_overlay_does_not_save_a_crop(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(view, "_find_headset_window", _window), \
                mock.patch.object(steamvr, "background_client") as client, \
                mock.patch.object(placement, "world_matrix", return_value=[[1, 0, 0, 0]] * 3), \
                mock.patch.object(headset_view, "overlay_size", return_value=(1, 1)), \
                mock.patch.object(headset_view, "calibrate"), mock.patch.object(view.time, "sleep"), \
                mock.patch.object(window_capture, "capture_client") as capture:
            vr = client.return_value.__enter__.return_value
            vr.error_code.OverlayError = LookupError
            vr.VRSystem().getDeviceToAbsoluteTrackingPose.return_value = [SimpleNamespace(bPoseIsValid=False)]
            for new in (2, LookupError()):
                vr.VROverlay().findOverlay.side_effect = [1, new]
                code, out, err = _run(["view", "save", "--headset", "--overlay", "KEY",
                                       "--out", str(Path(root) / "view.png"), "--format", "json"])
                self.assertEqual((code, out), (output.NOT_MET, ""))
                self.assertIn("replaced", err)
            capture.assert_not_called()
            self.assertEqual(list(Path(root).iterdir()), [])

    def save(self, lit):
        width, height = 480, 270
        rgba = bytearray(bytes([16, 16, 16, 255]) * width * height)
        for x, y in lit:
            i = 4 * ((102 + y) * width + 45 + x)
            rgba[i:i + 3] = b"\xff\xff\xff"
        openvr = mock.MagicMock()
        openvr.VRSystem().getDeviceToAbsoluteTrackingPose.return_value = [SimpleNamespace(bPoseIsValid=False)]
        client = mock.MagicMock()
        client.__enter__.return_value = openvr
        world = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, -0.4], [0.0, 0.0, 1.0, -1.0]]
        head = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(view, "_find_headset_window", _window), \
                mock.patch.object(window_capture, "capture_client", lambda hwnd: (width, height, bytes(rgba))), \
                mock.patch.object(steamvr, "background_client", lambda: client), \
                mock.patch.object(placement, "world_matrix", side_effect=[head, world]), \
                mock.patch.object(headset_view, "overlay_size", side_effect=[(0.5, 0.1), (1.0, 0.077)]), \
                mock.patch.object(headset_view, "calibrate",
                                  lambda *a, **k: {"left": headset_view.EyeMap(180.0, 0.0, 150.0, 0.0)}), \
                mock.patch.object(headset_view, "eye_views", lambda o: {"left": (head, (-1.0, 1.0, -1.0, 1.0))}), \
                mock.patch.object(view.time, "sleep"):
            code, out, _ = _run(["view", "save", "--headset", "--overlay", "KEY", "--out",
                                 str(Path(root) / "view.png"), "--format", "json"])
        record = json.loads(out)
        self.assertEqual((record["width"], record["height"]), (90, 6))
        return code, record["blank"]

    def test_a_short_caption_in_a_small_window_is_not_blank(self):
        glyph = [(x, y) for x in range(43, 47) for y in range(1, 5)]
        self.assertEqual(self.save(glyph), (output.OK, False))

    def test_a_crop_of_one_colour_is_blank(self):
        self.assertEqual(self.save([]), (output.NOT_MET, True))


class ViewScreenshotTest(unittest.TestCase):
    def test_an_empty_folder_is_a_usage_error_before_connecting(self):
        spaces = (["--dir", " "], ["--dir=   "]) if host.WINDOWS else ()  # Windows resolves " " to the current folder
        for options in (["--dir", ""], ["--dir="], *spaces):
            with self.subTest(options=options), \
                    mock.patch.object(steamvr, "background_client") as client, \
                    mock.patch.object(screenshots, "take_stereo") as take:
                code, out, err = _run(["view", "screenshot", *options])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--dir", err)
                client.assert_not_called()
                take.assert_not_called()

    def test_an_invalid_name_is_a_usage_error_before_connecting(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("", "   ", ".", "..", "../escape", "sub/shot", r"sub\shot", "bad:name", "a*b", "a?b", "a\nb", "a\x00b", "a\x7fb"):
                with self.subTest(name=name), \
                        mock.patch.object(steamvr, "background_client") as client, \
                        mock.patch.object(screenshots, "take_stereo") as take:
                    code, out, err = _run(["view", "screenshot", "--dir", root, "--name", name])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--name", err)
                    client.assert_not_called()
                    take.assert_not_called()

    def test_windows_reserved_device_names_are_refused_before_connecting(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("CON", "con", "NUL.", "aux .shot", "COM1.", "LPT9.", "com¹", "LPT².shot", "COM³"):
                with self.subTest(name=name), \
                        mock.patch.object(steamvr, "background_client") as client, \
                        mock.patch.object(screenshots, "take_stereo") as take:
                    code, out, err = _run(["view", "screenshot", "--dir", root, "--name", name])
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--name", err)
                    client.assert_not_called()
                    take.assert_not_called()
        for allowed in ("console", "null_shot", "COM10", "COM¹0"):
            with self.subTest(allowed=allowed):
                self.assertTrue(view._valid_screenshot_name(allowed))

    def test_windows_space_only_save_out_is_refused_before_capture(self):
        with mock.patch.object(host, "WINDOWS", True), mock.patch.object(window_capture, "require_supported") as req:
            code, out, err = _run(["view", "save", "--out", "   "])
        self.assertEqual((code, out), (output.USAGE, ""), err)
        self.assertIn("--out", err)
        req.assert_not_called()

    def shoot(self, *writes, before=()):
        """Run the command in a folder that holds `before`, with a SteamVR that writes `writes`. Return the exit code, the
        reported file names and stderr."""
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root).resolve()
            for name in before:
                (folder / name).write_bytes(b"earlier")
                os.utime(folder / name, ns=(1, 1))

            def take(preview, vr):
                self.assertEqual((preview, vr), (str(folder / "x_preview"), str(folder / "x_vr")))
                for name in writes:
                    (folder / name).write_bytes(b"written")  # as long as before: only the time tells

            client = SimpleNamespace(VRScreenshots=lambda: SimpleNamespace(takeStereoScreenshot=take))
            with mock.patch.object(steamvr, "background_client", lambda: contextlib.nullcontext(client)), \
                    mock.patch.object(screenshots, "time", mock.Mock(monotonic=mock.Mock(side_effect=range(99)))):
                code, out, err = _run(["view", "screenshot", "--dir", root, "--name", "x"])
            files = [Path(line) for line in out.splitlines()]
            self.assertTrue(all(f.parent == folder for f in files))
            return code, [f.name for f in files], err.replace(str(folder), "FOLDER")

    def test_both_files_are_reported_also_when_they_replace_an_earlier_shot(self):
        both = ["x_preview.png", "x_vr.png"]
        for before in ((), ("old_vr.png",), both):
            with self.subTest(before=before):
                self.assertEqual(self.shoot(*both, before=before), (output.OK, both, ""))

    def test_a_shot_with_a_file_missing_is_unmet(self):
        said = "sergulath: SteamVR took the screenshot request but wrote no {} to FOLDER within 10 s\n"
        both = ("x_preview.png", "x_vr.png")
        for writes, before, missing in (((), (), "file"), ((), both, "file"), (("x_preview.png",), (), "x_vr file"),
                                        (("x_vr.png",), both, "x_preview file")):
            with self.subTest(writes=writes, before=before):
                self.assertEqual(self.shoot(*writes, before=before), (output.NOT_MET, list(writes), said.format(missing)))

    @unittest.skipIf(host.WINDOWS, "a dangling link stands in for a file that goes away while it is looked at")
    def test_a_temporary_file_that_goes_away_does_not_end_the_wait(self):
        with tempfile.TemporaryDirectory() as root:
            link = lambda preview, vr: os.symlink("gone", vr + ".tmp")
            client = SimpleNamespace(VRScreenshots=lambda: SimpleNamespace(takeStereoScreenshot=link))
            self.assertEqual(screenshots.take_stereo(client, Path(root), "x", wait_s=0.1), ([], ["x_preview", "x_vr"]))

    def test_empty_files_and_directories_do_not_complete_a_screenshot(self):
        def take(preview, vr):
            Path(preview + ".png").touch()
            Path(vr + ".png").mkdir()

        client = SimpleNamespace(VRScreenshots=lambda: SimpleNamespace(takeStereoScreenshot=take))
        with tempfile.TemporaryDirectory() as root, mock.patch.object(screenshots, "time") as clock:
            clock.monotonic.side_effect = range(99)
            self.assertEqual(screenshots.take_stereo(client, Path(root), "x"), ([], ["x_preview", "x_vr"]))

    def test_a_screenshot_can_start_empty_and_finish_during_the_wait(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(screenshots, "time") as clock:
            folder = Path(root).resolve()
            preview, vr = folder / "x_preview.png", folder / "x_vr.png"

            def take(*paths):
                preview.touch()
                vr.write_bytes(b"stereo")

            def finish(seconds):
                if seconds == 0.2:
                    preview.write_bytes(b"preview")

            clock.monotonic.side_effect = range(99)
            clock.sleep.side_effect = finish
            client = SimpleNamespace(VRScreenshots=lambda: SimpleNamespace(takeStereoScreenshot=take))
            self.assertEqual(screenshots.take_stereo(client, folder, "x"), ([preview, vr], []))
            self.assertEqual(preview.read_bytes(), b"preview")

    def test_files_of_other_tools_are_not_reported(self):
        self.assertEqual(self.shoot("soak.csv", "x_preview.png", "x_vr.png"), (output.OK, ["x_preview.png", "x_vr.png"], ""))
        self.assertEqual(self.shoot("soak.csv")[:2], (output.NOT_MET, []))


class ChaperoneSnapshotTest(unittest.TestCase):
    def test_universes_ignore_the_time_stamp(self):
        a = json.dumps({"universes": [{"universeID": "12", "play_area": [1, 1], "time": "Sun Feb 16 2025"}]})
        b = json.dumps({"universes": [{"universeID": "12", "play_area": [1, 1], "time": "Mon Nov 23 2026"}]})
        self.assertEqual(chaperone.universes(a), chaperone.universes(b))
        self.assertEqual(chaperone.universes(None), {})

    def test_write_back_restores_the_file_or_removes_a_new_one(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            file = root / "chaperone_info.vrchap"
            kept = root / "kept.json"
            kept.write_text(json.dumps({"file": str(file), "content": "{\"universes\": []}\n"}))
            file.write_text("changed")
            chaperone.write_back(kept)
            self.assertEqual(file.read_text(), "{\"universes\": []}\n")
            kept.write_text(json.dumps({"file": str(file), "content": None}))
            chaperone.write_back(kept)
            self.assertFalse(file.exists())

    def test_walls_close_the_rectangle(self):
        import ctypes
        from types import SimpleNamespace

        class Vector(ctypes.Structure):  # openvr.HmdVector3_t; CI runs without the openvr package
            _fields_ = [("v", ctypes.c_float * 3)]

        class Quad(ctypes.Structure):  # openvr.HmdQuad_t
            _fields_ = [("vCorners", Vector * 4)]

        quads = chaperone.walls(SimpleNamespace(HmdQuad_t=Quad), 2.0, 3.0)
        floor = [(round(q.vCorners[0].v[0], 3), round(q.vCorners[0].v[2], 3)) for q in quads]
        self.assertEqual(floor, [(-1.0, -1.5), (1.0, -1.5), (1.0, 1.5), (-1.0, 1.5)])
        for q in quads:
            self.assertEqual([round(c.v[1], 2) for c in q.vCorners], [0.0, 0.0, 2.43, 2.43])

    def test_restore_without_a_snapshot_changes_nothing(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(chaperone, "SNAPSHOTS", Path(root)), \
                mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("no restart expected")):
            code, _, err = _run(["chaperone", "restore"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("nothing to restore", err)

    def test_same_second_snapshots_and_universe_snapshots_do_not_overwrite(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            chap_file = root / "chaperone_info.vrchap"
            chap_file.write_text('{"universes": []}\n', encoding="utf-8")
            snap_dir = root / "snaps"
            uni_dir = root / "uni"
            fixed_ns = 1_798_160_400_123_456_789
            counter = [1000]

            def decreasing_uuid():
                counter[0] -= 1
                return SimpleNamespace(hex=f"{counter[0]:032x}")

            with mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(root / "state")), \
                    mock.patch.object(chaperone, "read", return_value=chaperone.State("ok", (2.0, 2.0))), \
                    mock.patch.object(chaperone, "export_live", return_value="{}"), \
                    mock.patch.object(chaperone.time, "time_ns", return_value=fixed_ns), \
                    mock.patch.object(chaperone.uuid, "uuid4", side_effect=decreasing_uuid):
                s1 = chaperone.snapshot(SimpleNamespace(), path=chap_file, snapshot_dir=snap_dir)
                chap_file.write_text('{"universes": [{"universeID": "9"}]}\n', encoding="utf-8")
                s2 = chaperone.snapshot(SimpleNamespace(), path=chap_file, snapshot_dir=snap_dir)
                self.assertNotEqual(s1, s2)
                self.assertLess(s1.name, s2.name)
                self.assertEqual(chaperone.pending(snap_dir), [s1, s2])
                self.assertEqual(chaperone.load_snapshot(s1)["content"], '{"universes": []}\n')
                self.assertEqual(chaperone.load_snapshot(s2)["content"], '{"universes": [{"universeID": "9"}]}\n')
                r1 = chaperone.mark_restored(s1)
                r2 = chaperone.mark_restored(s2)
                self.assertNotEqual(r1, r2)
                self.assertTrue(r1.is_file() and r2.is_file())

                u1 = chaperone.ensure_universe("2", path=chap_file, snapshot_dir=uni_dir, label="hmd")
                u2 = chaperone.ensure_universe("2", path=chap_file, snapshot_dir=uni_dir, label="hmd")
                self.assertNotEqual(u1, u2)
                self.assertLess(u1.name, u2.name)
                self.assertEqual(chaperone.universe_pending(uni_dir, label="hmd"), [u1, u2])
                self.assertTrue(chaperone.load_universe(u1)["added"])
                self.assertFalse(chaperone.load_universe(u2)["added"])


if __name__ == "__main__":
    unittest.main()
