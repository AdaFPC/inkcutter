"""Cross-platform driver dispatch tests (POSIX parts skip on Windows)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link import drivers  # noqa: E402
from cricut_link.drivers import (
    Transport,
    open_transport,  # noqa: E402
    looks_like_mac,
)


class DispatchTest(unittest.TestCase):
    def test_virtual_transport_everywhere(self):
        transport = open_transport("virtual")
        self.assertIsInstance(transport, Transport)
        transport.close()

    def test_serial_class_matches_platform(self):
        cls = drivers._serial_class()
        if sys.platform == "win32":
            self.assertEqual(cls.__module__, "cricut_link.drivers.serial")
        else:
            self.assertEqual(cls.__module__, "cricut_link.drivers.posix_serial")

    def test_rfcomm_stub_raises_off_windows(self):
        if sys.platform == "win32":
            self.skipTest("Windows has a real RFCOMM driver")
        with self.assertRaises(NotImplementedError):
            drivers._rfcomm_class()("AA:BB:CC:DD:EE:FF")

    def test_module_import_never_pulls_native_libs(self):
        # importing the package must not load Ws2_32/kernel32 on POSIX
        import cricut_link.drivers as d

        self.assertTrue(hasattr(d, "open_transport"))


class DiscoveryHelpersTest(unittest.TestCase):
    def test_mac_detection(self):
        self.assertTrue(looks_like_mac("AA:BB:CC:DD:EE:FF"))
        self.assertTrue(looks_like_mac("aabbccddeeff"))
        self.assertFalse(looks_like_mac("COM4"))

    def test_find_cricut_port_explicit_passthrough(self):
        self.assertEqual(drivers.find_cricut_port("/dev/ttyUSB0"), "/dev/ttyUSB0")


@unittest.skipIf(sys.platform == "win32", "POSIX-only")
class PosixSerialTest(unittest.TestCase):
    def test_module_imports_and_helpers_work(self):
        from cricut_link.drivers import posix_serial as ps

        self.assertTrue(callable(ps.candidate_ports))
        self.assertFalse(ps.is_cricut_device("/dev/ttyNOPE"))

    def test_missing_port_raises(self):
        from cricut_link.drivers.posix_serial import SerialTransport

        with self.assertRaises((OSError, PermissionError)):
            SerialTransport("/dev/ttyDOES-NOT-EXIST-42")


@unittest.skipIf(sys.platform == "win32", "POSIX-only")
class UdevDetectionTest(unittest.TestCase):
    """The udevadm matcher once uppercased the property blob but kept the
    needle lowercase - it could never match, so plain /dev/ttyACM0 Cricuts
    went unflagged."""

    def test_lowercase_property_blob_matches(self):
        from cricut_link.drivers.posix_serial import _udev_blob_is_cricut

        blob = (
            "DEVPATH=/devices/virtual/tty/ttyACM0\n"
            "ID_VENDOR_ID=20d3\nID_MODEL_ID=505a\n"
        )
        self.assertTrue(_udev_blob_is_cricut(blob))

    def test_other_vendor_rejected(self):
        from cricut_link.drivers.posix_serial import _udev_blob_is_cricut

        self.assertFalse(_udev_blob_is_cricut("ID_VENDOR_ID=1a86\n"))


@unittest.skipIf(sys.platform == "win32", "POSIX-only")
class BaudTest(unittest.TestCase):
    def test_unsupported_baud_fails_before_open(self):
        from cricut_link.drivers.posix_serial import SerialError, SerialTransport

        with self.assertRaises(SerialError):
            SerialTransport("/dev/ttyDOES-NOT-EXIST-42", baud=921600)


if __name__ == "__main__":
    unittest.main()
