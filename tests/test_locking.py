"""Unit tests for the per-machine job lock (stdlib unittest, no hardware)."""

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link import locking  # noqa: E402


class LockingTest(unittest.TestCase):
    def setUp(self):
        self._old_dir = os.environ.get("CRICUT_LOCK_DIR")
        self._dir = tempfile.mkdtemp(prefix="cricut_lock_test_")
        os.environ["CRICUT_LOCK_DIR"] = self._dir

    def tearDown(self):
        if self._old_dir is None:
            os.environ.pop("CRICUT_LOCK_DIR", None)
        else:
            os.environ["CRICUT_LOCK_DIR"] = self._old_dir

    def test_acquire_and_release(self):
        with locking.machine_lock("COM4") as lock:
            self.assertIsNotNone(lock.path)
            path = lock.path
            self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(path))

    def test_second_acquire_fails_fast(self):
        with locking.machine_lock("COM4"):
            with self.assertRaises(locking.MachineBusy):
                locking.machine_lock("COM4").__enter__()

    def test_same_machine_different_spelling_collides(self):
        with locking.machine_lock("COM4"):
            with self.assertRaises(locking.MachineBusy):
                locking.machine_lock("com4").__enter__()

    def test_different_machines_do_not_collide(self):
        with locking.machine_lock("COM4"):
            with locking.machine_lock("COM5"):
                pass

    def test_mac_keying(self):
        self.assertEqual(locking.machine_key("AA:BB:CC:DD:EE:FF"),
                         "bt-AABBCCDDEEFF")
        self.assertEqual(locking.machine_key("mac:AA-BB-CC-DD-EE-FF"),
                         "bt-AABBCCDDEEFF")
        self.assertEqual(locking.machine_key("COM4"), "com-COM4")

    def test_stale_lock_broken_by_dead_pid(self):
        path = os.path.join(locking.lock_directory(),
                            locking.machine_key("COM4") + ".lock")
        with open(path, "w", encoding="utf-8") as fh:
            import json
            json.dump({"pid": 999999999, "machine": "COM4",
                       "started": time.time()}, fh)
        with locking.machine_lock("COM4") as lock:
            self.assertIsNotNone(lock.path)

    def test_live_foreign_pid_is_respected(self):
        path = os.path.join(locking.lock_directory(),
                            locking.machine_key("COM4") + ".lock")
        with open(path, "w", encoding="utf-8") as fh:
            import json
            json.dump({"pid": os.getpid(), "machine": "COM4",
                       "started": time.time()}, fh)
        self.assertIsNone(locking.try_acquire("COM4"))


if __name__ == "__main__":
    unittest.main()
