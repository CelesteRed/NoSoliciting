"""Patch real, unmodified app files. Skipped unless they exist.

Set NOSOLICITING_FIXTURES to a folder holding any of:
  modrinth.exe          an original "Modrinth App.exe"
  curseforge.asar       an original CurseForge resources/app.asar
  medal.asar            an original Medal current/resources/app.asar
"""
import os
import unittest
from pathlib import Path

from nosoliciting.common import Asar
from nosoliciting.targets import curseforge, medal, modrinth

from .helpers import make_exe

FIXTURES = Path(os.environ.get("NOSOLICITING_FIXTURES", "/nonexistent"))


def fixture(name):
    p = FIXTURES / name
    if not p.is_file():
        raise unittest.SkipTest(f"{p} not present")
    return p.read_bytes()


class RealBuilds(unittest.TestCase):
    def test_modrinth(self):
        out, report = modrinth.patch_exe(fixture("modrinth.exe"))
        self.assertTrue(any("init_ads_window=noop" in r for r in report))
        data = bytearray(out)
        self.assertTrue(modrinth._is_patched(data, modrinth.find_assets(modrinth.PE(data))))

    def test_curseforge(self):
        raw = fixture("curseforge.asar")
        new_asar, new_exe, _, report = curseforge.patch_files(raw, make_exe(Asar(raw).header_hash(), True))
        self.assertTrue(curseforge._is_patched(Asar(new_asar)))
        self.assertIsNotNone(new_exe)

    def test_medal(self):
        raw = fixture("medal.asar")
        new_asar, _, _, report = medal.patch_files(raw, None)
        a = Asar(new_asar)
        self.assertTrue(medal._is_patched(a))
        self.assertRegex(a.read("renderer.min.js"), rb'"ads-enabled",!0\),[\w$]+=!1;')


if __name__ == "__main__":
    unittest.main()
