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

    def test_encodes_keys_as_json_when_a_key_contains_a_comma(self):
        captured: list[list[str]] = []

        def fake_run(args, stdin=None, timeout=90):
            captured.append(args)
            return _ok('{"key": "a,b", "found": true, "visible": false, "alpha": 1.0, "image_error": 0, "width": 0, "height": 0, "drawn_px": 0}\n')

        with mock.patch.object(frame, "_run", side_effect=fake_run):
            records = frame.overlay_states(frame.Target(), ["a,b", "c"], None)

        remote_cmd = captured[0][-1]
        self.assertIn("SERGULATH_KEYS_JSON=", remote_cmd)
        self.assertNotIn("SERGULATH_KEYS=", remote_cmd)
        self.assertEqual(records[0]["key"], "a,b")


class FrameTransferTest(unittest.TestCase):
    def setUp(self):
        self.remote = self.enterContext(mock.patch.object(frame, "_run"))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shots"
        self.target = frame.Target("headset", "tester", Path("test key"))
        self.failed = subprocess.CompletedProcess(["ssh"], 1, "", "offline\n")

    def test_copies_only_saved_images_and_marks_a_failed_copy(self):
        records = [{"key": "a", "remote_file": "/tmp/probe/1.png"}, {"key": "missing", "found": False},
                   {"key": "b", "remote_file": "/tmp/probe/3.png"}]
        self.remote.side_effect = [_ok("/tmp/probe\n"), _ok("banner\n" + "\n".join(map(json.dumps, records))),
                                   _ok(""), self.failed, _ok("")]
        first, missing, last = frame.overlay_states(self.target, ["a", "missing", "b"], self.folder)
        self.assertEqual(first["file"], str(self.folder / "a.png"))
        self.assertNotIn("file", missing)
        self.assertIsNone(last["file"])
        calls = self.remote.call_args_list
        self.assertIn("SERGULATH_SAVE_DIR=/tmp/probe", calls[1].args[0][-1])
        self.assertEqual(calls[2].args[0], self.target.ssh_base("scp") + ["tester@headset:/tmp/probe/1.png", first["file"]])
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

    def test_cli_rejects_a_blank_key_before_ssh(self):
        self.remote.return_value = _ok()
        for keys in (["--key", ""], ["--key="], ["--key", " "], ["--key", "a", "--key", ""]):
            with self.subTest(keys=keys):
                self.remote.reset_mock()
                code, out, err = _run(["frame", "overlays", *keys])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--key", err)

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
        for host in ("", "  ", "\t", "-oProxyCommand=id", "bad host", "u@h", "h\nx"):
            with self.subTest(host=host):
                self.remote.reset_mock()
                code, out, err = _run(["frame", f"--host={host}", "overlays"])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--host", err)

    def test_cli_rejects_invalid_user_identity_and_watch_frame_host_before_ssh(self):
        self.remote.return_value = _ok()
        for user in ("", "  ", "-oProxyCommand=id", "bad user", "u@h"):
            with self.subTest(user=user):
                self.remote.reset_mock()
                code, out, err = _run(["frame", f"--user={user}", "overlays"])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--user", err)
        identities = ("", "   ") if os.name == "nt" else ("",)
        for identity in identities:
            with self.subTest(identity=identity):
                self.remote.reset_mock()
                code, out, err = _run(["frame", f"--identity={identity}", "overlays"])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--identity", err)
        for bad_host in ("-oProxyCommand=id", "bad host", "u@h"):
            with self.subTest(watch_host=bad_host):
                self.remote.reset_mock()
                code, out, err = _run(["watch", "--frame", f"--frame-host={bad_host}", "--count", "1"])
                self.assertEqual((code, out, self.remote.call_count), (output.USAGE, "", 0))
                self.assertIn("--frame-host", err)
        self.assertEqual(self.target.ssh_base()[-1], "--")
        self.assertEqual(self.target.ssh_base("scp")[-1], "--")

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


