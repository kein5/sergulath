"""Offline unit tests for `sergulath upgrade` (works on Windows and Linux without network)."""

import contextlib
import io
import itertools
import json
import io as _io
import os
import re
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from sergulath import cli, output, profiles
from sergulath.core import host, steamvr, suite, upgrade
from sergulath.profiles import check


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


# The executables as files on this system: vrct-vox.exe and astarot.exe on Windows, vrct-vox and
# astarot on Linux (the profile's process names keep the Windows spelling; `upgrade.file_names`).
OLD_EXE, NEW_EXE = upgrade.file_names(["vrct-vox.exe", "astarot.exe"])


def _make_package_zip(path: Path, version: str, extra_files: dict[str, bytes] | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(OLD_EXE, f"VERSION={version}\n".encode("utf-8"))
        zf.writestr("_internal/runtime.txt", f"runtime-{version}\n".encode("utf-8"))
        for name, data in (extra_files or {}).items():
            zf.writestr(name, data)
    return path


def _fake_version_reader(exe: Path) -> str | None:
    text = exe.read_text(encoding="utf-8", errors="ignore").strip()
    return text.split("=", 1)[1] if text.startswith("VERSION=") else None


class SemVerTest(unittest.TestCase):
    def test_precedence_with_beta_prereleases(self):
        ordered = ["0.5.2", "0.6.0-beta.1", "0.6.0-beta.2", "0.6.0-beta.10", "0.6.0", "0.6.1-beta.1", "0.6.1", "0.7.0-beta.1"]
        parsed = [upgrade.parse_semver(v) for v in ordered]
        for low, high in zip(parsed, parsed[1:]):
            self.assertLess(low, high, f"{low} should be < {high}")
        self.assertFalse(upgrade.is_newer("0.6.0", "0.6.0"))
        self.assertTrue(upgrade.is_newer("0.6.1-beta.1", "0.6.0"))
        self.assertFalse(upgrade.is_newer("0.6.0-beta.2", "0.6.0"))


class RenamedExecutableTest(unittest.TestCase):
    """0.7 renamed vrct-vox.exe to astarot.exe: the update crosses the rename."""

    def test_update_from_old_name_to_new_name(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            install = root / "install"
            names = [NEW_EXE, OLD_EXE]
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            new_zip = root / "new.zip"
            with zipfile.ZipFile(new_zip, "w") as zf:
                zf.writestr(NEW_EXE, b"VERSION=0.7.0-beta.1\n")
                zf.writestr("_internal/runtime.txt", b"runtime-0.7.0-beta.1\n")
            upgrade.apply_package_update(install, old_zip, names)
            self.assertEqual(upgrade.find_exe(install, names), install / OLD_EXE)
            upgrade.apply_package_update(install, new_zip, names)
            self.assertEqual(upgrade.find_exe(install, names), install / NEW_EXE)
            self.assertFalse((install / OLD_EXE).exists(), "stale old executable is removed")
            self.assertEqual(_fake_version_reader(install / NEW_EXE), "0.7.0-beta.1")

    def test_full_upgrade_check_crosses_rename(self):
        profile = profiles.load("astarot")
        boots = []

        def fake_boot(exe, settings_dir, window_title, **kw):
            boots.append((exe.name, _fake_version_reader(exe)))
            return True, True, ""

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "VRCT-VOX.zip", "0.6.0")
            new_zip = root / "ASTAROT.zip"
            with zipfile.ZipFile(new_zip, "w") as zf:
                zf.writestr(NEW_EXE, b"VERSION=0.7.0-beta.1\n")
                zf.writestr("_internal/runtime.txt", b"runtime-0.7.0-beta.1\n")
            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=root / "work",
                from_path=old_zip,
                from_version="0.6.0",
                to_path=new_zip,
                version_reader=_fake_version_reader,
                boot_runner=fake_boot,
            )
        self.assertEqual(result.status, "pass", result.reason)
        self.assertEqual(boots, [(OLD_EXE, "0.6.0"), (NEW_EXE, "0.7.0-beta.1")])

    def test_package_without_any_known_name_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            bad = root / "bad.zip"
            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("other.exe", b"x")
            with self.assertRaises(ValueError):
                upgrade.apply_package_update(root / "install", bad, [NEW_EXE, OLD_EXE])


