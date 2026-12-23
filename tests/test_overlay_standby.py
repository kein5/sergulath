"""`overlay --save` while the headset is in standby: no pixels, and the caller is told why.

On 2026-12-04 the virtual headset went to standby about 5 minutes after SteamVR started, and
`overlay --save` kept handing out ASTAROT's pixels from before standby, which read as "the
overlay does not follow".
"""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output
from sergulath.core import host, overlay, steamvr, window_capture

STALE = bytes((212, 161, 98, 255))
STANDBY, IDLE = 3, 0


class FakeOverlay:
    """Hands out the same old image whatever the headset does, as SteamVR did under standby."""

    def __init__(self):
        self.reads = 0

    def findOverlay(self, key):
        return key

    def isOverlayVisible(self, handle):
        return True

    def getOverlayAlpha(self, handle):
        return 1.0

    def getOverlayWidthInMeters(self, handle):
        return 0.5

    def getOverlayImageData(self, handle, buffer, size):
        self.reads += 1
        buffer[: len(STALE)] = STALE
        return 1, 1


def _openvr(levels):
    """A stand-in for OpenVR whose headset reports `levels` in turn (the last one repeats)."""
    levels = list(levels)
    fake = FakeOverlay()

    def level(index):
        return levels.pop(0) if len(levels) > 1 else levels[0]

    system = SimpleNamespace(getTrackedDeviceActivityLevel=level)
    return SimpleNamespace(IVROverlay=lambda: fake, VRSystem=lambda: system, k_unTrackedDeviceIndex_Hmd=0), fake


