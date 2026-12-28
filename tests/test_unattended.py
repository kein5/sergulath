"""settings (snapshot and restore) and logs (one timeline), without SteamVR."""

import contextlib
import json
import os
import tempfile
import time
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.commands import logs
from sergulath.core import driver, lock, settings, steamvr
from tests.test_cli import _run


class SettingsTest(unittest.TestCase):
    def test_a_change_is_snapshotted_and_restored_key_by_key(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            path = root / "steamvr.vrsettings"
            path.write_text(json.dumps({"power": {"turnOffScreensTimeout": 300}, "steamvr": {"mirrorViewEye": 0}}))
            done, snapshot = settings.apply({"power.turnOffScreensTimeout": 1800, "steamvr.forcedDriver": "null"},
                                            path, root / "snapshots")
            self.assertEqual(done[0].before, 300)
            self.assertEqual(done[1].before, settings.MISSING)
            data = json.loads(path.read_text())
            self.assertEqual((data["power"]["turnOffScreensTimeout"], data["steamvr"]["forcedDriver"]), (1800, "null"))
            # SteamVR writes other keys meanwhile; restore leaves them.
            data["steamvr"]["mirrorViewEye"] = 1
            path.write_text(json.dumps(data))
            self.assertEqual(settings.pending(root / "snapshots"), [snapshot])
            settings.restore(snapshot)
            data = json.loads(path.read_text())
            self.assertEqual(data["power"]["turnOffScreensTimeout"], 300)
            self.assertNotIn("forcedDriver", data["steamvr"])
            self.assertEqual(data["steamvr"]["mirrorViewEye"], 1)
            self.assertEqual(settings.pending(root / "snapshots"), [])

    def test_values_are_json_or_text(self):
        self.assertIs(settings.parse_value("false"), False)
        self.assertEqual(settings.parse_value("300"), 300)
        self.assertEqual(settings.parse_value("null-driver"), "null-driver")
        self.assertEqual(settings.parse_value('"NaN"'), "NaN")
        self.assertEqual(settings.parse_value("nan"), "nan")
        for key in ("nosection", ".name", "section.", "./devices/x"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                settings.split(key)

    def test_an_app_has_a_section_with_dots_in_its_name(self):
        """SteamVR keeps the settings of one app under its app key; the names under `trackers` are device paths."""
        for section, name in (("power", "turnOffScreensTimeout"), ("steam.app.438100", "DominantHand"),
                              ("system.generated.game.exe", "blockOculusSDK"), ("trackers", "/devices/htc/vive_tracker.v3LHR-1"),
                              ("steam.app.1", "/devices/a.b/c.d")):
            with self.subTest(section=section, name=name):
                self.assertEqual(settings.split(f"{section}.{name}"), (section, name))

    def test_the_settings_of_an_app_are_changed_and_restored(self):
        before = {"steam": {"x": 1}, "steam.app.438100": {"DominantHand": 1}, "steamvr": {"mirrorViewEye": 0}}
        changes = {"steam.app.438100.DominantHand": 2, "steam.app.620980.resolutionScale": 80}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "steamvr.vrsettings"
            path.write_text(json.dumps(before))
            done, snapshot = settings.apply(changes, path, Path(root) / "snapshots")
            self.assertEqual([change.before for change in done], [1, settings.MISSING])
            self.assertEqual(json.loads(path.read_text()), {**before, "steam.app.438100": {"DominantHand": 2},
                                                            "steam.app.620980": {"resolutionScale": 80}})
            settings.restore(snapshot)
            self.assertEqual(json.loads(path.read_text()), before)

    def test_every_key_shown_has_its_value(self):
        data = {"steamvr": {"mirrorViewEye": 0}, "steam.app.438100": {"DominantHand": 1}, "trackers": {"/devices/a.b/c": "TrackerRole_Waist"},
                "odd": {"a.b": None}}
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(settings, "settings_file", return_value=Path(root) / "steamvr.vrsettings"):
            settings.settings_file().write_text(json.dumps(data))
            wanted = [{"key": f"{section}.{name}", "value": value, "present": True} for section, names in data.items() for name, value in names.items()]
            code, out, err = _run(["settings", "show", "--format", "json"])
            self.assertEqual((code, [json.loads(line) for line in out.splitlines()]), (output.OK, wanted), err)
            code, out, err = _run(["settings", "show", *(row["key"] for row in wanted[:3]), "steam.app.1.DominantHand", "--format", "json"])
            self.assertEqual((code, [json.loads(line) for line in out.splitlines()]),
                             (output.OK, [*wanted[:3], {"key": "steam.app.1.DominantHand", "value": None, "present": False}]), err)

    def test_show_rejects_malformed_keys_before_reading_settings(self):
        for bad in ("badkey", ".name", "section.", ""):
            with self.subTest(bad=bad), mock.patch.object(settings, "read") as read:
                code, out, err = _run(["settings", "show", bad])
                self.assertEqual((code, out), (output.USAGE, ""))
                self.assertIn("section.name", err)
                read.assert_not_called()


class SettingsSetCommandTest(unittest.TestCase):
    def _set(self, *pairs):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "steamvr.vrsettings"
            path.write_text("{}")
            with mock.patch.object(lock, "steamvr", return_value=nullcontext()), \
                    mock.patch.object(lock, "reserving", return_value=nullcontext()), \
                    mock.patch.object(steamvr, "running_processes", return_value=["vrserver.exe"]), \
                    mock.patch.object(settings, "settings_file", return_value=path), \
                    mock.patch.object(settings, "SNAPSHOTS", Path(root) / "snapshots"), \
                    mock.patch.object(driver, "quit_steamvr") as stop, \
                    mock.patch.object(driver, "start_steamvr") as start:
                code, out, err = _run(["settings", "set", *pairs, "--restart", "--format", "json"])
            return code, out, err, stop.call_count, start.call_count, json.loads(path.read_text())

    def test_malformed_pairs_are_a_usage_error_before_steamvr_is_stopped(self):
        for pairs, named in (
            (["demo.key"], "demo.key"),
            (["demo.a=1", "demo.key"], "demo.key"),
            (["demo.key", "demo.a=1"], "demo.key"),
            (["bad=1"], "bad"),
            (["demo.a=1", "bad=1"], "bad"),
        ):
            with self.subTest(pairs=pairs):
                code, out, err, stops, starts, data = self._set(*pairs)
                self.assertEqual((code, out, stops, starts, data), (output.USAGE, "", 0, 0, {}), err)
                self.assertIn(repr(named), err)

    def test_a_number_json_does_not_have_is_a_usage_error_before_steamvr_is_stopped(self):
        """Python reads and writes them, but SteamVR's whole settings file would no longer be JSON."""
        for value in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999", "[1, NaN]", '{"a": Infinity}'):
            for pairs in ([f"demo.key={value}"], ["demo.a=1", f"demo.key={value}"]):
                with self.subTest(pairs=pairs):
                    code, out, err, stops, starts, data = self._set(*pairs)
                    self.assertEqual((code, out, stops, starts, data), (output.USAGE, "", 0, 0, {}), err)
                    self.assertIn(f"demo.key: a number must be finite, not {value!r}", err)

    def test_the_value_is_everything_after_the_first_equals_sign(self):
        for pair, value in (("demo.key=", ""), ("demo.key=a=b", "a=b"), ("demo.key=300", 300)):
            with self.subTest(pair=pair):
                code, _, err, stops, starts, data = self._set(pair)
                self.assertEqual((code, stops, starts, data), (output.OK, 1, 1, {"demo": {"key": value}}), err)

    def test_a_setting_of_one_app_goes_into_the_section_steamvr_reads(self):
        code, out, err, _, _, data = self._set("steam.app.438100.DominantHand=1")
        self.assertEqual((code, data), (output.OK, {"steam.app.438100": {"DominantHand": 1}}), err)
        self.assertEqual(json.loads(out)["key"], "steam.app.438100.DominantHand")


class LogsTest(unittest.TestCase):
    def test_steamvr_local_and_app_utc_lines_share_one_clock(self):
        steamvr = logs.parse(["Mon Nov 23 2026 08:05:08.810 [Info] - vrserver startup",
                              "   (continued)"], "vrserver")
        app = logs.parse(["2026-11-22 23:05:09,000 UTC - process - INFO - overlay: started"], "app")
        self.assertEqual(steamvr[0].text, "[Info] - vrserver startup (continued)")
        self.assertEqual(app[0].when.astimezone(timezone.utc).hour, 23)
        merged = logs.merge(app, steamvr)
        self.assertEqual(len(merged), 2)
        self.assertTrue(all(a.when <= b.when for a, b in zip(merged, merged[1:])))

    def test_invalid_utc_date_stays_with_the_previous_app_entry(self):
        lines = logs.parse([
            "2026-02-28 23:59:59,000 UTC first",
            "2026-02-30 00:00:00,000 UTC invalid day",
            "2026-03-01 00:00:01,000 UTC last",
        ], "app")
        self.assertEqual([line.text for line in lines], ["first 2026-02-30 00:00:00,000 UTC invalid day", "last"])

    def test_an_app_may_write_any_iso_time_with_its_zone(self):
        for written, microsecond in (("2026-12-25T10:00:00.123456Z", 123456), ("2026-12-25T10:00:00.123456789Z", 123456),
                                     ("2026-12-25T10:00:00Z", 0), ("2026-12-25 10:00:00 UTC", 0), ("2026-12-25 10:00:00.5 UTC", 500000),
                                     ("2026-12-25T19:00:00.123+09:00", 123000), ("2026-12-25 05:00:00,123 -0500", 123000)):
            with self.subTest(written):
                [line] = logs.parse([f"{written}  INFO app: started", "  at main"], "app")
                self.assertEqual(line.when, datetime(2026, 12, 25, 10, 0, 0, microsecond, timezone.utc))
                self.assertEqual(line.text, "INFO app: started at main")

    def test_a_time_without_its_zone_is_no_time(self):
        for written in ("2026-12-25 10:00:00,123 - app", "2026-12-25T10:00:00.123", "2026-12-25 10:00:00 UTCX", "2026-12-25 10:00:00Zone",
                        "2026-12-25T25:00:00Z", "2026-12-25T10:00:00+99:00"):
            with self.subTest(written):
                self.assertEqual(logs.parse([f"{written} started"], "app"), [])

    def test_invalid_offset_minutes_do_not_start_a_new_log_entry(self):
        for offset in ("+00:60", "-0160", "+1299"):
            with self.subTest(offset=offset):
                raw = f"2026-12-25T12:00:00{offset} invalid"
                self.assertEqual(logs.parse([raw], "app"), [])
                [line] = logs.parse(["2026-12-25T10:59:00+00:59 first", raw], "app")
                self.assertEqual(line.when, datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc))
                self.assertEqual(line.text, f"first {raw}")

    def test_steamvr_microsecond_and_whole_second_timestamps_parse(self):
        lines = logs.parse([
            "Thu Nov 26 2026 13:35:25.844112 [Info] - vrserver 2.18.2 startup with PID=2264, arch=linuxarm64",
            '   "NumVioResets" : 33',
            "Sun Dec  6 2026 06:39:23.695301 [Info] - Read chaperone JSON",
            "Sun Nov 22 2026 09:20:08 [Info] - whole second timestamp",
        ], "vrserver")
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0].when.microsecond, 844112)
        self.assertIn('"NumVioResets" : 33', lines[0].text)
        self.assertEqual((lines[1].when.month, lines[1].when.day, lines[1].when.microsecond), (12, 6, 695301))
        self.assertEqual(lines[2].when.microsecond, 0)
        self.assertEqual(lines[2].text, "[Info] - whole second timestamp")

    def test_steamvr_all_twelve_months_and_invalid_dates(self):
        months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        raw = [f"Mon {name}  5 2026 12:34:56.789 [Info] - month {idx}" for idx, name in enumerate(months, start=1)]
        raw.append("Mon Foo  5 2026 12:34:56.789 [Info] - invalid month")
        raw.append("Mon Feb 30 2026 12:34:56.789 [Info] - invalid day")
        parsed = logs.parse(raw, "vrserver")
        self.assertEqual(len(parsed), 12)
        self.assertEqual([line.when.month for line in parsed], list(range(1, 13)))
        self.assertTrue(all(line.when.microsecond == 789000 for line in parsed))
        # Invalid timestamp lines do not crash and stay attached as continuations.
        self.assertIn("invalid month", parsed[-1].text)
        self.assertIn("invalid day", parsed[-1].text)

    def test_steamvr_month_parsing_is_independent_of_strptime_locale(self):
        class _NoStrptimeDatetime(datetime):
            @classmethod
            def strptime(cls, *args, **kwargs):
                raise AssertionError("SteamVR timestamp parsing must not depend on strptime locale")

        with mock.patch.object(logs, "datetime", _NoStrptimeDatetime):
            parsed = logs.parse([
                "Thu Nov 26 2026 13:35:25.844112 [Info] - ok",
                "Sun Dec  6 2026 06:39:23 [Info] - whole",
            ], "vrserver")
        self.assertEqual(len(parsed), 2)
        self.assertEqual((parsed[0].when.month, parsed[0].when.day, parsed[0].when.microsecond), (11, 26, 844112))
        self.assertEqual((parsed[1].when.month, parsed[1].when.day, parsed[1].when.microsecond), (12, 6, 0))

    def test_many_lines_in_a_row_without_a_time_stay_with_their_line_and_take_no_minutes(self):
        dump = [f"  at frame {i} " + "x" * 60 for i in range(150_000)]
        started = time.monotonic()
        lines = logs.parse(["Mon Nov 23 2026 08:05:08.810 [Error] - dump follows", *dump, "",
                            "Mon Nov 23 2026 08:05:10.000 [Info] - end", "  of the log"], "vrserver")
        self.assertLess(time.monotonic() - started, 5)  # joined one by one, these took 20 s and more
        self.assertEqual([line.text for line in lines],
                         [" ".join(["[Error] - dump follows", *map(str.strip, dump)]), "[Info] - end of the log"])


