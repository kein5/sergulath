"""Keep supported Python versions in sync across packaging, mise and CI."""

import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _toml(name):
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


class SupportedPython(unittest.TestCase):
    def setUp(self):
        self.supported = ["3.13", "3.14", "3.15"]
        self.pinned = _toml("mise.toml")["tools"]["python"]

    def test_supported_minor_versions(self):
        self.assertEqual(_toml("pyproject.toml")["project"]["requires-python"], ">=3.13,<3.16")
        self.assertCountEqual([v.rpartition(".")[0] for v in self.pinned], self.supported)

    def test_the_lock_holds_every_pinned_python_for_both_systems(self):
        locked = {entry["version"]: entry for entry in _toml("mise.lock")["tools"]["python"]}
        self.assertEqual(set(locked), set(self.pinned))
        for version, entry in locked.items():
            for system in ("linux-x64", "windows-x64"):
                with self.subTest(version=version, system=system):
                    self.assertRegex(entry[f"platforms.{system}"]["checksum"], r"^sha256:[0-9a-f]{64}$")

    def test_ci_matrix_covers_the_supported_versions(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        versions = next(line.split(":", 1)[1] for line in workflow.splitlines()
                        if line.strip().startswith("python:"))
        self.assertCountEqual(tomllib.loads("versions =" + versions)["versions"], self.supported)
        self.assertIn("PYTHON_MINOR: ${{ matrix.python }}", workflow)


if __name__ == "__main__":
    unittest.main()
