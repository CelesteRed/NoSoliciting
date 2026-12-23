import hashlib
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from nosoliciting import updater


class VersionTests(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(updater.is_newer("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer("2.0.0", "1.9.9"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("v0.9.0", "1.0.0"))
        self.assertFalse(updater.is_newer("latest", "1.0.0"))


def release(**kw):
    data = {"tag_name": "v1.2.3", "draft": False, "prerelease": False, "html_url": "https://x/rel",
            "assets": [{"name": "NoSoliciting.exe", "browser_download_url": "https://x/exe", "size": 10},
                       {"name": "NoSoliciting.exe.sha256", "browser_download_url": "https://x/sha"}]}
    data.update(kw)
    return data


class ReleaseParsing(unittest.TestCase):
    def test_valid(self):
        r = updater.parse_release(release())
        self.assertEqual((r.version, r.exe_url, r.sha_url, r.size), ("1.2.3", "https://x/exe", "https://x/sha", 10))

    def test_ignored(self):
        self.assertIsNone(updater.parse_release(release(draft=True)))
        self.assertIsNone(updater.parse_release(release(prerelease=True)))
        self.assertIsNone(updater.parse_release(release(tag_name="nightly")))
        self.assertIsNone(updater.parse_release(release(assets=[])))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.payload = b"new exe bytes" * 1000
        (root / "app.exe").write_bytes(self.payload)
        (root / "good.sha256").write_text(hashlib.sha256(self.payload).hexdigest() + "  NoSoliciting.exe\n")
        (root / "bad.sha256").write_text("0" * 64 + "\n")
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(root), **k)  # noqa: E731
        http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.dir.cleanup()

    def rel(self, sha):
        return updater.Release("9.9.9", f"{self.base}/app.exe", f"{self.base}/{sha}", len(self.payload), "")

    def test_verified_download(self):
        dest = Path(self.dir.name) / "out.exe"
        seen = []
        updater.download(self.rel("good.sha256"), dest, lambda d, t: seen.append(d))
        self.assertEqual(dest.read_bytes(), self.payload)
        self.assertEqual(seen[-1], len(self.payload))

    def test_bad_checksum_rejected(self):
        dest = Path(self.dir.name) / "out2.exe"
        with self.assertRaises(IOError):
            updater.download(self.rel("bad.sha256"), dest)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_name(dest.name + ".part").exists())


if __name__ == "__main__":
    unittest.main()