class PackageUpdateTest(unittest.TestCase):
    def test_zip_update_preserves_user_settings_and_models(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            install = root / "install"
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            new_zip = _make_package_zip(root / "new.zip", "0.6.1-beta.1")
            upgrade.apply_package_update(install, old_zip, OLD_EXE)
            hashes = upgrade.seed_state(install, {"UI_LANGUAGE": "ja"}, {"TRANSPARENCY": 87})
            upgrade.apply_package_update(install, new_zip, OLD_EXE)
            self.assertEqual(_fake_version_reader(install / OLD_EXE), "0.6.1-beta.1")
            self.assertEqual((install / "_internal" / "runtime.txt").read_text(encoding="utf-8").strip(), "runtime-0.6.1-beta.1")
            self.assertTrue(upgrade.verify_settings(install, {"UI_LANGUAGE": "ja", "TRANSPARENCY": 87})[0])
            self.assertTrue(upgrade.verify_models(install, "downloaded_models", hashes)[0])
            self.assertFalse((install / ".upd").exists())

    def test_zip_slip_is_rejected(self):
        import stat

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            for label, name, is_link in (
                ("posix traversal", "../escape.txt", False),
                ("windows backslash traversal", r"..\escape.txt", False),
                ("nested backslash traversal", r"a\..\..\escape.txt", False),
                ("windows drive-relative", "C:escape.txt", False),
                ("windows rooted backslash", r"\escape.txt", False),
                ("unix symlink", "link.txt", True),
            ):
                with self.subTest(label=label):
                    bad = root / f"{label.replace(' ', '_')}.zip"
                    out = root / f"out_{label.replace(' ', '_')}"
                    with zipfile.ZipFile(bad, "w") as zf:
                        info = zipfile.ZipInfo(name)
                        if is_link:
                            info.external_attr = (stat.S_IFLNK | 0o777) << 16
                        zf.writestr(info, b"nope")
                    with self.assertRaises(ValueError):
                        upgrade.extract_zip_safe(bad, out)

    def test_local_dir_update_ignores_source_user_data(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            install = root / "install"
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            upgrade.apply_package_update(install, old_zip, OLD_EXE)
            hashes = upgrade.seed_state(install, {"UI_LANGUAGE": "ja"}, {"TRANSPARENCY": 87})

            src_dir = root / "local_build"
            (src_dir / "_internal").mkdir(parents=True)
            (src_dir / OLD_EXE).write_text("VERSION=0.6.1-beta.1\n", encoding="utf-8")
            (src_dir / "_internal" / "runtime.txt").write_text("runtime-dir\n", encoding="utf-8")
            # Even if the source folder contains its own config.json, sandbox user data must stay untouched.
            (src_dir / "config.json").write_text('{"TRANSPARENCY": 100}', encoding="utf-8")

            delivery = upgrade.apply_package_update(install, src_dir, OLD_EXE)
            self.assertEqual(delivery, "local_dir")
            self.assertTrue(upgrade.verify_settings(install, {"TRANSPARENCY": 87})[0])
            self.assertTrue(upgrade.verify_models(install, "downloaded_models", hashes)[0])


class UpgradeFlowTest(unittest.TestCase):
    def test_unpublished_beta_without_local_file_reports_unsupported(self):
        profile = profiles.load("astarot")
        manifest = {"version": "0.6.0", "platforms": {"windows-x86_64": {"url": "https://example.invalid/setup.exe"}}}
        with tempfile.TemporaryDirectory() as root:
            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=Path(root) / "work",
                from_version="0.6.0",
                channel="beta",
                fetch=lambda url: manifest,
            )
        self.assertEqual(result.status, "unsupported")
        self.assertFalse(result.ok)
        self.assertIn("no release newer than 0.6.0", result.reason)

    def test_unusable_local_base_preserves_previous_install(self):
        profile = profiles.load("astarot")
        for source in ("missing.zip", "work/install", "work/install/old.zip"):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                install = root / "work" / "install"
                install.mkdir(parents=True)
                marker = install / "keep"
                marker.write_bytes(b"original")
                _make_package_zip(install / "old.zip", "0.6.0")
                target = _make_package_zip(root / "new.zip", "0.6.1-beta.1")
                result = upgrade.run_upgrade_check(
                    profile=profile,
                    work_dir=root / "work",
                    from_path=root / source,
                    to_path=target,
                )
                self.assertEqual(result.status, "fail")
                self.assertTrue(marker.is_file(), "the previous install was deleted")
                self.assertEqual(marker.read_bytes(), b"original")

    def _update_between_folders(self, root: Path, old: str, new: str, work: str) -> upgrade.UpgradeResult:
        for folder, version in ((old, "0.6.0"), (new, "0.6.1-beta.1")):
            (root / folder).mkdir(parents=True)
            (root / folder / OLD_EXE).write_text(f"VERSION={version}\n", encoding="utf-8")
        return upgrade.run_upgrade_check(
            profile=profiles.load("astarot"), work_dir=root / work, from_path=root / old, to_path=root / new,
            allow_same_version=True, version_reader=_fake_version_reader, boot_runner=lambda *a, **kw: (True, True, ""),
        )

    def test_a_new_package_in_the_folder_to_clear_is_refused_and_kept(self):
        """It was deleted with the previous install, and the old version was then compared with itself."""
        for target in ("work/install", "work/install/build"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as root:
                result = self._update_between_folders(Path(root), "old", target, "work")
                self.assertEqual((result.status, result.to_version), ("fail", ""))
                self.assertIn("new package is inside the install folder", result.reason)
                self.assertEqual((Path(root) / target / OLD_EXE).read_text(encoding="utf-8"), "VERSION=0.6.1-beta.1\n")

    def test_a_new_package_in_the_folder_to_clear_is_refused_before_the_old_one_is_downloaded(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / "work"
            (work / "install").mkdir(parents=True)
            target = _make_package_zip(work / "install" / "new.zip", "0.6.1-beta.1")
            download = mock.Mock(side_effect=OSError("offline"))
            result = upgrade.run_upgrade_check(profile=profiles.load("astarot"), work_dir=work, to_path=target,
                                               download=download)
            self.assertIn("new package is inside the install folder", result.reason)
            self.assertTrue(target.is_file())
        download.assert_not_called()

    def test_a_package_folder_that_holds_the_install_folder_is_refused(self):
        """Copying such a folder into the install folder copied the copy, and so on."""
        for package in ("old", "new"):
            with self.subTest(package=package), tempfile.TemporaryDirectory() as root:
                result = self._update_between_folders(Path(root), "old", "new", f"{package}/sandbox")
                self.assertEqual(result.status, "fail")
                self.assertIn(f"{package} package holds the install folder", result.reason)
                self.assertEqual([p.name for p in (Path(root) / package).iterdir()], [OLD_EXE])

    def test_packages_next_to_the_install_folder_are_used(self):
        with tempfile.TemporaryDirectory() as root:
            result = self._update_between_folders(Path(root), "work/install-old", "work/install-new", "work")
        self.assertEqual((result.status, result.from_version, result.to_version), ("pass", "0.6.0", "0.6.1-beta.1"),
                         result.reason)

    def _install_with(self, root: Path, *files: str) -> Path:
        install = root / "work" / "install"
        for name in files:
            (install / name).parent.mkdir(parents=True, exist_ok=True)
            (install / name).write_bytes(b"mine")
        return install

    def test_an_install_folder_that_the_check_did_not_make_is_refused_and_kept(self):
        """It was cleared whatever it held: `--work-dir .` deleted the user's own `install` folder."""
        astarot = (NEW_EXE, "config.json", "downloaded_models/whisper/model.bin")
        for files in (("notes.txt",), ("photos/1.png",), (".hidden",), astarot):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as root:
                install = self._install_with(Path(root), *files)
                result = self._update_between_folders(Path(root), "old", "new", "work")
                self.assertEqual((result.status, result.to_version), ("fail", ""))
                self.assertIn(str(install.resolve()), result.reason)
                self.assertIn("--work-dir", result.reason)
                self.assertEqual([(install / name).read_bytes() for name in files], [b"mine"] * len(files))

    def test_such_an_install_folder_is_refused_before_the_old_version_is_downloaded(self):
        with tempfile.TemporaryDirectory() as root:
            self._install_with(Path(root), "notes.txt")
            download = mock.Mock(side_effect=OSError("offline"))
            result = upgrade.run_upgrade_check(profile=profiles.load("astarot"), work_dir=Path(root) / "work",
                                               to_path=_make_package_zip(Path(root) / "new.zip", "0.6.1-beta.1"),
                                               download=download)
            self.assertIn("did not make", result.reason)
        download.assert_not_called()

    def test_the_install_folder_of_an_earlier_run_is_cleared(self):
        def leave_a_file(exe, settings_dir, window_title, **kw):
            (settings_dir / "left over").write_bytes(b"")
            return True, True, ""

        def stop(*args, **kw):
            raise KeyboardInterrupt

        def again(root: Path) -> None:
            result = upgrade.run_upgrade_check(**options, boot_runner=lambda *a, **kw: (True, True, ""))
            self.assertEqual(result.status, "pass", result.reason)
            self.assertFalse((root / "work" / "install" / "left over").exists())

        for ended in ("passed", "stopped before the app was there", "made by version 0.2.0", "empty"):
            with self.subTest(ended=ended), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                options = {"profile": profiles.load("astarot"), "work_dir": root / "work",
                           "from_path": _make_package_zip(root / "old.zip", "0.6.0"),
                           "to_path": _make_package_zip(root / "new.zip", "0.6.1-beta.1"),
                           "version_reader": _fake_version_reader}
                if ended == "passed":
                    self.assertTrue(upgrade.run_upgrade_check(**options, boot_runner=leave_a_file).ok)
                elif ended == "stopped before the app was there":
                    with mock.patch.object(upgrade, "apply_package_update", stop), self.assertRaises(KeyboardInterrupt):
                        upgrade.run_upgrade_check(**options)
                    self._install_with(root, "left over")
                elif ended == "made by version 0.2.0":  # it left no mark, only the synthetic model
                    self._install_with(root, "left over", "downloaded_models/e2e-upgrade-sentinel/rev1/model.bin")
                else:
                    (root / "work" / "install").mkdir(parents=True)
                again(root)

    def test_local_zip_upgrade_passes_end_to_end(self):
        profile = profiles.load("astarot")
        boots = []

        def fake_boot(exe, settings_dir, window_title, **kw):
            boots.append(_fake_version_reader(exe))
            return True, True, ""

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "astarot-0.6.0.zip", "0.6.0")
            beta_zip = _make_package_zip(root / "astarot-0.6.1-beta.1.zip", "0.6.1-beta.1")
            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=root / "work",
                from_path=old_zip,
                from_version="0.6.0",
                to_path=beta_zip,
                version_reader=_fake_version_reader,
                boot_runner=fake_boot,
            )
        self.assertEqual(result.status, "pass", result.reason)
        self.assertTrue(result.ok)
        self.assertEqual((result.from_version, result.to_version), ("0.6.0", "0.6.1-beta.1"))
        self.assertTrue(result.settings_preserved)
        self.assertTrue(result.models_preserved)
        self.assertTrue(result.launched_ok)
        self.assertEqual(boots, ["0.6.0", "0.6.1-beta.1"])

    def test_lost_setting_after_launch_fails(self):
        profile = profiles.load("astarot")

        def corrupting_boot(exe, settings_dir, window_title, **kw):
            if _fake_version_reader(exe) == "0.6.1-beta.1":
                cfg = settings_dir / "config.json"
                data = json.loads(cfg.read_text(encoding="utf-8"))
                data["TRANSPARENCY"] = 100
                cfg.write_text(json.dumps(data), encoding="utf-8")
            return True, True, ""

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            beta_zip = _make_package_zip(root / "beta.zip", "0.6.1-beta.1")
            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=root / "work",
                from_path=old_zip,
                from_version="0.6.0",
                to_path=beta_zip,
                version_reader=_fake_version_reader,
                boot_runner=corrupting_boot,
            )
        self.assertEqual(result.status, "fail")
        self.assertFalse(result.settings_preserved)
        self.assertTrue(result.models_preserved)
        self.assertIn("TRANSPARENCY", result.reason)

    def test_deleted_model_after_launch_fails(self):
        profile = profiles.load("astarot")

        def deleting_boot(exe, settings_dir, window_title, **kw):
            if _fake_version_reader(exe) == "0.6.1-beta.1":
                (settings_dir / "downloaded_models" / "e2e-upgrade-sentinel" / "rev1" / "model.bin").unlink()
            return True, True, ""

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            beta_zip = _make_package_zip(root / "beta.zip", "0.6.1-beta.1")
            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=root / "work",
                from_path=old_zip,
                from_version="0.6.0",
                to_path=beta_zip,
                version_reader=_fake_version_reader,
                boot_runner=deleting_boot,
            )
        self.assertEqual(result.status, "fail")
        self.assertTrue(result.settings_preserved)
        self.assertFalse(result.models_preserved)
        self.assertIn("model.bin", result.reason)

    @unittest.skipUnless(host.WINDOWS, "version resources are read on Windows only")
    def test_the_version_resource_of_a_real_executable_is_read(self):
        cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        self.assertRegex(upgrade.read_version(cmd) or "", r"^\d+\.\d+")

    @unittest.skipUnless(host.WINDOWS, "the NSIS installer route is Windows only")
    def test_beta_channel_installer_path_snapshots_and_runs_installer(self):
        profile = profiles.load("astarot")
        manifest = {
            "version": "0.6.1-beta.1",
            "platforms": {"windows-x86_64": {"url": "https://github.com/kein5/astarot/releases/download/v0.6.1-beta.1/VRCT-VOX_setup.exe"}},
        }
        installer_calls = []

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            fake_setup = root / "VRCT-VOX_setup.exe"
            fake_setup.write_bytes(b"setup")

            def fake_download(url, dest, sha256_url=None):
                return fake_setup if url.endswith(".exe") else old_zip

            def fake_installer(install_dir, installer_exe, registry_keys, snapshot_path):
                installer_calls.append((install_dir, installer_exe.name, registry_keys))
                (install_dir / OLD_EXE).write_text("VERSION=0.6.1-beta.1\n", encoding="utf-8")

            result = upgrade.run_upgrade_check(
                profile=profile,
                work_dir=root / "work",
                from_version="0.6.0",
                channel="beta",
                fetch=lambda url: manifest,
                download=fake_download,
                version_reader=_fake_version_reader,
                boot_runner=lambda exe, *a, **kw: (True, True, ""),
                installer_runner=fake_installer,
            )
        self.assertEqual(result.status, "pass", result.reason)
        self.assertEqual(result.delivery, "beta_channel")
        self.assertEqual(len(installer_calls), 1)
        self.assertEqual(installer_calls[0][1], "VRCT-VOX_setup.exe")


