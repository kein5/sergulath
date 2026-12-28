"""The command line: formats, exit codes and composition, with a stand-in for OpenVR."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sergulath import cli, output, profiles
from sergulath.core import steamvr, watch
from sergulath.profiles import check


class _OverlayError(Exception):
    pass


class _FakeOverlay:
    shown = {"ASTAROT0": (True, 1.0, 1.0), "ASTAROT1": (True, 1.0, 0.25)}

    def findOverlay(self, key):
        if key not in self.shown:
            raise _OverlayError(key)
        return key

    def isOverlayVisible(self, handle):
        return self.shown[handle][0]

    def getOverlayAlpha(self, handle):
        return self.shown[handle][1]

    def getOverlayWidthInMeters(self, handle):
        return self.shown[handle][2]


class _FakeOpenVR:
    class error_code:
        OverlayError = _OverlayError

    @staticmethod
    def IVROverlay():
        return _FakeOverlay()


@contextlib.contextmanager
def _fake_client():
    yield _FakeOpenVR


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class HelpTest(unittest.TestCase):
    def test_redirected_help(self):
        for command, option, japanese in (
            ("view save", "--title", "VRビュー"),
            ("controller dashboard", "--require-input", "専用"),
        ):
            for encoding in ("cp1252", "utf-8"):
                with self.subTest(command=command, encoding=encoding):
                    with io.TextIOWrapper(io.BytesIO(), encoding=encoding) as out:
                        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as exit_status:
                            cli.main([*command.split(), "--help"])
                        self.assertEqual(exit_status.exception.code, 0)
                        out.seek(0)
                        text = out.read()
                        self.assertIn(option, text)
                        if encoding == "utf-8":
                            self.assertIn(japanese, text)


class OverlayCommandTest(unittest.TestCase):
    def test_platform_key_label_is_escaped_in_text_and_preserved_in_json(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.dict(_FakeOverlay.shown, {"windows": (True, 1.0, 1.0)}):
            path = Path(root) / "myapp.toml"
            path.write_text('[overlays]\nwindows = "panel\\n\\u001b[2J"')
            argv = ["overlay", "--profile", str(path)]
            code, out, err = _run(argv)
            self.assertEqual(code, output.OK, err)
            self.assertEqual(out, r"windows ('panel\n\x1b[2J'): visible=True alpha=1.00 width=1.00 m" + "\n")
            code, out, err = _run([*argv, "--format", "json"])
            self.assertEqual(code, output.OK, err)
            self.assertEqual(json.loads(out)["label"], "panel\n\x1b[2J")

    def test_only_the_exact_overlay_key_needs_a_valid_label(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "custom.toml"
            for table, flags in (("overlays", []), ("legacy_overlays", ["--legacy"])):
                for key, other in (("panel", "panel.left"), ("panel.left", "panel")):
                    with self.subTest(table=table, key=key), mock.patch.dict(_FakeOverlay.shown, {key: (True, 1.0, 1.0)}):
                        path.write_text(f'[{table}]\n"{key}" = "chosen"\n"{other}" = 3\n', encoding="utf-8")
                        args = ["overlay", "--profile", str(path), *flags, "--format", "json", "--key", key]
                        with mock.patch.object(steamvr, "background_client", _fake_client):
                            code, out, err = _run(args)
                            self.assertEqual(code, output.OK, err)
                            self.assertEqual(json.loads(out)["label"], "chosen")
                        with mock.patch.object(steamvr, "background_client") as client:
                            self.assertEqual(_run([*args, "--key", other])[0], output.USAGE)
                            client.assert_not_called()

    def test_json_lines_one_object_per_overlay(self):
        with mock.patch.object(steamvr, "background_client", _fake_client):
            code, out, _ = _run(["overlay", "--format", "json"])
        self.assertEqual(code, output.OK)
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["key"] for r in records], [f"ASTAROT{i}" for i in range(5)])
        self.assertTrue(records[0]["found"] and records[0]["visible"])
        self.assertEqual(records[1]["label"], "caption, multiple lines (hand)")
        self.assertFalse(records[2]["found"])

    def test_nonfinite_width_keeps_the_overlay_record_readable(self):
        with mock.patch.object(steamvr, "background_client", _fake_client):
            for width in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(width=width), mock.patch.dict(_FakeOverlay.shown, {"ASTAROT0": (True, 1.0, width)}):
                    code, out, err = _run(["overlay", "--format", "json"])
                    self.assertEqual(code, output.OK, err)
                    rows = [json.loads(line) for line in out.splitlines()]
                    self.assertIsNone(rows[0]["width_m"])
                    self.assertTrue(rows[0]["found"] and rows[0]["visible"])
                    self.assertEqual(rows[1]["width_m"], 0.25)
                    self.assertIn("width=invalid", _run(["overlay"])[1])

    def test_require_all_found_accepts_hidden_keys_and_preserves_partial_results(self):
        with mock.patch.object(steamvr, "background_client", _fake_client), mock.patch.dict(
                _FakeOverlay.shown, {"ASTAROT1": (False, 1.0, 0.25)}):
            for other, expected in (("ASTAROT1", output.OK), ("missing", output.NOT_MET)):
                args = ["overlay", "--key", "ASTAROT0", "--key", other, "--format", "json"]
                code, out, err = _run(args)
                self.assertEqual(code, output.OK)
                self.assertEqual(_run(args + ["--require-all-found"]), (expected, out, err))
            self.assertEqual(_run(["overlay", "--require-all-found"])[0], output.NOT_MET)

    def test_require_all_visible_needs_every_key_and_preserves_the_records(self):
        with mock.patch.object(steamvr, "background_client", _fake_client), mock.patch.dict(
                _FakeOverlay.shown, {"HIDDEN": (False, 1.0, 0.25)}):
            for other, expected in (("ASTAROT1", output.OK), ("HIDDEN", output.NOT_MET), ("missing", output.NOT_MET)):
                args = ["overlay", "--key", "ASTAROT0", "--key", other, "--format", "json"]
                _, out, err = _run(args)
                self.assertEqual(_run(args + ["--require-all-visible"]), (expected, out, err))
        with self.assertRaises(SystemExit) as error:
            _run(["overlay", "--require-all-found", "--require-all-visible"])
        self.assertEqual(error.exception.code, output.USAGE)

    def test_require_all_hidden_needs_every_key_and_preserves_the_records(self):
        with mock.patch.object(steamvr, "background_client", _fake_client), mock.patch.dict(
                _FakeOverlay.shown, {"HIDDEN": (False, 1.0, 0.25), "SECOND": (False, 1.0, 0.25)}):
            for other, expected in (("SECOND", output.OK), ("ASTAROT0", output.NOT_MET), ("missing", output.NOT_MET)):
                args = ["overlay", "--key", "HIDDEN", "--key", other, "--format", "json"]
                _, out, err = _run(args)
                self.assertEqual(_run(args + ["--require-all-hidden"]), (expected, out, err))
        for flag in ("--require-all-found", "--require-all-visible"):
            with self.assertRaises(SystemExit) as error:
                _run(["overlay", "--require-all-hidden", flag])
            self.assertEqual(error.exception.code, output.USAGE)

    def test_hidden_check_rejects_a_lost_or_replaced_handle_and_keeps_other_keys(self):
        with mock.patch.object(steamvr, "background_client", _fake_client), mock.patch.dict(
                _FakeOverlay.shown, {"first": (False, 1.0, 0.25), "second": (False, 1.0, 0.25)}):
            for changed in (_OverlayError("gone"), "replacement"):
                with self.subTest(changed=changed), mock.patch.object(
                        _FakeOverlay, "findOverlay", side_effect=["first", changed, "second", "second"]):
                    code, out, err = _run(["overlay", "--key", "first", "--key", "second",
                                           "--require-all-hidden", "--format", "json"])
                    self.assertEqual(code, output.NOT_MET, err)
                    first, second = map(json.loads, out.splitlines())
                    self.assertFalse(first["found"])
                    self.assertTrue(first["error"])
                    self.assertTrue(second["found"])
                    self.assertFalse(second["visible"])

    def test_listing_requirements_cannot_be_ignored_by_press(self):
        with mock.patch("sergulath.core.driver.require_supported"), mock.patch.object(steamvr, "background_client") as client:
            for flag, *values in (["--require-all-found"], ["--require-all-visible"], ["--require-all-hidden"],
                                  ["--key", "OTHER"],
                                  ["--legacy"], ["--placement"], ["--save", ""], ["--save", "shots"],
                                  ["--pixels", "profile"], ["--pixels", "rgba"]):
                code, _, err = _run(["overlay", flag, *values, "press", "--overlay", "K", "--at", "0.5", "0.5"])
                self.assertEqual(code, output.USAGE)
                self.assertIn(flag, err)
            client.assert_not_called()

    def test_nothing_found_is_exit_code_1(self):
        with mock.patch.object(steamvr, "background_client", _fake_client):
            code, out, _ = _run(["overlay", "--legacy"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("VRCT0", out)


class CaptionCheckTest(unittest.TestCase):
    def _check(self, alpha, drawn, key="ASTAROT0", argv=("caption", "check"), fmt="json"):
        class Overlay(_FakeOverlay):
            shown = {key: (True, alpha, 1.0)}

            def getOverlayImageData(self, handle, buf, size):
                for i in range(3, 16, 4):
                    buf[i] = 255 if drawn else 0
                return (2, 2)

        class OpenVR(_FakeOpenVR):
            @staticmethod
            def IVROverlay():
                return Overlay()

        @contextlib.contextmanager
        def client():
            yield OpenVR

        with mock.patch.object(steamvr, "background_client", client):
            return _run([*argv, "--format", fmt])

    def test_a_missing_malformed_or_blank_selected_key_is_a_usage_error_before_steamvr(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "myapp.toml"
            for line, other in (("one", "multi"), ("multi", "one")):
                for config in ("", "captions = 1", f'[captions]\n{other} = "KEY"', f"[captions]\n{line} = 1",
                               f'[captions]\n{line} = ""', f'[captions]\n{line} = " \\t"',
                               f'[captions]\n{line} = "KEY\\u0000"'):
                    with self.subTest(line=line, config=config), \
                            mock.patch.object(steamvr, "background_client", side_effect=_fake_client) as client:
                        path.write_text(config)
                        code, out, err = _run(["caption", "--profile", str(path), "check", "--line", line])
                        self.assertEqual(code, output.USAGE, err)
                        self.assertEqual(out, "")
                        self.assertIn(f"captions.{line}", err)
                        client.assert_not_called()

    def test_a_valid_selected_key_is_looked_up_unchanged_whatever_the_other_line_holds(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "myapp.toml"
            for line, other in (("one", "multi"), ("multi", "one")):
                with self.subTest(line=line):
                    path.write_text(f'[captions]\n{line} = " MY KEY "\n{other} = 1')
                    code, out, err = self._check(alpha=1.0, drawn=True, key=" MY KEY ", argv=[
                        "caption", "--profile", str(path), "check", "--line", line])
                    self.assertEqual(code, output.OK, err)
                    self.assertEqual(json.loads(out)["key"], " MY KEY ")

    def test_invalid_opacity_cannot_pass_even_with_drawn_pixels(self):
        for alpha in (float("nan"), float("inf"), -0.01, 1.01):
            with self.subTest(alpha=alpha):
                code, out, _ = self._check(alpha, drawn=True)
                self.assertEqual(code, output.NOT_MET)
                record = json.loads(out)
                self.assertIsNone(record["alpha"])
                self.assertIn("alpha=invalid", self._check(alpha, drawn=True, fmt="text")[1])
                self.assertFalse(record["rendered"])

    def test_a_shown_drawn_caption_passes(self):
        code, out, _ = self._check(alpha=1.0, drawn=True)
        self.assertEqual(code, output.OK)
        self.assertTrue(json.loads(out)["rendered"])

    def test_a_faded_caption_fails_even_with_pixels_left(self):
        code, out, _ = self._check(alpha=0.0, drawn=True)
        self.assertEqual(code, output.NOT_MET)
        self.assertFalse(json.loads(out)["rendered"])


class WatchFrameTest(unittest.TestCase):
    def _run_watch(self, overlay_states):
        from sergulath.core import frame, watch

        sample = watch.DeviceSample("t0", 0, 0, "hmd", "-", True, False, "calibrating_out_of_range", "standby")
        with mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", lambda openvr, n: [sample]), \
                mock.patch.object(frame, "overlay_states", overlay_states):
            return _run(["watch", "--count", "1", "--frame"])

    def test_names_the_headset_screens_that_are_shown(self):
        states = lambda target, keys, save: [  # noqa: E731
            {"key": "XRService-CameraOverlay", "found": True, "visible": True},
            {"key": "system.systemui", "found": True, "visible": False},
        ]
        code, out, _ = self._run_watch(states)
        self.assertEqual(code, output.OK)
        self.assertIn("frame: XRService-CameraOverlay shown", out)

    def test_an_unreachable_headset_does_not_end_the_watch(self):
        def fail(target, keys, save):
            raise RuntimeError("ssh failed")

        code, out, _ = self._run_watch(fail)
        self.assertEqual(code, output.OK)
        self.assertIn("frame: unreachable (ssh failed)", out)

    def test_a_screen_that_was_not_read_is_not_called_hidden(self):
        stopped = {"error": "exit 255", "unread": ["system.systemui"]}
        camera = {"key": "XRService-CameraOverlay", "found": True}
        for states, text in [
            ([{**camera, "visible": True}, stopped], "frame: XRService-CameraOverlay shown, system.systemui not read (exit 255)"),
            ([{**camera, "visible": False}, stopped], "frame: system.systemui not read (exit 255)"),
            ([{"init_error": 121}], "frame: not read (init_error 121)"),
            ([{**camera, "visible": False}], "frame: no system screen shown"),
        ]:
            with self.subTest(text=text):
                code, out, _ = self._run_watch(lambda target, keys, save: states)
                self.assertEqual(code, output.OK)
                self.assertTrue(out.strip().endswith(text), out)


class WatchOverlayTest(unittest.TestCase):
    def test_platform_names_can_be_overlay_keys_alongside_os_overrides(self):
        from sergulath.core import overlay, watch

        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", return_value=[]), \
                mock.patch.object(overlay, "capture", return_value=[]) as capture:
            path = Path(root) / "myapp.toml"
            argv = ["watch", "--profile", str(path), "--count", "1"]
            for key, other in [("windows", "linux"), ("linux", "windows")]:
                path.write_text(f'[overlays]\n{key} = "panel"\nX = "other"\n[overlays.{other}]\nY = "extra"')
                with mock.patch("sergulath.profiles.platform", return_value=other):
                    self.assertEqual(_run(argv)[0], output.OK)
                    capture.assert_called_with(_FakeOpenVR, [key, "X", "Y"], read_placement=True)
                with mock.patch("sergulath.profiles.platform", return_value=key):
                    self.assertEqual(_run([*argv, "--overlay", key])[0], output.OK)
                    capture.assert_called_with(_FakeOpenVR, [key], read_placement=True)

    def test_profile_control_characters_and_separators_are_escaped_only_for_display(self):
        from sergulath.core import overlay, watch

        keys = ["shown\nsecond", "missing\x1b[2J", "A not found; B"]
        states = [overlay.OverlayState(key, key == keys[0]) for key in keys]
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", return_value=[]), \
                mock.patch.object(overlay, "capture", return_value=states) as capture:
            path = Path(root) / "myapp.toml"
            path.write_text('[overlays]\n"shown\\nsecond" = "first"\n"missing\\u001b[2J" = "second"\n'
                            '"A not found; B" = "third"')
            argv = ["watch", "--profile", str(path), "--count", "1"]
            code, out, err = _run(argv)
            self.assertEqual(code, output.OK, err)
            capture.assert_called_once_with(_FakeOpenVR, keys, read_placement=True)
            self.assertEqual(len(out.splitlines()), 1)
            self.assertEqual(out.strip().split("; ")[1:], [
                f"{keys[0]!r} visible=False alpha=0.00 ?", f"{keys[1]!r} not found", r"'A not found\x3b B' not found"])
            code, out, err = _run([*argv, "--format", "json"])
            self.assertEqual(code, output.OK, err)
            rows = [json.loads(line) for line in out.splitlines()]
            self.assertEqual([row["key"] for row in rows if row["source"] == "overlay"], keys)

    def test_profile_order_missing_overlays_and_device_only_csv(self):
        from sergulath import profiles
        from sergulath.core import overlay, watch

        def devices(openvr, n):
            return [watch.DeviceSample("t0", n, 0, "hmd", "-", True, True, "running_ok", "standby")]

        def missing(openvr, keys, *, read_placement):
            self.assertTrue(read_placement)
            return [overlay.OverlayState(key, False) for key in keys]

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "myapp.toml"
            path.write_text('[overlays]\nZ = "first"\nA = "second"\n[legacy_overlays]\nB = "old"\n')
            csv = Path(root) / "devices.csv"
            csv.write_text("old data" * 100)
            with mock.patch.object(steamvr, "background_client", _fake_client), \
                    mock.patch.object(profiles, "load_with_source", wraps=profiles.load_with_source) as load, \
                    mock.patch.object(watch, "sample_devices", devices), \
                    mock.patch.object(overlay, "capture", side_effect=missing) as capture:
                code, out, err = _run(["watch", "--profile", str(path), "--count", "2", "--interval", "0",
                                       "--csv", str(csv), "--format", "json"])
            self.assertEqual(code, output.OK, err)
            load.assert_called_once_with(str(path))
            self.assertEqual(capture.call_count, 2)
            self.assertEqual(csv.read_text().splitlines(), [",".join(watch.FIELDS)] +
                             [",".join(map(str, devices(None, n)[0].row())) for n in range(2)])
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([(r["sample"], r["source"], r.get("key"), r.get("found")) for r in records],
                         [(n, source, key, found) for n in range(2) for source, key, found in
                          [("steamvr", None, None), ("overlay", "Z", False), ("overlay", "A", False)]])

    def test_overlay_filters_profile_in_profile_order_or_stands_alone(self):
        from sergulath.core import overlay, watch

        options = ["--overlay", "ASTAROT3", "--overlay", "other", "--overlay", "ASTAROT1", "--overlay", "ASTAROT3"]
        for args, expected in [
            (["--profile", "astarot", *options], ["ASTAROT1", "ASTAROT3"]),
            (options, ["ASTAROT3", "other", "ASTAROT1"]),
            ([], []),
        ]:
            with self.subTest(args=args), mock.patch.object(steamvr, "background_client", _fake_client), \
                    mock.patch.object(watch, "sample_devices", return_value=[]), \
                    mock.patch.object(overlay, "capture", return_value=[]) as capture:
                code, _, err = _run(["watch", "--count", "1", *args])
                self.assertEqual(code, output.OK, err)
                if expected:
                    capture.assert_called_once_with(_FakeOpenVR, expected, read_placement=True)
                else:
                    capture.assert_not_called()

    def test_an_overlay_that_the_profile_lacks_is_named(self):
        """It is left out of the record, which can take 20 minutes: a misspelled key went unnoticed until then."""
        from sergulath.core import overlay, watch

        for keys, code, absent in ((["ASTAROT0", "ASTAROT33", "astarot1", "ASTAROT33"], output.OK, "'ASTAROT33', 'astarot1'"),
                                   (["ASTAROT33"], output.NOT_MET, "'ASTAROT33'"), (["ASTAROT0"], output.OK, "")):
            with self.subTest(keys=keys), mock.patch.object(steamvr, "background_client", _fake_client), \
                    mock.patch.object(watch, "sample_devices", return_value=[]), \
                    mock.patch.object(overlay, "capture", return_value=[]):
                got, _, err = _run(["watch", "--profile", "astarot", "--count", "1", *(a for key in keys for a in ("--overlay", key))])
                self.assertEqual(got, code, err)
                expected = f"sergulath: not in the [overlays] of profile 'astarot', so not watched: {absent}"
                self.assertEqual(err.splitlines()[:1], [expected] if absent else [])

    def test_blank_overlay_without_profile_preserves_csv(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client"):
            csv = Path(root) / "devices.csv"
            for options in (["--overlay", ""], ["--overlay", "A", "--overlay", "   "]):
                with self.subTest(options=options):
                    csv.write_bytes(b"previous samples")
                    code, out, err = _run(["watch", "--count", "1", "--csv", str(csv), *options])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn("--overlay", err)
                    self.assertEqual(csv.read_bytes(), b"previous samples")

    def test_empty_or_invalid_profile_stops_before_csv_and_steamvr(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client") as client:
            path = Path(root) / "myapp.toml"
            csv = Path(root) / "devices.csv"
            argv = ["watch", "--profile", str(path), "--csv", str(csv)]
            self.assertEqual(_run(argv)[0], output.USAGE)
            for content, expected in [("[legacy_overlays]", output.NOT_MET), ("[overlays]", output.NOT_MET),
                                      ("[overlays", output.USAGE), ("overlays = 1", output.USAGE),
                                      ('[overlays]\n"" = "empty"', output.USAGE)]:
                with self.subTest(content=content):
                    path.write_text(content)
                    self.assertEqual(_run(argv)[0], expected)
            path.write_text('[overlays]\nA = "first"')
            self.assertEqual(_run([*argv, "--overlay", "B"])[0], output.NOT_MET)
            self.assertEqual(_run([*argv, "--overlay", ""])[0], output.USAGE)
            with mock.patch("sergulath.profiles.load_with_source", side_effect=PermissionError("denied")):
                self.assertEqual(_run(argv)[0], output.FAILED)
            client.assert_not_called()
            self.assertFalse(csv.exists())

    def test_csv_cannot_overwrite_explicit_or_bundled_profile_through_an_alias(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client") as client:
            path = Path(root) / "example.toml"
            original = b'[overlays]\nA = "first"\n'
            path.write_bytes(original)
            alias = Path(root) / "alias.csv"
            alias.hardlink_to(path)
            with mock.patch("sergulath.profiles.resources.files", return_value=Path(root)):
                for name in (str(path), "example"):
                    for csv in (path, alias):
                        with self.subTest(name=name, csv=csv):
                            code, _, err = _run(["watch", "--profile", name, "--csv", str(csv)])
                            self.assertEqual(code, output.USAGE, err)
                            self.assertIn("--csv", err)
                            self.assertEqual(path.read_bytes(), original)
            client.assert_not_called()

    def test_read_only_profile_conflict_is_rejected_before_writable_open(self):
        from sergulath.core import watch

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text('[overlays]\nA = "first"')
            with mock.patch.object(Path, "open", side_effect=PermissionError("read only")) as opened:
                with self.assertRaises(watch.InputOverwriteError):
                    watch.CsvRecord(path, protect=(path, path.stat()))
                opened.assert_not_called()

    def test_separate_csv_still_works_after_profile_removal(self):
        from sergulath.core import watch

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text('[overlays]\nA = "first"')
            existing = Path(root) / "existing.csv"
            existing.write_text("old contents")
            source = (path, path.stat())
            path.unlink()
            for csv in (existing, Path(root) / "new.csv"):
                record = watch.CsvRecord(csv, protect=source)
                record.add(watch.Round(0, "now", []))
                record.close()
                self.assertEqual(csv.read_text().splitlines(), [",".join(watch.FIELDS), "now,0,,,,,,,"])

    def test_csv_follows_dangling_symlinks_but_protects_profile_links(self):
        import sys

        from sergulath.core import watch

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text('[overlays]\nA = "first"')
            source = (path, path.stat())
            link = Path(root) / "out.csv"
            target = Path(root) / "target.csv"
            try:
                link.symlink_to("next.csv")
            except OSError as e:
                self.skipTest(f"cannot create symlinks here: {e}")
            (Path(root) / "next.csv").symlink_to(target.name)
            watch.CsvRecord(link, protect=source).close()
            self.assertTrue(link.is_symlink())
            self.assertEqual(target.read_text().splitlines(), [",".join(watch.FIELDS)])
            target.unlink()
            target.symlink_to(path.name)
            with self.assertRaises(watch.InputOverwriteError):
                watch.CsvRecord(link, protect=source)
            self.assertEqual(path.read_text(), '[overlays]\nA = "first"')
            if sys.platform.startswith("linux"):
                target.unlink()
                target.symlink_to("future-directory/")
                with self.assertRaises(OSError):
                    watch.CsvRecord(link, protect=source)
                self.assertFalse((Path(root) / "future-directory").exists())

    def test_csv_protects_both_versions_when_profile_is_replaced_after_read(self):
        from sergulath import profiles

        load = profiles.load_with_source

        def load_then_replace(name):
            result = load(name)
            replacement.replace(path)
            return result

        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client") as client:
            path = Path(root) / "profile.toml"
            replacement = Path(root) / "replacement.toml"
            alias = Path(root) / "old.csv"
            old = b'[overlays]\nA = "old"'
            new = b'[overlays]\nB = "new"'
            for csv in (alias, path):
                path.write_bytes(old)
                alias.hardlink_to(path)
                replacement.write_bytes(new)
                with mock.patch.object(profiles, "load_with_source", side_effect=load_then_replace):
                    code, _, err = _run(["watch", "--profile", str(path), "--csv", str(csv)])
                self.assertEqual(code, output.USAGE, err)
                self.assertEqual(alias.read_bytes(), old)
                self.assertEqual(path.read_bytes(), new)
                alias.unlink()
            client.assert_not_called()

    def test_profile_watch_preserves_runtime_exit_codes(self):
        from sergulath.core import overlay, watch

        argv = ["watch", "--profile", "astarot", "--count", "1"]
        with mock.patch.object(steamvr, "background_client", side_effect=steamvr.SteamVRNotRunning("stopped")):
            self.assertEqual(_run(argv)[0], output.STEAMVR_NOT_RUNNING)
        with mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", return_value=[]), \
                mock.patch.object(overlay, "capture", side_effect=OSError("read failed")):
            self.assertEqual(_run(argv)[0], output.FAILED)

    def test_each_sample_names_the_overlay_its_alpha_and_what_it_follows(self):
        from sergulath.core import overlay, watch

        sample = watch.DeviceSample("t0", 0, 0, "hmd", "-", True, True, "running_ok", "user_interaction")
        state = overlay.OverlayState("ASTAROT3", True, True, 0.0, 0.18, placement={
            "transform": "absolute", "world_m": [0.0, 0.0, 0.0], "head_distance_m": 1.6})
        with mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", lambda openvr, n: [sample]), \
                mock.patch.object(overlay, "capture", lambda openvr, keys, **kw: [state]):
            code, out, _ = _run(["watch", "--count", "1", "--overlay", "ASTAROT3"])
            self.assertEqual(code, output.OK)
            self.assertIn("ASTAROT3 visible=True alpha=0.00 absolute at [0.0, 0.0, 0.0] 1.6 m from head", out)
            code, out, _ = _run(["watch", "--count", "1", "--overlay", "ASTAROT3", "--format", "json"])
        records = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([r["source"] for r in records], ["steamvr", "overlay"])
        self.assertEqual(records[1]["placement"]["transform"], "absolute")


class SteamVRStatusCommandTest(unittest.TestCase):
    def test_not_running_is_exit_code_1_without_connecting(self):
        from sergulath.core import steamvr_status

        stopped = steamvr_status.Status(processes={n: None for n in steamvr_status.PROCESSES})
        with mock.patch.object(steamvr_status, "read_status", lambda: stopped), \
                mock.patch.object(steamvr, "background_client", side_effect=AssertionError("must not connect")):
            code, out, _ = _run(["steamvr", "status", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertFalse(record["running"])
        self.assertNotIn("devices", record)


class _OpenVRError(Exception):
    pass


class InitError_Init_NoServerForBackgroundApp(_OpenVRError):  # the real one has an empty message too
    pass


class SteamVRWaitCommandTest(unittest.TestCase):
    def test_rejects_invalid_timeout_before_polling(self):
        for timeout in ("-1", "nan", "inf", "-inf", "1e999"):
            with self.subTest(timeout=timeout), mock.patch.object(
                    steamvr, "missing_processes", side_effect=AssertionError("must not poll")):
                code, out, err = _run(["steamvr", "wait", f"--timeout={timeout}"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--timeout", err)

    def test_zero_timeout_is_not_a_usage_error(self):
        with mock.patch.object(steamvr, "missing_processes", return_value=["vrserver"]):
            code, out, _ = _run(["steamvr", "wait", "--timeout=0", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertFalse(json.loads(out)["ready"])

    def wait(self, *looks, fmt="json", load=None):
        """Run `steamvr wait` on a clock that only `sleep` moves. Each look is what SteamVR is like then, and the last one
        stays: "stopped", "starting" (its processes run, but openvr.init raises), or a headset, connected or not."""
        state = {"now": 0.0, "looks": list(looks)}
        look = lambda: state["looks"][0]

        def sleep(seconds):
            state["now"] += seconds
            if len(state["looks"]) > 1:
                state["looks"].pop(0)

        def init(kind):
            if look() == "starting":
                raise InitError_Init_NoServerForBackgroundApp

        headset = lambda vr, sample: [watch.DeviceSample("t", 0, 0, "hmd", "hmd", look() == "connected", False, "running_ok", "idle")]
        client = SimpleNamespace(init=init, shutdown=mock.Mock(), VRApplication_Background=3, OpenVRError=_OpenVRError)
        with mock.patch.object(steamvr, "running_processes", lambda: set() if look() == "stopped" else set(steamvr.REQUIRED_PROCESSES)), \
                mock.patch.object(steamvr, "import_openvr", load or (lambda: client)), \
                mock.patch.object(watch, "sample_devices", headset), \
                mock.patch("sergulath.commands.steamvr.time", SimpleNamespace(monotonic=lambda: state["now"], sleep=sleep)):
            code, out, err = _run(["steamvr", "wait", "--timeout", "60", "--format", fmt])
        return code, json.loads(out) if out and fmt == "json" else out, err

    def test_looks_until_the_timeout_and_not_longer(self):
        """The headset can be ready after the last full pause, and a timeout of 0 asks about now."""
        for timeout, ready, code in ((0, 0, output.OK), (1, 0.9, output.OK), (60, 4.5, output.OK), (5, 4.5, output.OK), (60, 60, output.OK),
                                     (0, 1, output.NOT_MET), (5, 5.5, output.NOT_MET)):
            with self.subTest(timeout=timeout, ready=ready):
                now = [0.0]

                def sleep(seconds):
                    now[0] += seconds

                headset = lambda vr, sample: [watch.DeviceSample("t", 0, 0, "hmd", "-", now[0] >= ready, False, "running_ok", "idle")]
                with mock.patch.object(steamvr, "background_client", return_value=contextlib.nullcontext()), \
                        mock.patch.object(watch, "sample_devices", headset), \
                        mock.patch("sergulath.commands.steamvr.time", SimpleNamespace(monotonic=lambda: now[0], sleep=sleep)):
                    self.assertEqual(_run(["steamvr", "wait", "--timeout", str(timeout)])[0], code)
                self.assertLessEqual(now[0], min(timeout, ready + 2))

    def test_goes_on_waiting_while_steamvr_starts(self):
        for looks in (["stopped", "starting", "starting", "off", "connected"], ["starting", "connected"],
                      ["connected"], ["starting", "stopped", "connected"]):
            with self.subTest(looks=looks):
                code, record, err = self.wait(*looks)
                self.assertEqual((code, err), (output.OK, ""))
                self.assertTrue(record["ready"])

    def test_a_timeout_says_what_was_missing_at_the_end(self):
        for first, last, reason in (("off", "starting", "InitError_Init_NoServerForBackgroundApp"),
                                    ("off", "stopped", "SteamVR is not running"), ("starting", "off", None)):
            with self.subTest(last=last):
                self.assertIn(reason or "connected=False", self.wait(first, last, fmt="text")[1])
                code, record, err = self.wait(first, last)
                self.assertEqual((code, err, record["ready"]), (output.NOT_MET, "", False))
                if reason:
                    self.assertIn(reason, record["reason"])
                    self.assertIsNone(record["headset"], "the headset was seen before SteamVR went away")
                else:
                    self.assertIsNone(record["reason"])
                    self.assertFalse(record["headset"]["connected"])

    def test_a_library_that_does_not_load_is_not_waited_for(self):
        code, record, err = self.wait("connected", load=mock.Mock(side_effect=OSError("no libopenvr_api.so")))
        self.assertEqual((code, record), (output.FAILED, ""))
        self.assertIn("no libopenvr_api.so", err)

    def test_other_commands_say_that_steamvr_may_still_be_starting(self):
        client = SimpleNamespace(init=mock.Mock(side_effect=InitError_Init_NoServerForBackgroundApp), VRApplication_Background=3,
                                 OpenVRError=_OpenVRError)
        with mock.patch.object(steamvr, "missing_processes", lambda *a: []), mock.patch.object(steamvr, "import_openvr", lambda: client):
            code, out, err = _run(["overlay"])
        self.assertEqual((code, out), (output.FAILED, ""))
        self.assertIn("may still be starting", err)


class ProfilesCommandTest(unittest.TestCase):
    def test_check_bundled_profile_and_same_named_file(self):
        argv = ["profiles", "check", "--profile", "astarot", "--for", "overlay"]
        code, out, _ = _run(argv)
        self.assertEqual(code, output.OK)
        self.assertIn("overlays.ASTAROT0", out)
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            Path("astarot").write_text('[overlays]\nLOCAL = "local"', encoding="utf-8")
            code, out, _ = _run(argv)
        self.assertEqual(code, output.OK)
        self.assertIn("overlays.LOCAL", out)
        self.assertNotIn("ASTAROT0", out)

    @mock.patch.dict("os.environ", SERGULATH_APP_EXE="")
    def test_check_reports_the_effective_os_and_counts(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text('[app]\nprocess = "test"\n[app.windows]\nexe = "test.exe"\n[app.linux]\nexe = 3',
                            encoding="utf-8")
            for system, expected in (("windows", output.OK), ("linux", output.NOT_MET)):
                with self.subTest(system=system), mock.patch("sergulath.profiles.platform", return_value=system):
                    code, out, _ = _run(["profiles", "check", "--for", "app-status", "--profile", str(path),
                                         "--format", "json"])
                    self.assertEqual(code, expected)
                    result = json.loads(out)
                    self.assertEqual(result["platform"], system)
                    self.assertEqual(result["summary"]["invalid"], int(system == "linux"))
                    self.assertEqual(result["items"][-1]["path"], "app.exe")

    def test_check_application_logs_needs_paths_but_no_executable_or_existing_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "logs.toml"
            argv = ["profiles", "check", "--for", "logs", "--profile", str(path), "--format", "json"]
            for fields, problems in (
                    ('log = "future.log"', {}),
                    ('log = "future.log"\nlegacy_log = ["old.log"]', {}),
                    ('legacy_log = ["old.log"]', {"app.log": "missing"}),
                    ('log = " "', {"app.log": "invalid"}),
                    ('log = 3', {"app.log": "invalid"}),
                    ('log = "new.log"\nlegacy_log = "old.log"', {"app.legacy_log": "invalid"}),
                    ('log = "new.log"\nlegacy_log = ["old.log", ""]', {"app.legacy_log": "invalid"})):
                with self.subTest(fields=fields):
                    path.write_text("[app]\n" + fields, encoding="utf-8")
                    code, out, err = _run(argv)
                    self.assertEqual(code, output.NOT_MET if problems else output.OK, err)
                    items = json.loads(out)["items"]
                    self.assertEqual({i["path"]: i["status"] for i in items if i["status"] != "ok"}, problems)

    def test_check_reports_missing_versions_without_breaking_profile_loading(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            path.write_text('[overlays]\nA = "main"\n[buttons.A]\ngo = [0.5, 0.5]\n'
                            '[button_bounds.A]\ngo = [0, 0, 1, 1]\n', encoding="utf-8")
            argv = ["profiles", "check", "--profile", str(path), "--for", "overlay"]
            code, out, _ = _run(argv)
            self.assertEqual(code, output.NOT_MET)
            self.assertIn("missing: target_versions.A.buttons", out)
            self.assertIn("missing: target_versions.A.button_bounds", out)
            with path.open("a", encoding="utf-8") as stream:
                stream.write('[target_versions.A]\nbuttons = "1.0"\nbutton_bounds = "1.1"\n')
            code, out, _ = _run([*argv, "--format", "json"])
            self.assertEqual(code, output.OK)
            self.assertEqual(json.loads(out)["summary"], {"ok": 3, "missing": 0, "invalid": 0, "unknown": 0})

    @mock.patch.dict("os.environ", SERGULATH_APP_EXE="")
    def test_check_names_a_misspelled_key_for_every_command(self):
        """Commands ignore a key they do not know, so an optional part would be missing without a word."""
        good = Path("examples/myapp-profile.toml").read_text(encoding="utf-8")
        good = re.sub(r"(?m)^# (?=\[[\w.]+\]|\w+ = )", "", good)  # with its optional sections
        good += ('[app.isolation]\nformat = "env-only"\n[app.isolation.env]\nANY = "data"\n[app.check_settings]\nANY = 1\n'
                 '[app.other_windows]\nany = ["w"]\n[holders]\nMYAPP0 = "left"\n[legacy_overlays]\nANY = "old"\n'
                 '[upgrade]\nbase_version = "1.0.0"\n[upgrade.sentinel_settings]\nANY = 1\n')
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "profile.toml"
            for old, new, unknown, known in (
                    ("", "", None, None),
                    ("[overlay_pixels]", "[overlay_pixel]", "overlay_pixel", "one of name, app, overlays, "),
                    ("\n[app.linux]\n", "\n[app.linus]\n", "app.linus", "one of process, "),
                    ('back = "Back"', 'bakc = "Back"', "ui.en.bakc", "one of open_settings, "),
                    ("multi = ", "multy = ", "captions.multy", "one of one, multi"),
                    ('button_bounds = "1.2.0"', 'bounds = "1.2.0"', "target_versions.MYAPP0.bounds", "one of buttons, button_bounds"),
                    ("format = ", "formt = ", "app.isolation.formt", "one of format, env"),
                    ("bgra = ", "brga = ", "overlay_pixels.brga", "one of bgra"),
                    ("pitch_up_deg", "pitch", "laser.pitch", "one of pitch_up_deg"),
                    ("base_version", "version", "upgrade.version", "one of repository, ")):
                self.assertIn(old, good)
                path.write_text(good.replace(old, new, 1), encoding="utf-8")
                for target in check.TARGETS:
                    argv = ["profiles", "check", "--profile", str(path), "--for", target, "--lang", "en"]
                    with self.subTest(new=new, target=target):
                        code, out, _ = _run([*argv, "--format", "json"])
                        record = json.loads(out)
                        found = [item for item in record["items"] if item["status"] == "unknown"]
                        self.assertEqual([item["path"] for item in found], [unknown] if unknown else [])
                        self.assertEqual(record["summary"]["unknown"], len(found))
                        self.assertEqual(code, output.NOT_MET if unknown else output.OK, out)
                        if unknown:
                            self.assertTrue(found[0]["expected"].startswith(known), found)
                            self.assertRegex(_run(argv)[1], rf"(?s)  unknown: {re.escape(unknown)} \(one of .*, 1 unknown\n$")

    def test_a_key_that_check_calls_unknown_stops_no_command(self):
        self.assertEqual(check.unusable({"app": {"process": "a", "exe": "b", "proces": "c"}}, "app-status", "app"), [])

    def test_every_known_profile_key_is_documented_and_the_bundled_profiles_use_no_other(self):
        def keys(schema):
            for key, inner in schema.items():
                yield from (() if key == "*" else (key,))
                yield from keys(inner or {})

        for doc in ("docs/profiles.md", "docs/profiles.ja.md"):
            text = Path(doc).read_text(encoding="utf-8")
            for key in keys(check.SCHEMA):
                with self.subTest(doc=doc, key=key):
                    self.assertRegex(text, rf"\b{key}\b")
        for name in profiles.names():
            self.assertEqual(check.unknown_keys(profiles.load_bundled(name)), [])

    def test_check_missing_caption_language(self):
        code, out, _ = _run(["profiles", "check", "--profile", "astarot", "--for", "caption-sample",
                             "--lang", "en", "--line", "one"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("missing: ui.en", out)
        self.assertIn("1 missing", out)

    def test_redirected_text_escapes_only_what_stdout_cannot_encode(self):
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            Path("overlay.toml").write_text('[overlays]\n"café キー" = "main"', encoding="utf-8")
            for encoding, shown in (("cp1252", r"café \u30ad\u30fc"), ("utf-8", "café キー")):
                with self.subTest(encoding=encoding), \
                        io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict") as out:
                    err = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = cli.main(["profiles", "check", "--profile", "overlay.toml", "--for", "overlay"])
                    self.assertEqual(code, output.OK, err.getvalue())
                    out.seek(0)
                    self.assertIn(f"  ok: overlays.{shown} (non-empty string)\n", out.read())

    def test_check_rejects_unknown_target_and_invalid_line(self):
        for options in (["--for", "watch"], ["--for", "caption-sample", "--line", "two"]):
            with self.subTest(options=options), self.assertRaises(SystemExit) as error:
                _run(["profiles", "check", "--profile", "astarot", *options])
            self.assertEqual(error.exception.code, output.USAGE)

    def test_check_escapes_control_characters_only_in_display_paths(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "control.toml"
            path.write_text(r'overlays."KEY\n\u001b[2J" = "main"', encoding="utf-8")
            argv = ["profiles", "check", "--profile", str(path), "--for", "overlay"]
            code, out, _ = _run(argv)
            self.assertEqual(code, output.OK)
            self.assertIn(r"KEY\n\x1b[2J", out)
            self.assertEqual(len(out.splitlines()), 3)
            record = json.loads(_run(argv + ["--format", "json"])[1])
            self.assertEqual(record["items"][0]["path"], "overlays.KEY\n\x1b[2J")

    def test_redirected_json_round_trips_keys_stdout_cannot_encode(self):
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            path = Path("overlay.toml")
            for encoding, key, encodable in (("cp1252", "キー", False), ("cp1252", "café", True), ("utf-8", "キー", True)):
                path.write_text(f'[overlays]\n"{key}" = "main"', encoding="utf-8")
                for fmt in ("json", "text") if encodable else ("json",):
                    with self.subTest(encoding=encoding, key=key, fmt=fmt), \
                            io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict") as out:
                        err = io.StringIO()
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            code = cli.main(["profiles", "check", "--profile", str(path), "--for", "overlay",
                                             "--format", fmt])
                        self.assertEqual(code, output.OK, err.getvalue())
                        out.seek(0)
                        text = out.read()
                        if encodable:
                            self.assertIn(f"overlays.{key}", text)
                        if fmt == "json":
                            self.assertEqual(len(text.splitlines()), 1)
                            self.assertEqual(json.loads(text)["items"][0]["path"], f"overlays.{key}")

    def test_check_inherits_format_unless_overridden(self):
        argv = ["profiles", "--format", "json", "check", "--profile", "astarot", "--for", "overlay"]
        self.assertEqual(json.loads(_run(argv)[1])["target"], "overlay")
        self.assertIn("ok: overlays.ASTAROT0", _run(argv + ["--format", "text"])[1])

    def test_check_input_errors(self):
        argv = ["profiles", "check", "--for", "overlay", "--profile"]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "broken.toml"
            self.assertEqual(_run(argv + [str(path)])[0], output.USAGE)
            path.write_text("[bad", encoding="utf-8")
            self.assertEqual(_run(argv + [str(path)])[0], output.USAGE)
            with mock.patch.object(Path, "open", side_effect=FileNotFoundError("removed after stat")):
                self.assertEqual(_run(argv + [str(path)])[0], output.FAILED)
            with mock.patch.object(Path, "open", side_effect=PermissionError("denied")):
                self.assertEqual(_run(argv + [str(path)])[0], output.FAILED)

    def test_trimasel_observation_profile_keeps_dotted_keys_intact(self):
        args = ["profiles", "check", "--profile", "trimasel", "--format", "json", "--for"]
        code, out, err = _run([*args, "overlay"])
        self.assertEqual(code, output.OK, err)
        keys = {"keyboard", "launcher", "pointer.left", "pointer.right", "beam.left", "beam.right"}
        self.assertEqual({item["path"] for item in json.loads(out)["items"]},
                         {"overlays.trimasel." + key for key in keys})
        self.assertEqual(profiles.load_bundled("trimasel")["app"]["process"], "trimasel.exe")
        self.assertEqual(_run([*args, "overlay-press"])[0], output.NOT_MET)

    def test_lists_astarot_without_steamvr(self):
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            Path("astarot").write_text('[overlays]\nLOCAL = "local"', encoding="utf-8")
            code, out, _ = _run(["profiles", "--format", "json"])
        self.assertEqual(code, output.OK)
        record = json.loads(out.splitlines()[0])
        self.assertEqual(record["profile"], "astarot")
        self.assertEqual(record["overlays"][0], "ASTAROT0")


class ProfileThatCannotBeLoadedTest(unittest.TestCase):
    COMMANDS = {
        "app status": lambda p: ["app", "--profile", p, "status"],
        "app start": lambda p: ["app", "start", "--profile", p],
        "caption check": lambda p: ["caption", "--profile", p, "check"],
        "logs": lambda p: ["logs", "--profile", p, "--source", "app"],
        "overlay": lambda p: ["overlay", "--profile", p],
        "overlay press": lambda p: ["overlay", "press", "--profile", p, "--overlay", "KEY", "--button", "x"],
        "profiles check": lambda p: ["profiles", "check", "--profile", p, "--for", "overlay"],
        "soak": lambda p: ["soak", "--profile", p, "--duration", "0"],
        "upgrade channel": lambda p: ["upgrade", "--profile", p, "channel"],
        "watch": lambda p: ["watch", "--profile", p, "--count", "1"],
    }

    def test_every_command_names_the_file_and_exits_2_before_it_connects(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(steamvr, "background_client") as client:
            typo, not_utf8 = Path(root) / "typo.toml", Path(root) / "sjis.toml"
            typo.write_text('[app]\nprocess = "myapp.exe\n', encoding="utf-8")
            not_utf8.write_bytes('name = "テスト"'.encode("cp932"))
            missing = Path(root) / "missing.toml"
            for path, start, reason in ((typo, f"{str(typo)!r}: ", "line 2"), (not_utf8, f"{str(not_utf8)!r}: ", "utf-8"),
                                        (missing, "unknown profile or file: ", repr(str(missing)))):
                for name, argv in self.COMMANDS.items():
                    with self.subTest(command=name, profile=path.name):
                        code, out, err = _run(argv(str(path)))
                        self.assertEqual((code, out), (output.USAGE, ""), err)
                        self.assertEqual(len(err.splitlines()), 1, err)
                        self.assertTrue(err.startswith(f"sergulath: {start}"), err)
                        self.assertIn(reason, err)
            client.assert_not_called()


class ExitCodeTest(unittest.TestCase):
    def test_steamvr_not_running_is_exit_code_3_with_a_message_on_stderr(self):
        with mock.patch.object(steamvr, "missing_processes", lambda running=None: ["vrserver.exe"]):
            code, out, err = _run(["overlay"])
        self.assertEqual(code, output.STEAMVR_NOT_RUNNING)
        self.assertEqual(out, "")
        self.assertIn("SteamVR is not running", err)

    def test_watch_refuses_a_count_below_one(self):
        code, _, err = _run(["watch", "--count", "0"])
        self.assertEqual(code, output.USAGE)
        self.assertIn("--count", err)

    def test_watch_rejects_invalid_intervals_before_overwriting_csv(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(
                steamvr, "background_client", side_effect=steamvr.SteamVRNotRunning("stopped")):
            csv = Path(folder) / "watch.csv"
            for interval in ("-1", "nan", "inf"):
                with self.subTest(interval=interval):
                    csv.write_text("previous recording")
                    code, out, err = _run(["watch", "--interval", interval, "--csv", str(csv)])
                    self.assertEqual(csv.read_text(), "previous recording")
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("--interval", err)

    def test_watch_rejects_an_empty_csv_path_before_connecting(self):
        from sergulath.core import host, watch

        spaces = (["--csv", " "], ["--csv=   "]) if host.WINDOWS else ()
        for option in (["--csv", ""], ["--csv="], *spaces):
            with self.subTest(option=option), \
                    mock.patch.object(steamvr, "background_client") as client, \
                    mock.patch.object(watch, "sample_devices", return_value=[]):
                code, out, err = _run(["watch", "--count", "1", *option])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--csv", err)
                client.assert_not_called()

    def test_watch_rejects_a_blank_frame_host_before_connecting(self):
        from sergulath.core import frame, watch

        for host in ("", "  "):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(steamvr, "background_client") as client, \
                    mock.patch.object(watch, "sample_devices", return_value=[]), \
                    mock.patch.object(frame, "overlay_states", return_value=[]):
                csv = Path(folder) / "watch.csv"
                csv.write_text("previous recording")
                code, out, err = _run(["watch", "--count", "1", "--csv", str(csv), "--frame", "--frame-host", host])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--frame-host", err)
                self.assertEqual(csv.read_text(), "previous recording")
                client.assert_not_called()

    def test_driver_build_rejects_blank_cargo_and_toolchain(self):
        from sergulath.core import driver

        for option, value in (("--toolchain", ""), ("--toolchain", "   "), ("--cargo", ""), ("--cargo", "   ")):
            with self.subTest(option=option, value=value), \
                    mock.patch.object(driver, "build", side_effect=AssertionError("should not build")) as build:
                code, out, err = _run(["driver", "build", option, value])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn(option, err)
                build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
