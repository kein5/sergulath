"""Which package of a release `upgrade check` takes, and where it finds its SHA-256: `<asset>.sha256`, else the
release's SHA256SUMS-windows or SHA256SUMS-linux, by system (ASTAROT 0.7 publishes only those)."""

import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from sergulath import profiles
from sergulath.core import upgrade

HASH_ZIP = "a" * 64
HASH_EXE = "b" * 64
SUMS = f"{HASH_ZIP}  ASTAROT.zip\n{HASH_EXE} *ASTAROT_setup.exe\n"
BASE = "https://github.com/kein5/astarot/releases/download/v0.7.0-beta.2"
SUMS_NAME = upgrade.SUMS_FILES[0]  # SHA256SUMS-windows on Windows, SHA256SUMS-linux on Linux


def _server(files: dict, add_cleanup):
    def get(url, timeout=30.0):
        if url in files:
            return files[url]
        error = urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
        add_cleanup(error.close)
        raise error
    return get


class Sha256SumsTest(unittest.TestCase):
    def test_parse_sums_with_text_and_binary_markers(self):
        self.assertEqual(upgrade.parse_sha256_sums(SUMS, "ASTAROT.zip"), HASH_ZIP)
        self.assertEqual(upgrade.parse_sha256_sums(SUMS, "ASTAROT_setup.exe"), HASH_EXE)
        self.assertIsNone(upgrade.parse_sha256_sums(SUMS, "VRCT-VOX.zip"))

    def test_a_per_asset_file_still_comes_first(self):
        files = {f"{BASE}/ASTAROT_setup.exe.sha256": f"{'c' * 64}  ASTAROT_setup.exe\n",
                 f"{BASE}/{SUMS_NAME}": SUMS}
        with mock.patch.object(upgrade, "_get_text", _server(files, self.addCleanup)):
            found = upgrade.expected_sha256_for(f"{BASE}/ASTAROT_setup.exe", f"{BASE}/ASTAROT_setup.exe.sha256")
        self.assertEqual(found, "c" * 64)

    def test_without_it_the_release_sums_file_is_read(self):
        with mock.patch.object(upgrade, "_get_text", _server({f"{BASE}/{SUMS_NAME}": SUMS}, self.addCleanup)):
            found = upgrade.expected_sha256_for(f"{BASE}/ASTAROT_setup.exe", f"{BASE}/ASTAROT_setup.exe.sha256")
        self.assertEqual(found, HASH_EXE)

    def test_no_hash_anywhere_is_an_error_naming_what_was_tried(self):
        with mock.patch.object(upgrade, "_get_text", _server({f"{BASE}/{SUMS_NAME}": SUMS}, self.addCleanup)):
            with self.assertRaises(ValueError) as caught:
                upgrade.expected_sha256_for(f"{BASE}/Other.zip", f"{BASE}/Other.zip.sha256")
        self.assertIn("Other.zip.sha256: 404", str(caught.exception))
        self.assertIn(f"{SUMS_NAME}: no line for Other.zip", str(caught.exception))

    def test_other_http_errors_are_not_hidden(self):
        def boom(url, timeout=30.0):
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, io.BytesIO(b""))
        with mock.patch.object(upgrade, "_get_text", boom):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                upgrade.expected_sha256_for(f"{BASE}/ASTAROT.zip", f"{BASE}/ASTAROT.zip.sha256")
            caught.exception.close()


class ReleasePackageTest(unittest.TestCase):
    """The package is downloaded under its current name. The older names are for releases without that one."""

    NAMES = ("ASTAROT.zip", "VRCT-VOX.zip")

    def _check(self, which: str, answers: dict):
        """`upgrade check` with the base version or the update from the release, and the names it asked for."""
        asked = []

        def download(url, dest, sha256_url=None):
            asked.append(url.rsplit("/", 1)[-1])
            answer = answers[asked[-1]]
            if isinstance(answer, Exception):
                raise answer
            return answer

        profile = profiles.load("astarot")
        profile["upgrade"] = {**profile["upgrade"], "package_asset": self.NAMES[0], "legacy_package_assets": [self.NAMES[1]]}
        with tempfile.TemporaryDirectory() as root:
            package = Path(root) / "package"
            package.mkdir()
            exe, = upgrade.file_names([profile["app"]["process"]])
            (package / exe).write_text("app", encoding="utf-8")
            answers = {name: package if answer == "good" else answer for name, answer in answers.items()}
            versions = iter(("0.6.0", "0.7.1"))
            result = upgrade.run_upgrade_check(
                profile=profile, work_dir=Path(root) / "work", from_version="0.6.0", method="zip",
                fetch=lambda url: {"version": "0.7.1"}, download=download, version_reader=lambda exe: next(versions),
                boot_runner=lambda *a, **kw: (True, True, ""), **{"base": {"to_path": package}, "update": {"from_path": package}}[which])
        return result, asked

    def _http(self, code: int):
        error = urllib.error.HTTPError(f"{BASE}/ASTAROT.zip", code, "Unavailable", {}, io.BytesIO(b""))
        self.addCleanup(error.close)
        return error

    def _not_published(self, name: str):
        with mock.patch.object(upgrade, "_get_text", _server({}, self.addCleanup)):
            with self.assertRaises(ValueError) as caught:
                upgrade.expected_sha256_for(f"{BASE}/{name}", f"{BASE}/{name}.sha256")
        return caught.exception

    def test_another_failure_than_a_missing_name_is_reported_and_no_older_name_is_tried(self):
        for which in ("base", "update"):
            for error in (ValueError("SHA-256 mismatch for ASTAROT.zip"), self._http(503), ConnectionResetError("reset by peer")):
                with self.subTest(which=which, error=error):
                    result, asked = self._check(which, {"ASTAROT.zip": error, "VRCT-VOX.zip": "good"})
                    self.assertEqual((result.status, asked), ("fail", ["ASTAROT.zip"]))
                    self.assertIn(str(error), result.reason)

    def test_an_older_name_is_used_when_the_release_has_no_current_one(self):
        for which in ("base", "update"):
            for missing in (self._not_published("ASTAROT.zip"), self._http(404)):
                with self.subTest(which=which, missing=missing):
                    result, asked = self._check(which, {"ASTAROT.zip": missing, "VRCT-VOX.zip": "good"})
                    self.assertEqual((result.status, asked), ("pass", list(self.NAMES)), result.reason)

    def test_a_release_without_any_of_the_names_is_reported_with_each_of_them(self):
        for which in ("base", "update"):
            for missing in ({name: self._not_published(name) for name in self.NAMES}, dict.fromkeys(self.NAMES, self._http(404))):
                with self.subTest(which=which, missing=missing):
                    result, asked = self._check(which, missing)
                    self.assertEqual((result.status, asked), ("fail", list(self.NAMES)))
                    for name in self.NAMES:
                        self.assertIn(name, result.reason)


if __name__ == "__main__":
    unittest.main()
