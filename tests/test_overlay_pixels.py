"""`overlay --save` writes the colours the headset shows: texture overlays come back BGRA."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output, profiles
from sergulath.core import host, overlay, steamvr, window_capture

AMBER_RGBA = bytes((212, 161, 98, 255))
AMBER_BGRA = bytes((98, 161, 212, 255))


def _read_png_pixel(path: Path) -> bytes:
    import zlib
    data = path.read_bytes()
    idat = data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8]
    return zlib.decompress(idat)[1:5]  # filter byte, then the first pixel


class FakeOverlay:
    def __init__(self, images: dict):
        self.images = images

    def findOverlay(self, key):
        return key

    def isOverlayVisible(self, handle):
        return True

    def getOverlayAlpha(self, handle):
        return 1.0

    def getOverlayWidthInMeters(self, handle):
        return 1.0

    def getOverlayImageData(self, handle, buffer, size):
        data = self.images[handle]
        buffer[: len(data)] = data
        return 1, 1


class OverlayPixelsTest(unittest.TestCase):
    def test_image_path_and_error_are_escaped_only_for_text(self):
        key = "panel\nsecond"
        path = Path("records") / f"{key}.png"
        state = overlay.OverlayState(key, True, width_px=1, height_px=1, image=path)
        text = overlay.describe(state)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertIn(f" -> {str(path)!r}", text)
        self.assertEqual(state.to_dict()["image"], str(path))

        state.image = None
        state.error = f"cannot save {path}"
        self.assertIn(f"({state.error!r})", overlay.describe(state))
        self.assertEqual(state.to_dict()["error"], state.error)

    def test_swap(self):
        self.assertEqual(overlay.bgra_to_rgba(AMBER_BGRA * 2), AMBER_RGBA * 2)

    def test_profile_names_the_texture_overlays(self):
        bgra = profiles.load("astarot")["overlay_pixels"]["bgra"]
        self.assertEqual(bgra, ["ASTAROT2", "ASTAROT3", "ASTAROT4"])

    def _save(self, extra):
        fake = FakeOverlay({"ASTAROT0": AMBER_RGBA, "ASTAROT3": AMBER_BGRA})
        openvr = SimpleNamespace(IVROverlay=lambda: fake)

        @contextlib.contextmanager
        def client():
            yield openvr

        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, True))
        with mock.patch.object(steamvr, "background_client", client), \
                contextlib.redirect_stdout(io.StringIO()):
            cli.main(["overlay", "--key", "ASTAROT0", "--key", "ASTAROT3", "--save", str(root), *extra])
        return _read_png_pixel(root / "ASTAROT0.png"), _read_png_pixel(root / "ASTAROT3.png")

    def test_raw_and_texture_overlays_both_save_amber(self):
        self.assertEqual(self._save([]), (AMBER_RGBA, AMBER_RGBA))

    def test_the_byte_order_can_be_forced(self):
        self.assertEqual(self._save(["--pixels", "rgba"]), (AMBER_RGBA, AMBER_BGRA))

    def test_an_empty_save_directory_is_rejected_before_the_profile_and_steamvr(self):
        openvr = SimpleNamespace(IVROverlay=lambda: FakeOverlay({"ASTAROT0": AMBER_RGBA}))
        spaces = (["--save", " "], ["--save", "   "]) if host.WINDOWS else ()
        for save in (["--save", ""], ["--save="], *spaces):
            with self.subTest(save=save), \
                    mock.patch.object(profiles, "load", wraps=profiles.load) as load, \
                    mock.patch.object(steamvr, "background_client",
                                      return_value=contextlib.nullcontext(openvr)) as client, \
                    contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                code = cli.main(["overlay", "--key", "ASTAROT0", *save])
                self.assertEqual(code, 2)
                load.assert_not_called()
                client.assert_not_called()
                self.assertEqual(out.getvalue(), "")
                self.assertIn("--save", err.getvalue())

    def test_probes_exact_image_size_when_function_table_is_present(self):
        calls = []

        class FakeOverlayError(Exception):
            @staticmethod
            def check_error_value(code):
                if code != 0:
                    raise FakeOverlayError(f"code={code}")

        def raw_get_image(handle, buf, size, w_ptr, h_ptr):
            calls.append(("probe", handle, buf, size))
            if handle == "BAD":
                return 24
            if handle == "HUGE":
                w_ptr._obj.value = 10000
                h_ptr._obj.value = 10000
                return 22
            w_ptr._obj.value = 2
            h_ptr._obj.value = 1
            return 22

        class TableOverlay(FakeOverlay):
            function_table = SimpleNamespace(getOverlayImageData=raw_get_image)

            def getOverlayImageData(self, handle, buffer, size):
                calls.append(("read", handle, size))
                data = self.images[handle]
                buffer[: len(data)] = data
                return 2, 1

        fake = TableOverlay({"GOOD": AMBER_RGBA * 2})
        openvr = SimpleNamespace(
            IVROverlay=lambda: fake,
            VROverlayError_ArrayTooSmall=22,
            error_code=SimpleNamespace(OverlayError=FakeOverlayError),
        )
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, True))
        states = overlay.capture(openvr, ["GOOD", "BAD", "HUGE"], root, retries=1)
        self.assertEqual(calls[0], ("probe", "GOOD", None, 0))
        self.assertEqual(calls[1], ("read", "GOOD", 8))
        self.assertEqual((states[0].width_px, states[0].height_px, states[0].drawn_px), (2, 1, 2))
        self.assertEqual(_read_png_pixel(root / "GOOD.png"), AMBER_RGBA)
        self.assertIn("code=24", states[1].error)
        self.assertIn("exceeds limit", states[2].error)

    def test_read_returns_only_current_pixels_even_when_the_buffer_is_reused(self):
        fake = FakeOverlay({"a": AMBER_RGBA, "b": AMBER_BGRA})
        buf = (overlay.ctypes.c_uint8 * 8)(*([255] * 8))
        first = overlay._read_image_data(SimpleNamespace(), fake, "a", buf)
        second = overlay._read_image_data(SimpleNamespace(), fake, "b", buf)
        self.assertEqual(first, (1, 1, AMBER_RGBA))
        self.assertEqual(second, (1, 1, AMBER_BGRA))
        self.assertIsInstance(first[2], bytes)

    def test_zero_dimensions_skip_the_second_read(self):
        fake = FakeOverlay({})
        fake.function_table = SimpleNamespace(getOverlayImageData=lambda *args: 22)
        self.assertEqual(overlay._read_image_data(SimpleNamespace(), fake, "empty"), (0, 0, b""))

    def test_transient_read_failure_clears_on_retry_and_counts_partial_alpha(self):
        fake = FakeOverlay({})
        fake.function_table = SimpleNamespace(getOverlayImageData=lambda *args: 22)
        pixels = bytes(4) + bytes([0, 0, 0, 1])
        with mock.patch.object(overlay, "_read_image_data", side_effect=[RuntimeError("busy"), (2, 1, pixels)]) as read, \
                mock.patch.object(overlay.time, "sleep"):
            state, = overlay.capture(SimpleNamespace(IVROverlay=lambda: fake), ["key"], retries=2, read_pixels=True)
        self.assertEqual(read.call_count, 2)
        self.assertEqual((state.error, state.drawn_px), ("", 1))

    def test_failed_pixel_reads_wait_only_between_attempts(self):
        fake = FakeOverlay({})
        fake.function_table = SimpleNamespace(getOverlayImageData=lambda *args: 22)
        for attempts in (1, 3):
            with self.subTest(attempts=attempts), \
                    mock.patch.object(overlay, "_read_image_data", side_effect=RuntimeError("busy")) as read, \
                    mock.patch.object(overlay.time, "sleep") as sleep:
                state, = overlay.capture(SimpleNamespace(IVROverlay=lambda: fake), ["key"],
                                         retries=attempts, read_pixels=True)
                self.assertEqual(read.call_count, attempts)
                self.assertEqual(sleep.call_args_list, [mock.call(0.2)] * (attempts - 1))
                self.assertIn("busy", state.error)
                self.assertIsNone(state.image)

    def test_save_failure_does_not_discard_the_next_overlay(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        fake = FakeOverlay({"a": AMBER_RGBA, "b": AMBER_RGBA})
        (root / "a.png").mkdir()
        with mock.patch.object(overlay, "_MAX_BYTES", 4):
            first, second = overlay.capture(SimpleNamespace(IVROverlay=lambda: fake), ["a", "b"], root)
        self.assertIn("image:", first.error)
        self.assertIsNone(first.image)
        self.assertEqual(_read_png_pixel(second.image), AMBER_RGBA)


class InvalidTexture(Exception):
    """What SteamVR answers for the pixels of an overlay drawn from a GPU texture."""


class SaveVerdictTest(unittest.TestCase):
    """`--save` asks for files: the exit code says whether they are there."""

    def _run(self, argv, images, unwritable=(), save=True):
        """`images` maps each overlay to its pixels, b"" (no image yet), an exception, or None (not found)."""
        class Overlay(FakeOverlay):
            def findOverlay(self, key):
                if self.images[key] is None:
                    raise LookupError("UnknownOverlay")
                return key

            def getOverlayImageData(self, handle, buffer, size):
                if isinstance(self.images[handle], Exception):
                    raise self.images[handle]
                return super().getOverlayImageData(handle, buffer, size) if self.images[handle] else (0, 0)

        openvr = SimpleNamespace(IVROverlay=lambda: Overlay(images), error_code=SimpleNamespace(OverlayError=LookupError))
        self.saved_in = root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "asked"
        root.mkdir()
        for key in unwritable:
            (root / f"{key}.png").mkdir()
        with mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext(openvr)), \
                mock.patch.object(overlay, "_MAX_BYTES", 4), mock.patch.object(overlay.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main([*argv, *(["--save", str(root)] if save else [])])
        return code, out.getvalue(), err.getvalue(), sorted(f.stem for f in root.glob("*.png") if f.is_file())

    def test_overlay_save_that_saves_nothing_is_not_done(self):
        texture = InvalidTexture()
        for images in ({"a": texture}, {"a": b""}, {"a": texture, "b": b""}, {"a": None, "b": texture}):
            with self.subTest(images=images):
                argv = ["overlay", *(arg for key in images for arg in ("--key", key))]
                code, out, err, saved = self._run(argv, images)
                self.assertEqual((code, saved), (1, []))
                self.assertEqual(len(out.splitlines()), len(images), "every overlay is still listed")
                self.assertIn("no pixels were saved", err)
                self.assertEqual(self._run(argv, images, save=False)[::2], (0, ""), "a plain listing asks for no pixels")

    def test_overlay_save_is_done_when_an_overlay_was_saved(self):
        code, out, err, saved = self._run(["overlay", "--key", "a", "--key", "b"], {"a": InvalidTexture(), "b": AMBER_RGBA})
        self.assertEqual((code, err, saved), (0, "", ["b"]))
        self.assertIn("InvalidTexture", out)

    PROFILE = {"overlays": {"KEY": "panel"}, "captions": {"one": "KEY"}, "overlay_pixels": {"bgra": ["KEY"]}}

    def _with_profile(self, argv, save, **changes):
        """The exit code, stderr, and the colour of the saved image, when the overlay hands out BGRA."""
        profile = {key: value for key, value in {**self.PROFILE, **changes}.items() if value is not None}
        with mock.patch.object(profiles, "load", return_value=profile):
            code, _, err, saved = self._run(argv, {"KEY": AMBER_BGRA}, save=save)
        return code, err, _read_png_pixel(self.saved_in / "KEY.png") if saved else None

    def test_both_commands_save_the_colours_that_the_headset_shows(self):
        for argv in (["overlay"], ["caption", "check"]):
            with self.subTest(argv=argv):
                self.assertEqual(self._with_profile(argv, True), (0, "", AMBER_RGBA))
                self.assertEqual(self._with_profile(argv, True, overlay_pixels=None), (0, "", AMBER_BGRA))

    def test_a_profile_that_cannot_be_used_is_a_usage_error_and_saves_nothing(self):
        for argv, changes, named in (
            (["overlay"], {"overlay_pixels": {"bgra": "KEY"}}, "overlay_pixels.bgra"),
            (["overlay"], {"overlay_pixels": {"bgra": [3]}}, "overlay_pixels.bgra"), (["overlay"], {"overlay_pixels": 3}, "overlay_pixels"),
            (["overlay", "--key", "KEY"], {"overlay_pixels": {"bgra": "KEY"}}, "overlay_pixels.bgra"),
            (["caption", "check"], {"overlay_pixels": {"bgra": "KEY"}}, "overlay_pixels.bgra"),
            (["caption", "check"], {"overlay_pixels": []}, "overlay_pixels"),
            (["overlay"], {"overlays": 3}, "overlays"), (["overlay"], {"overlays": ["KEY"]}, "overlays"),
            (["overlay"], {"overlays": {}}, "overlays"), (["overlay"], {"overlays": None}, "overlays"),
            (["overlay", "--key", "KEY"], {"overlays": 3}, "overlays"),
            (["overlay", "--legacy"], {"legacy_overlays": "KEY"}, "legacy_overlays"),
        ):
            with self.subTest(argv=argv, changes=changes):
                code, err, colour = self._with_profile(argv, True, **changes)
                self.assertEqual((code, colour), (output.USAGE, None), err)
                self.assertIn(f"{named}: expected", err)

    def test_a_profile_part_that_is_not_read_stops_nothing(self):
        text = {"overlay_pixels": {"bgra": "KEY"}}
        for argv, save, changes in (
            (["overlay"], False, text), (["overlay", "--pixels", "bgra"], True, text), (["caption", "check"], False, text),
            (["overlay"], False, {"overlay_pixels": 3}),
            (["overlay", "--key", "KEY"], False, {"overlay_pixels": {"bgra": 3}}),
            (["caption", "check"], True, {"overlays": 3}), (["overlay"], True, {"legacy_overlays": 3}),
            (["overlay", "--key", "KEY"], True, {"overlays": None}), (["overlay", "--key", "KEY"], True, {"overlays": {}}),
            (["overlay", "--key", "KEY"], True, {"overlays": {"OTHER": 3}}),
            (["overlay", "--legacy"], True, {"legacy_overlays": {"KEY": "old"}, "overlays": 3}),
        ):
            with self.subTest(argv=argv, save=save, changes=changes):
                self.assertEqual(self._with_profile(argv, save, **changes), (0, "", AMBER_RGBA if save else None))

    def test_invalid_overlay_entries_are_rejected_offline_and_before_steamvr(self):
        for section, options in (("overlays", []), ("legacy_overlays", ["--legacy"])):
            for key, description in ((" ", "blank"), ("KEY\0other", "truncated"), ("KEY", 7), ("KEY", "")):
                profile = {**self.PROFILE, section: {key: description}}
                with self.subTest(section=section, key=key, description=description), \
                        mock.patch.object(profiles, "load", return_value=profile), \
                        mock.patch.object(steamvr, "background_client") as client, \
                        contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    code = cli.main(["profiles", "check", "--profile", "sample", "--for", "overlay"])
                    self.assertEqual(code, output.NOT_MET)
                    self.assertIn(f"invalid: {section}.", out.getvalue())
                    self.assertEqual(cli.main(["overlay", *options]), output.USAGE)
                    client.assert_not_called()

    def test_a_blank_key_is_refused_before_steamvr(self):
        for keys in (["--key", ""], ["--key="], ["--key", " "], ["--key", "ASTAROT0", "--key", ""]):
            with self.subTest(keys=keys), mock.patch.object(steamvr, "background_client") as client, \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = cli.main(["overlay", *keys])
                self.assertEqual((code, out.getvalue()), (output.USAGE, ""))
                self.assertIn("--key", err.getvalue())
                client.assert_not_called()

    def test_an_overlay_is_saved_in_the_folder_whatever_its_key(self):
        """A key is any text: `/` failed, `../` wrote outside the folder, and Windows hides what follows a `:`."""
        for keys, saved in ((["app/main"], ["app%2Fmain"]), (["../a"], ["..%2Fa"]), (["app:main"], ["app%3Amain"]),
                            (['<a>|"b"?*\\\n'], ["%3Ca%3E%7C%22b%22%3F%2A%5C%0A"]), (["a/b", "a%2Fb"], ["a%252Fb", "a%2Fb"]),
                            (["app.main 字幕"], ["app.main 字幕"]),
                            (["CON", "nul", "AUX.overlay", "com1", "LPT9.1", "con .test"],
                             ["%41UX.overlay", "%43ON", "%4CPT9.1", "%63om1", "%63on .test", "%6Eul"]),
                            (["CON", "%43ON"], ["%2543ON", "%43ON"]),
                            (["COM¹", "LPT².panel", "com³"], ["%43OM¹", "%4CPT².panel", "%63om³"]),
                            (["CONSOLE", "COM10", "CON foo"], ["COM10", "CON foo", "CONSOLE"]),
                            (["a\x7fb"], ["a%7Fb"])):
            with self.subTest(keys=keys):
                argv = ["overlay", "--format", "json", *(arg for key in keys for arg in ("--key", key))]
                code, out, err, written = self._run(argv, dict.fromkeys(keys, AMBER_RGBA))
                self.assertEqual((code, err, written), (0, "", saved))
                named = [Path(json.loads(line)["image"]).stem for line in out.splitlines()]
                self.assertEqual(sorted(named), saved)

    def test_overlay_save_without_any_overlay_says_nothing_about_pixels(self):
        self.assertEqual(self._run(["overlay", "--key", "a"], {"a": None})[::2], (1, ""))

    def test_a_file_that_cannot_be_written_fails_the_command(self):
        for argv, images, saved in ((["overlay", "--key", "ASTAROT0"], {"ASTAROT0": AMBER_RGBA}, []),
                                    (["overlay", "--key", "ASTAROT0", "--key", "b"], {"ASTAROT0": AMBER_RGBA, "b": AMBER_RGBA}, ["b"]),
                                    (["caption", "check"], {"ASTAROT0": AMBER_RGBA}, [])):
            with self.subTest(argv=argv):
                code, out, err, written = self._run(argv, images, unwritable=["ASTAROT0"])
                self.assertEqual((code, written), (4, saved))
                self.assertIn("ASTAROT0", out)
                self.assertIn("could not save ASTAROT0", err)

    def test_caption_check_keeps_its_verdict_when_the_file_is_there_or_not_asked_for(self):
        self.assertEqual(self._run(["caption", "check"], {"ASTAROT0": AMBER_RGBA})[::2], (0, ""))
        self.assertEqual(self._run(["caption", "check"], {"ASTAROT0": AMBER_RGBA}, save=False)[::2], (0, ""))
        self.assertEqual(self._run(["caption", "check"], {"ASTAROT0": InvalidTexture()})[0], 1)

    def test_caption_check_says_in_text_why_it_saw_no_caption(self):
        for image, reason in ((None, "(overlay not found)"), (InvalidTexture("lost"), "drawn_px=0); pixels not read: InvalidTexture lost"),
                              (bytes(4), "drawn_px=0)"), (b"", "drawn_px=0)")):
            with self.subTest(image=image):
                code, out, err, _ = self._run(["caption", "check"], {"ASTAROT0": image}, save=False)
                self.assertEqual((code, err), (1, ""))
                self.assertTrue(out.strip().endswith(reason), out)
        # Pixels that were read but not written are a matter of the file, and stderr names it.
        _, out, err, _ = self._run(["caption", "check"], {"ASTAROT0": AMBER_RGBA}, unwritable=["ASTAROT0"])
        self.assertIn("could not save", err)
        self.assertNotIn("not read", out)

    def test_caption_check_says_in_text_that_the_vr_view_was_blank(self):
        window = SimpleNamespace(visible=True, minimized=False, title="VR View", hwnd=1)
        view = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new folder" / "view.png"
        for blank in (True, False):
            with self.subTest(blank=blank), mock.patch.object(window_capture, "require_supported"), \
                    mock.patch.object(window_capture, "windows", return_value=[window]), \
                    mock.patch.object(window_capture, "capture_client", return_value=(1, 1, AMBER_RGBA)), \
                    mock.patch.object(window_capture, "vr_view_is_blank", return_value=blank):
                code, out, _, _ = self._run(["caption", "check", "--view", str(view)], {"ASTAROT0": AMBER_RGBA}, save=False)
                self.assertEqual(code, 0)  # the exit code is about the caption
                self.assertTrue(out.strip().endswith(f"VR View -> {view}" + (" (blank)" if blank else "")), out)
                self.assertTrue(view.is_file())

    def _view(self, view, windows, capture=(1, 1, AMBER_RGBA), images=None, save=False, unwritable=(), extra=()):
        capture = {"side_effect": capture} if isinstance(capture, Exception) else {"return_value": capture}
        windows = {"side_effect": windows} if isinstance(windows, Exception) else {"return_value": windows}
        with mock.patch.object(window_capture, "require_supported"), \
                mock.patch.object(window_capture, "windows", **windows), \
                mock.patch.object(window_capture, "capture_client", **capture):
            return self._run(["caption", "check", "--view", str(view), *extra], images or {"ASTAROT0": AMBER_RGBA},
                             save=save, unwritable=unwritable)[:3]

    def test_caption_check_fails_when_the_vr_view_was_not_saved(self):
        """It exited 0, and an image from an earlier run could be taken for the new one."""
        window = SimpleNamespace(visible=True, minimized=False, title="VR View", hwnd=1)
        minimized = SimpleNamespace(visible=True, minimized=True, title="VR View", hwnd=1)
        hidden = SimpleNamespace(visible=False, minimized=False, title="VR View", hwnd=1)
        other = SimpleNamespace(visible=True, minimized=False, title="Settings", hwnd=2)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "file").touch()
        for name, windows, capture, reason in (
            ("a.png", [], None, "the VR View window is not open"),
            ("a.png", [hidden, other], None, "the VR View window is not open"),
            ("a.png", [other, minimized], None, "the VR View window is minimized"),
            ("a.png", OSError(0, "cannot open the X display"), None, "cannot open the X display"),
            ("a.png", [window], OSError(0, "the window is gone"), "the window is gone"),
            ("file/a.png", [window], (1, 1, AMBER_RGBA), "file"),
        ):
            for image, verdict in ((AMBER_RGBA, "caption (ASTAROT0): rendered"), (bytes(4), "caption (ASTAROT0): not rendered")):
                with self.subTest(reason=reason, verdict=verdict):
                    code, out, err = self._view(folder / name, windows, capture, {"ASTAROT0": image})
                    self.assertEqual(code, 4)
                    self.assertIn(verdict, out)  # what was seen of the caption is still told
                    self.assertIn(f"could not save {folder / name} (", err)
                    self.assertIn(reason, err)
        self.assertEqual([f.name for f in folder.iterdir()], ["file"])

    def test_caption_check_names_every_image_it_did_not_save(self):
        code, _, err = self._view(Path("view.png"), [], save=True, unwritable=["ASTAROT0"])
        self.assertEqual((code, err.count("could not save")), (4, 2), err)

    def test_caption_check_tells_in_json_why_the_vr_view_was_not_saved(self):
        code, out, _ = self._view(Path("view.png"), [], extra=["--format", "json"])
        record = json.loads(out)
        self.assertEqual((code, record["rendered"]), (4, True))
        self.assertEqual(record["view"], {"file": None, "error": "the VR View window is not open"})

    def test_growing_overlay_between_probe_and_read_retries_and_saves(self):
        class GrowingOverlay:
            def __init__(self):
                self.reads = 0
                self.function_table = self

            def findOverlay(self, key):
                return 1

            def isOverlayVisible(self, h):
                return True

            def getOverlayAlpha(self, h):
                return 1.0

            def getOverlayWidthInMeters(self, h):
                return 1.0

            def getOverlayImageData(self, handle, buf, size, pw=None, ph=None):
                if pw is not None:
                    pw._obj.value, ph._obj.value = (1, 1) if self.reads == 0 else (2, 2)
                    return 22
                self.reads += 1
                if self.reads == 1:
                    return 2, 2  # grew beyond the 4-byte probed buffer
                for i in range(16):
                    buf[i] = 255
                return 2, 2

        ov = GrowingOverlay()
        vr = mock.Mock()
        vr.IVROverlay.return_value = ov
        vr.VROverlayError_ArrayTooSmall = 22
        vr.VRSystem.return_value.getTrackedDeviceActivityLevel.return_value = 1
        vr.k_unTrackedDeviceIndex_Hmd = 0

        with tempfile.TemporaryDirectory() as root, mock.patch.object(overlay.time, "sleep"):
            state = overlay.capture(vr, ["K"], Path(root))[0]
        self.assertEqual(ov.reads, 2)
        self.assertEqual((state.width_px, state.height_px, state.drawn_px), (2, 2, 4))
        self.assertIsNotNone(state.image)
        self.assertFalse(state.write_failed)
        self.assertEqual(state.error, "")

        # Fallback path (no raw function_table): oversized dimensions raise instead of returning truncated bytes.
        class OversizedFallback:
            def getOverlayImageData(self, handle, buf, size):
                return 10, 10  # 400 bytes > 4-byte buffer

        small_buf = (overlay.ctypes.c_uint8 * 4)()
        with self.assertRaisesRegex(ValueError, "exceeds buffer"):
            overlay._read_image_data(vr, OversizedFallback(), 1, fallback_buffer=small_buf)


if __name__ == "__main__":
    unittest.main()
