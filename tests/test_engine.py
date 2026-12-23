import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from nosoliciting import engine
from nosoliciting.common import wait_until_settled
from nosoliciting.targets.base import Inspection, Target


class FakeApp(Target):
    """An app that may install an update (new version, unpatched) when it is closed."""
    key, name, process_names = "fake", "Fake", ("Fake.exe",)

    def __init__(self, root, running=True, patched=False, update_on_close=None, reopen_on_close=0):
        self.root, self.running, self.patched = root, running, patched
        self.version, self.update_on_close, self.reopen_on_close = "1.0", update_on_close, reopen_on_close
        self.events = []

    def find(self):
        return self.root

    def inspect(self, root):
        return Inspection(self.version, self.patched)

    def patch(self, root, log):
        self.events.append(f"patch {self.version}")
        self.patched = True
        return []

    def restore(self, root, log):
        self.events.append("restore")
        self.patched = False

    def launch_path(self, root):
        return root / "Fake.exe"

    def watch_paths(self, root):
        return [root / "Fake.exe"]

    def close(self):
        self.events.append("close")
        if self.update_on_close:
            self.version, self.patched, self.update_on_close = self.update_on_close, False, None
        self.running = self.reopen_on_close > 0
        self.reopen_on_close = max(0, self.reopen_on_close - 1)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "Fake.exe").write_bytes(b"MZ")

    def tearDown(self):
        self.tmp.cleanup()

    def run_engine(self, app, mode="patch"):
        logs = []
        with mock.patch.object(engine, "running_processes", lambda: {"fake.exe"} if app.running else set()), \
             mock.patch.object(engine, "close_processes", lambda names: app.close()), \
             mock.patch.object(engine, "wait_until_settled", lambda *a, **k: True), \
             mock.patch.object(engine, "launch", lambda p: (app.events.append("launch"), setattr(app, "running", True))):
            res = engine.run([app], mode, logs.append)
        return res, logs

    def test_patches_the_version_installed_while_closing(self):
        app = FakeApp(self.root, update_on_close="1.1")
        res, logs = self.run_engine(app)
        self.assertEqual(res.changed, ["Fake"])
        self.assertEqual(app.events, ["close", "patch 1.1", "launch"])
        self.assertTrue(any("updated itself from 1.0 to 1.1" in m for m in logs))

    def test_restore_skips_when_the_close_update_already_reverted(self):
        app = FakeApp(self.root, patched=True, update_on_close="1.1")
        res, _ = self.run_engine(app, "restore")
        self.assertEqual(res.unchanged, ["Fake"])
        self.assertEqual(app.events, ["close", "launch"])

    def test_closes_again_if_it_reopens_itself(self):
        app = FakeApp(self.root, reopen_on_close=1)
        res, logs = self.run_engine(app)
        self.assertEqual(app.events, ["close", "close", "patch 1.0", "launch"])
        self.assertTrue(any("closing it again" in m for m in logs))

    def test_gives_up_if_it_never_stays_closed(self):
        app = FakeApp(self.root, reopen_on_close=99)
        res, _ = self.run_engine(app)
        self.assertEqual(res.failed, ["Fake"])
        self.assertNotIn("patch 1.0", app.events)

    def test_not_running_is_not_closed_or_reopened(self):
        app = FakeApp(self.root, running=False)
        res, _ = self.run_engine(app)
        self.assertEqual(app.events, ["patch 1.0"])

    def test_respects_dont_close(self):
        app = FakeApp(self.root)
        with mock.patch.object(engine, "running_processes", lambda: {"fake.exe"}):
            res = engine.run([app], "patch", lambda m: None, close_running=False)
        self.assertEqual(res.failed, ["Fake"])
        self.assertEqual(app.events, [])


class SettleTests(unittest.TestCase):
    def test_waits_for_changes_to_stop(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.bin"
            f.write_bytes(b"0")

            def writer():
                for i in range(4):
                    time.sleep(0.3)
                    f.write_bytes(b"0" * (i + 2))
            threading.Thread(target=writer).start()
            start = time.monotonic()
            self.assertTrue(wait_until_settled([f], quiet=0.8, timeout=10))
            self.assertGreaterEqual(time.monotonic() - start, 1.2 + 0.8 - 0.3)

    def test_missing_file_times_out(self):
        self.assertFalse(wait_until_settled([Path("/nonexistent/file")], quiet=0.2, timeout=1))


if __name__ == "__main__":
    unittest.main()
