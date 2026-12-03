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
P31 = bytes.fromhex("400000003ecccccd400000003ecccccd40400000421a666640400000421a6666")
SPEED = [
    bytes.fromhex("00610000012c"),
    bytes.fromhex("00860000012c"),
    bytes.fromhex("005e00000096"),
    bytes.fromhex("008300000096"),
]
PARK = (4.0, 0.0)
VECTORS_PER_FRAME = 13  # what fits in one 128-byte encrypted block
MAX_FRAME_ATTEMPTS = 300

# The machine buffers whatever we stream and executes it at its own pace; the
# 0x73 "progress" byte tracks the queued vector count (observed: +13 per
# 13-vector frame, draining steadily during a pause). Streaming in small
# frames and refilling only when the queue is nearly empty is what makes a
# Go press pause the head within a couple of seconds - a deep queue would
# keep cutting for tens of seconds.
FRAME_VECTORS = 4  # vectors per 0x43 frame while streaming
QUEUE_LOW = 2  # refill the queue when it drains this far

# --- interface bits ---
BUTTON_GO = 0x02  # Go/Pause pressed (latched; cleared by 0x71)
BUTTON_LOAD = 0x04  # Load/Eject pressed (observed live, 5 s hold)
LIGHT_MAT = 0x10  # mat loaded

