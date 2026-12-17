"""`overlay --save` writes the colours the headset shows: texture overlays come back BGRA."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, profiles
from sergulath.core import host, overlay, steamvr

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

    def test_save_failure_does_not_discard_the_next_overlay(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        fake = FakeOverlay({"a": AMBER_RGBA, "b": AMBER_RGBA})
        (root / "a.png").mkdir()
        with mock.patch.object(overlay, "_MAX_BYTES", 4):
            first, second = overlay.capture(SimpleNamespace(IVROverlay=lambda: fake), ["a", "b"], root)
        self.assertIn("image:", first.error)
        self.assertIsNone(first.image)
        self.assertEqual(_read_png_pixel(second.image), AMBER_RGBA)


if __name__ == "__main__":
    unittest.main()
