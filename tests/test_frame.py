"""Tests for SSH command construction in sergulath.core.frame."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import frame
from tests.test_cli import _run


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
        self.assertIn("LD_LIBRARY_PATH=/srv/steamvr/bin/linuxarm64", remote_cmd)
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
        self.assertIn("LD_LIBRARY_PATH='/opt/my steamvr'", remote_cmd)
        self.assertIn("SERGULATH_KEYS='key with space'", remote_cmd)


class FrameTransferTest(unittest.TestCase):
    def setUp(self):
        self.remote = self.enterContext(mock.patch.object(frame, "_run"))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shots"
        self.target = frame.Target("headset", "tester", Path("test key"))
        self.failed = subprocess.CompletedProcess(["ssh"], 1, "", "offline\n")

    def test_copies_only_saved_images_and_marks_a_failed_copy(self):
        records = [{"remote_file": "/tmp/probe/a.png"}, {"found": False}, {"remote_file": "/tmp/probe/b.png"}]
        self.remote.side_effect = [_ok("/tmp/probe\n"), _ok("banner\n" + "\n".join(map(json.dumps, records))),
                                   _ok(""), self.failed, _ok("")]
        first, missing, last = frame.overlay_states(self.target, ["a", "missing", "b"], self.folder)
        self.assertEqual(first["file"], str(self.folder / "a.png"))
        self.assertNotIn("file", missing)
        self.assertIsNone(last["file"])
        calls = self.remote.call_args_list
        self.assertIn("SERGULATH_SAVE_DIR=/tmp/probe", calls[1].args[0][-1])
        self.assertEqual(calls[2].args[0], self.target.ssh_base("scp") + ["tester@headset:/tmp/probe/a.png", first["file"]])
        self.assertEqual(calls[-1].args[0][-1], "rm -rf /tmp/probe")

    def test_failed_mktemp_stops_before_probe(self):
        self.remote.return_value = self.failed
        with self.assertRaisesRegex(RuntimeError, "ssh failed: offline"):
            frame.overlay_states(self.target, ["a"], self.folder)
        self.remote.assert_called_once()
        self.assertFalse(self.folder.exists())

    def test_bad_json_and_failed_probe_still_remove_the_remote_folder(self):
        for reply, error in [(_ok("{bad"), json.JSONDecodeError), (self.failed, RuntimeError)]:
            with self.subTest(reply=reply):
                self.remote.side_effect = [_ok("/tmp/probe"), reply, _ok("")]
                with self.assertRaises(error):
                    frame.overlay_states(self.target, ["a"], self.folder)
                self.assertEqual(self.remote.call_args.args[0][-1], "rm -rf /tmp/probe")

    def test_cli_distinguishes_absent_overlay_from_transport_failure(self):
        self.remote.side_effect = [_ok('{"key":"a","found":false}'), self.failed]
        argv = ["frame", "overlays", "--key", "a"]
        code, out, _ = _run(argv)
        self.assertEqual((code, out.strip()), (output.NOT_MET, "a: not found"))
        code, out, err = _run(argv)
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn("offline", err)

    def test_cli_rejects_an_empty_save_folder_before_ssh(self):
        self.remote.return_value = _ok()
        cases = [["--save", ""], ["--save="]]
        if os.name == "nt":
            cases.extend([["--save", " "], ["--save=   "]])
        for save in cases:
            with self.subTest(save=save):
                self.remote.reset_mock()
                code, out, err = _run(["frame", "overlays", *save])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--save", err)

    def test_cli_rejects_a_blank_host_before_ssh(self):
        self.remote.return_value = _ok()
        for host in ("", "  ", "\t"):
            with self.subTest(host=host):
                self.remote.reset_mock()
                code, out, err = _run(["frame", "--host", host, "overlays"])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--host", err)

    def test_cli_preserves_probe_errors_and_their_exit_codes(self):
        for status, record in [(3, {"init_error": 101}), (4, {"interface_error": 105})]:
            for fmt in ("text", "json"):
                with self.subTest(status=status, fmt=fmt):
                    self.remote.return_value = subprocess.CompletedProcess(["ssh"], status, json.dumps(record) + "\n", "")
                    code, out, _ = _run(["frame", "overlays", "--format", fmt])
                    self.assertEqual(code, status)
                    if fmt == "json":
                        self.assertEqual(json.loads(out), record)
                    else:
                        self.assertIn(next(iter(record)), out)

    def test_found_but_hidden_is_a_successful_query(self):
        self.remote.return_value = _ok()
        code, out, _ = _run(["frame", "overlays", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertFalse(json.loads(out)["visible"])


if __name__ == "__main__":
    unittest.main()