LIGHT_LOAD_BLINK = (0x46, 0x20)  # blinking load prompt / "done"
LIGHT_GO_BLINK = (0x02, 0x08)  # blinking Go prompt / "paused"
LIGHT_GO_SOLID = (0x02, 0x04)  # Go solid - running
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
    """Batch entries into full frames (used by tools/tests, not by streaming)."""
    return [b"".join(entries[i : i + size]) for i in range(0, len(entries), size)]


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
    preset_name = "explore_air2"

    def __init__(self, session, **kw):
        # position_cb(x, y): sampled during the pacing gaps for live
        # visualization (CricutCam). Costs one 0xB9 query per sample.
        self.position_cb = kw.pop("position_cb", None)
        self._samples = 0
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
            st = MachineState(
                lights=body[1], buttons=body[2], progress=body[4], dial=body[5]
            )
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

    def dial_material(self):
        """(pressure, label, passes) for the current dial position, or None."""
        try:
            from .. import materials

            data = materials.load(self.preset_name)
            dial = self.session.dial()
            if dial is None:
                return None
            return (
                materials.pressure_for_dial(data, dial),
                materials.label_for_dial(data, dial),
                materials.passes_for_dial(data, dial),
            )
        except Exception:
            return None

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
                    self._settle(2.0)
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
            action = self._wait_press("Go (repeat) or Load/Eject (unload)")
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

        # one live position read-out; on a dead link the job still completes
        try:
            result.position = self.position()
        except Exception:
            result.position = None
        self.log("job complete: %s" % result)
        return result

    # ------------------------------------------------------------------ pieces
    def _prompt(self, text):
        self.log(text)

    def _check_control(self):
        """Honour the UI window: pause holds the stream, abort stops the job."""
        if self.control is None:
            return
        action = self.control()
        if action == "abort":
            raise Cancelled("aborted from the job window")
        if action == "pause":
            self._ui_pause()

    def _ui_pause(self):
        self.log(
            "paused from the job window - Go on the machine or Resume "
            "in the window to continue"
        )
        self.lights(*LIGHT_GO_BLINK)
        while not self.cancelled():
            action = self.control() if self.control else None
            if action == "abort":
                raise Cancelled("aborted from the job window")
            if action == "resume":
                break
            st = self.state()
            if st and st.go_pressed:  # the machine button too
                self.clear_buttons()
                break
            time.sleep(self.poll)
        self.clear_buttons()
        self.lights(*LIGHT_GO_SOLID)
        self.log("resumed")

    def _drain(self):
        """Wait until the machine's move queue has nearly emptied.

        The 0x73 progress byte is the queued vector count. Refilling only at
        QUEUE_LOW keeps a Go press able to stop the head within a couple of
        seconds; a deep queue would keep cutting for tens of seconds.

        Returns None to proceed, or "unload" if the user ejected while paused.
        """
        while not self.cancelled():
            self._check_control()
            _body, st = self._state_raw()
            if st:
                if st.go_pressed:
                    self.clear_buttons()
                    if self._pause() == "unload":
                        return "unload"
                elif st.progress <= QUEUE_LOW:
                    self._sample_position()
                    return None
                # Load/Eject while cutting is ignored, like Design Space
            time.sleep(self.poll)
        raise Cancelled()

    def _sample_position(self):
        """Feed the live head position to CricutCam (best effort)."""
        if self.position_cb is None:
            return
        self._samples += 1
        if self._samples % 2:  # every other refill cycle
            return
        try:
            pos = self.session.position()
            if pos:
                self.position_cb(pos[0], pos[1])
        except Exception:
            pass

    def _wait(self, cond, what):
        self.log("waiting: %s" % what)
        misses = 0
        while not self.cancelled():
            body, st = self._state_raw()
            if not body:
                misses += 1
                if misses % 25 == 0:  # link went quiet; resync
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

    def _wait_press(self, what):
        """Wait for a Go or Load/Eject press, debounced.

        Some machine states hold a button bit steady (e.g. Load lit after a
        cut), so a press only counts once the bits have read zero at least
        once - or after a grace period, so a stuck bit cannot hang the job.
        """
        self.log("waiting: %s" % what)
        settled = False
        grace = time.monotonic() + 6.0
        misses = 0
        while not self.cancelled():
            body, st = self._state_raw()
            if not body:
                misses += 1
                if misses % 25 == 0:
                    try:
                        self.session.machine_status(800)
                    except Exception:
                        pass
            else:
                misses = 0
            if st:
                if not settled:
                    if not (st.buttons & (BUTTON_GO | BUTTON_LOAD)):
                        settled = True
                    elif time.monotonic() > grace:
                        settled = True
                elif st.go_pressed:
                    return "go"
                elif st.load_pressed:
                    return "load"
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
        self.session.abort()  # reset cut state, as Design Space does
        self.lights(*LIGHT_BUSY)

        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")
        self._enc(
            OP_SET_MACHINE,
            set_machine_state(job.pressure),
            "SetMachineState p=%d" % job.pressure,
        )
        self._enc(OP_GEOMETRY, P31, "geometry 0x31")
        for i, sp in enumerate(SPEED):
            self._enc(OP_SPEED, sp, "speed 0xA1[%d]" % i)
        self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw")
        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")
        self._enc(
            OP_ORIENT_BLADE, bytes.fromhex("0000003e00000080"), "OrientBlade", 3000
        )
        self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw")

        entries = vector_entries(job.polylines)
        total = len(entries)
        frames = (total + FRAME_VECTORS - 1) // FRAME_VECTORS
        last_fifo = -1
        sent = 0
        while sent < total:
            if self.cancelled():
                raise Cancelled()
            self._check_control()

            # Refill only when the queue has nearly drained - this is where a
            # Go press becomes a fast pause instead of a long coast.
            if self._drain() == "unload":
                raise Unloaded()

            take = min(FRAME_VECTORS, total - sent)
            body = b"".join(entries[sent : sent + take])
            last_fifo = self._send_frame(
                body,
                "MultiDrawVector %d/%d" % (sent // FRAME_VECTORS + 1, frames),
                last_fifo,
            )
            sent += take
            self.progress(sent // FRAME_VECTORS, frames)

        self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw")

        if job.park:
            self.log("parking carriage")
            self._enc(OP_BEGINDRAW, b"\x00\x00\x00", "BeginDraw(park)")
            self._send_frame(park_frame(), "park", last_fifo)
            self._enc(OP_ENDDRAW, b"\x00\x00\x00", "EndDraw(park)")

        self.log("job sent (%d vectors in %d frames)" % (total, frames))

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