def _make_package_tar(path: Path, folder: str, exe: str, version: str, manifest: bytes | None = None) -> Path:
    """A release tar.gz the way ASTAROT's Linux builds are laid out: one folder named after the
    app holding the executable, _internal/ and build-manifest.json (`manifest` replaces its text)."""
    if manifest is None:
        manifest = json.dumps({"schema": 1, "version": version}).encode()
    with tarfile.open(path, "w:gz") as tf:
        for name, data in ((exe, f"VERSION={version}\n".encode()),
                           ("_internal/runtime.txt", f"runtime-{version}\n".encode()),
                           ("build-manifest.json", manifest)):
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size = len(data)
            info.mode = 0o755 if name == exe else 0o644
            tf.addfile(info, _io.BytesIO(data))
    return path


class LinuxPackageTest(unittest.TestCase):
    """The Linux route: the release's tar.gz unpacked over the older version (runs everywhere)."""

    def test_tar_update_crosses_the_rename_and_keeps_user_data(self):
        profile = profiles.load("astarot")
        boots = []

        def fake_boot(exe, settings_dir, window_title, **kw):
            boots.append((exe.name, upgrade.read_manifest_version(exe)))
            return True, True, ""

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old = _make_package_tar(root / "VRCT-VOX-0.6.0-linux-x64-release.tar.gz", "VRCT-VOX", OLD_EXE, "0.6.0")
            new = _make_package_tar(root / "ASTAROT-0.7.0-linux-x64-release.tar.gz", "ASTAROT", NEW_EXE, "0.7.0")
            result = upgrade.run_upgrade_check(profile=profile, work_dir=root / "work", from_path=old,
                                               from_version="0.6.0", to_path=new,
                                               version_reader=upgrade.read_manifest_version, boot_runner=fake_boot)
            install = root / "work" / "install"
            self.assertFalse((install / OLD_EXE).exists(), "the older executable name is gone")
            self.assertEqual((install / "_internal" / "runtime.txt").read_text().strip(), "runtime-0.7.0")
        self.assertEqual(result.status, "pass", result.reason)
        self.assertEqual(result.delivery, "local_tar")
        self.assertEqual((result.from_version, result.to_version), ("0.6.0", "0.7.0"))
        self.assertEqual(boots, [(OLD_EXE, "0.6.0"), (NEW_EXE, "0.7.0")])

    def _update_to_manifest(self, manifest: bytes, **options):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old = _make_package_tar(root / "old.tar.gz", "ASTAROT", NEW_EXE, "0.6.0")
            new = _make_package_tar(root / "new.tar.gz", "ASTAROT", NEW_EXE, "0.7.0", manifest)
            return upgrade.run_upgrade_check(profile=profiles.load("astarot"), work_dir=root / "work", from_path=old,
                                             from_version="0.6.0", version_reader=upgrade.read_manifest_version,
                                             boot_runner=lambda *a, **kw: (True, True, ""),
                                             **({"to_path": new} | options))

    def _keys_read(self):
        """The keys of [app] and [upgrade] that a whole check and both channel queries ask for."""
        class Table(dict):
            def __init__(self, table):
                super().__init__(table)
                self.read = set()

            def __getitem__(self, key):
                self.read.add(key)
                return super().__getitem__(key)

            def get(self, key, default=None):
                self.read.add(key)
                return super().get(key, default)

        profile = {name: Table(table) if name in ("app", "upgrade") else table
                   for name, table in profiles.load("astarot").items()}
        with mock.patch.object(profiles, "load", return_value=profile), \
                mock.patch.object(upgrade, "fetch_json", lambda url: {"version": "0.7.0"}):
            self.assertEqual(self._update_to_manifest(b'{"version": "0.7.0"}').status, "pass")
            for channel in ("beta", "stable"):
                self.assertEqual(_run(["upgrade", "channel", "--channel", channel])[0], output.OK)
        return profile["app"].read, profile["upgrade"].read

    def test_the_profile_format_has_no_upgrade_key_without_an_effect(self):
        self.assertEqual(set(check.SCHEMA["upgrade"]), self._keys_read()[1])

    def test_the_docs_name_the_profile_keys_that_are_read(self):
        app, update = self._keys_read()
        for doc in ("docs/profiles.md", "docs/profiles.ja.md"):
            with self.subTest(doc=doc):
                text = Path(doc).read_text(encoding="utf-8")
                named, readers = set(), ""
                for key, column in re.findall(r"(?m)^\| `(\w+)` \|[^|]*\|([^|]*)\|", text[text.index("\n`[app]`"):]):
                    readers = readers if column.strip() in ("the same", "同上") else column
                    named |= {key} if "`upgrade`" in readers else set()
                self.assertEqual(named, app)
                reads, = re.findall(r"(?m)^- `sergulath upgrade` .*?`\[upgrade\]` ?[(（](.*?)[)）]", text)
                self.assertEqual(set(re.findall(r"`(\w+)`", reads)), update)

    def test_an_expected_version_that_cannot_be_read_fails(self):
        for manifest in (b"", b'{"version": ', b'{"schema": 1}'):
            for allow_same in (False, True):
                with self.subTest(manifest=manifest, allow_same_version=allow_same):
                    result = self._update_to_manifest(manifest, expect_version="9.9.9", allow_same_version=allow_same)
                    self.assertEqual((result.status, result.ok), ("fail", False))
                    self.assertEqual((result.from_version, result.to_version), ("0.6.0", ""), "only a version that was read")
                    self.assertIn("could not read the updated version", result.reason)
                    self.assertIn("expected 9.9.9", result.reason)
                    self.assertTrue(result.launched_ok, "the launch is still checked")

    def test_the_channel_version_is_not_taken_for_the_updated_version(self):
        with tempfile.TemporaryDirectory() as root:
            new = _make_package_tar(Path(root) / "new.tar.gz", "ASTAROT", NEW_EXE, "0.7.0", b"{}")
            result = self._update_to_manifest(
                b"{}", to_path=None, channel="beta", download=lambda url, dest, sha256_url=None: new,
                fetch=lambda url: {"version": "0.7.0", "platforms": {
                    upgrade.MANIFEST_PLATFORM: {"url": "https://example.invalid/ASTAROT.tar.gz"}}})
        self.assertEqual((result.status, result.to_version), ("fail", ""))
        self.assertIn("expected 0.7.0", result.reason)

    def test_a_version_may_be_written_with_the_v_of_its_tag(self):
        for options in ({"expect_version": "v0.7.0"}, {"to_path": None, "channel": "beta"}):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as root:
                new = _make_package_tar(Path(root) / "new.tar.gz", "ASTAROT", NEW_EXE, "0.7.0")
                result = self._update_to_manifest(b'{"version": "0.7.0"}', fetch=lambda url: {"version": "v0.7.0"},
                                                  method="zip", download=lambda url, dest, sha256_url=None: new, **options)
                self.assertEqual((result.status, result.to_version, result.reason), ("pass", "0.7.0", ""))

    def test_without_an_expected_version_an_unread_one_passes_only_when_no_change_is_required(self):
        result = self._update_to_manifest(b"{}")
        self.assertEqual((result.status, result.to_version), ("fail", ""))
        self.assertIn("could not read the updated version", result.reason)
        self.assertIn("--allow-same-version", result.reason)
        result = self._update_to_manifest(b"{}", allow_same_version=True)
        self.assertEqual((result.status, result.to_version, result.reason), ("pass", "", ""))

    def test_a_version_that_was_read_must_be_the_expected_one_and_a_new_one(self):
        for version, options, reason in (
            ("0.7.0", {}, ""),
            ("0.7.0", {"expect_version": "0.7.0"}, ""),
            ("0.7.0", {"expect_version": "9.9.9"}, "updated version is 0.7.0, expected 9.9.9"),
            ("0.6.0", {}, "version stayed at 0.6.0"),
            ("0.6.0", {"expect_version": "0.6.0"}, "version stayed at 0.6.0"),
            ("0.6.0", {"allow_same_version": True}, ""),
        ):
            with self.subTest(version=version, **options):
                result = self._update_to_manifest(json.dumps({"version": version}).encode(), **options)
                self.assertEqual((result.status, result.to_version), ("fail" if reason else "pass", version))
                self.assertTrue(result.reason.startswith(reason) if reason else not result.reason, result.reason)

    def test_tar_entries_leaving_the_folder_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            bad = root / "bad.tar.gz"
            with tarfile.open(bad, "w:gz") as tf:
                info = tarfile.TarInfo("../escape.txt")
                info.size = 4
                tf.addfile(info, _io.BytesIO(b"nope"))
            with self.assertRaises(Exception):
                upgrade.extract_tar_safe(bad, root / "out")
            self.assertFalse((root / "escape.txt").exists())

    def test_asset_names_fill_in_the_version(self):
        self.assertEqual(upgrade.asset_names(["ASTAROT-{version}-linux-x64-release.tar.gz", "ASTAROT.zip"], "v0.7.0"),
                         ["ASTAROT-0.7.0-linux-x64-release.tar.gz", "ASTAROT.zip"])

    def test_file_names_and_the_manifest_entry_follow_the_system(self):
        names = upgrade.file_names(["astarot.exe", "vrct-vox.exe"])
        if host.WINDOWS:
            self.assertEqual(names, ["astarot.exe", "vrct-vox.exe"])
            self.assertEqual((upgrade.MANIFEST_PLATFORM, upgrade.SUMS_FILES[0]), ("windows-x86_64", "SHA256SUMS-windows"))
        else:
            self.assertEqual(names, ["astarot", "vrct-vox"])
            self.assertEqual((upgrade.MANIFEST_PLATFORM, upgrade.SUMS_FILES[0]), ("linux-x86_64", "SHA256SUMS-linux"))

    def test_the_profile_names_the_linux_assets(self):
        raw = profiles.for_platform(__import__("tomllib").loads(
            (Path(profiles.__file__).parent / "astarot.toml").read_text(encoding="utf-8")), "linux")
        self.assertEqual(raw["upgrade"]["package_asset"], "ASTAROT-{version}-linux-x64-release.tar.gz")
        self.assertEqual(raw["upgrade"]["registry_keys"], [])
        self.assertEqual(raw["upgrade"]["sentinel_settings"]["TRANSPARENCY"], 87, "subtables survive the merge")


