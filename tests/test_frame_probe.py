"""Run the headset script against a Python stand-in for the OpenVR function table."""

import contextlib
import ctypes
import io
import json
import os
import runpy
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock


class ProbeTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(root) / "private"
        self.root.mkdir()
        self.lib = self.enterContext(mock.patch.object(ctypes, "CDLL")).return_value
        # Keep calls in Python, including writes through byref() output arguments.
        table = {0: self.find, 7: self.image, 17: self.alpha, 45: lambda handle: True}
        self.enterContext(mock.patch.object(ctypes, "cast", return_value=table))
        self.enterContext(mock.patch.object(ctypes, "CFUNCTYPE", return_value=lambda fn: fn))
        self.reads = []

    def find(self, key, handle):
        if key == b"missing":
            return 10
        handle._obj.value = int(key)
        return 0

    def alpha(self, handle, value):
        value._obj.value = 0.625
        return 0

    def image(self, handle, buf, size, width, height):
        if handle.value == 3:
            return 24
        width._obj.value = 4097 if handle.value == 4 else 2
        height._obj.value = 4096 if handle.value == 4 else 1
        if buf is None:
            return 22
        self.reads.append((handle.value, size))
        buf.raw = b"\x01\x02\x03\x00" * 2 if handle.value == 2 else b"\x01\x02\x03\x01" + bytes(4)
        return 0

    def probe(self, keys, expected_exit=0):
        out = io.StringIO()
        with mock.patch.dict(os.environ, SERGULATH_KEYS=keys, SERGULATH_SAVE_DIR=str(self.root)), \
                contextlib.redirect_stdout(out):
            try:
                runpy.run_module("sergulath.core.frame_probe")
            except SystemExit as exc:
                self.assertEqual(exc.code, expected_exit)
            else:
                self.assertEqual(expected_exit, 0)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_init_failure_stops_before_interface_lookup(self):
        def fail(error, kind, startup):
            self.assertEqual(kind, 3)
            error._obj.value = 101

        self.lib.VR_InitInternal2.side_effect = fail
        self.assertEqual(self.probe("1", 3), [{"init_error": 101}])
        self.lib.VR_GetGenericInterface.assert_not_called()

    def test_missing_interface_reports_its_error(self):
        def fail(name, error):
            error._obj.value = 105
            return None

        self.lib.VR_GetGenericInterface.side_effect = fail
        self.assertEqual(self.probe("1", 4), [{"interface_error": 105}])

    def test_only_drawn_images_are_saved(self):
        drawn, transparent = self.probe("1,,2")
        self.assertEqual(self.reads, [(1, 8), (2, 8)])
        self.assertEqual((drawn["drawn_px"], transparent["drawn_px"]), (1, 0))
        self.assertNotIn("remote_file", transparent)
        self.assertEqual(list(self.root.iterdir()), [self.root / "1.png"])
        png = Path(drawn["remote_file"]).read_bytes()
        self.assertEqual(zlib.decompress(png[png.index(b"IDAT") + 4:]), b"\0\1\2\3\1" + bytes(4))
        self.lib.VR_ShutdownInternal.assert_called_once_with()

    def test_an_image_stays_in_the_temporary_folder_whatever_its_key(self):
        """That folder is removed afterwards: a file outside it would stay on the headset."""
        ctypes.cast.return_value[0] = lambda key, handle: setattr(handle._obj, "value", 1) or 0  # every key is there
        records = self.probe("../outside,app:main,app/main")
        self.assertEqual([rec["drawn_px"] for rec in records], [1, 1, 1])
        self.assertEqual(sorted(Path(rec["remote_file"]) for rec in records), sorted(self.root.iterdir()))
        self.assertEqual(len(set(rec["remote_file"] for rec in records)), 3)

    def test_missing_texture_and_oversized_images_skip_pixel_reads(self):
        missing, texture, huge = self.probe("missing,3,4")
        self.assertEqual(missing, {"key": "missing", "found": False, "error": 10})
        self.assertEqual((texture["image_error"], huge["image_error"]), (24, 22))
        self.assertEqual(self.reads, [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_json_keys_preserve_commas_in_overlay_keys(self):
        seen = []
        ctypes.cast.return_value[0] = lambda key, handle: (seen.append(key.decode()), setattr(handle._obj, "value", 1))[1] or 0
        out = io.StringIO()
        with mock.patch.dict(os.environ, SERGULATH_KEYS_JSON=json.dumps(["a,b", "c"]), SERGULATH_SAVE_DIR=str(self.root)), \
                contextlib.redirect_stdout(out):
            runpy.run_module("sergulath.core.frame_probe")
        records = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(seen, ["a,b", "c"])
        self.assertEqual([r["key"] for r in records], ["a,b", "c"])
