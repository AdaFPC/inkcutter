"""A Cricut simulator: a Transport that behaves like the real machine.

Development, CI and demos should not need the (loud) hardware. This implements
the machine side of the wire protocol:

- plaintext queries (0x60/0x73/0x38/0xB9/0x72/0x71/0x84/0x68)
- the NewAES handshake for real: reply encrypted under the derived KEK, a
  session key chosen by the "machine", then AES-256-ECB both ways with
  checksum validation
- the vector queue: 0x43 frames raise the queued-vector count (the progress
  byte), frames are dropped when the queue is full, and the queue drains at a
  configurable rate so pacing/pause behaviour can be tested without sleeping
  through real cut speeds
- the ritual state: mat loaded bit, latched Go/Load press bits (driven by the
  test through `machine.press_go()` / `machine.press_load()`), lights

Byte-stuffing note: the real machine's replies are only known to escape
0x24 -> 0x5E 0xA2 (that is all the client un-stuffs). We do exactly that and
leave literal 0x5E alone.
"""

from __future__ import annotations

import os
import struct
import threading
import time

from ..aes import ecb_decrypt, ecb_encrypt
from .. import wire
from .base import Transport

CAPACITY = 160                    # queued vectors before frames are dropped


class VirtualCricut:
    """The simulated machine state; tests drive the buttons through this."""

    def __init__(self, machine_type=wire.MACHINE_TYPE_HELIUM2, drain_rate=1000.0):
        self.machine_type = machine_type
        self.drain_rate = drain_rate          # queued vectors per second
        self.firmware = 0x6A
        self.dial = 11
        self.mat_loaded = False
        self.lights = (0x46, 0x00)
        self.buttons = 0
        self.session_key = None
        self._queue = 0
        self._queue_at = time.monotonic()
        self._position = (4.06, 0.0)
        self.log = []

    # -- test-facing controls ------------------------------------------------
    def press_go(self):
        self.buttons |= 0x02

    def press_load(self):
        self.buttons |= 0x04

    def load_mat(self):
        self.mat_loaded = True

    def eject_mat(self):
        self.mat_loaded = False

    def set_dial(self, stop):
        self.dial = stop

    # -- internals -----------------------------------------------------------
    def _drain(self):
        now = time.monotonic()
        elapsed = now - self._queue_at
        drained = int(elapsed * self.drain_rate)
        if drained > 0:
            self._queue = max(0, self._queue - drained)
            self._queue_at = now
        return self._queue

    @property
    def progress(self):
        return self._drain()

    @property
    def fifo_free(self):
        return max(0, CAPACITY - self._drain())

    def _lights_byte(self):
        a, b = self.lights
        value = (b & 0x2E) | (a & 0x01)
        if self.mat_loaded:
            value |= 0x10
        return value & 0xFF