class UpgradeProfileTest(unittest.TestCase):
    """A mistake in the profile is named before the check asks for, clears or writes anything."""

    GOOD = {"app": {"process": "a.exe", "legacy_process": ["b.exe"], "main_window_title": "A", "check_settings": {"X": 1}},
            "upgrade": {"base_version": "0.6.0", "repository": "a/b", "package_asset": "A.zip",
                        "legacy_package_assets": ["B.zip"], "stable_manifest": "https://example.invalid/stable.json",
                        "beta_manifest": "https://example.invalid/beta.json", "models_dir": "data/models",
                        "registry_keys": ["Software\\A"], "sentinel_settings": {"Y": 2}}}

    def _run(self, action, *options, table="upgrade", **changes):
        """The exit code, stderr, and whether the work began, with these values in the table (None: left out)."""
        profile = {name: dict(content) for name, content in self.GOOD.items()}
        profile[table].update(changes)
        profile[table] = {key: value for key, value in profile[table].items() if value is not None}
        status = upgrade.ChannelStatus("beta", "", "0.6.0", "0.7.1", True)
        with mock.patch.object(profiles, "load", return_value=profile), \
                mock.patch.object(host, "WINDOWS", False), mock.patch.object(host, "LINUX", True), \
                mock.patch.object(upgrade, "check_channel", return_value=status) as asked, \
                mock.patch.object(upgrade, "run_upgrade_check", return_value=upgrade.UpgradeResult("pass", True)) as checked:
            code, _, err = _run(["upgrade", action, *(["--work-dir", "work"] if action == "check" else []), *options])
        return code, err, asked.called or checked.called

    def test_a_value_that_the_check_cannot_use_is_a_usage_error(self):
        outside = [str(Path("models").resolve()), "../models", "a/../../models", ".", "", 3]
        for table, key, values in (
            ("upgrade", "models_dir", outside),
            ("upgrade", "registry_keys", ["Software\\A", ["HKCU\\Software\\A"], ["HKEY_CURRENT_USER\\Software\\A"],
                                          ["hklm\\Software\\A"], ["\\Software\\A"], ["Software\\A", ""], [3], 3]),
            ("upgrade", "legacy_package_assets", ["B.zip", [3], 3]), ("upgrade", "package_asset", ["", 3]),
            ("upgrade", "repository", ["", 3]), ("upgrade", "sentinel_settings", [3, "Y", ["Y"]]),
            ("upgrade", "base_version", ["latest", "0.6", "", 3]), ("upgrade", "beta_manifest", ["example.invalid/beta.json", 3]),
            ("app", "process", [None, "", 3]), ("app", "legacy_process", ["b.exe", 3]),
            ("app", "main_window_title", [None, 3]), ("app", "check_settings", [3, ["X"]]),
        ):
            for value in values:
                with self.subTest(key=key, value=value):
                    code, err, began = self._run("check", table=table, **{key: value})
                    self.assertEqual((code, began), (output.USAGE, False), err)
                    self.assertIn(f"{table}.{key}", err)

    def test_a_value_that_is_not_read_stops_nothing(self):
        for action, options, table, changes in (
            ("check", [], "upgrade", {}), ("channel", [], "upgrade", {}),
            ("check", [], "upgrade", dict.fromkeys(self.GOOD["upgrade"])),  # ASTAROT's facts stand in
            ("check", [], "upgrade", {"beta_manifest": ""}),  # no such channel, which the check reports itself
            ("check", ["--to", "new.zip"], "upgrade", {"beta_manifest": 3}),
            ("check", ["--from-version", "0.6.0"], "upgrade", {"base_version": 3}),
            ("check", [], "upgrade", {"stable_manifest": 3}), ("channel", [], "upgrade", {"stable_manifest": 3}),
            ("channel", ["--from-version", "0.6.0"], "upgrade", {"base_version": 3}),
            ("channel", [], "upgrade", {"registry_keys": 3}), ("channel", [], "app", {"process": None}),
        ):
            with self.subTest(action=action, options=options, changes=changes):
                code, err, began = self._run(action, *options, table=table, **changes)
                self.assertEqual((code, began), (output.OK, True), err)

    def test_the_channel_names_what_it_cannot_use(self):
        for key, value in (("beta_manifest", "example.invalid/beta.json"), ("beta_manifest", 3), ("base_version", "latest")):
            with self.subTest(key=key, value=value):
                code, err, began = self._run("channel", **{key: value})
                self.assertEqual((code, began), (output.USAGE, False), err)
                self.assertIn(f"upgrade.{key}", err)

    def test_profiles_check_covers_upgrade_and_the_bundled_profile_fits(self):
        self.assertEqual({item["status"] for item in check.requirements(self.GOOD, "upgrade")}, {"ok"})  # without app.exe
        for system in ("windows", "linux"):
            with self.subTest(system=system), mock.patch.object(profiles, "platform", return_value=system):
                code, out, err = _run(["profiles", "check", "--profile", "astarot", "--for", "upgrade", "--format", "json"])
                self.assertEqual(code, output.OK, err)
                found = {item["path"] for item in json.loads(out)["items"]}
                values = set(check.SCHEMA["upgrade"]) - {"sentinel_settings"}  # a table is listed only when it is wrong
                self.assertLessEqual({f"upgrade.{key}" for key in values}, found)


