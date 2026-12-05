"""OpenVR library fallback when pyopenvr's bundled .so cannot load (e.g. ARM64 Linux)."""

import builtins
import ctypes
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from sergulath.core import host, steamvr


class OpenVRCandidatesTest(unittest.TestCase):
    def test_arm64_candidate_order_and_deduplication(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            vrpath = root / "openvrpaths.vrpath"
            vrpath.write_text(json.dumps({"runtime": ["/opt/steamvr", "/custom/SteamVR"]}), encoding="utf-8")
            candidates = steamvr.openvr_library_candidates(
                machine="aarch64",
                env={"SERGULATH_OPENVR_LIB": "/override/libopenvr_api.so"},
                home=root / "home",
                vrpath=vrpath,
                system_runtimes=(Path("/opt/steamvr"),),
            )
        expected = [
            Path("/override/libopenvr_api.so"),
            Path("/opt/steamvr/bin/linuxarm64/libopenvr_api.so"),
            Path("/custom/SteamVR/bin/linuxarm64/libopenvr_api.so"),
            root / "home" / ".steam" / "steam" / "steamapps" / "common" / "SteamVR" / "bin" / "linuxarm64" / "libopenvr_api.so",
            root / "home" / ".local" / "share" / "Steam" / "steamapps" / "common" / "SteamVR" / "bin" / "linuxarm64" / "libopenvr_api.so",
            root / "home" / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam" / "steamapps" / "common" / "SteamVR" / "bin" / "linuxarm64" / "libopenvr_api.so",
        ]
        self.assertEqual(candidates, expected)

    def test_x86_64_uses_linux64_folder(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidates = steamvr.openvr_library_candidates(
                machine="x86_64",
                env={},
                home=root / "home",
                vrpath=root / "missing.vrpath",
                system_runtimes=(Path("/opt/steamvr"),),
            )
        self.assertEqual(candidates[-1], Path("/opt/steamvr/bin/linux64/libopenvr_api.so"))
        self.assertTrue(all("linux64" in str(p) for p in candidates))

    def test_find_returns_first_existing_file(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            steamvr_so = (root / "home" / ".steam" / "steam" / "steamapps" / "common" / "SteamVR"
                          / "bin" / "linuxarm64" / "libopenvr_api.so")
            steamvr_so.parent.mkdir(parents=True)
            steamvr_so.write_bytes(b"")
            found = steamvr.find_openvr_library(
                machine="aarch64",
                env={},
                home=root / "home",
                vrpath=root / "missing.vrpath",
                system_runtimes=(root / "opt" / "steamvr",),
            )
        self.assertEqual(found, steamvr_so)

    def test_vrpath_uses_override_then_xdg_then_home(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            override_file = root / "override.vrpath"
            override_file.write_text(json.dumps({"runtime": ["/override/SteamVR"]}), encoding="utf-8")
            xdg_file = root / "xdg" / "openvr" / "openvrpaths.vrpath"
            xdg_file.parent.mkdir(parents=True)
            xdg_file.write_text(json.dumps({"runtime": ["/xdg/SteamVR"]}), encoding="utf-8")
            home_file = root / "home" / ".config" / "openvr" / "openvrpaths.vrpath"
            home_file.parent.mkdir(parents=True)
            home_file.write_text(json.dumps({"runtime": ["/home/SteamVR"]}), encoding="utf-8")

            from_override = steamvr.openvr_library_candidates(
                machine="aarch64",
                env={"VR_PATHREG_OVERRIDE": str(override_file), "XDG_CONFIG_HOME": str(root / "xdg")},
                home=root / "home",
                system_runtimes=(),
            )
            self.assertEqual(from_override[0], Path("/override/SteamVR/bin/linuxarm64/libopenvr_api.so"))

            from_xdg = steamvr.openvr_library_candidates(
                machine="aarch64",
                env={"XDG_CONFIG_HOME": str(root / "xdg")},
                home=root / "home",
                system_runtimes=(),
            )
            self.assertEqual(from_xdg[0], Path("/xdg/SteamVR/bin/linuxarm64/libopenvr_api.so"))

            from_home = steamvr.openvr_library_candidates(
                machine="aarch64",
                env={},
                home=root / "home",
                system_runtimes=(),
            )
            self.assertEqual(from_home[0], Path("/home/SteamVR/bin/linuxarm64/libopenvr_api.so"))

    def test_load_fallback_library_passes_absolute_path_for_relative_name(self):
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            rel_lib = root_path / "libopenvr_api.so"
            rel_lib.write_bytes(b"arm64")
            seen: list[str] = []
            sentinel = object()

            def fake_loader(path_str: str):
                seen.append(path_str)
                return sentinel

            old_cwd = os.getcwd()
            try:
                os.chdir(root_path)
                loaded = steamvr._load_fallback_library(fake_loader, candidates=[Path("libopenvr_api.so")])
            finally:
                os.chdir(old_cwd)

            self.assertIsNotNone(loaded)
            loaded_path, loaded_obj = loaded
            self.assertIs(loaded_obj, sentinel)
            self.assertTrue(loaded_path.is_absolute())
            self.assertEqual(loaded_path.resolve(), rel_lib.resolve())
            self.assertEqual(seen, [str(loaded_path)])


class ImportOpenVRFallbackTest(unittest.TestCase):
    def test_working_bundled_openvr_is_untouched(self):
        fake = types.ModuleType("openvr")
        with mock.patch.dict(sys.modules, {"openvr": fake}), \
                mock.patch.object(steamvr, "_load_fallback_library", side_effect=AssertionError("must not fall back")):
            self.assertIs(steamvr.import_openvr(), fake)

    def test_oserror_falls_back_clears_partial_submodules_and_restores_loader(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            bad = root / "bad.so"
            good = root / "good.so"
            bad.write_bytes(b"x86")
            good.write_bytes(b"arm64")

            sentinel_lib = object()
            real_import = builtins.__import__
            attempts = {"n": 0}
            had_before = "LoadLibrary" in ctypes.cdll.__dict__

            def fake_load(path):
                if str(path) == str(good):
                    return sentinel_lib
                raise OSError(f"cannot load {path}")

            def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
                if name == "openvr":
                    attempts["n"] += 1
                    if attempts["n"] == 1:
                        # Simulate pyopenvr importing openvr.error_code before failing at LoadLibrary.
                        sys.modules["openvr.error_code"] = types.ModuleType("openvr.error_code")
                        raise OSError("libopenvr_api_64.so: wrong ELF class")
                    # On retry, partial submodule must have been cleared.
                    self.assertNotIn("openvr.error_code", sys.modules)
                    loaded = ctypes.cdll.LoadLibrary("/site-packages/openvr/libopenvr_api_64.so")
                    mod = types.ModuleType("openvr")
                    mod._openvr = loaded
                    mod._openvr_lib_path = "/site-packages/openvr/libopenvr_api_64.so"
                    mod.error_code = types.ModuleType("openvr.error_code")
                    sys.modules["openvr"] = mod
                    return mod
                return real_import(name, globals, locals, fromlist, level)

            saved_openvr = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "openvr" or k.startswith("openvr.")}
            try:
                with mock.patch.object(host, "LINUX", True), \
                        mock.patch.object(steamvr, "openvr_library_candidates", return_value=[bad, good]), \
                        mock.patch.object(ctypes.cdll, "LoadLibrary", fake_load), \
                        mock.patch.object(builtins, "__import__", fake_import):
                    mod = steamvr.import_openvr()
                self.assertIs(mod._openvr, sentinel_lib)
                self.assertEqual(mod._openvr_lib_path, str(good))
                self.assertEqual(attempts["n"], 2)
                self.assertEqual("LoadLibrary" in ctypes.cdll.__dict__, had_before)
            finally:
                for k in list(sys.modules):
                    if k == "openvr" or k.startswith("openvr."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_openvr)

    def test_oserror_reraises_when_no_fallback_is_found(self):
        real_import = builtins.__import__

        def fail_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "openvr":
                raise OSError("bundled libopenvr_api_64.so failed")
            return real_import(name, globals, locals, fromlist, level)

        saved_openvr = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "openvr" or k.startswith("openvr.")}
        try:
            with mock.patch.object(host, "LINUX", True), \
                    mock.patch.object(steamvr, "openvr_library_candidates", return_value=[]), \
                    mock.patch.object(builtins, "__import__", fail_import):
                with self.assertRaisesRegex(OSError, "bundled libopenvr_api_64.so failed"):
                    steamvr.import_openvr()
        finally:
            sys.modules.update(saved_openvr)


if __name__ == "__main__":
    unittest.main()
