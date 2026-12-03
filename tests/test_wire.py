"""Wire framing, checksum and KEK derivation tests (previously only covered
indirectly through the virtual machine)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link import wire  # noqa: E402
from cricut_link.aes import ecb_decrypt  # noqa: E402


class PlainFrameTest(unittest.TestCase):
    def test_header_counts_bytes_after_itself(self):
        self.assertEqual(wire.plain_frame(0x60, b"\x01\x02"), b"\x03\x60\x01\x02")

    def test_payload_at_the_limit_fits(self):
        frame = wire.plain_frame(0x43, bytes(126))
        self.assertEqual(frame[0], 127)

    def test_oversized_payload_refuses_instead_of_looking_encrypted(self):
        # a length byte >= 0x80 would parse as an encrypted header
        with self.assertRaises(ValueError):
            wire.plain_frame(0x43, bytes(127))


class UnescapeTest(unittest.TestCase):
    def test_stuff_pair_decodes(self):
        self.assertEqual(wire.unescape(b"\x5e\xa2"), b"\x24")

    def test_trailing_escape_stays_literal(self):
        self.assertEqual(wire.unescape(b"\x01\x5e"), b"\x01\x5e")

    def test_plain_5e_is_left_alone(self):
        self.assertEqual(wire.unescape(b"\x5e\x31"), b"\x5e\x31")


class EncFrameTest(unittest.TestCase):
    def test_round_trip_preserves_core_and_checksum(self):
        key = bytes(range(32))
        frame = wire.enc_frame(wire.OP_MULTI_DRAW, b"\x01\x02\x03", key)
        self.assertTrue(frame[0] & 0x80)
        inner = ecb_decrypt(frame[1:], key)
        self.assertEqual(len(inner) % 16, 0)
        core_len = inner[0]
        core = inner[: 1 + core_len]
        self.assertEqual(core[1], wire.OP_MULTI_DRAW)
        self.assertEqual(inner[-1], wire.checksum(core))

    def test_checksum_never_overwrites_core(self):
        # core lengths that are one less than a block would collide if the
        # padding logic were off by one
        key = bytes(32)
        for payload_len in (0, 13, 14, 15, 30, 31):
            frame = wire.enc_frame(0x21, bytes(payload_len), key)
            inner = ecb_decrypt(frame[1:], key)
            core_len = inner[0]
            self.assertLess(1 + core_len, len(inner), "checksum ate core")
            self.assertEqual(inner[-1], wire.checksum(inner[: 1 + core_len]))


class BodyLenTest(unittest.TestCase):
    def test_encrypted_zero_length_means_128(self):
        self.assertEqual(wire.body_len(0x80), 128)

    def test_plain_header(self):
        self.assertEqual(wire.body_len(0x43), 0x43)


class KekTest(unittest.TestCase):
    def test_kek_is_odd_bytes_of_base_reversed(self):
        base = bytes(range(64))
        kek = wire.kek_from_base(base)
        self.assertEqual(len(kek), 32)
        self.assertEqual(kek[0], base[63])
        self.assertEqual(kek[-1], base[1])

    def test_unknown_machine_type_raises(self):
        with self.assertRaises(ValueError):
            wire.base_buffer(machine_type=99)

    def test_env_override_validated(self):
        good = "ab" * 64
        os.environ["CRICUT_BASE_BUFFER_HELIUM2"] = good
        try:
            self.assertEqual(wire.base_buffer(), bytes.fromhex(good))
            os.environ["CRICUT_BASE_BUFFER_HELIUM2"] = "ab" * 16
            with self.assertRaises(ValueError):
                wire.base_buffer()
        finally:
            del os.environ["CRICUT_BASE_BUFFER_HELIUM2"]


if __name__ == "__main__":
    unittest.main()