class UpgradeCommandTest(unittest.TestCase):
    def test_empty_work_dir_preserves_current_install(self):
        for value in (("", " ") if host.WINDOWS else ("",)):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
                marker = Path("install/keep")
                marker.parent.mkdir()
                marker.write_bytes(b"original")
                Path("target").mkdir()
                code, out, err = _run(["upgrade", "check", "--work-dir", value, "--from", "missing", "--to", "target"])
                self.assertEqual(code, output.USAGE)
                self.assertEqual(out, "")
                self.assertIn("--work-dir", err)
                self.assertEqual(marker.read_bytes(), b"original")

    def test_check_rejects_nonfinite_boot_times_before_package_lookup(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(host, "WINDOWS", True):
            args = ["upgrade", "check", "--work-dir", root, "--to", str(Path(root) / "missing.zip")]
            for option in ("--boot-wait", "--boot-timeout"):
                for value in ("nan", "inf", "1e999"):
                    with self.subTest(option=option, value=value):
                        code, out, err = _run([*args, f"{option}={value}"])
                        self.assertEqual(code, output.USAGE)
                        self.assertEqual(out, "")
                        self.assertIn(option, err)

    def test_empty_package_path_is_rejected_before_the_sandbox_install_is_cleared(self):
        for option, value in itertools.product(("--from", "--to"), ("", " ", "   ")):
            with self.subTest(option=option, value=value), tempfile.TemporaryDirectory() as root, \
                    mock.patch.object(host, "WINDOWS", True):
                root = Path(root)
                marker = root / "work" / "install" / "keep"
                marker.parent.mkdir(parents=True)
                marker.write_bytes(b"original")
                (root / "target").mkdir()
                env = {"SERGULATH_UPGRADE_FROM": str(root / "missing"), "SERGULATH_UPGRADE_TO": str(root / "target")}
                with mock.patch.dict(os.environ, env), contextlib.chdir(root / "target"):
                    code, out, err = _run(["upgrade", "check", "--work-dir", str(root / "work"), option, value])
                self.assertEqual(code, output.USAGE, out)
                self.assertEqual(out, "")
                self.assertIn(option, err)
                self.assertEqual(marker.read_bytes(), b"original")

    def test_space_only_package_path_stays_a_file_name_on_linux(self):
        passed = upgrade.UpgradeResult(status="pass", ok=True)
        for option, name in (("--from", "from_path"), ("--to", "to_path")):
            with self.subTest(option=option), mock.patch.object(host, "WINDOWS", False), \
                    mock.patch.object(host, "LINUX", True), \
                    mock.patch.object(upgrade, "run_upgrade_check", return_value=passed) as check:
                code, _, err = _run(["upgrade", "check", "--work-dir", "work", option, " "])
                self.assertEqual(code, output.OK, err)
                self.assertEqual(check.call_args.kwargs[name], Path(" "))

    def test_environment_package_paths_apply_only_when_the_option_is_omitted(self):
        for option, missing in ((None, "env-old"), ("--from", "cli-old"), ("--to", "cli-new")):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as root, \
                    mock.patch.object(host, "WINDOWS", True):
                root = Path(root)
                (root / "target").mkdir()
                env = {"SERGULATH_UPGRADE_FROM": str(root / "env-old"), "SERGULATH_UPGRADE_TO": str(root / "target")}
                options = [option, str(root / missing)] if option else []
                with mock.patch.dict(os.environ, env):
                    code, out, err = _run(["upgrade", "check", "--work-dir", str(root / "work"), *options])
                self.assertEqual(code, output.NOT_MET, err)
                self.assertIn(f"package does not exist: {(root / missing).resolve()}", out)

    def test_channel_command_exit_codes(self):
        same = {"version": "0.6.0", "platforms": {"windows-x86_64": {"url": "https://example.invalid/s.exe"}}}
        newer = {"version": "0.6.1-beta.1", "platforms": {"windows-x86_64": {"url": "https://example.invalid/s.exe"}}}
        with mock.patch.object(upgrade, "fetch_json", lambda url: same):
            code, out, _ = _run(["upgrade", "channel", "--channel", "beta", "--from-version", "0.6.0", "--format", "json"])
        self.assertEqual(code, output.NOT_MET)
        self.assertFalse(json.loads(out)["newer"])

        with mock.patch.object(upgrade, "fetch_json", lambda url: newer):
            code, out, _ = _run(["upgrade", "channel", "--channel", "beta", "--from-version", "0.6.0", "--format", "json"])
        self.assertEqual(code, output.OK)
        self.assertTrue(json.loads(out)["newer"])

    def test_check_channel_validates_manifest_structure_and_null_fields(self):
        url = "https://example.invalid/beta.json"
        for label, payload, pattern in (
            ("non-dict manifest", ["0.7.0"], "not a JSON object"),
            ("null version", {"version": None}, "has no version"),
            ("int version", {"version": 7}, "has no version"),
            ("non-dict platforms", {"version": "0.7.0", "platforms": ["windows-x86_64"]}, "invalid platforms"),
            ("non-dict platform entry", {"version": "0.7.0", "platforms": {"windows-x86_64": "https://example.invalid/a.exe"}},
             "invalid platform entry"),
        ):
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, pattern):
                    upgrade.check_channel(url, "0.6.0", platform="windows-x86_64", fetch=lambda _: payload)
        status = upgrade.check_channel(
            url, "0.6.0", platform="windows-x86_64",
            fetch=lambda _: {"version": "0.7.0", "pub_date": None, "notes": None,
                             "platforms": {"windows-x86_64": {"url": None}}},
        )
        self.assertEqual((status.download_url, status.pub_date, status.notes), ("", "", ""))

    def test_what_is_not_a_version_is_a_usage_error_before_anything_is_asked_for(self):
        for action, option, value in (
            *((action, "--from-version", value) for action in ("channel", "check") for value in ("", " ", "0.6", "latest")),
            ("check", "--expect-version", ""), ("check", "--expect-version", " "),
        ):
            with self.subTest(action=action, option=option, value=value), \
                    mock.patch.object(upgrade, "fetch_json", return_value={"version": "0.7.0"}) as fetch, \
                    mock.patch.object(upgrade, "run_upgrade_check", return_value=upgrade.UpgradeResult("pass", True)) as check:
                work = ["--work-dir", "work"] if action == "check" else []
                code, out, err = _run(["upgrade", action, *work, option, value])
                self.assertEqual((code, out), (output.USAGE, ""), err)
                self.assertIn(option, err)
                fetch.assert_not_called()
                check.assert_not_called()

    def test_empty_cache_dir_is_rejected_before_the_sandbox_install_is_cleared(self):
        blank = (["--cache-dir", " "], ["--cache-dir", "   "]) if host.WINDOWS else ()
        for option in (["--cache-dir", ""], ["--cache-dir="], *blank):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as root, \
                    mock.patch.object(host, "WINDOWS", True):
                root = Path(root)
                marker = root / "work" / "install" / "keep"
                marker.parent.mkdir(parents=True)
                marker.write_bytes(b"original")
                (root / "target").mkdir()
                code, out, err = _run([
                    "upgrade", "check", "--work-dir", str(root / "work"), "--from", str(root / "missing"),
                    "--to", str(root / "target"), *option,
                ])
                self.assertEqual(code, output.USAGE, out)
                self.assertEqual(out, "")
                self.assertIn("--cache-dir", err)
                self.assertEqual(marker.read_bytes(), b"original")

    def test_env_var_fallback_and_steamvr_guard(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            old_zip = _make_package_zip(root / "old.zip", "0.6.0")
            beta_zip = _make_package_zip(root / "beta.zip", "0.6.1-beta.1")
            env_patch = {"SERGULATH_UPGRADE_FROM": str(old_zip), "SERGULATH_UPGRADE_TO": str(beta_zip)}
            with mock.patch.dict(os.environ, env_patch, clear=False), \
                    mock.patch.object(host, "WINDOWS", True), \
                    mock.patch.object(steamvr, "missing_processes", lambda running=None: ["vrserver.exe"]):
                code, _, err = _run([
                    "upgrade", "check", "--work-dir", str(root / "work"), "--check-overlay", "ASTAROT0",
                ])
        self.assertEqual(code, output.STEAMVR_NOT_RUNNING)
        self.assertIn("SteamVR is not running", err)

    def test_blank_check_overlay_is_rejected_before_the_sandbox_install_is_cleared(self):
        for key in ("", "  ", "\t"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as root, \
                    mock.patch.object(host, "WINDOWS", True), \
                    mock.patch.object(steamvr, "missing_processes", lambda running=None: ["vrserver.exe"]):
                root = Path(root)
                marker = root / "work" / "install" / "keep"
                marker.parent.mkdir(parents=True)
                marker.write_bytes(b"original")
                (root / "target").mkdir()
                code, out, err = _run([
                    "upgrade", "check", "--work-dir", str(root / "work"), "--from", str(root / "missing"),
                    "--to", str(root / "target"), "--check-overlay", key,
                ])
                self.assertEqual(code, output.USAGE, err)
                self.assertEqual(out, "")
                self.assertIn("--check-overlay", err)
                self.assertEqual(marker.read_bytes(), b"original")

    def test_omitted_and_nonblank_check_overlay_reach_the_check_unchanged(self):
        passed = upgrade.UpgradeResult(status="pass", ok=True)
        for options, expected in (([], None), (["--check-overlay", " ASTAROT0 "], " ASTAROT0 ")):
            with self.subTest(options=options), mock.patch.object(host, "WINDOWS", True), \
                    mock.patch.object(upgrade, "run_upgrade_check", return_value=passed) as check:
                code, _, err = _run(["upgrade", "check", "--work-dir", "work", *options])
                self.assertEqual(code, output.OK, err)
                self.assertEqual(check.call_args.kwargs["overlay_key"], expected)

    def test_suite_maps_unpublished_upgrade_to_unsupported_not_fail(self):
        py = __import__("sys").executable.replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as root:
            case_file = Path(root) / "u.toml"
            step = (
                f'{{ run = ["{py}", "-c", "import json, sys; '
                "print(json.dumps({'source': 'upgrade', 'status': 'unsupported', 'reason': 'no beta yet'})); "
                'sys.exit(1)"], json = { source = "upgrade", ok = true }, '
                'unsupported_when = { source = "upgrade", status = "unsupported" } }'
            )
            case_file.write_text(
                f'[suite]\nname = "u"\n\n[[case]]\nid = "E26"\ngroup = "upgrade"\ntitle = "upgrade"\nsteps = [{step}]\n',
                encoding="utf-8",
            )
            results, problem = suite.run_suite(suite.load(case_file))
        self.assertEqual(problem, "")
        self.assertEqual(results[0].status, suite.UNSUPPORTED)
        self.assertEqual(results[0].reason, "no beta yet")


class InstallerSafetyTest(unittest.TestCase):
    def test_uac_error_stops_and_still_restores_registry_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            snap = root / "reg.json"
            err = OSError("elevation required")
            err.winerror = 740
            restored = []
            with mock.patch.object(upgrade, "snapshot_hkcu_registry", lambda keys, p: p.write_text("{}", encoding="utf-8")), \
                    mock.patch.object(upgrade, "restore_hkcu_registry", lambda p: restored.append(p)), \
                    mock.patch("subprocess.run", side_effect=err):
                with self.assertRaises(upgrade.UacRequiredError):
                    upgrade.apply_installer_update(root / "install", root / "setup.exe", ["Software\\Test"], snap)
            self.assertEqual(restored, [snap])

    @unittest.skipUnless(os.name == "nt", "Windows HKCU registry test")
    def test_hkcu_registry_snapshot_and_restore_round_trip(self):
        import winreg

        key_path = f"Software\\sergulath-unit-test-{os.getpid()}"
        with tempfile.TemporaryDirectory() as root:
            snap = Path(root) / "reg.json"
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "C:\\Original\\ASTAROT")
                    winreg.SetValueEx(k, "Count", 0, winreg.REG_DWORD, 7)
                upgrade.snapshot_hkcu_registry([key_path], snap)
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "C:\\Sandbox\\ASTAROT")
                    winreg.SetValueEx(k, "Extra", 0, winreg.REG_SZ, "remove-me")
                upgrade.restore_hkcu_registry(snap)
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as k:
                    self.assertEqual(winreg.QueryValueEx(k, "")[0], "C:\\Original\\ASTAROT")
                    self.assertEqual(winreg.QueryValueEx(k, "Count")[0], 7)
                    with self.assertRaises(FileNotFoundError):
                        winreg.QueryValueEx(k, "Extra")
                self.assertTrue((Path(root) / "reg.restored.json").is_file())
            finally:
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
                except OSError:
                    pass


