"""Pairing-window helper tests (no windows, no machine required)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# pair.test_machine is production code (a read-only machine check), but its
# name matches pytest's testfunc collection rule - alias it out of the way.
from cricut_link.pair import collect_inventory  # noqa: E402
from cricut_link.pair import test_machine as run_machine_check  # noqa: E402


class InventoryTest(unittest.TestCase):
    def test_inventory_is_strings_and_marks_auto(self):
        lines = collect_inventory()
        self.assertTrue(lines)
        for line in lines:
            self.assertIsInstance(line, str)
        self.assertTrue(any(line.startswith("auto ->") for line in lines))

    def test_inventory_on_virtual_free_machine(self):
        # with no Cricut present the inventory still assembles (CI-safe)
        self.assertTrue(
            any("paired Cricut MAC" in line for line in collect_inventory())
        )


class TestMachineTest(unittest.TestCase):
    def test_read_only_check_against_virtual(self):
        text = run_machine_check("virtual")
        self.assertIn("transport : virtual", text)
        self.assertIn("dial", text)
        self.assertIn("position", text)

    def test_bad_target_reports_failure(self):
        with self.assertRaises(Exception):
            run_machine_check("COM-DOES-NOT-EXIST-999")


if __name__ == "__main__":
    unittest.main()
