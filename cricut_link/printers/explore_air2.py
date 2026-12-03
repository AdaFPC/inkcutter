"""Cricut Explore Air 2 (HELIUM2): motion sequence + button ritual.

The ritual, matching Design Space:

  send            -> machine blinks Load until it sees the mat,
                     then blinks Go; the user presses Go and it cuts
  Go while cutting -> pause (the machine starves its move buffer)
  Go while paused  -> resume
  Load while paused-> abort and eject the mat
  Load while cutting -> ignored (Design Space does the same)
  cut finished    -> machine blinks Load/Eject; Go repeats the same cut,
                     Load/Eject ejects the mat

Pause is implemented by flow control: the machine executes what is in its
buffer and waits for more vectors, so stopping the stream pauses it and
continuing the stream resumes it.
"""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass

from .. import wire
from .base import Cancelled, CutJob, CutResult, Printer, Unloaded

# --- job constants (captured from Design Space) ---
OP_BEGINDRAW = 0x21
OP_ENDDRAW = 0x22
OP_SET_MACHINE = 0x30
OP_GEOMETRY = 0x31
OP_SPEED = 0xA1
OP_ORIENT_BLADE = 0x76
P31 = bytes.fromhex(
    "400000003ecccccd400000003ecccccd"
    "40400000421a666640400000421a6666"
)
SPEED = [
    bytes.fromhex("00610000012c"),
    bytes.fromhex("00860000012c"),
    bytes.fromhex("005e00000096"),
    bytes.fromhex("008300000096"),
]
PARK = (4.0, 0.0)
VECTORS_PER_FRAME = 13          # 13 * 9 + 2 header = 119 -> one 128-byte block
MAX_FRAME_ATTEMPTS = 300

# Pacing keeps the machine's move FIFO nearly empty so that a Go press pauses
# the cut within about a frame instead of after the whole buffer drains.
PACING_START = 0.4              # seconds between frames
PACING_HIGH = 120               # fifo free slots: machine is keeping up
PACING_LOW = 24                 # fifo free slots: buffer is filling

# --- interface bits ---
BUTTON_GO = 0x02                # Go/Pause pressed (latched; cleared by 0x71)
BUTTON_LOAD = 0x08              # Load/Eject pressed (verify with cricut_link.watch)
LIGHT_MAT = 0x10                # mat loaded

LIGHT_LOAD_BLINK = (0x46, 0x20)  # blinking load prompt / "done"
LIGHT_GO_BLINK = (0x02, 0x08)    # blinking Go prompt / "paused"
LIGHT_GO_SOLID = (0x02, 0x04)    # Go solid - running
LIGHT_BUSY = (0x01, 0x01)
LIGHT_OFF = (0x46, 0x00)


def set_machine_state(pressure: int) -> bytes:
    b = bytearray.fromhex("2800000d0c03e803e800")
    b += bytes([(pressure >> 8) & 0xFF, pressure & 0xFF])
    return bytes(b)


def _f32le(v: float) -> bytes:
    return struct.pack("<f", v)


def vector_entries(polylines):
    """[type][x f32 LE][y f32 LE]; type 2 = pen-up MOVE, 0 = pen-down LINE."""
    entries = []
    for pl in polylines:
        for i, (x, y) in enumerate(pl):
            entries.append(bytes([2 if i == 0 else 0]) + _f32le(x) + _f32le(y))
    return entries


def park_frame() -> bytes:
    out = b""
    for _ in range(2):
        out += bytes([2]) + _f32le(PARK[0]) + _f32le(PARK[1])
    return out


def chunk(entries, size=VECTORS_PER_FRAME):
    return [b"".join(entries[i:i + size]) for i in range(0, len(entries), size)]


@dataclass
class MachineState:
    lights: int = 0
    buttons: int = 0
    progress: int = 0
    dial: int = 0

    @property
    def mat_loaded(self):
        return bool(self.lights & LIGHT_MAT)

    @property
    def go_pressed(self):
        return bool(self.buttons & BUTTON_GO)

    @property
    def load_pressed(self):
        return bool(self.buttons & BUTTON_LOAD)