class InterruptedInstallerTest(unittest.TestCase):
    """A check that was killed while an installer ran leaves the registry changed, and its snapshot behind."""

    KEY = f"Software\\sergulath-unit-test-{os.getpid()}"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "work"

    def leave(self, name: str) -> Path:
        upgrade.snapshot_hkcu_registry([self.KEY], self.work / name)
        return self.work / name

    def restore(self, *more):
        return _run(["upgrade", "restore", "--work-dir", str(self.work), *more])

    def test_the_next_check_keeps_the_snapshot_and_names_the_way_back(self):
        """It took a new one of the changed registry over it, passed, and put the changed registry back."""
        for name in ("registry-old.json", "registry-update.json"):
            with self.subTest(name=name):
                snapshot = self.leave(name)
                before = snapshot.read_bytes()
                download, installer = mock.Mock(), mock.Mock()
                result = upgrade.run_upgrade_check(
                    profile=profiles.load("astarot"), work_dir=self.work, to_path=_make_package_zip(self.root / "new.zip", "0.6.1"),
                    download=download, installer_runner=installer)
                self.assertEqual(result.status, "fail")
                self.assertIn(f'sergulath upgrade restore --work-dir "{self.work.resolve()}"', result.reason)
                self.assertEqual(snapshot.read_bytes(), before)
                self.assertFalse((self.work / "install").exists())
                download.assert_not_called()
                installer.assert_not_called()
                snapshot.unlink()

    def test_restore_ends_with_the_oldest_snapshot(self):
        """Up to 0.2.0 a second check went on, so both files can be there."""
        for first, second in (("registry-old.json", "registry-update.json"), ("registry-update.json", "registry-old.json")):
            with self.subTest(first=first):
                paths = [self.leave(first), self.leave(second)]
                for seconds, path in enumerate(paths, 1_000_000_000):
                    os.utime(path, (seconds, seconds))
                with mock.patch.object(host, "WINDOWS", True), \
                        mock.patch.object(upgrade, "restore_hkcu_registry", side_effect=Path.unlink) as put_back:
                    code, out, err = self.restore("--format", "json")
                self.assertEqual((code, err), (output.OK, ""))
                self.assertEqual([call.args[0] for call in put_back.call_args_list], paths[::-1])
                self.assertEqual([json.loads(line)["snapshot"] for line in out.splitlines()], [str(p) for p in paths[::-1]])

    def test_restore_without_a_snapshot_changes_nothing(self):
        with mock.patch.object(host, "WINDOWS", True):
            code, out, err = self.restore()
        self.assertEqual((code, out), (output.NOT_MET, ""))
        self.assertIn(str(self.work), err)

    def test_restore_refuses_an_empty_work_dir(self):
        with mock.patch.object(host, "WINDOWS", True):
            self.assertEqual(_run(["upgrade", "restore", "--work-dir", ""])[0], output.USAGE)

    def test_restore_leaves_the_snapshot_alone_where_there_is_no_registry(self):
        snapshot = self.leave("registry-update.json")
        with mock.patch.object(host, "WINDOWS", False):
            code, out, _ = self.restore("--format", "json")
        self.assertEqual((code, json.loads(out)["status"]), (output.NOT_MET, "unsupported"))
        self.assertTrue(snapshot.is_file())

    def test_a_snapshot_that_was_not_written_to_its_end_does_not_count(self):
        with mock.patch.object(Path, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.leave("registry-update.json")
        self.assertFalse((self.work / "registry-update.json").exists())

    @unittest.skipUnless(os.name == "nt", "Windows HKCU registry test")
    def test_restore_puts_the_registry_back(self):
        import winreg

        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, self.KEY)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "C:\\Original")
            self.leave("registry-update.json")
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "C:\\Sandbox")
            self.assertEqual(self.restore()[0], output.OK)
            self.assertEqual(winreg.QueryValueEx(key, "")[0], "C:\\Original")
        self.assertEqual(self.restore()[0], output.NOT_MET)


if __name__ == "__main__":
    unittest.main()
