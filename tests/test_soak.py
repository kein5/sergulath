"""Offline unit tests for `sergulath soak` (no SteamVR, no live app needed)."""

import contextlib
import csv
import ctypes
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import app as app_core
from sergulath.core import host, overlay, soak, steamvr


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _sample(n: int, elapsed: float, tree_mb: float, main_mb: float | None = None, alive: bool = True):
    return soak.SoakSample(
        time=f"2026-11-24T09:{n:02d}:00+09:00",
        sample=n,
        elapsed_s=elapsed,
        pid=1234,
        alive=alive,
        process_count=3 if alive else 0,
        main_private_mb=main_mb if main_mb is not None else tree_mb * 0.5,
        main_working_set_mb=tree_mb * 0.5,
        tree_private_mb=tree_mb,
        tree_working_set_mb=tree_mb,
    )


class MemoryEvaluationTest(unittest.TestCase):
    def test_flat_memory_after_warmup_passes(self):
        # Big warmup allocation from 150 -> 260 MiB in first 2 minutes, then steady around 260 MiB.
        samples = [
            _sample(0, 0.0, 150.0),
            _sample(1, 60.0, 220.0),
            _sample(2, 120.0, 260.0),
            _sample(3, 600.0, 265.0),
            _sample(4, 1200.0, 262.0),
            _sample(5, 1800.0, 264.0),
        ]
        report = soak.evaluate_memory(samples, warmup_s=120.0, max_growth_mb=100.0, max_slope_mb_per_hour=120.0)
        self.assertTrue(report.ok, report.reason)
        self.assertEqual(report.warmup_samples, 2)
        self.assertEqual(report.baseline_mb, 260.0)
        self.assertEqual(report.growth_mb, 4.0)

    def test_steady_leak_exceeding_slope_fails_even_below_max_growth(self):
        # Steady +3 MiB/min = 180 MiB/h over 20 minutes post-warmup (+60 MiB < 100 MiB cap, but slope > 120).
        samples = [_sample(i, i * 60.0, 200.0 + i * 3.0) for i in range(23)]
        report = soak.evaluate_memory(samples, warmup_s=120.0, max_growth_mb=100.0, max_slope_mb_per_hour=120.0)
        self.assertFalse(report.ok)
        self.assertIn("trend", report.reason)
        self.assertAlmostEqual(report.slope_mb_per_hour, 180.0, places=1)

    def test_short_run_noise_does_not_false_fail_on_slope(self):
        # +2 MiB over 10 seconds extrapolates to 720 MiB/h, but net growth is below the 16 MiB floor.
        samples = [_sample(0, 0.0, 200.0), _sample(1, 10.0, 202.0)]
        report = soak.evaluate_memory(samples, warmup_s=0.0, max_growth_mb=100.0, max_slope_mb_per_hour=120.0)
        self.assertTrue(report.ok, report.reason)

    def test_growth_over_limit_fails(self):
        samples = [_sample(0, 0.0, 200.0), _sample(1, 900.0, 320.0)]
        report = soak.evaluate_memory(samples, warmup_s=0.0, max_growth_mb=100.0, max_slope_mb_per_hour=1000.0)
        self.assertFalse(report.ok)
        self.assertIn("grew by 120.00 MiB", report.reason)

    def test_one_sample_after_warmup_is_judged_with_the_warmup(self):
        """Compared with itself, a single sample never grows, whatever leaked."""
        for warmup, judged, left_out in ((60.0, 2, 1), (61.0, 3, 0), (120.0, 3, 0), (121.0, 3, 0)):
            with self.subTest(warmup=warmup):
                samples = [_sample(i, i * 60.0, 200.0 + i * 500.0) for i in range(3)]
                report = soak.evaluate_memory(samples, warmup_s=warmup, max_growth_mb=100.0)
                self.assertFalse(report.ok)
                self.assertEqual((report.evaluated_samples, report.warmup_samples), (judged, left_out))
                self.assertEqual(report.growth_mb, 500.0 * (judged - 1))