class ExploreAir2(Printer):
    name = "Cricut Explore Air 2"
    machine_type = wire.MACHINE_TYPE_HELIUM2

    def __init__(self, session, **kw):
        super().__init__(session, **kw)
        self.state_seen = None
        self._last_state_body = None

    # ------------------------------------------------------------- interface
    def state(self) -> MachineState:
        return self._state_raw()[1]

    def _state_raw(self):
        """One 0x73 query; returns (raw body, state or None). Logs changes."""
        try:
            body = self.session.interface_state()
        except Exception as exc:
            body = b""
            if self._last_state_body != b"error":
                self._last_state_body = b"error"
                self.log("  state: link error %s" % exc)
            return body, None
        st = None
        if len(body) >= 6 and body[0] == wire.OP_INTERFACE_STATE:
            st = MachineState(lights=body[1], buttons=body[2],
                              progress=body[4], dial=body[5])
            self.state_seen = st
        if body != self._last_state_body:
            self._last_state_body = body
            self.log("  state %s" % (body.hex(" ") if body else "(no reply)"))
        return body, st

    def lights(self, a, b):
        return self.session.set_lights(a, b)

    def clear_buttons(self):
        return self.session.clear_buttons()

    def position(self):
        return self.session.position()

    def unload(self):
        self.log("ejecting mat")
        try:
            self.session.unload_mat()
        except Exception as exc:
            self.log("unload failed: %s" % exc)

    # ------------------------------------------------------------------ ritual
    def execute(self, job: CutJob) -> CutResult:
        result = CutResult()
        self.session.handshake(log=self.log)

        first = True
        while True:
            if self.cancelled():
                raise Cancelled()

            if first:
                self.clear_buttons()
                if job.wait_mat:
                    self._prompt("load a mat")
                    self.lights(*LIGHT_LOAD_BLINK)
                    if not self._wait(lambda st: st.mat_loaded, "mat loaded"):
                        raise Cancelled("cancelled while waiting for the mat")
                    time.sleep(1.0)
                if job.wait_go:
                    self._prompt("press Go to start")
                    self.clear_buttons()
                    self.lights(*LIGHT_GO_BLINK)
                    if not self._wait(lambda st: st.go_pressed, "Go button"):
                        raise Cancelled("cancelled while waiting for Go")
                    self.clear_buttons()

            self.lights(*LIGHT_GO_SOLID)
            self.log("running")

            self.clear_buttons()
            try:
                self._cut(job)
            except Unloaded:
                result.paused = True
                self.unload()
                result.unloaded = True
                result.reason = "unloaded while paused"
                self.lights(*LIGHT_OFF)
                break

            result.cuts += 1
            first = False

            if job.unload:
                self.unload()
                result.unloaded = True
                self.lights(*LIGHT_OFF)
                break

            if not job.repeat:
                self.lights(*LIGHT_OFF)
                break

            # done: blink Load/Eject, wait for the next decision
            self.lights(*LIGHT_LOAD_BLINK)
            self._prompt("done - Go cuts the same job again, Load/Eject unloads")
            self.clear_buttons()
            self._settle(2.0)
            action = self._wait(
                lambda st: st.go_pressed or st.load_pressed,
                "Go (repeat) or Load/Eject (unload)")
            if action != "go":
                self.unload()
                result.unloaded = True
                result.reason = "unloaded after job"
                self.lights(*LIGHT_OFF)
                break
            self.clear_buttons()
            self.log("repeating the same cut")
            result.repeats += 1
            # a fresh session per cut, like Design Space
            self.session.handshake(log=self.log)

        result.position = self.position()
        self.log("job complete: %s" % result)
        return result

    # ------------------------------------------------------------------ pieces
    def _prompt(self, text):
        self.log(text)

    def _gap(self, delay):
        """Wait between frames, honouring the buttons (pause = flow control)."""
        deadline = time.monotonic() + delay
        while not self.cancelled():
            _body, st = self._state_raw()
            if st and st.go_pressed:
                self.clear_buttons()
                if self._pause() == "unload":
                    return "unload"
                deadline = time.monotonic() + delay
            # Load/Eject while cutting is ignored, like Design Space
            if time.monotonic() >= deadline:
                return None
            time.sleep(self.poll)
        raise Cancelled()

    def _wait(self, cond, what):
        self.log("waiting: %s" % what)
        misses = 0
        while not self.cancelled():
            body, st = self._state_raw()
            if not body:
                misses += 1
                if misses % 25 == 0:            # link went quiet; resync
                    try:
                        self.session.machine_status(800)
                    except Exception:
                        pass
            else:
                misses = 0
            if st and cond(st):
                return "go" if st.go_pressed else "load"
            time.sleep(self.poll)
        return None

    def _enc(self, op, payload, label, wait_ms=1000):
        for attempt in range(1, MAX_FRAME_ATTEMPTS + 1):
            r = self.session.send_enc(op, payload, wait_ms)
            dropped = len(r) > 2 and r[1] == 0x01 and r[2] == op
            if dropped:
                self.log("  %-18s DROPPED (retry %d)" % (label, attempt))
                time.sleep(0.5)
                continue
            self.log("  %-18s -> %s" % (label, r[:8].hex(" ")))
            return r
        raise RuntimeError("machine kept dropping %s" % label)

    def _send_frame(self, body, label, last_fifo):
        need = len(body) // 9 + 2
        for attempt in range(1, MAX_FRAME_ATTEMPTS + 1):
            if self.cancelled():
                raise Cancelled()
            r = self.session.send_enc(wire.OP_MULTI_DRAW, body, 1500)
            if len(r) > 5:
                last_fifo = r[5]
            if not (len(r) > 1 and r[1] == 0x01):
                self.log("  %-22s ok fifo=%s" % (label, last_fifo))
                return last_fifo
            short = need - max(last_fifo, 0)
            time.sleep(min(3.0, max(0.3, short * 0.1)))
        raise RuntimeError("machine kept dropping %s" % label)

    def _cut(self, job: CutJob):
        self.session.abort()                       # reset cut state, as Design Space does
        self.lights(*LIGHT_BUSY)

        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")
        self._enc(OP_SET_MACHINE, set_machine_state(job.pressure),
                  "SetMachineState p=%d" % job.pressure)
        self._enc(OP_GEOMETRY, P31, "geometry 0x31")
        for i, sp in enumerate(SPEED):
            self._enc(OP_SPEED, sp, "speed 0xA1[%d]" % i)
        self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw")
        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")
        self._enc(OP_ORIENT_BLADE, bytes.fromhex("0000003e00000080"),
                  "OrientBlade", 3000)
        self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw")

        frames = chunk(vector_entries(job.polylines))
        last_fifo = -1
        gap = PACING_START
        for i, body in enumerate(frames, 1):
            if self.cancelled():
                raise Cancelled()

            # The gap between frames is where a Go press becomes a pause.
            if self._gap(gap) == "unload":
                raise Unloaded()

            last_fifo = self._send_frame(
                body, "MultiDrawVector %d/%d" % (i, len(frames)), last_fifo)
            self.progress(i, len(frames))

            # Adapt the pacing to how fast the machine drains its FIFO.
            if last_fifo is not None and last_fifo >= 0:
                if last_fifo >= PACING_HIGH:
                    gap = max(0.05, gap * 0.7)
                elif last_fifo <= PACING_LOW:
                    gap = min(3.0, gap * 1.6)

        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")

        if job.park:
            self.log("parking carriage")
            self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw(park)")
            self._send_frame(park_frame(), "park", last_fifo)
            self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw(park)")

        self.log("job sent (%d frames)" % len(frames))

    def _settle(self, timeout=2.0):
        """Wait until the button bits read 0 (or timeout) so a stale latch or
        duplicated frame cannot count as a fresh press."""
        deadline = time.monotonic() + timeout
        while not self.cancelled() and time.monotonic() < deadline:
            _body, st = self._state_raw()
            if st and not (st.buttons & (BUTTON_GO | BUTTON_LOAD)):
                return True
            time.sleep(self.poll)
        return False

    def _pause(self):
        """Machine is starving; decide what the user wants next."""
        self.log("paused - Go resumes, Load/Eject unloads")
        self.lights(*LIGHT_GO_BLINK)
        self.clear_buttons()
        self._settle(2.0)

        while not self.cancelled():
            _body, st = self._state_raw()
            if st:
                if st.go_pressed:
                    self.clear_buttons()
                    self.lights(*LIGHT_GO_SOLID)
                    self.log("resumed")
                    return "resume"
                if st.load_pressed:
                    self.clear_buttons()
                    self.log("load/eject pressed (buttons=0x%02x)" % st.buttons)
                    return "unload"
            time.sleep(self.poll)
        raise Cancelled()

    def abort_and_lights_off(self):
        try:
            self.session.abort()
        except Exception:
            pass
        try:
            self.lights(*LIGHT_OFF)
        except Exception:
            pass
