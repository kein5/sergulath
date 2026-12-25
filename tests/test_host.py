"""Linux support: the process list from /proc, Steam's folders, and Windows-only features that
end with a clear "not available" instead of a traceback. Runs on Windows and Linux alike."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sergulath import cli, output
from sergulath.core import driver, host, settings, soak, steamvr, steamvr_status, suite


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def _fake_proc(root: Path, pid: int, comm: str, ppid: int = 1, cmdline: bytes = b"", status: str = "",
               rollup: str | None = None) -> None:
    folder = root / str(pid)
    folder.mkdir(parents=True)
    (folder / "comm").write_text(comm + "\n")
    (folder / "cmdline").write_bytes(cmdline)
    (folder / "stat").write_text(f"{pid} ({comm}) S {ppid} {pid} {pid} 0 -1 4194560\n")
    (folder / "status").write_text(status or f"Name:\t{comm}\nState:\tS (sleeping)\nVmRSS:\t    2048 kB\n")
    if rollup is not None:
        (folder / "smaps_rollup").write_text(rollup)


class ProcessTableTest(unittest.TestCase):
    def test_names_keep_the_windows_spelling(self):
        self.assertEqual(host.normalize("vrserver"), "vrserver.exe")
        self.assertEqual(host.normalize("VRServer.EXE"), "vrserver.exe")

    def test_proc_table_reads_argv0_then_comm(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            # /proc/PID/exe is a link only the kernel makes; without it argv[0] names the program.
            _fake_proc(root, 100, "vrserver", cmdline=b"/home/u/.steam/steam/steamapps/common/SteamVR/bin/linux64/vrserver\0--keepalive\0")
            _fake_proc(root, 101, "vrcompositor")
            (root / "self").mkdir()  # not a pid
            table = sorted(host._proc_table(root))
        self.assertEqual(table, [("vrcompositor.exe", 101), ("vrserver.exe", 100)])

    def test_zombie_compositor_does_not_complete_startup(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            _fake_proc(root, 100, "vrserver")
            _fake_proc(root, 101, "vrcompositor")
            (root / "101" / "stat").write_text("101 (vrcompositor) Z 1 101 101")
            running = {name for name, _ in host._proc_table(root)}
            self.assertEqual(steamvr.missing_processes(running), ["vrcompositor.exe"])

    def test_tree_follows_parents_even_with_spaces_in_names(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            _fake_proc(root, 10, "astarot", ppid=1)
            _fake_proc(root, 11, "Web Content (x)", ppid=10)
            _fake_proc(root, 12, "python3", ppid=11)
            _fake_proc(root, 20, "other", ppid=1)
            parents = host.parent_map(root)
        self.assertEqual(parents[11], 10)
        self.assertEqual(host.tree(10, parents), [10, 11, 12])
        self.assertEqual(host.tree(99, parents), [])

    def test_malformed_proc_stat_is_ignored_without_raising(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            for pid, content in (
                (10, "10 42\n"),                    # missing ')'
                (11, ""),                           # empty stat
                (12, "12 (prog) S\n"),              # truncated before ppid/pgrp
                (13, "13 (prog) S 1 notanint\n"),   # non-numeric pgrp
                (14, "14 (dead) x 1 500\n"),        # dead state
                (15, "15 (zombie) Z 1 500\n"),      # zombie state
                (16, "16 (exiting) X 1 500\n"),     # exiting state
                (17, "17 (Web (x)) S 10 500\n"),    # valid running process in group 500
                (18, "18 (other) S 10 501\n"),      # valid running process in another group
            ):
                folder = root / str(pid)
                folder.mkdir()
                (folder / "stat").write_text(content, encoding="utf-8")

            self.assertEqual(host.linux_process_state(root / "10"), (None, None))
            self.assertEqual(host.linux_process_state(root / "11"), (None, None))
            self.assertEqual(host.linux_process_state(root / "12"), ("S", None))

            parents = host.parent_map(root)
            self.assertNotIn(10, parents)
            self.assertNotIn(11, parents)
            self.assertNotIn(12, parents)
            self.assertEqual(parents[13], 1)
            self.assertEqual(parents[17], 10)

            self.assertEqual(
                host._running_in(500, [10, 11, 12, 13, 14, 15, 16, 17, 18, 99], root=root),
                [17],
            )

    def test_status_uses_the_shared_process_table(self):
        with mock.patch.object(host, "process_table", lambda: [("vrserver.exe", 5), ("vrcompositor.exe", 6)]):
            pids = steamvr_status.process_pids()
        self.assertEqual(pids["vrserver.exe"], 5)
        self.assertIsNone(pids["vrmonitor.exe"])

    def test_linux_steam_folders(self):
        roots = host.linux_steam_roots(Path("/home/u"))
        self.assertEqual(roots[0], Path("/home/u/.steam/steam"))
        self.assertIn(Path("/home/u/.var/app/com.valvesoftware.Steam/.local/share/Steam"), roots)


@unittest.skipUnless(sys.platform == "win32", "Windows' own list of processes")
class WindowsProcessTableTest(unittest.TestCase):
    def test_a_program_is_found_by_its_name_whatever_letters_it_has(self):
        # The code page of a console program's output lacks one name or the other on every Windows.
        for name in ("sergulath-Müller.exe", "sergulath-日本語.exe"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                program = Path(folder) / name
                shutil.copy(Path(os.environ["SystemRoot"], "System32", "PING.EXE"), program)
                running = subprocess.Popen([str(program), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
                try:
                    self.assertEqual(host.pids(name), [running.pid])
                    self.assertIn(os.getpid(), [pid for _, pid in host.process_table()])
                finally:
                    running.kill()
                    running.wait()

    def test_no_other_program_is_started_for_the_list(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started a program")):
            self.assertIn(os.getpid(), host.pids(Path(sys.executable).name))


class LinuxMemoryTest(unittest.TestCase):
    def test_private_and_resident_bytes(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            _fake_proc(root, 7, "astarot", rollup="Rss:  4096 kB\nPrivate_Clean:  100 kB\nPrivate_Dirty:  900 kB\nSwap:  24 kB\n")
            self.assertEqual(soak._linux_memory_bytes(7, root), (1024 * 1024, 2048 * 1024))

    def test_without_smaps_rollup_falls_back_to_status(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            _fake_proc(root, 8, "x", status="State:\tS\nVmRSS:\t 300 kB\nRssAnon:\t 200 kB\nVmSwap:\t 56 kB\n")
            self.assertEqual(soak._linux_memory_bytes(8, root), (256 * 1024, 300 * 1024))

    def test_a_zombie_or_missing_process_has_no_memory(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            _fake_proc(root, 9, "x", status="State:\tZ (zombie)\n")
            self.assertIsNone(soak._linux_memory_bytes(9, root))
            self.assertIsNone(soak._linux_memory_bytes(404, root))


@mock.patch.object(host, "WINDOWS", False)
class UnsupportedSystemTest(unittest.TestCase):
    """What a user of a system that is neither Windows nor Linux sees for the parts that need one
    of them: exit 1, one line, JSON status unsupported, and nothing changed or run. Simulated by
    clearing both flags, so it runs (and refuses before any side effect) on Windows and Linux."""

    def setUp(self):
        patcher = mock.patch.multiple(host, WINDOWS=False, LINUX=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_audio_says_unsupported_in_json(self):
        code, out, err = _run(["audio", "devices", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        record = json.loads(out)
        self.assertEqual((record["source"], record["status"]), ("audio", "unsupported"))
        self.assertIn("unsupported_on", record)
        self.assertIn("not available", err)
        self.assertIn("WASAPI", err)

    def test_text_format_prints_nothing_on_stdout(self):
        code, out, err = _run(["app", "press", "Start"])
        self.assertEqual(code, output.NOT_MET)
        self.assertEqual(out, "")
        self.assertIn("UI Automation", err)

    def test_view_open_changes_nothing_before_saying_so(self):
        with mock.patch.object(settings, "apply", side_effect=AssertionError("no change expected")), \
                mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, _, err = _run(["view", "open"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("view open", err)

    def test_hmd_with_driver_stops_before_steamvr_quits(self):
        with mock.patch.object(settings, "latest_snapshot", lambda label="": None), \
                mock.patch.object(driver, "quit_steamvr", side_effect=AssertionError("SteamVR must not stop")):
            code, _, err = _run(["hmd", "on", "--with-driver"])
        self.assertEqual(code, output.NOT_MET)
        self.assertIn("virtual controller driver", err)

    def test_controller_and_driver(self):
        never = AssertionError("nothing may run")
        with mock.patch("subprocess.run", side_effect=never), mock.patch("subprocess.Popen", side_effect=never):
            for argv in (["controller", "connect", "--hand", "left"], ["driver", "register"], ["driver", "build"],
                         ["overlay", "press", "--overlay", "ASTAROT3", "--at", "0.5", "0.5"],
                         ["caption", "sample", "start"], ["upgrade", "check", "--work-dir", "unused"]):
                with self.subTest(argv=argv):
                    code, _, err = _run(argv)
                    self.assertEqual(code, output.NOT_MET)
                    self.assertIn("not available", err)

    def test_read_only_dashboard_status_is_not_refused(self):
        with mock.patch("sergulath.core.steamvr.missing_processes", lambda running=None: ["vrserver.exe"]):
            code, _, _ = _run(["controller", "dashboard", "status"])
        self.assertEqual(code, output.STEAMVR_NOT_RUNNING)


class LinuxPortTest(unittest.TestCase):
    """The Linux side of the parts that used to be Windows only, without SteamVR, a desktop or a
    sound server: what is staged where, what is read from pactl, X pixels, profiles and paths."""

    def test_the_driver_is_staged_for_this_system(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            target, stage = root / "target", root / "stage" / driver.NAME

            def cargo(command, check=True, env=None, **kw):
                self.assertIn("--lib", command)
                built = Path(env["CARGO_TARGET_DIR"]) / "release" / driver.CARGO_OUTPUT
                built.parent.mkdir(parents=True)
                built.write_bytes(b"library")

            with mock.patch.object(driver, "STAGE", stage), mock.patch("subprocess.run", cargo), \
                    mock.patch.object(driver, "steamvr_holds", lambda folder: False):
                folder = driver.build(target_dir=target)
            staged = driver.binary(folder)
            self.assertEqual(staged.parent.name, "win64" if host.WINDOWS else (steamvr._linux_arch_dir() or "linux64"))
            self.assertEqual(staged.name, "driver_sergulath.dll" if host.WINDOWS else "driver_sergulath.so")
            self.assertEqual(staged.read_bytes(), b"library")
            self.assertTrue((folder / "driver.vrdrivermanifest").is_file())

    @unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc/PID/maps")
    def test_a_loaded_library_is_seen_in_the_process_maps(self):
        import os

        libc = next(line.split()[-1] for line in Path("/proc/self/maps").read_text().splitlines()
                    if "libc" in line and line.split()[-1].startswith("/"))
        self.assertTrue(host.maps_file(os.getpid(), Path(libc)))
        self.assertFalse(host.maps_file(os.getpid(), Path("/nonexistent/driver_sergulath.so")))

    def test_pactl_sinks_are_read_through_their_monitors_and_sources_are_inputs(self):
        from sergulath.core import audio

        sinks = [{"index": 43, "name": "vrct.managed.tts", "description": "VRCT Managed TTS Input",
                  "sample_specification": "float32le 1ch 48000Hz", "monitor_source": "vrct.managed.tts.monitor"}]
        sources = [{"index": 43, "name": "vrct.managed.tts.monitor", "description": "Monitor of VRCT Managed TTS Input",
                    "sample_specification": "float32le 1ch 48000Hz", "properties": {"device.class": "monitor"}},
                   {"index": 40, "name": "vrct.managed.source", "description": "VRCT Managed Virtual Microphone",
                    "sample_specification": "s16le 2ch 44100Hz", "properties": {"device.class": "virtual"}}]
        found = audio.pulse_devices(sinks, sources)
        self.assertEqual([(d.kind, d.name, d.source, d.channels, d.rate) for d in found],
                         [("output", "VRCT Managed TTS Input", "vrct.managed.tts.monitor", 1, 48000),
                          ("input", "VRCT Managed Virtual Microphone", "vrct.managed.source", 2, 44100)])
        self.assertEqual(audio.find("vrct.managed.tts", found=found).source, "vrct.managed.tts.monitor")
        with self.assertRaises(PermissionError):  # a recording device is microphone use
            audio.find("Virtual Microphone", found=found)
        self.assertEqual(audio.find("Virtual Microphone", allow_input=True, found=found).kind, "input")
        self.assertNotIn("source", audio.Device(1, "CABLE Input", "output", 2, 48000).to_dict(),
                         "Windows records keep their fields")

    @unittest.skipIf(sys.platform == "win32", "a shell-script stand-in for parec")
    def test_parec_audio_is_measured_from_its_first_data(self):
        import stat
        from sergulath.core import audio

        with tempfile.TemporaryDirectory() as root:
            fake = Path(root) / "parec"
            # 0.5 s of a loud square wave, then silence, for 48 kHz mono 16-bit, until stopped.
            fake.write_text("#!/usr/bin/env python3\nimport sys, time\nout = sys.stdout.buffer\n"
                            "out.write((b'\\x00\\x40' * 48 + b'\\x00\\xc0' * 48) * 250)\n"
                            "while True:\n    out.write(b'\\x00' * 1920); out.flush(); time.sleep(0.02)\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            device = audio.Device(1, "probe", "output", 1, 48000, "probe.monitor", "probe")
            started = []
            with mock.patch.object(audio, "_pulse_tool", lambda name: str(fake)), \
                    mock.patch.object(audio.host, "WINDOWS", False), mock.patch.object(audio.host, "LINUX", True):
                level = audio.check(device, 1.0, during=lambda: started.append(True))
        self.assertEqual(started, [True])
        self.assertTrue(level.sound)
        self.assertEqual(level.active_ms, 500)

    def test_x_pixels_become_rgba(self):
        from sergulath.core import window_capture

        # Two pixels on a row padded to 12 bytes: blue-green-red-x in memory on a little-endian server.
        data = bytes([0x30, 0x20, 0x10, 0x00, 0xc0, 0xb0, 0xa0, 0x00, 0xee, 0xee, 0xee, 0xee]) * 2
        rgba = window_capture.bgrx_to_rgba(data, 2, 2, 12)
        self.assertEqual(rgba, bytes([0x10, 0x20, 0x30, 0xff, 0xa0, 0xb0, 0xc0, 0xff]) * 2)

    def test_profile_tables_take_the_systems_values(self):
        from sergulath import profiles

        raw = {"app": {"exe": "C:\\a.exe", "process": "a.exe", "other_windows": {"settings": "S"},
                       "linux": {"exe": "/opt/a/a"}, "windows": {"note": "w"}}, "name": "A"}
        linux, windows = profiles.for_platform(raw, "linux"), profiles.for_platform(raw, "windows")
        self.assertEqual((linux["app"]["exe"], linux["app"]["process"], linux["app"]["other_windows"]),
                         ("/opt/a/a", "a.exe", {"settings": "S"}))
        self.assertNotIn("linux", linux["app"])
        self.assertEqual((windows["app"]["exe"], windows["app"]["note"]), ("C:\\a.exe", "w"))
        self.assertNotIn("windows", windows["app"])

    @unittest.skipIf(sys.platform == "win32", "XDG folders are Linux's")
    def test_profile_paths_fill_in_xdg_folders_with_their_defaults(self):
        with mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": ""}), mock.patch.object(Path, "home", lambda: Path("/h")):
            self.assertEqual(host.expand_path("${XDG_CONFIG_HOME}/astarot/logs/process.log"),
                             Path("/h/.config/astarot/logs/process.log"))
        with mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": "/x"}):
            self.assertEqual(host.expand_path("$XDG_CONFIG_HOME/astarot"), Path("/x/astarot"))

    def test_an_app_started_for_a_check_has_its_own_folders_and_its_accessibility(self):
        from sergulath.core import app

        env = app.isolated_env(Path("checks") / "s")
        self.assertEqual(env["ASTAROT_DATA_DIR"], str((Path("checks") / "s" / "data").resolve()))
        self.assertEqual(env["VRCT_CONFIG_DIR"], env["ASTAROT_CONFIG_DIR"])
        with mock.patch.object(host, "LINUX", True):
            self.assertNotIn("NO_AT_BRIDGE", app.launch_env({"NO_AT_BRIDGE": "1", "A": "b"}))
        with mock.patch.object(host, "LINUX", False):
            self.assertEqual(app.launch_env({"NO_AT_BRIDGE": "1"})["NO_AT_BRIDGE"], "1")

    def test_linux_presses_go_through_atspi_with_the_same_request(self):
        from sergulath.core import uia

        seen = {}

        def fake_run(command, env=None, timeout=None, **kw):
            import base64

            seen["request"] = json.loads(base64.b64decode(env["SERGULATH_UIA"]))
            seen["timeout"] = timeout

            class Done:
                returncode, stderr = 0, ""
                stdout = json.dumps({"ok": True, "steps": [{"name": "Go", "ok": True, "done": "invoke", "window": "main"}]})
            return Done()

        with mock.patch.multiple(host, WINDOWS=False, LINUX=True), mock.patch.object(uia, "atspi_python", lambda: "py"), \
                mock.patch("subprocess.run", fake_run):
            result = uia.press(42, [{"title": "App", "role": "main"}], [uia.Step("Go", timeout=2, settle_ms=0)])
        self.assertTrue(result["ok"])
        self.assertEqual(seen["request"]["pid"], 42)
        self.assertEqual(seen["request"]["steps"][0]["name"], "Go")
        self.assertGreaterEqual(seen["timeout"], 2)


class SuiteCountsOsUnsupportedApartTest(unittest.TestCase):
    def test_a_step_reporting_unsupported_on_is_unsupported_without_unsupported_when(self):
        record = {"source": "audio", "status": "unsupported", "unsupported_on": "Linux", "reason": "audio needs Windows"}
        step = suite.Step(run=[sys.executable, "-c", f"import sys; print({json.dumps(json.dumps(record))}); sys.exit(1)"])
        result = suite.run_step(step)
        self.assertTrue(result.unsupported)
        self.assertEqual(result.why, "audio needs Windows")

    def test_an_unsupported_line_with_bare_nan_still_fails(self):
        line = '{"status": "unsupported", "unsupported_on": "Linux", "x": NaN}'
        step = suite.Step(run=[sys.executable, "-c", f"import sys; print({line!r}); sys.exit(1)"])
        result = suite.run_step(step)
        self.assertFalse(result.unsupported)
        self.assertFalse(result.ok)

    def test_a_plain_exit_1_still_fails(self):
        step = suite.Step(run=[sys.executable, "-c", "import sys; sys.exit(1)"])
        result = suite.run_step(step)
        self.assertFalse(result.unsupported)
        self.assertFalse(result.ok)

    def test_exit_1_with_a_malformed_unsupported_on_still_fails(self):
        for platform in ("   ", 1, ["Linux"]):
            with self.subTest(unsupported_on=platform):
                record = {"status": "unsupported", "unsupported_on": platform, "reason": "probe"}
                step = suite.Step(run=[sys.executable, "-c", f"import sys; print({json.dumps(json.dumps(record))}); sys.exit(1)"])
                result = suite.run_step(step)
                self.assertFalse(result.unsupported)
                self.assertFalse(result.ok)


class EndGroupWindowsTest(unittest.TestCase):
    def test_windows_taskkill_uses_a_timeout_and_does_not_kill_directly_on_success(self):
        proc = mock.Mock(pid=4321)
        with mock.patch.object(host, "WINDOWS", True), mock.patch("subprocess.run") as run:
            host.end_group(proc)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["taskkill", "/F", "/T", "/PID", "4321"])
        self.assertEqual(run.call_args.kwargs["timeout"], host.TASKKILL_TIMEOUT_S)
        proc.kill.assert_not_called()

    def test_windows_falls_back_to_proc_kill_when_taskkill_times_out_or_fails(self):
        for err in (subprocess.TimeoutExpired(["taskkill"], 15), FileNotFoundError("no taskkill")):
            with self.subTest(err=type(err).__name__):
                proc = mock.Mock(pid=4321)
                with mock.patch.object(host, "WINDOWS", True), mock.patch("subprocess.run", side_effect=err):
                    host.end_group(proc)
                proc.kill.assert_called_once_with()
        proc = mock.Mock(pid=4321)
        proc.kill.side_effect = OSError("already gone")
        with mock.patch.object(host, "WINDOWS", True), \
                mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["taskkill"], 15)):
            host.end_group(proc)
        proc.kill.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
