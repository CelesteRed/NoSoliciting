import os
import random
import struct
import tempfile
import unittest
from pathlib import Path

from nosoliciting.common import Asar, BackupStore, NothingToRestore, pe_checksum, swap_asar_hash

from .helpers import make_asar, make_exe


def reference_checksum(data: bytes, checksum_off: int) -> int:
    total = 0
    buf = data + b"\0" * (len(data) % 2)
    for i in range(0, len(buf), 2):
        if i in (checksum_off, checksum_off + 2):
            continue
        total += struct.unpack_from("<H", buf, i)[0]
        total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (total + len(data)) & 0xFFFFFFFF


class AsarTests(unittest.TestCase):
    def test_round_trip_and_rewrite(self):
        raw = make_asar({"a.js": b"one", "dir/b.js": b"two", "dir/c.bin": b"\x00" * 10})
        a = Asar(raw)
        self.assertEqual(sorted(p for p, _ in a.files()), ["a.js", "dir/b.js", "dir/c.bin"])
        a.write("dir/b.js", b"TWO!")
        out, h = a.serialize()
        b = Asar(out)
        self.assertEqual(b.header_hash(), h)
        self.assertEqual(b.verify(), 3)
        self.assertEqual((b.read("a.js"), b.read("dir/b.js")), (b"one", b"TWO!"))

    def test_swap_hash_requires_exactly_one(self):
        exe = make_exe("a" * 64, True)
        self.assertIn(b"b" * 64, swap_asar_hash(exe, "a" * 64, "b" * 64))
        with self.assertRaises(Exception):
            swap_asar_hash(exe + exe, "a" * 64, "b" * 64)


class ChecksumTests(unittest.TestCase):
    def test_matches_reference(self):
        rnd = random.Random(7)
        for size in (1000, 1001, 4096):
            data = bytes(rnd.getrandbits(8) for _ in range(size))
            self.assertEqual(pe_checksum(data, 200), reference_checksum(data, 200))


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["NOSOLICITING_HOME"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("NOSOLICITING_HOME", None)
        self.tmp.cleanup()

    def test_save_find_prune(self):
        store = BackupStore("demo")
        old = store.save(b"old", version="1.0", original_id="aa" * 32, patched_id="p1", suffix=".bin")
        new = store.save(b"new", version="2.0", original_id="bb" * 32, patched_id="p2", suffix=".bin")
        self.assertEqual(store.find("p1").path, old)
        store.prune(new)
        self.assertEqual(store.find("p2").path.read_bytes(), b"new")
        with self.assertRaises(NothingToRestore):
            store.find("p1")
        self.assertEqual(sorted(p.name for p in Path(store.dir).iterdir()),
                         sorted([new.name, new.name.replace(".bin", ".json")]))



class ChildEnvTests(unittest.TestCase):
    def test_strips_pyinstaller_state(self):
        from unittest import mock

        from nosoliciting.common import child_env
        fake = {"PATH": "x", "_PYI_ARCHIVE_FILE": "a", "_PYI_APPLICATION_HOME_DIR": "b", "_MEIPASS2": "c",
                "TCL_LIBRARY": "d", "USERPROFILE": "e"}
        with mock.patch.dict(os.environ, fake, clear=True):
            self.assertEqual(child_env(), {"PATH": "x", "USERPROFILE": "e"})
            self.assertEqual(child_env(restart_self=True)["PYINSTALLER_RESET_ENVIRONMENT"], "1")


if __name__ == "__main__":
    unittest.main()
