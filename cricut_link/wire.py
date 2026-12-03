"""Cricut wire protocol (framing, checksums, AES session).

This layer knows nothing about transports or machines. It takes any object with
``write`` / ``read_reply`` / ``drain`` and turns bytes into messages.

Plaintext frame : [len][op][payload]              len = bytes after len, NO checksum
Encrypted frame : [0x80|encLen][AES-256-ECB(inner)]
                  inner = [len][op][payload] zero-padded to the next 16-byte
                  multiple; the 8-bit sum of the core sits in the last byte of
                  the block.
Reply           : [hdr][body]; hdr & 0x80 => body is encrypted; the byte pair
                  0x5E 0xA2 un-stuffs to 0x24.

Motion requires a NewAES handshake. The machine answers a 0xC7 (48 random
bytes, first byte = slot) with 48 bytes that decrypt under a per-machine-type
KEK; the decrypted block starts 0x01 and the next 32 bytes are the AES-256
session key.
"""

from __future__ import annotations

import os
import struct
import time

from .aes import ecb_decrypt, ecb_encrypt

# --- opcodes (the subset used here) ---
OP_MACHINE_STATUS = 0x60
OP_INTERFACE_STATE = 0x73
OP_MATERIAL_DIAL = 0x38
OP_SET_LIGHTS = 0x72
OP_CLEAR_BUTTONS = 0x71
OP_UNLOAD_MAT = 0x84
OP_ABORT = 0x68
OP_READ_POSITION = 0xB9
OP_NEWAES = 0xC7
OP_RESET_AES = 0xCF
OP_MULTI_DRAW = 0x43

# Design Space machine type ids.
MACHINE_TYPE_WARRO = 9
MACHINE_TYPE_HELIUM = 8
MACHINE_TYPE_HELIUM2 = 10

MACHINE_NAMES = {
    MACHINE_TYPE_HELIUM: "Cricut Explore Air",
    MACHINE_TYPE_WARRO: "Cricut Explore",
    MACHINE_TYPE_HELIUM2: "Cricut Explore Air 2",
}

# Per-machine-type 64-byte "base buffer" from which the KEK is derived.
# Provenance: published by the OpenCutter interoperability project (MIT) for the
# Explore Air 2, which recovered it from Cricut's own software. Override with
# CRICUT_BASE_BUFFER_HELIUM2 (128 hex chars) if you extract your own.
_HELIUM2_BASE = bytes.fromhex(
    "204c63cd413760ad33e2142121165655"
    "728372dd44c351db15947136336078aa"
    "21d913388505788b568a3787112c2500"
    "011e64e570b231cb56c9868605401618"
)


def base_buffer(machine_type=MACHINE_TYPE_HELIUM2) -> bytes:
    if machine_type == MACHINE_TYPE_HELIUM2:
        env = os.environ.get("CRICUT_BASE_BUFFER_HELIUM2")
        if env:
            raw = bytes.fromhex(env.strip())
            if len(raw) != 64:
                raise ValueError("base buffer must be 64 bytes (128 hex chars)")
            return raw
        return _HELIUM2_BASE
    raise ValueError("no base buffer for machine type %d" % machine_type)


def kek_from_base(base: bytes) -> bytes:
    """KEK[i] = base[63 - 2i] - the odd-indexed bytes of the base, reversed."""
    if len(base) != 64:
        raise ValueError("base buffer must be 64 bytes")
    return bytes(base[63 - 2 * i] for i in range(32))


def kek_for_type(machine_type=MACHINE_TYPE_HELIUM2) -> bytes:
    return kek_from_base(base_buffer(machine_type))


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def plain_frame(op: int, payload: bytes = b"") -> bytes:
    if len(payload) > 0x7E:
        # a header byte >= 0x80 would read as an encrypted frame
        raise ValueError("plaintext frame payload too long: %d > 126" % len(payload))
    return bytes([1 + len(payload), op]) + payload