class VirtualTransport(Transport):
    """Accepts the same bytes the real machine would, replies in kind."""

    def __init__(self, machine=None, drain_rate=1000.0):
        self.machine = machine or VirtualCricut(drain_rate=drain_rate)
        self.name = "virtual"
        self._rx = bytearray()
        self._tx = bytearray()
        self._lock = threading.Lock()

    # -- Transport API -------------------------------------------------------
    def write(self, data: bytes):
        self._rx += bytes(data)
        with self._lock:
            self._consume()

    def read_reply(self, max_ms=1000) -> bytes:
        deadline = time.monotonic() + max_ms / 1000.0
        while time.monotonic() < deadline:
            if self._tx:
                out = bytes(self._tx)
                self._tx.clear()
                return out
            time.sleep(0.001)
        return b""

    def drain(self):
        self._rx.clear()
        self._tx.clear()

    def close(self):
        self.drain()

    # -- machine side --------------------------------------------------------
    def _consume(self):
        buf = self._rx
        while buf:
            hdr = buf[0]
            if hdr & 0x80:
                enc_len = 128 if (hdr & 0x7F) == 0 else (hdr & 0x7F)
                need = 1 + enc_len
                if len(buf) < need:
                    return
                block = bytes(buf[1:need])
                del buf[:need]
                self._on_encrypted(block)
            else:
                need = 1 + hdr
                if len(buf) < need or hdr == 0:
                    if hdr == 0:
                        del buf[:1]
                    return
                body = bytes(buf[1:need])
                del buf[:need]
                self._on_plain(body)

    def _on_plain(self, body):
        # frame body after the length header is [op][payload...]
        op = body[0] if body else 0
        m = self.machine
        m.log.append(("plain", op))

        if op == wire.OP_MACHINE_STATUS:
            payload = bytes([m.firmware]) + bytes(7)
            self._emit_plain(bytes([wire.OP_MACHINE_STATUS]) + payload)
        elif op == wire.OP_INTERFACE_STATE:
            body_out = bytes([wire.OP_INTERFACE_STATE, m._lights_byte(),
                              m.buttons, 0x03, min(m.progress, 255), m.dial])
            self._emit_plain(body_out)
        elif op == wire.OP_MATERIAL_DIAL:
            self._emit_plain(bytes([wire.OP_MATERIAL_DIAL, m.dial]))
        elif op == wire.OP_READ_POSITION:
            x, y = m._position
            self._emit_plain(bytes([wire.OP_READ_POSITION])
                             + struct.pack(">f", x) + struct.pack(">f", y))
        elif op == wire.OP_SET_LIGHTS:
            if len(body) >= 3:
                m.lights = (body[1], body[2])
            self._emit_plain(bytes([wire.OP_SET_LIGHTS]) + bytes(body[1:3]))
        elif op == wire.OP_CLEAR_BUTTONS:
            m.buttons = 0
            self._emit_plain(bytes([wire.OP_CLEAR_BUTTONS, 0x00]))
        elif op == wire.OP_ABORT:
            m._queue = 0
            self._emit_plain(bytes([wire.OP_ABORT, 0x00]))
        elif op == wire.OP_UNLOAD_MAT:
            m.eject_mat()
            self._emit_plain(bytes([wire.OP_UNLOAD_MAT, 0x00]))
        elif op == wire.OP_RESET_AES:
            m.session_key = None
            self._emit_plain(bytes([wire.OP_RESET_AES, 0x00]))
        elif op == wire.OP_NEWAES:
            self._on_newaes()
        else:
            self._emit_plain(bytes([op, 0x00]))

    def _on_newaes(self):
        m = self.machine
        key = os.urandom(32)
        m.session_key = key
        plain = bytes([0x01]) + key + os.urandom(15)
        encrypted = ecb_encrypt(plain, wire.kek_for_type(m.machine_type))
        self._emit_plain(encrypted, marker=0x30)

    def _on_encrypted(self, block):
        m = self.machine
        if m.session_key is None:
            self._emit_plain(bytes([0x00, 0x01]))
            return
        inner = ecb_decrypt(block, m.session_key)
        core_len = inner[0]                    # counts bytes after itself
        core = inner[1:1 + core_len]           # [op][payload...]
        if wire.checksum(inner[:1 + core_len]) != inner[-1]:
            self._emit_plain(bytes([0x00, 0x02]))       # bad checksum
            return
        op = core[0] if core else 0
        m.log.append(("enc", op))
        payload = core[1:]

        if op == wire.OP_MULTI_DRAW:
            vectors = len(payload) // 9
            fifo = m.fifo_free
            if vectors > fifo:
                # dropped: the queue cannot take it
                self._emit_encrypted(bytes([5, 0x01, op, 0x84, 0x01, fifo]))
                return
            m._queue += vectors
            if vectors >= 1:
                last = payload[(vectors - 1) * 9 + 1:(vectors - 1) * 9 + 9]
                if len(last) == 8:
                    m._position = (struct.unpack("<f", last[:4])[0],
                                   struct.unpack("<f", last[4:])[0])
            self._emit_encrypted(bytes([5, 0x00, op, 0x84, 0x01, m.fifo_free]))
        else:
            # generic acknowledgement, mirrors the observed [5 00 op 84 01 ..]
            self._emit_encrypted(bytes([5, 0x00, op, 0x84, 0x01, m.fifo_free]))

    # -- emit helpers --------------------------------------------------------
    def _emit_plain(self, body, marker=None):
        frame_body = body if marker is None else bytes([marker]) + body
        hdr = len(frame_body)
        if hdr > 0x7F:
            hdr = 0x80
        frame = bytes([hdr]) + frame_body
        self._tx += _escape(frame)

    def _emit_encrypted(self, core):
        """core: the decrypted-visible reply ([05][status][op][..][fifo]),
        padded to a block with the trailing checksum, then encrypted."""
        padded = (len(core) // 16 + 1) * 16
        inner = bytearray(padded)
        inner[:len(core)] = core
        inner[-1] = wire.checksum(core)
        ct = ecb_encrypt(bytes(inner), self.machine.session_key)
        hdr = 0x80 | (padded & 0x7F)
        self._tx += _escape(bytes([hdr]) + ct)


def _escape(data: bytes) -> bytes:
    out = bytearray()
    for b in data:
        if b == 0x24:
            out += b"\x5e\xa2"
        else:
            out.append(b)
    return bytes(out)
