"""SERGULATH after `pip install .`: the package lies apart from the driver's sources, which stay in the checkout."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sergulath.core import driver

REPO = Path(__file__).resolve().parents[1]
MANIFEST = Path("driver/sergulath/driver.vrdrivermanifest")


class InstalledTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.site, self.checkout, self.elsewhere = (self.root / name for name in ("site", "check out", "elsewhere"))
        shutil.copytree(REPO / "sergulath", self.site / "sergulath", ignore=shutil.ignore_patterns("__pycache__"))
        (self.checkout / MANIFEST).parent.mkdir(parents=True)
        shutil.copy(REPO / MANIFEST, self.checkout / MANIFEST)
        self.elsewhere.mkdir()

    def python(self, folder, code, package):
        done = subprocess.run([sys.executable, "-c", code], cwd=folder, env={**os.environ, "PYTHONPATH": str(package), "PYTHONUTF8": "1"},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=60)
        return done.stdout.strip(), done.stderr

    def test_the_driver_is_built_and_found_in_the_checkout_the_command_runs_in(self):
        for package, folder, expected in ((self.site, self.checkout, self.checkout), (self.site, self.elsewhere, self.site),
                                          (REPO, self.checkout, REPO)):  # a checkout's own package keeps to it
            with self.subTest(package=package.name, folder=folder.name):
                out, err = self.python(folder, "from sergulath.core import driver as d; print(d.SOURCE, d.STAGE, d.TARGET, sep='\\n')", package)
                self.assertEqual([Path(line) for line in out.splitlines()],
                                 [expected / "driver", expected / "build/driver/sergulath", expected / "build/driver-target"], err)

    def test_without_a_checkout_it_says_where_to_run_it(self):
        _, err = self.python(self.elsewhere, "from sergulath import cli; cli.main(['driver', 'build'])", self.site)
        self.assertIn("in the folder of the cloned repository", err)

    @unittest.skipIf(os.name == "nt", "Windows keeps the folder that a process works in")
    def test_a_working_folder_that_is_gone_does_not_matter(self):
        out, err = self.python(self.elsewhere, f"import os; os.rmdir({str(self.elsewhere)!r}); import sys; sys.path[0] = {str(self.site)!r}; "
                               "from sergulath.core import driver as d; print(d.REPO)", self.site)
        self.assertEqual(out, str(self.site), err)


if __name__ == "__main__":
    unittest.main()
