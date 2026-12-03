"""End-to-end tests against the simulated machine (no hardware, no waiting).

The drain rate is set high so queues empty instantly; the point is protocol
and printer-layer correctness, not timing.
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link import wire  # noqa: E402
from cricut_link.drivers.virtual import VirtualTransport  # noqa: E402
from cricut_link.printers import CutJob, CutResult, ExploreAir2, Unloaded  # noqa: E402
from cricut_link.printers.explore_air2 import set_machine_state  # noqa: E402
from cricut_link.wire import Session  # noqa: E402

SQUARE = [[(1.0, 1.0), (1.4, 1.0), (1.4, 1.4), (1.0, 1.4), (1.0, 1.0)]]


def make(drain_rate=100000.0):
    transport = VirtualTransport(drain_rate=drain_rate)
    session = Session(transport)
    return transport, session


class WireProtocolTest(unittest.TestCase):
    def test_handshake_exchanges_key(self):
        transport, session = make()
        with transport:
            key = session.handshake()
            self.assertEqual(len(key), 32)
            self.assertIsNotNone(session.key)

    def test_plaintext_queries(self):
        transport, session = make()
        with transport:
            st = session.machine_status()
            self.assertEqual(st[0], wire.OP_MACHINE_STATUS)
            self.assertEqual(st[1], transport.machine.firmware)

            ui = session.interface_state()
            self.assertEqual(ui[0], wire.OP_INTERFACE_STATE)
            self.assertEqual(ui[5], transport.machine.dial)

            self.assertEqual(session.dial(), transport.machine.dial)

    def test_position_roundtrip(self):
        transport, session = make()
        with transport:
            transport.machine._position = (2.5, 3.25)
            self.assertAlmostEqual(session.position()[0], 2.5, places=3)
            self.assertAlmostEqual(session.position()[1], 3.25, places=3)

    def test_encrypted_command_roundtrip(self):
        transport, session = make()
        with transport:
            session.handshake()
            r = session.send_enc(0x22, b"\x00\x00\x00")
            self.assertFalse(len(r) > 2 and r[1] == 0x01 and r[2] == 0x22)

    def test_no_session_rejects_encrypted(self):
        transport, session = make()
        with transport:
            with self.assertRaises(RuntimeError):
                session.send_enc(0x22, b"")

    def test_queue_drop_when_full(self):
        transport, session = make()
        with transport:
            session.handshake()
            transport.machine.drain_rate = 0.0  # queue never drains
            entry = bytes([2]) + b"\x00" * 8
            dropped = False
            for _ in range(20):  # capacity is 160
                r = session.send_enc(0x43, entry * 13, wait_ms=2000)
                if len(r) > 1 and r[1] == 0x01:
                    dropped = True
                    break
            self.assertTrue(dropped)


class PrinterRitualTest(unittest.TestCase):
    def _run(self, transport, job):
        session = Session(transport)
        printer = ExploreAir2(session)
        return printer.execute(job)

    def test_full_cut_with_manual_triggers(self):
        transport, _ = make()
        transport.machine.load_mat()
        with transport:
            result = self._run(
                transport,
                CutJob(
                    polylines=SQUARE,
                    pressure=157,
                    wait_mat=False,
                    wait_go=False,
                    park=True,
                    repeat=False,
                ),
            )
            self.assertEqual(result.cuts, 1)
            self.assertEqual(result.repeats, 0)
            # parked at (4.0, 0.0): the park frame is the last streamed
            px, py = result.position
            self.assertAlmostEqual(px, 4.0, places=2)
            self.assertAlmostEqual(py, 0.0, places=2)

    def test_mat_wait_then_go_press(self):
        transport, _ = make()
        job = CutJob(polylines=SQUARE, wait_mat=True, wait_go=True)
        import threading

        outcome = {}

        def run():
            outcome["result"] = self._run(transport, job)

        with transport:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            deadline = time.time() + 10
            while time.time() < deadline and not transport.machine.mat_loaded:
                if not worker.is_alive():
                    break
                time.sleep(0.01)
            transport.machine.load_mat()  # printer prompted: load
            deadline = time.time() + 10
            while time.time() < deadline and transport.machine.buttons == 0:
                if not worker.is_alive():
                    break
                time.sleep(0.01)
            transport.machine.press_go()  # printer prompted: Go
            worker.join(timeout=30)
        self.assertIn("result", outcome)
        self.assertEqual(outcome["result"].cuts, 1)

    def test_eject_while_paused(self):
        transport, _ = make()
        transport.machine.load_mat()
        # long job: 30 combs so the queue is still busy when we pause
        polylines = [[(1.0 + i * 0.15, 1.0), (1.0 + i * 0.15, 2.0)] for i in range(30)]
        job = CutJob(polylines=polylines, wait_mat=False, wait_go=False, repeat=False)
        import threading

        outcome = {}

        def run():
            try:
                outcome["result"] = self._run(transport, job)
            except Exception as exc:  # Unloaded surfaces here
                outcome["error"] = exc

        transport.machine.drain_rate = 30.0  # slow enough to catch
        with transport:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            deadline = time.time() + 15
            while time.time() < deadline:
                if transport.machine.progress >= 4:
                    break
                time.sleep(0.01)
            transport.machine.press_go()  # pause
            deadline = time.time() + 15
            while time.time() < deadline:
                st = transport.machine
                time.sleep(0.05)
                if st.buttons == 0:  # printer cleared the press
                    break
            transport.machine.press_load()  # eject while paused
            worker.join(timeout=30)
        self.assertNotIn("error", outcome)
        result = outcome.get("result")
        self.assertIsNotNone(result)
        self.assertTrue(result.unloaded)
        self.assertFalse(transport.machine.mat_loaded)


class MachineStateTest(unittest.TestCase):
    def test_lights_reflect_mat_and_commands(self):
        transport, _ = make()
        with transport:
            session = Session(transport)
            session.set_lights(0x02, 0x08)
            ui = session.interface_state()
            self.assertTrue(ui[1] & 0x08)

    def test_clear_buttons(self):
        transport, _ = make()
        with transport:
            transport.machine.press_go()
            transport.machine.press_load()
            session = Session(transport)
            session.clear_buttons()
            self.assertEqual(transport.machine.buttons, 0)

    def test_abort_empties_queue(self):
        transport, _ = make()
        with transport:
            transport.machine._queue = 50
            session = Session(transport)
            session.abort()
            self.assertEqual(transport.machine.progress, 0)

    def test_set_machine_state_payload(self):
        payload = set_machine_state(272)
        self.assertEqual(payload[-2:], bytes([0x01, 0x10]))  # 272 = 0x0110


class AbortOnCancelTest(unittest.TestCase):
    """A cancelled job must leave the machine stopped with lights off -
    runner.run_job is the single choke point every cancel path crosses."""

    def test_cancelled_run_job_sends_abort_and_clears_lights(self):
        from unittest import mock

        from cricut_link import runner
        from cricut_link.drivers.virtual import VirtualCricut, VirtualTransport
        from cricut_link.printers import Cancelled

        machine = VirtualCricut()
        transport = VirtualTransport(machine=machine)
        job = {
            "port": "virtual",
            "polylines": [[(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]],
            "wait": False,
            "park": False,
            "repeat": False,
            "unload": True,
        }
        with mock.patch.object(runner, "open_transport", return_value=transport):
            with self.assertRaises(Cancelled):
                runner.run_job(job, log=lambda m: None, cancelled=lambda: True)
        ops = [op for kind, op in machine.log]
        self.assertIn(wire.OP_ABORT, ops)
        self.assertIn(wire.OP_SET_LIGHTS, ops)


if __name__ == "__main__":
    unittest.main()