class SoakLoopTest(unittest.TestCase):
    def test_samples_cover_the_whole_duration(self):
        for duration, interval, samples in (
                (0.0, 60.0, 1), (1e-9, 60.0, 2), (50.0, 60.0, 2), (60.0, 60.0, 2), (61.0, 60.0, 3),
                (110.0, 60.0, 3), (120.0, 60.0, 3), (1790.0, 60.0, 31), (1800.0, 60.0, 31),
                # Divided as floats these are just below or just above a whole number.
                (0.3, 0.1, 4), (1.0, 0.1, 11), (2.7, 0.3, 10)):
            with self.subTest(duration=duration, interval=interval):
                self.assertEqual(soak.planned_samples(duration, interval), samples)

    def test_process_exit_stops_early_and_fails(self):
        ticks = [0.0]
        responses = [
            soak.ProcessMemory(99, True, 2, 100.0, 110.0, 200.0, 220.0),
            soak.ProcessMemory(99, True, 2, 101.0, 111.0, 201.0, 221.0),
            None,
        ]
        idx = [0]

        def read_proc(pid):
            r = responses[min(idx[0], len(responses) - 1)]
            idx[0] += 1
            return r

        def fake_sleep(s):
            ticks[0] += s

        samples, summary = soak.run_soak(
            pid=99, duration_s=600.0, interval_s=60.0, warmup_s=0.0,
            read_process=read_proc, sleep=fake_sleep, clock=lambda: ticks[0],
        )
        self.assertEqual(len(samples), 3)
        self.assertFalse(summary.ok)
        self.assertFalse(summary.alive)
        self.assertIn("exited", summary.reason)

    def test_overlay_dropping_below_min_alpha_fails(self):
        ticks = [0.0]
        alphas = [1.0, 1.0, 0.0]
        idx = [0]

        def read_ov(keys, min_alpha):
            a = alphas[idx[0]]
            idx[0] += 1
            problem = "" if a >= min_alpha else "below --min-alpha"
            return [{"key": "ASTAROT0", "found": True, "visible": True, "alpha": a, "error": "", "problem": problem}], not problem

        _, summary = soak.run_soak(
            pid=99, duration_s=120.0, interval_s=60.0, warmup_s=0.0,
            overlay_keys=["ASTAROT0"], min_alpha=0.01,
            read_process=lambda pid: soak.ProcessMemory(pid, True, 2, 100.0, 100.0, 200.0, 200.0),
            read_overlays=read_ov,
            sleep=lambda s: ticks.__setitem__(0, ticks[0] + s),
            clock=lambda: ticks[0],
        )
        self.assertFalse(summary.ok)
        self.assertTrue(summary.alive)
        self.assertTrue(summary.memory_ok)
        self.assertFalse(summary.overlay_ok)
        self.assertEqual(summary.overlay_failures, 1)


class OverlayAlphaTest(unittest.TestCase):
    """The command with a stand-in for OpenVR, which hands out alpha as a 32-bit float."""

    def soak(self, *states, min_alpha="0"):
        """One sample per (found, visible, alpha) of the overlay KEY."""
        now = iter(states)

        def states_now(openvr, keys, **options):
            found, visible, alpha = next(now)
            return [overlay.OverlayState("KEY", found, visible, ctypes.c_float(alpha).value)]

        mem = soak.ProcessMemory(42, True, 3, 120.0, 130.0, 250.0, 260.0)
        with mock.patch.object(soak, "sample_process_tree", lambda pid: mem), \
                mock.patch.object(steamvr, "background_client", contextlib.nullcontext), \
                mock.patch.object(overlay, "capture", states_now), mock.patch.object(soak.time, "sleep"):
            code, out, err = _run(["soak", "--pid", "42", "--duration", str(len(states) - 1), "--interval", "1",
                                   "--overlay", "KEY", "--min-alpha", min_alpha])
        *lines, summary = out.splitlines()
        self.assertEqual(len(lines), len(states), err)
        return code, [line.split("; ")[-1] for line in lines], summary

    def test_an_overlay_at_exactly_the_wanted_alpha_passes(self):
        for hundredth in range(101):
            wanted = f"{hundredth / 100}"
            with self.subTest(alpha=wanted):
                code, lines, _ = self.soak((True, True, hundredth / 100), min_alpha=wanted)
                self.assertEqual((code, lines), (output.OK, [f"KEY:ok(a={hundredth / 100:.3f})"]))

    def test_each_line_and_the_summary_say_why_an_overlay_failed(self):
        code, lines, summary = self.soak((True, True, 1.0), (True, True, 0.899), (True, False, 1.0), (False, False, 0.0),
                                         (True, True, 0.5), min_alpha="0.9")
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(lines, ["KEY:ok(a=1.000)", "KEY:below --min-alpha(a=0.899)", "KEY:hidden(a=1.000)",
                                 "KEY:not found(a=0.000)", "KEY:below --min-alpha(a=0.500)"])
        self.assertIn("overlay check failed in 4 of 5 samples "
                      "(KEY below --min-alpha in 2, KEY hidden in 1, KEY not found in 1)", summary)