class FrameIncompleteTest(unittest.TestCase):
    """What was asked for did not all arrive: the exit code and the output have to say so."""

    def setUp(self):
        self.remote = self.enterContext(mock.patch.object(frame, "_run"))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shots"

    @staticmethod
    def state(key, image=False):
        rec = {"key": key, "found": True, "visible": True, "alpha": 1.0, "image_error": 0 if image else 24,
               "width": 2, "height": 1, "drawn_px": 2 if image else 0}
        return {**rec, "remote_file": f"/tmp/probe/{key}.png"} if image else rec

    @staticmethod
    def answer(*records, code=0, stderr="", before=""):
        return subprocess.CompletedProcess(["ssh"], code, before + "".join(json.dumps(r) + "\n" for r in records), stderr)

    def overlays(self, *keys, save=False):
        argv = ["frame", "overlays", "--format", "json"]
        for key in keys:
            argv += ["--key", key]
        code, out, err = _run(argv + (["--save", str(self.folder)] if save else []))
        return code, [json.loads(line) for line in out.splitlines()], err

    def test_an_image_that_is_not_copied_back_fails_and_is_named(self):
        lost = subprocess.CompletedProcess(["scp"], 255, "", "Warning: a banner\nscp: Connection closed\n")
        self.remote.side_effect = [_ok("/tmp/probe\n"), self.answer(self.state("a", True), self.state("b", True)),
                                   _ok(""), lost, _ok("")]
        code, (first, second), err = self.overlays("a", "b", save=True)
        self.assertEqual(code, output.FAILED)
        self.assertEqual(first["file"], str(self.folder / "a.png"))
        self.assertNotIn("copy_error", first)
        self.assertIsNone(second["file"])
        self.assertEqual(second["copy_error"], "exit 255: scp: Connection closed")
        self.assertIn("b (exit 255: scp: Connection closed)", err)
        self.assertNotIn("a (", err)

    def test_saving_no_image_at_all_is_not_met(self):
        reply = self.answer(self.state("a"), {"key": "b", "found": False, "error": 10})
        self.remote.side_effect = [_ok("/tmp/probe\n"), reply, _ok(""), reply]
        code, records, err = self.overlays("a", "b", save=True)
        self.assertEqual((code, len(records)), (output.NOT_MET, 2))
        self.assertIn("no image was saved", err)
        # Without --save the same answer is complete.
        code, records, err = self.overlays("a", "b")
        self.assertEqual((code, len(records), err), (output.OK, 2, ""))

    def test_overlays_that_were_not_found_are_not_said_to_hold_no_image(self):
        self.remote.side_effect = [_ok("/tmp/probe\n"), self.answer({"key": "a", "found": False, "error": 10}), _ok("")]
        code, records, err = self.overlays("a", save=True)
        self.assertEqual((code, len(records), err), (output.NOT_MET, 1, ""))

    def test_an_image_is_copied_into_the_folder_whatever_its_key(self):
        state = {**self.state("../app:main", True), "remote_file": "/tmp/probe/1.png"}
        self.remote.side_effect = [_ok("/tmp/probe\n"), self.answer(state), _ok(""), _ok("")]
        code, (record,), err = self.overlays("../app:main", save=True)
        self.assertEqual((code, err, record["file"]), (output.OK, "", str(self.folder / "..%2Fapp%3Amain.png")))
        self.assertEqual(self.remote.call_args_list[2].args[0][-1], record["file"])

    def test_one_saved_image_is_enough(self):
        self.remote.side_effect = [_ok("/tmp/probe\n"), self.answer(self.state("a", True), self.state("b")), _ok(""), _ok("")]
        code, _, err = self.overlays("a", "b", save=True)
        self.assertEqual((code, err), (output.OK, ""))

    def test_a_probe_that_stops_midway_fails_and_names_what_was_not_read(self):
        full = "Traceback (most recent call last):\n  File \"<stdin>\"\nOSError: [Errno 28] No space left on device\n"
        for status, stderr, reason in [(1, full, "exit 1: OSError: [Errno 28] No space left on device"),
                                       (255, "", "exit 255"), (124, "", "no answer within 60 s")]:
            with self.subTest(status=status):
                self.remote.side_effect = [self.answer(self.state("a"), code=status, stderr=stderr)]
                code, (read, stopped), err = self.overlays("a", "b", "c")
                self.assertEqual((code, read["key"]), (output.FAILED, "a"))
                self.assertEqual(stopped, {"error": reason, "unread": ["b", "c"]})
                self.assertIn(f"b, c ({reason})", err)

    def test_images_read_before_the_probe_stopped_are_still_copied(self):
        self.remote.side_effect = [_ok("/tmp/probe\n"), self.answer(self.state("a", True), code=1), _ok(""), _ok("")]
        code, (read, _), _ = self.overlays("a", "b", save=True)
        self.assertEqual((code, read["file"]), (output.FAILED, str(self.folder / "a.png")))
        self.assertEqual(self.remote.call_args.args[0][-1], "rm -rf /tmp/probe")

    def test_a_probe_that_fails_after_its_last_overlay_has_answered_everything(self):
        self.remote.side_effect = [self.answer(self.state("a"), self.state("b"), code=139)]
        code, records, err = self.overlays("a", "b")
        self.assertEqual((code, len(records), err), (output.OK, 2, ""))

    def test_a_login_banner_does_not_hide_a_failed_probe(self):
        self.remote.side_effect = [self.answer(code=127, stderr="python3: not found\n", before="Welcome\n")]
        code, records, err = self.overlays("a")
        self.assertEqual((code, records), (output.FAILED, []))
        self.assertIn("python3: not found", err)


