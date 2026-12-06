"""Tests for SSH command construction in sergulath.core.frame."""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest import mock

from sergulath.core import frame


def _ok(stdout: str = '{"key": "system.systemui", "found": true, "visible": false, "alpha": 1.0, "image_error": 0, "width": 0, "height": 0, "drawn_px": 0}\n'):
    return subprocess.CompletedProcess(args=["ssh"], returncode=0, stdout=stdout, stderr="")


class FrameOverlayStatesEnvTest(unittest.TestCase):
    def test_does_not_forward_local_openvr_lib_without_frame_override(self):
        captured: list[list[str]] = []

        def fake_run(args, stdin=None, timeout=90):
            captured.append(args)
            return _ok()

        with mock.patch.dict(os.environ, {"SERGULATH_OPENVR_LIB": "/pc/only/libopenvr_api.so"}, clear=False), \
                mock.patch.object(frame, "_run", side_effect=fake_run):
            os.environ.pop("SERGULATH_FRAME_OPENVR_LIB", None)
            records = frame.overlay_states(frame.Target(), ["system.systemui"], None)

        self.assertEqual(len(records), 1)
        remote_cmd = captured[0][-1]
        self.assertNotIn("SERGULATH_OPENVR_LIB=", remote_cmd)
        self.assertIn("LD_LIBRARY_PATH=/opt/steamvr/bin/linuxarm64", remote_cmd)
        self.assertIn("SERGULATH_KEYS=system.systemui", remote_cmd)

    def test_forwards_frame_openvr_lib_override_to_remote_probe(self):
        captured: list[list[str]] = []

        def fake_run(args, stdin=None, timeout=90):
            captured.append(args)
            return _ok()

        custom = "/srv/steamvr/bin/linuxarm64/libopenvr_api.so"
        with mock.patch.dict(os.environ, {"SERGULATH_FRAME_OPENVR_LIB": custom}, clear=False), \
                mock.patch.object(frame, "_run", side_effect=fake_run):
            frame.overlay_states(frame.Target(), ["system.systemui", "XRService-CameraOverlay"], None)

        remote_cmd = captured[0][-1]
        self.assertIn(f"SERGULATH_OPENVR_LIB={custom}", remote_cmd)
        self.assertIn("LD_LIBRARY_PATH=/opt/steamvr/bin/linuxarm64", remote_cmd)
        self.assertIn("SERGULATH_KEYS=system.systemui,XRService-CameraOverlay", remote_cmd)

    def test_quotes_spaces_in_frame_openvr_lib_and_keys(self):
        captured: list[list[str]] = []

        def fake_run(args, stdin=None, timeout=90):
            captured.append(args)
            return _ok()

        custom = "/opt/my steamvr/libopenvr_api.so"
        with mock.patch.dict(os.environ, {"SERGULATH_FRAME_OPENVR_LIB": f"  {custom}  "}, clear=False), \
                mock.patch.object(frame, "_run", side_effect=fake_run):
            frame.overlay_states(frame.Target(), ["key with space"], None)

        remote_cmd = captured[0][-1]
        self.assertIn("SERGULATH_OPENVR_LIB='/opt/my steamvr/libopenvr_api.so'", remote_cmd)
        self.assertIn("LD_LIBRARY_PATH=/opt/steamvr/bin/linuxarm64", remote_cmd)
        self.assertIn("SERGULATH_KEYS='key with space'", remote_cmd)


if __name__ == "__main__":
    unittest.main()