@unittest.skipUnless(hasattr(time, "tzset"), "the time zone of a process can be set on Linux only")
class LogsDaylightSavingTest(unittest.TestCase):
    """New York's rules: UTC-4 until 2026-11-01 06:00 UTC, when 02:00 becomes 01:00 again, then UTC-5."""

    def setUp(self):
        self.addCleanup(time.tzset)  # runs after the variable is back
        self.enterContext(mock.patch.dict(os.environ, {"TZ": "EST5EDT,M3.2.0,M11.1.0"}))
        time.tzset()

    def _read_at(self, now, *raw):
        with self._clock(now):
            return [line.when.isoformat() for line in logs.parse(raw, "log")]

    def _clock(self, now):
        moment = datetime.fromisoformat(now).replace(tzinfo=timezone.utc).timestamp()

        class _Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromtimestamp(moment, tz)  # as in the command: Python 3.11 forgets a subclass's `fold`

        return mock.patch.object(logs, "datetime", _Clock)

    def test_a_line_from_before_the_clocks_changed_keeps_the_offset_of_its_day(self):
        self.assertEqual(self._read_at("2026-12-24 03:00", "Thu Oct 15 2026 10:00:00 [Info] - server"), ["2026-10-15T10:00:00-04:00"])
        self.assertEqual(self._read_at("2026-12-24 03:00", "2026-10-15 14:00:00,000 UTC app"), ["2026-10-15T10:00:00-04:00"])
        self.assertEqual(self._read_at("2026-07-24 03:00", "Thu Jan 15 2026 09:00:00 [Info] - server"), ["2026-01-15T09:00:00-05:00"])

    def test_the_hour_that_comes_twice_is_told_apart_by_the_order_of_the_lines(self):
        written = [f"Sun Nov 01 2026 {clock} [Info] - server" for clock in ("00:30:00", "01:20:00", "01:50:00", "01:10:00", "01:34:00", "02:10:00")]
        self.assertEqual(self._read_at("2026-11-02 12:00", *written), [
            "2026-11-01T00:30:00-04:00", "2026-11-01T01:20:00-04:00", "2026-11-01T01:50:00-04:00",
            "2026-11-01T01:10:00-05:00", "2026-11-01T01:34:00-05:00", "2026-11-01T02:10:00-05:00"])

    def test_in_the_hour_that_comes_twice_no_line_is_from_the_future(self):
        line = "Sun Nov 01 2026 01:30:00 [Info] - server"
        self.assertEqual(self._read_at("2026-11-01 05:35", line), ["2026-11-01T01:30:00-04:00"])
        self.assertEqual(self._read_at("2026-11-01 06:35", line), ["2026-11-01T01:30:00-05:00"])

    def test_a_line_written_in_utc_is_in_no_doubt_in_the_hour_that_comes_twice(self):
        self.assertEqual(self._read_at("2026-11-02 12:00", "2026-11-01 05:30:00,000 UTC app"), ["2026-11-01T01:30:00-04:00"])

    def test_lines_slightly_out_of_order_stay_in_the_same_hour(self):
        written = [f"Sun Nov 01 2026 01:30:00.{part} [Info] - server" for part in ("200", "100")]
        self.assertEqual(self._read_at("2026-11-01 06:35", *written), ["2026-11-01T01:30:00.200000-05:00", "2026-11-01T01:30:00.100000-05:00"])


    def test_a_log_moved_aside_ends_before_the_new_one_begins(self):
        with tempfile.TemporaryDirectory() as folder, self._clock("2026-11-02 12:00"):
            for name, clocks in (("vrserver.previous.txt", ("01:20:00", "01:50:00")), ("vrserver.txt", ("01:10:00", "02:10:00"))):
                Path(folder, name).write_text("".join(f"Sun Nov 01 2026 {clock} [Info] - server\n" for clock in clocks), encoding="utf-8")
            lines = logs._read(Path(folder, "vrserver.txt"), None, "vrserver")
        self.assertEqual([line.when.isoformat()[11:] for line in lines],
                         ["01:20:00-04:00", "01:50:00-04:00", "01:10:00-05:00", "02:10:00-05:00"])