def enc_frame(op: int, payload: bytes, key: bytes) -> bytes:
    core = plain_frame(op, payload)
    padded = (len(core) // 16 + 1) * 16
    inner = bytearray(padded)
    inner[: len(core)] = core
    inner[-1] = checksum(core)
    ct = ecb_encrypt(bytes(inner), key)
    return bytes([0x80 | (padded & 0x7F)]) + ct


def unescape(data: bytes) -> bytes:
    """Undo the machine's byte stuffing: 0x5E 0xA2 -> 0x24."""
    out = bytearray()
    i = 0
    while i < len(data):
        if data[i] == 0x5E and i + 1 < len(data) and data[i + 1] == 0xA2:
            out.append(0x24)
            i += 2
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def body_len(hdr: int) -> int:
    return 128 if hdr == 0x80 else (hdr & 0x7F)


def _f32_be(b: bytes) -> float:
    return struct.unpack(">f", b)[0]


class Session:
    """One open link to the machine (transport-agnostic)."""

    def __init__(self, transport, kek=None, log=None):
        self.link = transport
        self.kek = kek if kek is not None else kek_for_type()
        self.key = None
        self._log = log or (lambda msg: None)

    # ---------------------------------------------------------------- plaintext
    def query(self, op, payload=b"", wait_ms=1000):
        self.link.write(plain_frame(op, payload))
        return self._parse_body(self.link.read_reply(wait_ms))

    @staticmethod
    def _parse_body(raw):
        if not raw:
            return b""
        u = unescape(raw)
        n = body_len(u[0])
        return u[1 : 1 + n]

    def machine_status(self, wait_ms=1000):
        return self.query(OP_MACHINE_STATUS, b"\x00\x00\x00", wait_ms)

    def interface_state(self, wait_ms=1000):
        return self.query(OP_INTERFACE_STATE, b"", wait_ms)

    def dial(self, tries=3):
        for _ in range(tries):
            body = self.query(OP_MATERIAL_DIAL, b"\x00\x00\x00", 1000)
            if len(body) >= 2 and body[0] == OP_MATERIAL_DIAL:
                return body[1]
            self.link.drain()
        return None

    def position(self, wait_ms=600):
        body = self.query(OP_READ_POSITION, b"", wait_ms)
        if len(body) < 9 or body[0] != OP_READ_POSITION:
            return None
        return _f32_be(body[1:5]), _f32_be(body[5:9])

    def set_lights(self, a, b):
        return self.query(OP_SET_LIGHTS, bytes([a & 0xFF, b & 0xFF]), 600)

    def clear_buttons(self):
        return self.query(OP_CLEAR_BUTTONS, b"\x0f", 600)

    def abort(self):
        return self.query(OP_ABORT, b"", 1000)

    def unload_mat(self):
        return self.query(OP_UNLOAD_MAT, b"\x03\x00\x00", 3000)

    # ------------------------------------------------------------ key exchange
    def handshake(self, slot=7, log=None, attempts=3):
        log = log or self._log
        last = None
        for attempt in range(1, attempts + 1):
            try:
                self.machine_status(800)  # resync the machine's frame parser
            except Exception:
                pass
            self.link.drain()

            self.link.write(plain_frame(OP_RESET_AES, os.urandom(3)))
            self.link.read_reply(600)
            for _ in range(6):
                if not self.link.read_reply(150):
                    break
            self.link.drain()

            payload = bytes([slot & 0xFF]) + os.urandom(47)
            self.link.write(plain_frame(OP_NEWAES, payload))
            key = self._read_new_aes_response()
            if key is not None:
                self.key = key
                log(
                    "NewAES handshake OK on attempt %d (session key %s...)"
                    % (attempt, key[:4].hex())
                )
                return key
            last = RuntimeError("NewAES handshake did not complete")
            log("NewAES attempt %d failed" % attempt)
        raise last or RuntimeError("NewAES handshake failed")

    def _read_new_aes_response(self):
        acc = b""
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            chunk = self.link.read_reply(400)
            if chunk:
                acc += chunk
            u = unescape(acc)
            i = u.find(b"\x30")
            if i >= 0 and len(u) - i >= 49:
                plain = ecb_decrypt(u[i + 1 : i + 49], self.kek)
                if plain[0] == 0x01:
                    return plain[1:33]
                self._log(
                    "handshake block did not start with 0x01 "
                    "(got %02x) - wrong KEK or stale bytes" % plain[0]
                )
        return None

    # -------------------------------------------------------------- encrypted
    def send_enc(self, op, payload=b"", wait_ms=1000):
        if self.key is None:
            raise RuntimeError("no session key; run handshake() first")
        self.link.write(enc_frame(op, payload, self.key))
        u = unescape(self.link.read_reply(wait_ms))
        if not u:
            return b""
        n = body_len(u[0])
        body = u[1 : 1 + n]
        if (u[0] & 0x80) and body and len(body) % 16 == 0:
            return ecb_decrypt(body, self.key)
        return body
