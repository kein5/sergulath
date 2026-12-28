"""Offline watch summaries from synthetic JSON Lines."""

import contextlib
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import frame, host, overlay, steamvr, watch
from tests.test_cli import _fake_client, _run


def _row(number, source="steamvr", **fields):
    return dict(source=source, sample=number, time=f"t{number}", **fields)


def _hmd(number, valid=False, activity="idle"):
    return _row(number, device_class="hmd", pose_valid=valid, activity=activity)


class WatchSummaryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "watch.jsonl"
        self.args = ["watch", "summary", "--input", str(self.path)]

    def test_nonfinite_width_does_not_prevent_a_visibility_check(self):
        state = overlay.OverlayState("K", found=True, visible=True, width_m=float("nan"))
        self.record(_row(0, "overlay", **state.to_dict()))
        code, _, err = _run(self.args + ["--overlay-key", "K", "--require-visible"])
        self.assertEqual((code, err), (output.OK, ""))

    def test_overlay_summary_counts_exact_keys_once_without_a_headset(self):
        key = "panel.left"
        shown = _row(3, "overlay", key=key, found=True, visible=True)
        self.record(shown, _row(0, "overlay", key=key, found=True, visible=False), shown,
                    _row(1, "overlay", key="panel", found=True, visible=True),
                    _row(1, "frame", key=key, found=True, visible=True),
                    _row(2, "overlay", key=key, found=False, visible=False), _row(4, "no_devices"))
        code, out, err = _run(self.args + ["--overlay-key", key, "--format", "json"])
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(json.loads(out), dict(source="overlay_summary", key=key, samples=3,
                                               visible=1, hidden=1, not_found=1, missing=2))
        self.assertEqual(_run(self.args)[0], output.NOT_MET)
        code, out, _ = _run(self.args + ["--overlay-key", "absent", "--format", "json"])
        self.assertEqual((code, json.loads(out)["missing"]), (output.NOT_MET, 5))

    def test_overlay_summary_rejects_ambiguous_samples_without_partial_output(self):
        first = _row(0, "overlay", key="K", found=True, visible=True)
        for change in ({"found": False}, {"visible": False}, {"found": 1}, {"time": "later"}):
            with self.subTest(change=change):
                self.record(first, {**first, **change})
                code, out, err = _run(self.args + ["--overlay-key", "K"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_require_visible_changes_only_the_exit_code_for_a_recorded_overlay(self):
        args = self.args + ["--overlay-key", "K", "--format", "json"]
        hidden = _row(0, "overlay", key="K", found=True, visible=False)
        absent = _row(1, "overlay", key="K", found=False, visible=False)
        other = _row(2, "overlay", key="other", found=True, visible=True)
        self.record(hidden, absent, other)
        code, out, err = _run(args)
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(_run(args + ["--require-visible"]), (output.NOT_MET, out, ""))
        self.record(hidden, absent, other, _row(3, "overlay", key="K", found=True, visible=True))
        code, out, err = _run(args + ["--require-visible"])
        self.assertEqual((code, json.loads(out)["visible"], err), (output.OK, 1, ""))

    def test_require_found_accepts_hidden_but_not_a_failed_lookup(self):
        args = self.args + ["--overlay-key", "K", "--format", "json"]
        missed = _row(0, "overlay", key="K", found=False, visible=False)
        other = _row(1, "overlay", key="other", found=True, visible=True)
        for rows, expected in (((missed, other), output.NOT_MET), ((other,), output.NOT_MET),
                               ((missed, _row(2, "overlay", key="K", found=True, visible=False)), output.OK),
                               ((dict(other, key="K"),), output.OK)):
            with self.subTest(rows=rows):
                self.record(*rows)
                _, out, _ = _run(args)
                self.assertNotIn("found", json.loads(out))
                self.assertEqual(_run(args + ["--require-found"]), (expected, out, ""))
        self.assertEqual(_run(self.args + ["--require-found"])[0], output.USAGE)

    def test_require_hidden_needs_a_found_but_hidden_sample_for_the_key(self):
        args = self.args + ["--overlay-key", "K", "--format", "json"]
        self.record(_row(0, "overlay", key="K", found=True, visible=True),
                    _row(1, "overlay", key="K", found=False, visible=False),
                    _row(2, "overlay", key="other", found=True, visible=False))
        code, out, err = _run(args)
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(_run(args + ["--require-hidden"]), (output.NOT_MET, out, ""))
        self.record(_row(0, "overlay", key="K", found=True, visible=False))
        self.assertEqual(_run(args + ["--require-hidden"])[0], output.OK)
        self.assertEqual(_run(self.args + ["--require-hidden"])[0], output.USAGE)
        for conflict in (["--require-visible"], ["--require-transition", "hidden"]):
            with self.subTest(conflict=conflict):
                with self.assertRaises(SystemExit) as error:
                    _run(args + ["--require-hidden", *conflict])
                self.assertEqual(error.exception.code, output.USAGE)

    def test_require_visible_needs_a_key_before_opening_the_recording(self):
        code, out, err = _run(self.args + ["--require-visible"])
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("--overlay-key", err)

    def test_overlay_transitions_need_consecutive_found_samples_in_number_order(self):
        args = self.args + ["--overlay-key", "K", "--format", "json", "--require-transition"]
        hidden = _row(0, "overlay", key="K", found=True, visible=False)
        shown = _row(1, "overlay", key="K", found=True, visible=True)
        self.record(shown, hidden, shown)
        for direction, expected in (("visible", output.OK), ("hidden", output.NOT_MET)):
            code, out, err = _run(args + [direction])
            self.assertEqual((code, err), (expected, ""))
            self.assertEqual(json.loads(out)["became_visible"], 1)
            self.assertEqual(json.loads(out)["became_hidden"], 0)
        self.record(shown, _row(2, "overlay", key="K", found=True, visible=False))
        code, out, _ = _run(args + ["hidden"])
        self.assertEqual((code, json.loads(out)["became_hidden"]), (output.OK, 1))
        for middle in ([], [_row(1, "overlay", key="K", found=False, visible=False)],
                       [_row(1, "overlay", key="other", found=True, visible=True)]):
            self.record(hidden, *middle, _row(2, "overlay", key="K", found=True, visible=True))
            code, out, _ = _run(args + ["visible"])
            self.assertEqual((code, json.loads(out)["became_visible"]), (output.NOT_MET, 0))

    def test_require_all_needs_a_match_at_every_sample_number(self):
        args = self.args + ["--overlay-key", "K", "--format", "json"]
        for state in ("visible", "hidden"):
            first = _row(0, "overlay", key="K", found=True, visible=state == "visible")
            second = {**first, "sample": 1, "time": "t1"}
            for rows, expected in (
                    ((second, first, first), output.OK),
                    ((first, {**second, "visible": not first["visible"]}), output.NOT_MET),
                    ((first, {**second, "found": False, "visible": False}), output.NOT_MET),
                    ((second,), output.NOT_MET),
                    ((first, _hmd(2)), output.NOT_MET),
                    ((), output.NOT_MET)):
                with self.subTest(state=state, rows=rows):
                    self.record(*rows)
                    _, summary, _ = _run(args)
                    self.assertEqual(_run(args + ["--require-all", state]), (expected, summary, ""))
        self.assertEqual(_run(self.args + ["--require-all", "hidden"])[0], output.USAGE)

    def test_require_all_found_allows_visibility_changes_but_no_gaps_or_failed_lookups(self):
        args = self.args + ["--overlay-key", "K", "--require-all", "found"]
        first = _row(0, "overlay", key="K", found=True, visible=False)
        last = _row(1, "overlay", key="K", found=True, visible=True)
        for rows, expected in (((last, first), output.OK), ((last,), output.NOT_MET),
                               ((first, dict(last, found=False, visible=False)), output.NOT_MET),
                               ((), output.NOT_MET)):
            with self.subTest(rows=rows):
                self.record(*rows)
                self.assertEqual(_run(args)[0], expected)

    def test_require_all_not_found_needs_explicit_failures_without_gaps(self):
        args = self.args + ["--overlay-key", "K", "--format", "json"]
        first = _row(0, "overlay", key="K", found=False, visible=False)
        last = _row(1, "overlay", key="K", found=False, visible=False)
        for rows, expected in (
                ((last, first, first), output.OK),
                ((first, dict(last, found=True)), output.NOT_MET),
                ((first, dict(last, found=True, visible=True)), output.NOT_MET),
                ((last,), output.NOT_MET),
                ((first, _hmd(1)), output.NOT_MET),
                ((), output.NOT_MET)):
            with self.subTest(rows=rows):
                self.record(*rows)
                _, summary, _ = _run(args)
                self.assertEqual(_run(args + ["--require-all", "not-found"]), (expected, summary, ""))

    def test_final_state_uses_the_last_sample_even_when_the_overlay_is_missing(self):
        args = self.args + ["--overlay-key", "K", "--format", "json", "--require-final"]
        first = _row(0, "overlay", key="K", found=True, visible=True)
        for state, last in (("visible", _row(2, "overlay", key="K", found=True, visible=True)),
                            ("hidden", _row(2, "overlay", key="K", found=True, visible=False)),
                            ("not_found", _row(2, "overlay", key="K", found=False, visible=False)),
                            ("missing", _hmd(2))):
            self.record(last, first)
            code, out, _ = _run(args + ["found"])
            self.assertEqual(code, output.OK if state in ("visible", "hidden") else output.NOT_MET)
            self.assertEqual(json.loads(out)["final_state"], state)
            code, out, _ = _run(args + ["not-found"])
            self.assertEqual(code, output.OK if state == "not_found" else output.NOT_MET)
            self.assertEqual(json.loads(out)["final_state"], state)
            for wanted in ("visible", "hidden"):
                with self.subTest(state=state, wanted=wanted):
                    code, out, err = _run(args + [wanted])
                    self.assertEqual((code, err), (output.OK if state == wanted else output.NOT_MET, ""))
                    self.assertEqual(json.loads(out)["final_state"], state)
        self.record()
        self.assertEqual(_run(args + ["not-found"])[0], output.NOT_MET)
        self.assertEqual(_run(self.args + ["--require-final", "hidden"])[0], output.USAGE)
        with self.assertRaises(SystemExit) as error:
            _run(args + ["hidden", "--require-visible"])
        self.assertEqual(error.exception.code, output.USAGE)

    def test_transition_requires_an_overlay_key(self):
        code, out, err = _run(self.args + ["--require-transition", "visible"])
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("--overlay-key", err)

    def test_blank_overlay_key_is_a_parser_error(self):
        for key in ("", " ", "\t"):
            with self.subTest(key=key), self.assertRaises(SystemExit) as error:
                _run(self.args + ["--overlay-key", key])
            self.assertEqual(error.exception.code, output.USAGE)

    def test_require_all_poses_valid_keeps_the_summary_even_when_a_pose_is_missing(self):
        args = self.args + ["--format", "json"]
        first = _hmd(0, valid=True)
        for rows, expected in (
                ((first, _hmd(1, valid=True)), output.OK),
                ((first, _hmd(1)), output.NOT_MET),
                ((first, _hmd(2, valid=True)), output.NOT_MET),
                ((first, _row(1, "no_devices")), output.NOT_MET),
                ((), output.NOT_MET)):
            with self.subTest(rows=rows):
                self.record(*rows)
                code, summary, err = _run(args)
                self.assertEqual(code, output.OK if rows else output.NOT_MET)
                self.assertEqual(_run(args + ["--require-all-poses-valid"]), (expected, summary, err))
        self.assertEqual(_run(args + ["--require-all-poses-valid", "--overlay-key", "K"])[0], output.USAGE)

    def test_all_valid_poses_succeed_without_invalid_runs(self):
        self.record(_hmd(0, valid=True), _hmd(1, valid=True))
        code, out, err = _run(self.args + ["--format", "json"])
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(json.loads(out), dict(source="summary", hmd_samples=2, missing_hmd=0,
                                               standby=0, frame_errors=0, invalid_runs=0))

    def record(self, *rows):
        self.path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def test_bad_tracking_gives_no_partial_summary(self):
        for row in [_hmd(9), _row(9, device_class="controller")]:
            for tracking in [None, 200, " \t"]:
                with self.subTest(device=row["device_class"], tracking=tracking):
                    self.record(_hmd(0), dict(row, tracking=tracking))
                    code, out, err = _run(self.args)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)

    def test_one_round_must_have_one_time_across_sources(self):
        panel = _row(0, "overlay", key="K", found=True, visible=True)
        for other in (_hmd(0), _row(0, "frame", key="screen"), _row(0, "no_devices")):
            for options in ([], ["--overlay-key", "K"]):
                with self.subTest(other=other, options=options):
                    self.record(panel, _hmd(1), dict(other, time="later"))
                    code, out, err = _run(self.args + options)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 3", err)
                    self.assertIn("sample 0", err)
        self.record(_hmd(0), dict(panel, time=""), dict(_hmd(1), time="earlier"))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_no_devices_cannot_share_a_sample_with_a_device(self):
        empty = _row(2, "no_devices")
        panel = _row(2, "overlay", key="K", found=True, visible=True)
        for device in (_hmd(2), _row(2, device_class="controller")):
            for first, last in ((device, empty), (empty, device)):
                self.record(first, panel, last)
                for options in ([], ["--overlay-key", "K"]):
                    with self.subTest(first=first, last=last, options=options):
                        code, out, err = _run(self.args + options)
                        self.assertEqual((code, out), (output.USAGE, ""))
                        self.assertIn("line 3", err)
                        self.assertIn("sample 2", err)
        self.record(empty, panel, empty, _row(2, "frame", key="screen"))
        self.assertEqual(_run(self.args + ["--overlay-key", "K"])[0], output.OK)

    def test_multiple_sources_duplicates_gaps_and_missing_final_headset(self):
        self.record(
            _hmd(0, activity="standby"),
            _row(0, device_class="controller", pose_valid=False, activity=""),
            _row(0, "overlay", key="app"), _row(0, "frame", key="screen", error=10),
            _hmd(1, activity="standby"), _row(1, "frame", error="unreachable"),
            _row(1, "frame", error="unreachable"), _hmd(1, activity="standby"),
            _row(1, "frame", init_error=1),
            _hmd(3), _hmd(4, True, "standby"), _hmd(5),
            _row(6, device_class="controller"), _hmd(7), _row(8, "frame", key="screen"),
            _row(8, "frame", error="exit 255", unread=["other"]),
        )
        with mock.patch.object(steamvr, "background_client", side_effect=AssertionError):
            code, out, err = _run(self.args + ["--format", "json"])
        self.assertEqual((code, err), (output.OK, ""))
        *runs, totals = map(json.loads, out.splitlines())
        self.assertEqual(runs, [
            dict(source="invalid_pose", start_sample=a, end_sample=b, start_time=f"t{a}", end_time=f"t{b}")
            for a, b in [(0, 1), (3, 3), (5, 5), (7, 7)]
        ])
        self.assertEqual(totals, dict(source="summary", hmd_samples=6, missing_hmd=3,
                                      standby=3, frame_errors=2, invalid_runs=4))

    def test_bad_controller_pose_flag_gives_no_partial_summary(self):
        for value in ("false", 1, None):
            with self.subTest(value=value):
                self.record(_hmd(0), _row(9, device_class="controller", pose_valid=value))
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_out_of_order_samples_form_one_invalid_run(self):
        self.record(_hmd(10), _hmd(8), _hmd(9))
        code, out, _ = _run(self.args + ["--format", "json"])
        self.assertEqual(code, output.OK)
        run, totals = map(json.loads, out.splitlines())
        self.assertEqual(run, dict(source="invalid_pose", start_sample=8, end_sample=10,
                                   start_time="t8", end_time="t10"))
        self.assertEqual(totals["missing_hmd"], 8)

    def test_leading_gap_and_invalid_run_at_eof_without_newline(self):
        self.record(_hmd(2), _hmd(3))
        code, out, _ = _run(self.args)
        self.assertEqual(code, output.OK)
        self.assertIn("samples 2..3 (t2 .. t3)", out)
        self.assertIn("missing=2", out)

    def test_non_boolean_visible_gives_no_partial_summary(self):
        for source in ("overlay", "frame"):
            for visible in ("false", 0, None):
                with self.subTest(source=source, visible=visible):
                    self.record(_hmd(0), _row(9, source, key="app", visible=visible))
                    code, out, err = _run(self.args)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)

    def test_older_recording_of_a_round_without_devices_still_reads(self):
        self.record(dict(source="frame", sample=0, time="", error="unreachable"),
                    dict(source="overlay", sample=0, time="", key="app"))
        code, out, _ = _run(["watch", "--format", "json", *self.args[1:]])
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(json.loads(out)["frame_errors"], 1)

    def test_invalid_overlay_lookup_invalidates_the_whole_recording(self):
        for found in (0, "false", None, False):
            self.record(_hmd(0), _row(1, "overlay", key="other", found=found, visible=True))
            for options in ([], ["--overlay-key", "K"]):
                with self.subTest(found=found, options=options):
                    code, out, err = _run(self.args + options)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)

    def test_invalid_frame_found_gives_no_partial_summary(self):
        for found in (0, "false", None):
            with self.subTest(found=found):
                self.record(_hmd(0), _row(9, "frame", key="screen", found=found))
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_contradictory_frame_lookups_invalidate_both_summaries(self):
        for fields in (dict(found=False, visible=True), dict(found=True, error=10), dict(visible=True, error=10)):
            self.record(_hmd(0), _row(1, "frame", key="screen", **fields))
            for options in ([], ["--overlay-key", "K"]):
                with self.subTest(fields=fields, options=options):
                    code, out, err = _run(self.args + options)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)

    def test_frame_image_error_does_not_contradict_a_successful_lookup(self):
        self.record(_hmd(0), _row(0, "frame", key="screen", found=True, visible=True, image_error=22),
                    _row(0, "frame", key="other", found=False, error=10))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_zero_init_error_is_not_a_frame_failure(self):
        self.record(_hmd(0), _row(1, "frame", init_error=0))
        code, out, err = _run(self.args)
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("line 2", err)

    def test_invalid_frame_overlay_error_gives_no_partial_summary(self):
        for error in (0, True, "10", None):
            with self.subTest(error=error):
                self.record(_hmd(0), _row(9, "frame", key="screen", error=error))
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_no_headset(self):
        self.record(
            _row(0, "frame", init_error=1), _row(1, "frame", interface_error=2),
            _row(2, "frame", init_error=1), _row(2, "frame", interface_error=2),
        )
        code, out, _ = _run(self.args)
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("Frame errors=3", out)
        self.record()
        self.assertEqual(_run(self.args)[0], output.NOT_MET)

    def test_empty_file_has_zero_totals(self):
        self.record()
        code, out, err = _run(self.args + ["--format", "json"])
        self.assertEqual((code, err), (output.NOT_MET, ""))
        self.assertEqual(json.loads(out), dict(source="summary", hmd_samples=0, missing_hmd=0,
                                               standby=0, frame_errors=0, invalid_runs=0))

    def test_bad_rows_give_no_partial_summary(self):
        for row in [None, {}, _row(1, "other"), _hmd(-1), _hmd(True),
                    _hmd(1.0), _hmd(1.5), _hmd(1, "false"),
                    _hmd(1, activity=""), _hmd(1, activity=" \t"),
                    _row(1, device_class="controller", activity=200),
                    _hmd(0, True), _hmd(0, activity="standby"), dict(_hmd(0), time="later"),
                    _row(1, device_class="hmd"), _row(1, "frame"),
                    _row(1, "frame", error=""), _row(1, "frame", error=" \t"),
                    _row(1, "overlay", key=""), _row(1, "overlay", key=" \t"),
                    _row(1, "frame", key=""), _row(1, "frame", key=" \t"),
                    _row(1, "overlay", key="app\0x"), _row(1, "frame", key="app\0x")]:
            with self.subTest(row=row):
                self.record(_hmd(0), row)
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_bad_connected_flag_gives_no_partial_summary(self):
        for device in (_hmd(9), _row(9, device_class="controller", pose_valid=True)):
            for value in ("false", 0, None):
                with self.subTest(device=device["device_class"], value=value):
                    self.record(_hmd(0), dict(device, connected=value))
                    code, out, err = _run(self.args)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)
        self.record(dict(_hmd(0), connected=False), _row(0, device_class="controller", connected=True))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_blank_times_give_no_partial_summary(self):
        for row in [dict(_hmd(1), time=" "), dict(_row(0, "overlay", key="app"), time="   ")]:
            with self.subTest(row=row):
                self.record(_hmd(0), row)
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_nonfinite_constants_in_extra_fields_give_no_partial_summary(self):
        self.record(_hmd(0), dict(_hmd(1), extra=1))
        self.assertEqual(_run(self.args)[0], output.OK)
        for value in [float("nan"), float("inf"), float("-inf")]:
            with self.subTest(value=value):
                self.record(_hmd(0), dict(_hmd(1), extra=value))
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_unsafe_times_cannot_change_terminal_output(self):
        for unsafe in ["t0\nfake result", "t0\r", "\x1b[2J", "t0\u2028fake result", "\u009b2J"]:
            with self.subTest(time=unsafe):
                self.record(_hmd(0), dict(_hmd(1), time=unsafe))
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)
                self.assertNotIn(unsafe, err)

    def test_utf16_without_bom_is_rejected(self):
        for encoding in ("utf-16-le", "utf-16-be"):
            with self.subTest(encoding=encoding):
                self.path.write_bytes(json.dumps(_hmd(0)).encode(encoding))
                self.assertEqual(_run(self.args)[:2], (output.USAGE, ""))

    def test_duplicate_fields_give_no_partial_summary(self):
        self.record(_hmd(0), dict(_hmd(1), extra={"key": 1, "other": 2}))
        self.assertEqual(_run(self.args)[0], output.OK)
        for extra in [
            '"pose_valid":true',
            '"sample":1',
            r'"pose\u005fvalid":true',
            '"extra":{"key":1,"key":2}',
        ]:
            with self.subTest(extra=extra):
                row = json.dumps(_hmd(1))[:-1] + "," + extra + "}"
                self.path.write_text(json.dumps(_hmd(0)) + "\n" + row, encoding="utf-8")
                code, out, err = _run(self.args)
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 2", err)

    def test_blank_lines_give_no_partial_summary(self):
        for blank in ["", " \t"]:
            with self.subTest(blank=blank):
                lines = [json.dumps(_hmd(0)), json.dumps(_hmd(1)), blank, json.dumps(_hmd(2))]
                self.path.write_text("\n".join(lines), encoding="utf-8")
                code, out, err = _run(self.args + ["--format", "json"])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 3", err)

    def test_truncated_json_and_invalid_encoding(self):
        for tail in [b'{"source":', b'\xff']:
            self.path.write_bytes(json.dumps(_hmd(0)).encode() + b"\n" + tail)
            self.assertEqual(_run(self.args)[:2], (output.USAGE, ""))

    def test_utf16_record_with_either_byte_order_mark(self):
        for encoding, bom in [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")]:
            with self.subTest(encoding=encoding):
                self.path.write_bytes(bom + json.dumps(_hmd(0)).encode(encoding))
                code, out, _ = _run(self.args)
                self.assertEqual(code, output.OK)
                self.assertIn("HMD samples=1", out)

    def test_device_index_identifies_one_class_within_a_sample(self):
        headset = dict(_hmd(0), index=1)
        controller = _row(0, device_class="controller", index=1)
        for rows in ((headset, controller), (controller, headset)):
            self.record(*rows)
            for options in ([], ["--overlay-key", "K"]):
                with self.subTest(rows=rows, options=options):
                    code, out, err = _run(self.args + options)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)
                    self.assertIn("device 1 in sample 0", err)
        self.record(headset, headset, _row(1, device_class="controller", index=1))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_bad_device_index_gives_no_partial_summary(self):
        for device in (_hmd(9), _row(9, device_class="controller", pose_valid=True)):
            for value in (-1, True, 1.0, "1", None):
                with self.subTest(device=device["device_class"], value=value):
                    self.record(_hmd(0), dict(device, index=value))
                    code, out, err = _run(self.args)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)
        self.record(dict(_hmd(0), index=0), _row(0, device_class="controller", index=1))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_utf8_record_with_bom(self):
        self.path.write_text(json.dumps(_hmd(0)), encoding="utf-8-sig")
        code, out, _ = _run(self.args)
        self.assertEqual(code, output.OK)
        self.assertIn("HMD samples=1", out)

    def test_unsafe_filename_in_diagnostic(self):
        with mock.patch("sergulath.core.watch_summary.summarize", side_effect=ValueError("bad record")):
            code, out, err = _run(["watch", "summary", "--input", "watch\n\x1b[2J.jsonl"])
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertNotIn("\x1b", err)
        self.assertIn("bad record", err)

    def test_bad_role_gives_no_partial_summary(self):
        for device in (_hmd(9), _row(9, device_class="controller")):
            for role in (" \t", None, 200):
                with self.subTest(device=device["device_class"], role=role):
                    self.record(_hmd(0), dict(device, role=role))
                    code, out, err = _run(self.args)
                    self.assertEqual((code, out), (output.USAGE, ""))
                    self.assertIn("line 2", err)
        self.record(dict(_hmd(0), role="-"), _row(0, device_class="controller", role="treadmill"))
        self.assertEqual(_run(self.args)[0], output.OK)

    def test_excessive_json_nesting_gives_no_partial_summary(self):
        nested = "[" * 1_000_000 + "0" + "]" * 1_000_000
        row = json.dumps(_hmd(1))[:-1] + ',"extra":' + nested + "}"
        self.path.write_text(json.dumps(_hmd(0)) + "\n" + row, encoding="utf-8")
        code, out, err = _run(self.args)
        self.assertEqual((code, out), (output.USAGE, ""))
        self.assertIn("line 2", err)

    def test_missing_file(self):
        self.assertEqual(_run(self.args)[0], output.FAILED)

    def test_empty_or_windows_space_only_input_is_a_usage_error(self):
        for windows, values in ((False, ("",)), (True, ("", " ", "   "))):
            for value in values:
                for option in (["--input", value], ["--input=" + value]):
                    with self.subTest(windows=windows, option=option), mock.patch.object(host, "WINDOWS", windows):
                        with self.assertRaises(SystemExit) as error:
                            _run(["watch", "summary", *option])
                        self.assertEqual(error.exception.code, output.USAGE)

    def test_dot_and_real_names_still_name_a_path_to_open(self):
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            for name in ("\u3000", " a.jsonl"):
                Path(name).write_text(json.dumps(_hmd(0)), encoding="utf-8")
            for windows in (True, False):
                cases = [("\u3000", output.OK), (" a.jsonl", output.OK), (".", output.FAILED)]
                if not windows:
                    cases += [(" ", output.FAILED), ("   ", output.FAILED)]
                for path, code in cases:
                    with self.subTest(windows=windows, path=path), mock.patch.object(host, "WINDOWS", windows):
                        self.assertEqual(_run(["watch", "summary", "--input", path])[0], code)


