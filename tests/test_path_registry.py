"""SteamVR's list of its folders and drivers (openvrpaths.vrpath): read as SteamVR reads it, and named when it is damaged."""

import json
import sys
from pathlib import Path
from unittest import mock

from sergulath import output
from sergulath.core import chaperone, driver, lock, registration, settings, steamvr
from tests.test_damaged_play_area import PlayAreaCase
from tests.test_lock import _run


class PathRegistryTest(PlayAreaCase):
    def setUp(self):
        super().setUp()
        self.whole = {"config": [str(self.root)], "external_drivers": [], "runtime": [str(self.root / "SteamVR")]}
        self.damaged = {"empty": "", "cut off": json.dumps(self.whole)[:20], "a list": "[]", "null": "null",
                        "not UTF-8": b"\xff\xfe",
                        **{f"{name} is {value!r}": json.dumps({**self.whole, name: value})
                           for name in self.whole for value in (str(self.root), [3], {})}}
        self.registry.write_text(json.dumps(self.whole))

    def test_a_damaged_registry_is_named_before_anything_changes(self):
        for name, content in self.damaged.items():
            self.damage(self.registry, content)
            for command in (["driver", "status"], ["settings", "show"], ["settings", "set", "a.b=1", "--restart"],
                            ["hmd", "on"], ["driver", "run", "--", sys.executable, "-c", "0"]):
                with self.subTest(name, command=command):
                    self.assertIn(str(self.registry), self.refused(self.registry, *command))

    def test_a_damaged_registry_is_found_before_the_headset_is_put_back(self):
        self.assertEqual(_run(["hmd", "on"])[0], output.OK)
        for name, content in self.damaged.items():
            with self.subTest(name):
                self.damage(self.registry, content)
                self.refused(self.registry, "hmd", "off")
        self.registry.write_text(json.dumps(self.whole))  # what the error says to do
        self.assertEqual(_run(["hmd", "off"])[0], output.OK)
        self.assertEqual(json.loads(self.file.read_text()), {})
        self.assertFalse(chaperone.universe_pending() or settings.pending())

    def test_no_driver_is_registered_over_a_damaged_registry(self):
        """SteamVR's vrpathreg would write a new file without the folders and drivers it listed."""
        with mock.patch.object(driver, "require_supported"), mock.patch.object(driver, "binary", lambda *_: self.file), \
                mock.patch.object(driver.subprocess, "run") as vrpathreg:
            for name, content in self.damaged.items():
                self.damage(self.registry, content)
                for action in ("register", "unregister"):
                    with self.subTest(name, action=action):
                        self.refused(self.registry, "driver", action)
        vrpathreg.assert_not_called()

    def test_a_byte_order_mark_is_no_damage(self):
        """SteamVR's vrpathreg reads such a file too."""
        self.whole["external_drivers"] = [str(driver.STAGE)]
        self.registry.write_text(json.dumps(self.whole), encoding="utf-8-sig")
        self.assertTrue(driver.is_registered())
        self.assertEqual(_run(["settings", "set", "a.b=1", "--restart"])[0], output.OK)
        self.assertEqual(json.loads(self.file.read_text()), {"a": {"b": 1}})
        self.assertEqual(steamvr._openvr_runtimes(self.registry), [Path(self.whole["runtime"][0])])

    def test_lists_that_steamvr_left_out_are_empty(self):
        """`vrpathreg adddriver` writes null for the lists it does not know."""
        self.registry.write_text(json.dumps({"config": None, "external_drivers": [str(driver.STAGE)], "runtime": None}))
        self.assertTrue(driver.is_registered())
        self.assertEqual(steamvr._openvr_runtimes(self.registry), [])
        self.registry.unlink()
        self.assertFalse(driver.is_registered())

    def test_a_damaged_registry_does_not_stop_the_search_for_the_openvr_library(self):
        for name, content in self.damaged.items():
            with self.subTest(name):
                self.damage(self.registry, content)
                self.assertEqual(steamvr._openvr_runtimes(self.registry), [])

    def test_lock_diagnose_still_reports_a_registration_it_cannot_check(self):
        with lock.steamvr("driver run"):
            registration._write({**registration._identity("s"), "present_before": False, "added": True,
                                 "deferred": False, "spent": False})
        for name, content in self.damaged.items():
            with self.subTest(name):
                self.damage(self.registry, content)
                code, out, err = _run(["lock", "diagnose", "--format", "json"])
                self.assertEqual((code, err), (output.NOT_MET, ""))
                self.assertEqual([f["kind"] for f in json.loads(out)["findings"]], ["registration"])
