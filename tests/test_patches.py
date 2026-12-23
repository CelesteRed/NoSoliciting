import json
import unittest

from nosoliciting.common import AlreadyPatched, Asar, Unsupported
from nosoliciting.targets import curseforge, medal, modrinth

from .helpers import (CURSEFORGE_JS, MEDAL_LIBRARY_JS, MEDAL_RENDERER_JS, MODRINTH_JS, make_asar,
                      make_exe)

PKG = json.dumps({"version": "9.9.9"}).encode()


class ModrinthPatterns(unittest.TestCase):
    def test_all_patches_apply(self):
        out, applied = modrinth.patch_js(MODRINTH_JS)
        self.assertEqual(applied, ["hasPlus=true", "init_ads_window=noop", "consent_popup=false"])
        self.assertIn(b"let ae=g(()=>!0,()=>{var e,t;", out)
        self.assertIn(b"async function cA(e=!1){return}", out)
        self.assertIn(b"async function mA(){return!1}", out)
        self.assertIn(b"plugin:ads|perform_ads_consent_action", out)  # untouched

    def test_unrelated_code_untouched(self):
        js = b"function f(){return 1}"
        self.assertEqual(modrinth.patch_js(js), (js, []))


class CurseForgePatterns(unittest.TestCase):
    def test_all_patches_apply(self):
        out, applied = curseforge.patch_js(CURSEFORGE_JS)
        self.assertEqual(applied, ["ad-column", "ads-sdk", "consent-prompt"])
        self.assertIn(b'q="complete"===U&&!(D&&$),K=!1;', out)
        self.assertIn(b"start(e,t){return;this.stop(),this.container=e,", out)
        self.assertIn(b'if(!1){if(e.aborted)return;h("pending")', out)

    def _asar(self):
        return make_asar({"package.json": PKG, "dist/desktop/desktop.js": CURSEFORGE_JS,
                          "dist/game-dashboard/game-dashboard.js": CURSEFORGE_JS,
                          "dist/other.js": b"console.log(1)", "plugins/x.exe": b"MZ"},
                         unpacked=("plugins/x.exe",))

    def test_patch_files_swaps_exe_hash_when_fuse_on(self):
        raw = self._asar()
        old = Asar(raw).header_hash()
        new_asar, new_exe, meta, _ = curseforge.patch_files(raw, make_exe(old, integrity_fuse=True))
        patched = Asar(new_asar)
        patched.verify()
        self.assertTrue(curseforge._is_patched(patched))
        self.assertEqual(meta["patched_header_hash"], patched.header_hash())
        self.assertIn(patched.header_hash().encode(), new_exe)
        self.assertNotIn(old.encode(), new_exe)
        self.assertEqual(patched.read("dist/other.js"), b"console.log(1)")
        with self.assertRaises(AlreadyPatched):
            curseforge.patch_files(new_asar, new_exe)

    def test_fuse_off_leaves_exe_alone(self):
        raw = self._asar()
        _, new_exe, meta, _ = curseforge.patch_files(raw, make_exe(Asar(raw).header_hash(), integrity_fuse=False))
        self.assertIsNone(new_exe)
        self.assertFalse(meta["exe_hash_swapped"])

    def test_unknown_version_is_refused(self):
        raw = make_asar({"package.json": PKG, "dist/desktop/desktop.js": b'log("Starting electron ads sdk")'})
        with self.assertRaises(Unsupported):
            curseforge.patch_files(raw, None)


class MedalPatterns(unittest.TestCase):
    def test_all_patches_apply(self):
        out, counts = medal.patch_js(MEDAL_RENDERER_JS + MEDAL_LIBRARY_JS)
        self.assertEqual(counts, {"ad-gate": 1, "ad-card": 1, "ad-webview": 1, "library-ads": 1})
        self.assertIn(b'Mt("ads-enabled",!0),a=!1;', out)
        self.assertIn(b"withActionButtons:l=!0}){return null;const u=", out)
        self.assertIn(b'return !0?null:(0,s.jsxs)(s.Fragment,{children:[(0,s.jsx)("webview"', out)
        self.assertIn(b"hasRecapCard:r=!1}){n=!1;t=null;let a=null;", out)

    def test_patch_files_round_trip(self):
        raw = make_asar({"package.json": PKG, "renderer.min.js": MEDAL_RENDERER_JS,
                         "chunks/renderer-LibraryDateScrollbar.js": MEDAL_LIBRARY_JS,
                         "node_modules/x/index.js": MEDAL_RENDERER_JS})
        new_asar, new_exe, _, _ = medal.patch_files(raw, make_exe("0" * 64, integrity_fuse=False))
        a = Asar(new_asar)
        a.verify()
        self.assertIsNone(new_exe)
        self.assertTrue(medal._is_patched(a))
        self.assertEqual(a.read("node_modules/x/index.js"), MEDAL_RENDERER_JS)  # dependencies untouched

    def test_missing_pattern_is_refused(self):
        raw = make_asar({"package.json": PKG, "renderer.min.js": MEDAL_RENDERER_JS})  # no library chunk
        with self.assertRaises(Unsupported):
            medal.patch_files(raw, None)


if __name__ == "__main__":
    unittest.main()