class SoakCommandTest(unittest.TestCase):
    def test_a_failure_in_the_last_part_of_an_interval_is_seen(self):
        """`--duration 110` with a minute between samples stopped looking after 60 s."""
        def exited(now):
            return None if now >= 90 else soak.ProcessMemory(42, True, 1, 1.0, 1.0, 200.0, 1.0)

        def leaked(now):
            return soak.ProcessMemory(42, True, 1, 1.0, 1.0, 700.0 if now >= 90 else 200.0, 1.0)

        for name, read, alive, memory_ok in (("exit", exited, False, True), ("leak", leaked, True, False)):
            with self.subTest(name):
                ticks, slept = [0.0], []
                with mock.patch.object(soak, "sample_process_tree", lambda pid: read(ticks[0])), \
                        mock.patch.object(soak.time, "monotonic", lambda: ticks[0]), \
                        mock.patch.object(soak.time, "sleep",
                                          lambda s: (slept.append(s), ticks.__setitem__(0, ticks[0] + s))):
                    code, out, _ = _run(["soak", "--pid", "42", "--duration", "110", "--format", "json"])
                record = json.loads(out.splitlines()[-1])
                self.assertEqual((code, record["alive"], record["memory_ok"]), (output.NOT_MET, alive, memory_ok))
                self.assertEqual((record["elapsed_s"], slept), (120.0, [60.0, 60.0]))

    def test_a_leak_in_a_run_as_long_as_the_default_warmup_fails(self):
        ticks, leak = [0.0], iter(range(200, 9000, 500))
        with mock.patch.object(app_core, "running_pid", lambda name: 42), \
                mock.patch.object(soak, "sample_process_tree",
                                  lambda pid: soak.ProcessMemory(pid, True, 1, 1.0, 1.0, float(next(leak)), 1.0)), \
                mock.patch.object(soak.time, "monotonic", lambda: ticks[0]), \
                mock.patch.object(soak.time, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + s)):
            for options, judged, left_out in (((), 3, 0), (("--warmup", "60"), 2, 1)):
                with self.subTest(options=options):
                    code, out, _ = _run(["soak", "--duration", "120", *options, "--format", "json"])
                    record = json.loads(out.splitlines()[-1])
                    self.assertEqual((code, record["memory_ok"]), (output.NOT_MET, False))
                    self.assertEqual((record["evaluated_samples"], record["warmup_samples"]), (judged, left_out))
                    code, out, _ = _run(["soak", "--duration", "120", *options])
                    self.assertEqual(code, output.NOT_MET)
                    self.assertIn(f"memory judged on {judged} of 3 samples", out)

    def test_cli_json_and_csv_pass(self):
        with tempfile.TemporaryDirectory() as root:
            csv_path = Path(root) / "soak.csv"
            mem = soak.ProcessMemory(42, True, 3, 120.0, 130.0, 250.0, 260.0)
            with mock.patch.object(app_core, "running_pid", lambda name: 42), \
                    mock.patch.object(soak, "sample_process_tree", lambda pid: mem), \
                    mock.patch("time.sleep", lambda s: None):
                code, out, _ = _run([
                    "soak", "--duration", "120", "--interval", "60", "--warmup", "0",
                    "--csv", str(csv_path), "--format", "json",
                ])
            self.assertEqual(code, output.OK)
            records = [json.loads(line) for line in out.splitlines()]
            self.assertEqual(records[-1]["source"], "summary")
            self.assertTrue(records[-1]["ok"])
            self.assertEqual(records[-1]["samples"], 3)
            with csv_path.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.reader(stream))
            self.assertEqual(rows[0], soak.CSV_FIELDS)
            self.assertEqual(len(rows), 4)

    def test_not_running_exits_1(self):
        with mock.patch.object(app_core, "running_pid", lambda name: None):
            code, out, _ = _run(["soak", "--duration", "0", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertFalse(json.loads(out)["alive"])

    def test_overlay_requires_steamvr_exit_3(self):
        with mock.patch.object(app_core, "running_pid", lambda name: 42), \
                mock.patch.object(steamvr, "missing_processes", lambda running=None: ["vrserver.exe"]):
            code, out, err = _run(["soak", "--duration", "0", "--overlay", "ASTAROT0"])
        self.assertEqual(code, output.STEAMVR_NOT_RUNNING)
        self.assertEqual(out, "")
        self.assertIn("SteamVR is not running", err)

    def test_nonfinite_options_rejected_before_profile_lookup(self):
        for option in ("--duration", "--interval", "--warmup", "--max-growth-mb", "--max-slope-mb-per-hour"):
            for value in ("nan", "inf"):
                with self.subTest(option=option, value=value):
                    code, out, err = _run(["soak", option, value, "--profile", "missing.toml"])
                    self.assertEqual(code, output.USAGE)
                    self.assertEqual(out, "")
                    self.assertIn(option, err)

    def test_empty_csv_rejected_before_sampling(self):
        mem = soak.ProcessMemory(42, True, 3, 120.0, 130.0, 250.0, 260.0)
        for value in (("", " ", "   ") if host.WINDOWS else ("",)):
            with self.subTest(value=value), \
                    mock.patch.object(soak, "sample_process_tree", return_value=mem) as sample:
                code, out, err = _run(["soak", "--pid", "42", "--duration", "0", "--csv", value])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("--csv", err)
                sample.assert_not_called()

    def test_blank_overlay_key_rejected_before_profile_csv_and_steamvr(self):
        mem = soak.ProcessMemory(42, True, 3, 120.0, 130.0, 250.0, 260.0)
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(soak, "sample_process_tree", lambda pid: mem), \
                mock.patch.object(steamvr, "missing_processes", lambda running=None: ["vrserver.exe"]):
            csv_path = Path(root) / "soak.csv"
            for profile in ("astarot", "missing.toml"):
                for keys in ([""], ["   "], ["ASTAROT0", ""], ["ASTAROT0", "\t"], ["", "ASTAROT0"]):
                    with self.subTest(profile=profile, keys=keys):
                        csv_path.write_bytes(b"previous samples")
                        options = [arg for key in keys for arg in ("--overlay", key)]
                        code, out, err = _run(["soak", "--profile", profile, "--pid", "42", "--duration", "0",
                                               "--csv", str(csv_path), *options])
                        self.assertEqual((code, out, csv_path.read_bytes()), (output.USAGE, "", b"previous samples"))
                        self.assertIn("--overlay", err)

    def test_nonblank_overlay_keys_are_checked_unchanged(self):
        mem = soak.ProcessMemory(42, True, 3, 120.0, 130.0, 250.0, 260.0)

        def sample_overlays(openvr, keys, min_alpha):
            return [{"key": key, "found": True, "visible": True, "alpha": 1.0, "error": "", "problem": ""} for key in keys], True

        with mock.patch.object(soak, "sample_process_tree", lambda pid: mem), \
                mock.patch.object(steamvr, "background_client", contextlib.nullcontext), \
                mock.patch.object(soak, "sample_overlays", sample_overlays):
            code, out, _ = _run(["soak", "--pid", "42", "--duration", "0", "--format", "json",
                                 "--overlay", " ASTAROT0 ", "--overlay", "ASTAROT1"])
        self.assertEqual(code, output.OK)
        sample = json.loads(out.splitlines()[0])
        self.assertEqual([overlay["key"] for overlay in sample["overlays"]], [" ASTAROT0 ", "ASTAROT1"])

    def test_nonpositive_pid_rejected_before_csv_creation(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(soak, "sample_process_tree", lambda pid: None):
            for value in ("0", "-1"):
                with self.subTest(value=value):
                    csv_path = Path(root) / f"soak{value}.csv"
                    code, out, err = _run(["soak", "--pid", value, "--duration", "0", "--csv", str(csv_path)])
                    self.assertEqual((code, out, csv_path.exists()), (output.USAGE, "", False))
                    self.assertIn("--pid", err)

    def test_explicit_pid_needs_no_profile_process(self):
        mem = soak.ProcessMemory(42, True, 1, 100.0, 110.0, 100.0, 110.0)
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(soak, "sample_process_tree", lambda pid: mem if pid == 42 else None):
            profile = Path(root) / "custom.toml"
            for table in ("[app]", "[overlays]"):
                with self.subTest(table=table):
                    profile.write_text(table, encoding="utf-8")
                    code, out, err = _run(["soak", "--profile", str(profile), "--pid", "42",
                                           "--duration", "0", "--format", "json"])
                    self.assertEqual(code, output.OK, err)
                    self.assertEqual(json.loads(out.splitlines()[-1])["pid"], 42)

    def test_smallest_positive_pid_is_sampled(self):
        mem = soak.ProcessMemory(1, True, 1, 100.0, 110.0, 100.0, 110.0)
        with mock.patch.object(soak, "sample_process_tree", lambda pid: mem if pid == 1 else None):
            code, out, _ = _run(["soak", "--pid", "1", "--duration", "0", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertEqual(json.loads(out.splitlines()[-1])["pid"], 1)

    def test_bad_arguments_exit_2(self):
        code, _, err = _run(["soak", "--interval", "0"])
        self.assertEqual(code, output.USAGE)
        self.assertIn("--interval", err)


if __name__ == "__main__":
    unittest.main()
