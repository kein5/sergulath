"""CI has to run the unit tests on the oldest Python that pyproject.toml allows."""

import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _toml(name):
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


class OldestPython(unittest.TestCase):
    def setUp(self):
        self.oldest = _toml("pyproject.toml")["project"]["requires-python"].removeprefix(">=")
        self.pinned = _toml("mise.toml")["tools"]["python"]

    def test_mise_pins_the_oldest_python_next_to_the_one_for_development(self):
        self.assertIsInstance(self.pinned, list)
        self.assertNotEqual(self.pinned[0].rpartition(".")[0], self.oldest)
        self.assertEqual([v.rpartition(".")[0] for v in self.pinned[1:]], [self.oldest])

    def test_the_lock_holds_every_pinned_python_for_both_systems(self):
        locked = {entry["version"]: entry for entry in _toml("mise.lock")["tools"]["python"]}
        self.assertEqual(set(locked), set(self.pinned))
        for version, entry in locked.items():
            for system in ("linux-x64", "windows-x64"):
                with self.subTest(version=version, system=system):
                    self.assertRegex(entry[f"platforms.{system}"]["checksum"], r"^sha256:[0-9a-f]{64}$")

    def test_ci_runs_the_unit_tests_on_the_oldest_python(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn(f"oldest=$(mise exec python@{self.oldest} -- python", workflow)
        self.assertIn('uv run --isolated --locked --python "$oldest" python -m unittest discover -s tests -t . -v', workflow)


if __name__ == "__main__":
    unittest.main()