class UnreadableTimesTest(unittest.TestCase):
    def logs(self, text, *options):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, profile = folder / "app.log", folder / "app.toml"
        log.write_text(text, encoding="utf-8")
        profile.write_text(f"[app]\nlog = {json.dumps(str(log))}\n", encoding="utf-8")
        return *_run(["logs", "--profile", str(profile), "--source", "app", *options]), str(log)

    def test_a_log_of_which_no_line_can_be_placed_is_named(self):
        for text in ("2026-12-25 10:00:00,123 - app - INFO - started\n", "started\nready\n"):
            for options in ((), ("--minutes", "0")):
                with self.subTest(text=text, options=options):
                    code, out, err, log = self.logs(text, *options)
                    self.assertEqual((code, out), (output.NOT_MET, ""))
                    self.assertIn(log, err)
                    self.assertIn("2026-12-25T10:00:00.123Z", err)

    def test_a_log_that_says_nothing_or_is_only_old_is_not(self):
        for text in ("", "\n\n", "2020-01-01T00:00:00Z started\n  at main\n"):
            with self.subTest(text):
                code, out, err, _ = self.logs(text)
                self.assertEqual((code, out, err), (output.NOT_MET, "", ""))


class LogCommandTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(logs.steamvr_status, "steam_logs_folder", return_value=self.root))

    def test_steamvr_only_logs_ignore_missing_app_profile(self):
        (self.root / "vrserver.txt").write_bytes(b"Mon Nov 23 2026 08:05:08 [Info] - Ready\n")
        code, out, err = _run(["logs", "--source", "vrserver", "--minutes", "0",
                               "--profile", str(self.root / "missing.toml")])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Ready", out)

    def test_non_table_app_reports_usage_only_when_the_app_log_is_requested(self):
        (self.root / "vrserver.txt").write_bytes(b"Mon Nov 23 2026 08:05:08 [Info] - Ready\n")
        profile = self.root / "profile.toml"
        for text, source, expected in (
            ("app = 3", "app", 2),
            ("app = []", "app", 2),
            ("app = false", "app", 2),
            ("[other]", "app", 1),
            ("app = 3", "vrserver", 0),
        ):
            with self.subTest(profile=text, source=source):
                profile.write_text(text)
                code, out, err = _run(["logs", "--profile", str(profile), "--source", source, "--minutes", "0"])
                self.assertEqual(code, expected, err)
                self.assertEqual("Ready" in out, source == "vrserver")
                self.assertEqual("[app]" in err, expected == 2)

    def test_invalid_minutes_report_usage_without_printing_logs(self):
        (self.root / "vrserver.txt").write_bytes(b"Mon Nov 23 2026 08:05:08 [Info] - Ready\n")
        for value in ("-1", "nan", "inf", "1e20"):
            with self.subTest(minutes=value):
                code, out, err = _run(["logs", "--minutes", value])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--minutes", err)

    def test_a_blank_grep_is_a_usage_error_because_every_line_has_it(self):
        (self.root / "vrserver.txt").write_bytes(b"Mon Nov 23 2026 08:05:08 [Info] - Ready\n")
        for text in ("", " ", "\t"):
            with self.subTest(grep=text):
                code, out, err = _run(["logs", "--source", "vrserver", "--minutes", "0", "--grep", text])
                self.assertEqual((code, out), (2, ""))
                self.assertIn("--grep", err)
        code, out, err = _run(["logs", "--source", "vrserver", "--minutes", "0", "--grep", "- ready"])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Ready", out)

    def test_non_string_app_log_is_a_usage_error(self):
        profile = self.root / "profile.toml"
        for value in ("3", "false", '["main.log"]'):
            with self.subTest(log=value):
                profile.write_text(f"[app]\nlog = {value}\n", encoding="utf-8")
                code, out, err = _run(["logs", "--source", "app", "--minutes", "0", "--profile", str(profile)])
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("app.log", err)

    def test_grep_filters_merged_records_without_case_sensitivity(self):
        (self.root / "vrserver.txt").write_bytes(b"Mon Nov 23 2026 08:05:08 [Info] - Ready\xff\n")
        (self.root / "vrcompositor.txt").write_bytes(b"Mon Nov 23 2026 08:05:09 [Info] - ignored\n")
        with mock.patch.object(logs.profiles, "load", return_value={}):
            code, out, _ = _run(["logs", "--minutes", "0", "--grep", "READY", "--format", "json"])
        self.assertEqual(code, 0)
        record = json.loads(out)
        self.assertEqual(record["source"], "vrserver")
        self.assertIn("Ready\ufffd", record["text"])

    def test_grep_matches_unicode_case_variants_and_keeps_the_original_text(self):
        (self.root / "vrserver.txt").write_text(
            "Mon Nov 23 2026 08:05:08 Stra\u00dfe\n"
            "Mon Nov 23 2026 08:05:09 STRASSE\n"
            "Mon Nov 23 2026 08:05:10 ignored\n", encoding="utf-8")
        for text in ("STRASSE", "stra\u00dfe"):
            with self.subTest(grep=text):
                code, out, _ = _run(["logs", "--source", "vrserver", "--minutes", "0",
                                     "--grep", text, "--format", "json"])
                self.assertEqual(code, 0)
                self.assertEqual([json.loads(line)["text"] for line in out.splitlines()], ["Stra\u00dfe", "STRASSE"])

    def test_leading_utf8_bom_keeps_the_first_record(self):
        (self.root / "vrserver.txt").write_text(
            "Mon Nov 23 2026 08:05:08 first\n"
            "Mon Nov 23 2026 08:05:09 second\n", encoding="utf-8-sig")
        code, out, _ = _run(["logs", "--source", "vrserver", "--minutes", "0", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(line)["text"] for line in out.splitlines()], ["first", "second"])

    def test_a_large_log_is_read_back_to_the_start_of_the_requested_period(self):
        now = datetime.now().astimezone(timezone.utc)

        def line(hours_ago, text):
            return f"{now - timedelta(hours=hours_ago):%Y-%m-%d %H:%M:%S},000 UTC {text}\n"

        filler = "".join(line(1, "filler " + "x" * 1000) for _ in range(9000))
        (self.root / "vrserver.txt").write_text(line(9, "oldest") + line(3, "early") + filler + line(0.1, "late"),
                                                encoding="utf-8")
        self.assertGreater((self.root / "vrserver.txt").stat().st_size, 8 * 1024 * 1024)
        for minutes, expected in (("0", ["oldest", "early", "late"]), ("240", ["early", "late"]), ("30", ["late"])):
            with self.subTest(minutes=minutes):
                code, out, err = _run(["logs", "--source", "vrserver", "--minutes", minutes, "--format", "json"])
                self.assertEqual((code, err), (0, ""))
                texts = [json.loads(record)["text"] for record in out.splitlines()]
                self.assertEqual([text for text in texts if not text.startswith("filler")], expected)

    def test_the_log_that_steamvr_moved_aside_at_a_start_belongs_to_the_timeline(self):
        def write(name, *lines):
            now = datetime.now().astimezone(timezone.utc)
            (self.root / name).write_text("".join(f"{now - timedelta(minutes=ago):%Y-%m-%d %H:%M:%S},000 UTC {text}\n" for ago, text in lines),
                                          encoding="utf-8")

        for name in ("vrserver", "vrcompositor"):
            write(f"{name}.previous.txt", (300, "old"), (12, "crash"))
            for current, expected in (
                ([(9, "start"), (1, "ready")], {"0": ["old", "crash", "start", "ready"], "20": ["crash", "start", "ready"],
                                                "10": ["start", "ready"], "5": ["ready"]}),
                ([], {"0": ["old", "crash"], "20": ["crash"], "10": []}),
            ):
                write(f"{name}.txt", *current)
                for minutes, texts in expected.items():
                    with self.subTest(name=name, current=len(current), minutes=minutes):
                        code, out, err = _run(["logs", "--source", name, "--minutes", minutes, "--format", "json"])
                        self.assertEqual((code, err), (0 if texts else 1, ""))
                        self.assertEqual([(r["source"], r["text"]) for r in map(json.loads, out.splitlines())], [(name, t) for t in texts])

    def test_a_large_log_moved_aside_is_read_back_only_as_far_as_needed(self):
        now = datetime.now().astimezone(timezone.utc)

        def line(minutes_ago, text):
            return f"{now - timedelta(minutes=minutes_ago):%Y-%m-%d %H:%M:%S},000 UTC {text}\n"

        (self.root / "vrserver.previous.txt").write_text(
            line(400, "oldest") + "".join(line(300, "filler " + "x" * 1000) for _ in range(9000)) + line(12, "crash"), encoding="utf-8")
        (self.root / "vrserver.txt").write_text(line(9, "start"), encoding="utf-8")
        with mock.patch.object(logs, "parse", side_effect=logs.parse) as parse:
            code, out, _ = _run(["logs", "--source", "vrserver", "--minutes", "20", "--format", "json"])
        self.assertEqual((code, [json.loads(record)["text"] for record in out.splitlines()]), (0, ["crash", "start"]))
        self.assertLess(max(len(call.args[0]) for call in parse.call_args_list), 9000)

    def test_a_file_beside_the_apps_log_is_not_read(self):
        (self.root / "app.txt").write_bytes(b"2026-11-22 23:05:09,000 UTC started\n")
        (self.root / "app.previous.txt").write_bytes(b"2026-11-22 22:05:09,000 UTC something else\n")
        with mock.patch.object(logs.profiles, "load", return_value={"app": {"log": str(self.root / "app.txt")}}):
            code, out, _ = _run(["logs", "--source", "app", "--minutes", "0"])
        self.assertEqual((code, len(out.splitlines())), (0, 1), out)

    def test_missing_primary_app_log_uses_legacy_path(self):
        profile = {"app": {"log": "new", "legacy_log": ["older", "legacy"]}}
        (self.root / "legacy").write_bytes(b"2026-11-22 23:05:09,000 UTC - process - INFO - started\n")
        with mock.patch.object(logs.profiles, "load", return_value=profile), \
                mock.patch.object(logs.host, "expand_path", side_effect=lambda name: self.root / name):
            code, out, _ = _run(["logs", "--source", "app", "--minutes", "0"])
        self.assertEqual(code, 0)
        self.assertIn("started", out)

    def test_malformed_legacy_log_is_a_usage_error_when_the_fallback_is_needed(self):
        profile = self.root / "profile.toml"
        (self.root / "o").write_bytes(b"2026-11-22 23:05:09,000 UTC unrelated\n")
        (self.root / "old.log").write_bytes(b"2026-11-22 23:05:09,000 UTC legacy\n")

        def run(legacy_log):
            profile.write_text(f'[app]\nlog = "new.log"\nlegacy_log = {legacy_log}\n', encoding="utf-8")
            with contextlib.chdir(self.root):
                return _run(["logs", "--source", "app", "--minutes", "0", "--profile", str(profile)])

        for legacy_log in ('"old.log"', "[1]", '["old.log", 1]', "1"):
            with self.subTest(legacy_log=legacy_log):
                code, out, err = run(legacy_log)
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn("app.legacy_log", err)
        code, out, err = run('["old.log"]')
        self.assertEqual((code, err), (output.OK, ""))
        self.assertIn("legacy", out)
        (self.root / "new.log").write_bytes(b"2026-11-22 23:05:09,000 UTC primary\n")
        code, out, err = run('"old.log"')
        self.assertEqual((code, err), (output.OK, ""))
        self.assertIn("primary", out)

    def test_missing_source_has_no_output_and_reports_unmet(self):
        code, out, err = _run(["logs", "--source", "vrserver"])
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no vrserver log", err)


if __name__ == "__main__":
    unittest.main()