class FrameLeftoverTest(unittest.TestCase):
    """The images on the headset can show a room: say so when they could not be removed there."""

    def setUp(self):
        self.answers: dict[str, object] = {}
        self.enterContext(mock.patch.object(frame.subprocess, "run", self.remote))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shots"

    def remote(self, args, **options):
        """Answer one ssh or scp call; `self.answers` replaces the answer of a step."""
        last = args[-1]
        if args[0] == "scp":
            step, reply = Path(last).name, _ok("")
        elif last.startswith("mktemp"):
            step, reply = "mktemp", _ok("/tmp/sergulath.probe\n")
        elif last.startswith("rm -rf"):
            step, reply = last, _ok("")
        else:
            state = FrameIncompleteTest.state
            step, reply = "probe", FrameIncompleteTest.answer(state("a", True), state("b", True))
        reply = self.answers.get(step, reply)
        if reply == "no answer":
            raise subprocess.TimeoutExpired(args, options["timeout"])
        return reply

    def save(self):
        code, out, err = _run(["frame", "overlays", "--key", "a", "--key", "b", "--save", str(self.folder), "--format", "json"])
        return code, [json.loads(line) for line in out.splitlines()], err

    def test_a_folder_that_is_not_removed_is_named_and_the_images_still_count(self):
        gone = subprocess.CompletedProcess(["ssh"], 255, "", "a banner\nssh: No route to host\n")
        for reply, reason in [(gone, "exit 255: ssh: No route to host"), ("no answer", "no answer within 90 s")]:
            with self.subTest(reason=reason):
                self.answers = {"rm -rf /tmp/sergulath.probe": reply}
                code, records, err = self.save()
                self.assertEqual((code, [r["file"] for r in records]),
                                 (output.OK, [str(self.folder / "a.png"), str(self.folder / "b.png")]))
                self.assertEqual(len(err.splitlines()), 1)
                self.assertIn("/tmp/sergulath.probe", err)
                self.assertIn(reason, err)

    def test_a_failed_probe_does_not_hide_the_folder_it_left(self):
        failed = subprocess.CompletedProcess(["ssh"], 255, "", "offline\n")
        self.answers = {"probe": failed, "rm -rf /tmp/sergulath.probe": failed}
        code, records, err = self.save()
        self.assertEqual((code, records), (output.FAILED, []))
        self.assertIn("/tmp/sergulath.probe", err)
        self.assertIn("probe failed on the headset: offline", err)

    def test_nothing_is_said_about_a_folder_that_was_removed(self):
        code, _, err = self.save()
        self.assertEqual((code, err), (output.OK, ""))

    def test_a_copy_without_an_answer_fails_that_image_only(self):
        self.answers = {"a.png": "no answer"}
        code, (first, second), err = self.save()
        self.assertEqual((code, first["file"], second["file"]), (output.FAILED, None, str(self.folder / "b.png")))
        self.assertIn("no answer within 90 s", first["copy_error"])
        self.assertIn("could not copy these images from the headset: a (", err)

    def test_a_headset_without_an_answer_is_told_without_the_ssh_arguments(self):
        for step, start in [("mktemp", "ssh failed"), ("probe", "probe failed on the headset")]:
            with self.subTest(step=step):
                self.answers = {step: "no answer"}
                code, records, err = self.save()
                self.assertEqual((code, records), (output.FAILED, []))
                self.assertIn(f"{start}: no answer within 90 s", err)
                self.assertNotIn("BatchMode", err)


if __name__ == "__main__":
    unittest.main()
