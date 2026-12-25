"""Commands of one owner that change SteamVR's settings at the same time must not undo or damage each other's work."""

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from unittest import mock

from sergulath.core import lock, settings

OLD = {"power": {"x": 1}}


class TogetherTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.file = self.root / "steamvr.vrsettings"
        settings.write(OLD, self.file)
        self.enterContext(mock.patch.dict(os.environ, SERGULATH_STATE_DIR=str(self.root / "state")))
        self.enterContext(mock.patch.object(settings, "SNAPSHOTS", self.root / "records"))

    def together(self, *jobs):
        """Run the jobs so that each has read the file before any of them writes it, unless one waits for the other."""
        read, both = settings.read, threading.Barrier(len(jobs), timeout=0.5)

        def slow(path=None):
            data = read(path)
            with suppress(threading.BrokenBarrierError):
                both.wait()
            return data

        with mock.patch.object(settings, "read", slow), ThreadPoolExecutor(len(jobs)) as pool:
            return [job.result() for job in [pool.submit(job) for job in jobs]]

    def change(self, key):
        return lambda: settings.apply({key: 1}, self.file, reserve=True)[1]

    def test_no_change_is_lost(self):
        one, two = self.together(self.change("a.x"), self.change("b.x"))
        self.assertEqual(settings.read(self.file), {**OLD, "a": {"x": 1}, "b": {"x": 1}})
        self.together(lambda: settings.restore(one), self.change("c.x"))
        self.assertEqual(settings.read(self.file), {**OLD, "b": {"x": 1}, "c": {"x": 1}})
        self.together(lambda: settings.restore(two), lambda: settings.restore(settings.pending()[-1]))
        self.assertEqual(settings.read(self.file), OLD)
        self.assertEqual(settings.pending(), [])

    def test_a_file_that_stays_in_use_is_left_as_it_is(self):
        saved = self.change("a.x")()
        with mock.patch.object(lock, "GUARD_WAIT_S", 0.1), lock.changing_settings():
            for job in (self.change("b.x"), lambda: settings.restore(saved)):
                with self.assertRaisesRegex(lock.Busy, "settings"):
                    job()
        self.assertEqual(settings.read(self.file), {**OLD, "a": {"x": 1}})
        self.assertEqual(settings.pending(), [saved])
        settings.restore(saved)
        self.assertEqual(settings.read(self.file), OLD)

    def test_non_dict_section_is_missing_for_get_and_ignored_when_removing(self):
        data = {"power": None, "version": 1}
        self.assertEqual(settings.get(data, "power.x"), settings.MISSING)
        self.assertEqual(settings.get(data, "version.x"), settings.MISSING)
        settings.put(data, "power.x", settings.MISSING)
        settings.put(data, "version.x", settings.MISSING)
        self.assertEqual(data, {"power": None, "version": 1})

    def test_put_and_apply_reject_non_dict_section_without_leaving_a_snapshot(self):
        with self.assertRaisesRegex(RuntimeError, "not a JSON object"):
            settings.put({"power": None}, "power.x", 10)
        settings.write({"power": None}, self.file)
        with self.assertRaisesRegex(RuntimeError, "not a JSON object"):
            settings.apply({"power.x": 10}, self.file, reserve=True)
        self.assertEqual(settings.read(self.file), {"power": None})
        self.assertEqual(settings.pending(), [])
        self.assertEqual(list((self.root / "records").glob("*")), [])
        lease = lock.read() or {}
        self.assertEqual(lease.get("holds", []), [])


if __name__ == "__main__":
    unittest.main()
