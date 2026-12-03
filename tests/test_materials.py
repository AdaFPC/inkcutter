"""Material preset loading and dial mapping tests."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link import materials                                     # noqa: E402


class MaterialsTest(unittest.TestCase):
    def test_shipped_file_loads(self):
        data = materials.load("explore_air2")
        self.assertEqual(data["machine_type"], 10)
        self.assertIn("13", data["dial_stops"])

    def test_known_dial_pressures(self):
        data = materials.load("explore_air2")
        self.assertEqual(materials.pressure_for_dial(data, 3), 157)    # Paper
        self.assertEqual(materials.pressure_for_dial(data, 11), 249)   # Cardstock
        self.assertEqual(materials.pressure_for_dial(data, 13), 272)   # Bonded Fabric

    def test_labels(self):
        data = materials.load("explore_air2")
        self.assertEqual(materials.label_for_dial(data, 11), "Cardstock")
        self.assertEqual(materials.label_for_dial(data, 13), "Bonded Fabric")

    def test_unknown_dial_falls_back_to_default(self):
        data = materials.load("explore_air2")
        self.assertEqual(materials.pressure_for_dial(data, 99),
                         data["defaults"]["pressure"])

    def test_pressure_bounds_validated(self):
        bad = {"dial_stops": {"3": {"label": "X", "pressure": 9999}}}
        with self.assertRaises(materials.MaterialError):
            materials._validate(bad, "test")

    def test_passes_validated(self):
        bad = {"dial_stops": {"3": {"label": "X", "passes": 0}}}
        with self.assertRaises(materials.MaterialError):
            materials._validate(bad, "test")

    def test_missing_file_raises(self):
        with self.assertRaises(materials.MaterialError):
            materials.load("does_not_exist")

    def test_printer_dial_material_on_virtual(self):
        from cricut_link.drivers.virtual import VirtualTransport
        from cricut_link.printers.explore_air2 import ExploreAir2
        from cricut_link.wire import Session
        transport = VirtualTransport()
        transport.machine.load_mat()
        transport.machine.set_dial(13)
        with transport:
            printer = ExploreAir2(Session(transport))
            info = printer.dial_material()
        self.assertIsNotNone(info)
        pressure, label, passes = info
        self.assertEqual(pressure, 272)
        self.assertEqual(label, "Bonded Fabric")
        self.assertEqual(passes, 1)


if __name__ == "__main__":
    unittest.main()