class RoundWithoutDevicesTest(unittest.TestCase):
    """What `watch` records while SteamVR lists no headset and no controller, and what the summary makes of it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def watch(self, present, *options):
        """Run `watch` for one round per flag in `present`: whether the headset is there."""
        def devices(openvr, n):
            return [watch.DeviceSample(f"t{n}", n, 0, "hmd", "-", True, True, "running_ok", "idle")] if present[n] else []

        def missing(openvr, keys, *, read_placement):
            return [overlay.OverlayState(key, False) for key in keys]

        with mock.patch.object(steamvr, "background_client", _fake_client), \
                mock.patch.object(watch, "sample_devices", devices), \
                mock.patch.object(overlay, "capture", missing), \
                mock.patch.object(frame, "overlay_states", side_effect=RuntimeError("ssh failed")):
            code, out, err = _run(["watch", "--count", str(len(present)), "--interval", "0", *options])
        self.assertEqual((code, err), (output.OK, ""))
        return out

    def summary(self, recording):
        path = self.folder / "watch.jsonl"
        path.write_text(recording, encoding="utf-8")
        code, out, err = _run(["watch", "summary", "--input", str(path), "--format", "json"])
        self.assertEqual(err, "")
        totals = json.loads(out.splitlines()[-1])
        return code, totals["hmd_samples"], totals["missing_hmd"], totals["frame_errors"]

    def test_repeated_overlay_keys_are_sampled_once_per_round_in_first_seen_order(self):
        recording = self.watch([True, False], "--overlay", "B", "--overlay", "A",
                               "--overlay", "B", "--format", "json")
        rows = [json.loads(line) for line in recording.splitlines()]
        self.assertEqual([(r["sample"], r["key"]) for r in rows if r["source"] == "overlay"],
                         [(0, "B"), (0, "A"), (1, "B"), (1, "A")])

    def test_trimasel_recording_keeps_unfound_overlays_when_the_headset_leaves(self):
        recording = self.watch([True, False], "--profile", "trimasel", "--format", "json")
        path = self.folder / "watch.jsonl"
        path.write_text(recording, encoding="utf-8")
        key = "trimasel.keyboard"
        code, out, err = _run(["watch", "summary", "--input", str(path), "--overlay-key", key, "--format", "json"])
        self.assertEqual((code, err), (output.OK, ""))
        self.assertEqual(json.loads(out), dict(source="overlay_summary", key=key, samples=2,
                                               visible=0, hidden=0, not_found=2, missing=0))

    def test_rounds_after_the_headset_went_count_as_missing(self):
        for options, frame_errors in [([], 0), (["--overlay", "A"], 0), (["--frame"], 5)]:
            with self.subTest(options=options):
                recording = self.watch([True, True, False, False, False], *options, "--format", "json")
                self.assertEqual(self.summary(recording), (output.OK, 2, 3, frame_errors))

    def test_a_watch_that_never_saw_a_device_counts_every_round(self):
        recording = self.watch([False] * 3, "--frame", "--format", "json")
        self.assertEqual(self.summary(recording), (output.NOT_MET, 0, 3, 3))

    def test_each_json_row_has_its_rounds_number_and_time(self):
        recording = self.watch([True, False, False], "--overlay", "A", "--frame", "--format", "json")
        rows = [json.loads(line) for line in recording.splitlines()]
        self.assertEqual([(row["sample"], row["source"]) for row in rows], [
            (0, "steamvr"), (0, "overlay"), (0, "frame"),
            (1, "no_devices"), (1, "overlay"), (1, "frame"),
            (2, "no_devices"), (2, "overlay"), (2, "frame")])
        self.assertTrue(all(row["time"] for row in rows), rows)
        self.assertEqual(len({row["time"] for row in rows if row["sample"] == 1}), 1)

    def test_each_text_line_starts_with_the_time(self):
        first, second = self.watch([True, False]).splitlines()
        self.assertTrue(first.startswith("t0 hmd#0 "), first)
        self.assertRegex(second, r"^\d{4}-\d\d-\d\dT\S+ no headset or controllers$")

    def test_the_csv_keeps_the_round_with_empty_device_fields(self):
        path = self.folder / "watch.csv"
        self.watch([True, False], "--csv", str(path))
        with path.open(newline="", encoding="utf-8") as f:
            first, second = csv.DictReader(f)
        self.assertEqual((first["sample"], first["class"]), ("0", "hmd"))
        self.assertEqual(second.pop("sample"), "1")
        self.assertTrue(second.pop("time"))
        self.assertEqual(set(second.values()), {""})

    def test_a_round_without_devices_needs_its_number_and_time(self):
        good = dict(source="no_devices", sample=1, time="t1")
        self.assertEqual(self.summary(json.dumps(good)), (output.NOT_MET, 0, 2, 0))
        for change in [dict(time=""), dict(sample=0, time=""), dict(time=None), dict(sample=-1), dict(sample="1")]:
            with self.subTest(change=change):
                path = self.folder / "bad.jsonl"
                path.write_text(json.dumps(good | change), encoding="utf-8")
                code, out, err = _run(["watch", "summary", "--input", str(path)])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("line 1", err)