def _run(argv, openvr):
    @contextlib.contextmanager
    def client():
        yield openvr

    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(steamvr, "background_client", client), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class OverlayStandbyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, True))

    def test_standby_saves_nothing_and_says_so(self):
        openvr, fake = _openvr([STANDBY])
        code, out, err = _run(["overlay", "--key", "ASTAROT0", "--save", str(self.root), "--format", "json"], openvr)
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertEqual(record["headset"], "standby")
        self.assertIsNone(record["image"])
        self.assertEqual((record["width_px"], record["drawn_px"]), (0, 0))
        self.assertIn("standby", record["error"])
        self.assertTrue(record["found"] and record["visible"])  # the rest is still read
        self.assertEqual(fake.reads, 0)
        self.assertEqual(list(self.root.glob("*.png")), [])
        self.assertIn("standby", err)  # the message goes to stderr, the record to stdout

    def test_standby_that_begins_during_the_reads_drops_what_was_read(self):
        openvr, fake = _openvr([IDLE, STANDBY])
        code, out, _ = _run(["overlay", "--key", "ASTAROT0", "--key", "ASTAROT1", "--save", str(self.root),
                             "--format", "json"], openvr)
        self.assertEqual(code, output.NOT_MET)
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["headset"] for r in records], ["standby", "standby"])
        self.assertEqual([r["image"] for r in records], [None, None])
        self.assertEqual(fake.reads, 2)
        self.assertEqual(list(self.root.glob("*.png")), [])

    def test_awake_headset_saves_as_before(self):
        openvr, _ = _openvr([IDLE])
        code, out, _ = _run(["overlay", "--key", "ASTAROT0", "--save", str(self.root), "--format", "json"], openvr)
        self.assertEqual(code, output.OK)
        record = json.loads(out)
        self.assertEqual(record["headset"], "idle")
        self.assertEqual(record["drawn_px"], 1)
        self.assertTrue((self.root / "ASTAROT0.png").is_file())

    def test_text_format_names_the_standby(self):
        openvr, _ = _openvr([STANDBY])
        code, out, _ = _run(["overlay", "--key", "ASTAROT0", "--save", str(self.root)], openvr)
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("not read, the headset is in standby", out)

    def test_without_save_the_headset_is_not_asked(self):
        openvr, _ = _openvr([STANDBY])
        code, out, _ = _run(["overlay", "--key", "ASTAROT0", "--format", "json"], openvr)
        self.assertEqual(code, output.OK)
        self.assertNotIn("headset", json.loads(out))

    def test_caption_check_reports_standby(self):
        openvr, _ = _openvr([STANDBY])
        code, out, _ = _run(["caption", "check", "--format", "json"], openvr)
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertFalse(record["rendered"])
        self.assertEqual(record["headset"], "standby")
        text = _run(["caption", "check"], _openvr([STANDBY])[0])[1]
        self.assertTrue(text.strip().endswith("drawn_px=0); pixels not read: the headset is in standby"), text)

    def test_caption_check_rejects_an_empty_output_path_before_anything_else(self):
        missing, view = str(self.root / "missing.toml"), str(self.root / "view.png")
        unsupported = host.NotSupportedHere("capture", "no desktop")
        for option, argv in (
            ("--save", ["check", "--save", ""]),
            ("--view", ["check", "--view="]),
            ("--view", ["check", "--save", str(self.root), "--view", ""]),
            ("--save", ["--profile", missing, "check", "--save=", "--view", view]),
            ("--view", ["--profile", missing, "check", "--view", ""]),
        ):
            with self.subTest(argv=argv), \
                    mock.patch.object(window_capture, "require_supported", side_effect=unsupported):
                openvr, fake = _openvr([IDLE])
                code, out, err = _run(["caption", *argv], openvr)
                self.assertEqual((code, out, fake.reads), (output.USAGE, "", 0), err)
                self.assertIn(option, err)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_caption_check_rejects_a_space_only_output_path_on_windows(self):
        missing = str(self.root / "missing.toml")
        for option, argv in (
            ("--save", ["check", "--save", " "]),
            ("--save", ["--profile", missing, "check", "--save=   "]),
            ("--view", ["check", "--view", " "]),
            ("--view", ["--profile", missing, "check", "--save", str(self.root), "--view=   "]),
        ):
            with self.subTest(argv=argv), contextlib.chdir(self.root), mock.patch.object(host, "WINDOWS", True), \
                    mock.patch.object(window_capture, "windows", return_value=[]):
                openvr, fake = _openvr([IDLE])
                code, out, err = _run(["caption", *argv], openvr)
                self.assertEqual((code, out, fake.reads), (output.USAGE, "", 0), err)
                self.assertIn(option, err)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_caption_check_saves_to_names_with_a_leading_or_fullwidth_space_on_windows(self):
        view = SimpleNamespace(visible=True, minimized=False, title="VR View", hwnd=1)
        for option in ("--save", "--view"):
            for name in (" leading", "\u3000"):
                with self.subTest(option=option, name=name), tempfile.TemporaryDirectory() as root, \
                        contextlib.chdir(root), mock.patch.object(host, "WINDOWS", True), \
                        mock.patch.object(window_capture, "windows", return_value=[view]), \
                        mock.patch.object(window_capture, "capture_client", return_value=(1, 1, STALE)):
                    openvr, _ = _openvr([IDLE])
                    code, _, err = _run(["caption", "check", option, name], openvr)
                    self.assertEqual(code, output.OK, err)
                    saved = Path(root, name, "ASTAROT0.png") if option == "--save" else Path(root, name)
                    self.assertTrue(saved.is_file())

    def test_caption_check_takes_a_space_as_an_output_path_on_posix(self):
        missing = str(self.root / "missing.toml")
        for option in ("--save", "--view"):
            with self.subTest(option=option), mock.patch.object(host, "WINDOWS", False), \
                    mock.patch.object(window_capture, "require_supported"):
                openvr, _ = _openvr([IDLE])
                code, _, err = _run(["caption", "--profile", missing, "check", option, " "], openvr)
                self.assertEqual(code, output.USAGE)
                self.assertIn("missing.toml", err)  # stopped by the profile, not by the path
                self.assertNotIn(option, err)

    def test_a_png_that_cannot_be_written_is_reported_on_its_overlay_only(self):
        from sergulath.core import png

        openvr, _ = _openvr([IDLE])
        real = png.write_rgba

        def write(path, *args):
            if path.name == "ASTAROT0.png":
                raise PermissionError("locked")
            real(path, *args)

        with mock.patch.object(png, "write_rgba", write):
            states = overlay.capture(openvr, ["ASTAROT0", "ASTAROT1"], self.root)
        self.assertIsNone(states[0].image)
        self.assertIn("PermissionError", states[0].error)
        self.assertEqual(states[1].image, self.root / "ASTAROT1.png")
        self.assertEqual(states[1].error, "")

    def test_an_unreadable_activity_level_does_not_block_the_read(self):
        fake = FakeOverlay()
        openvr = SimpleNamespace(IVROverlay=lambda: fake)  # no VRSystem
        states = overlay.capture(openvr, ["ASTAROT0"], read_pixels=True)
        self.assertEqual(states[0].drawn_px, 1)
        self.assertEqual(states[0].headset, "")


if __name__ == "__main__":
    unittest.main()
