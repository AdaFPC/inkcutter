"""UI status/control plumbing tests (virtual machine, no windows opened)."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link.control import (ControlReader, StatusWriter,   # noqa: E402
                                 control_path_for, status_path_for)
from cricut_link.drivers.virtual import VirtualTransport        # noqa: E402
from cricut_link.printers import ExploreAir2                    # noqa: E402
from cricut_link.printers.base import Cancelled, CutJob         # noqa: E402
from cricut_link.wire import Session                            # noqa: E402


def comb(lines=40, height=1.0, gap=0.15):
    return [[(1.0 + i * gap, 1.0), (1.0 + i * gap, 1.0 + height)]
            for i in range(lines)]


class StatusControlTest(unittest.TestCase):
    def setUp(self):
        fd, self.job = tempfile.mkstemp(suffix=".json")
        os.close(fd)

    def tearDown(self):
        for p in (self.job, status_path_for(self.job), control_path_for(self.job)):
            try:
                os.remove(p)
            except OSError:
                pass

    def test_status_writer_merges_and_closes(self):
        writer = StatusWriter(status_path_for(self.job), job="x.json")
        writer.update(last_log="waiting: mat loaded")
        writer.update(frames_done=3, frames_total=10)
        writer.close(phase="done", result="ok")
        with open(status_path_for(self.job), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["last_log"], "waiting: mat loaded")
        self.assertEqual(data["frames_done"], 3)
        self.assertTrue(data["done"])
        self.assertEqual(data["phase"], "done")

    def test_control_reader_one_shot(self):
        path = control_path_for(self.job)
        with open(path, "w") as fh:
            json.dump({"action": "pause"}, fh)
        reader = ControlReader(path)
        self.assertEqual(reader.read(), "pause")
        self.assertIsNone(reader.read())            # consumed
        self.assertFalse(reader.pending_pause())

    def test_control_reader_garbage_is_none(self):
        path = control_path_for(self.job)
        with open(path, "w") as fh:
            fh.write("{not json")
        self.assertIsNone(ControlReader(path).read())

    def test_control_reader_bad_action_ignored(self):
        path = control_path_for(self.job)
        with open(path, "w") as fh:
            json.dump({"action": "teleport"}, fh)
        self.assertIsNone(ControlReader(path).read())


class JobControlTest(unittest.TestCase):
    def _run_job(self, transport, control, recorder):
        session = Session(transport)
        printer = ExploreAir2(session, progress=recorder, control=control)
        return printer.execute(CutJob(polylines=comb(40), pressure=157,
                                      wait_mat=False, wait_go=False,
                                      park=True, repeat=False))

    def test_ui_pause_then_resume(self):
        transport = VirtualTransport()
        state = {"paused": False, "resumed": False, "resume_sent": False}
        frames = []

        def progress(done, total):
            frames.append(done)
            if done >= 1 and not state["paused"]:
                state["paused"] = True

        def control():
            if state["resumed"]:
                if not state["resume_sent"]:
                    state["resume_sent"] = True
                    return "resume"
                return None
            return "pause" if state["paused"] else None

        with transport:
            worker = threading.Thread(
                target=lambda: self._run_job(transport, control, progress),
                daemon=True)
            worker.start()
            deadline = time.time() + 10
            while time.time() < deadline and not state["paused"]:
                time.sleep(0.01)
            time.sleep(1.0)                          # paused: nothing advances
            frozen = list(frames)
            self.assertLess(len(frozen), 5, frozen)  # would be ~8 unpaused
            state["resumed"] = True
            worker.join(timeout=60)
        self.assertFalse(worker.is_alive())

    def test_ui_abort(self):
        transport = VirtualTransport()
        state = {"paused": False}
        outcome = {}

        def progress(done, total):
            if done >= 1 and not state["paused"]:
                state["paused"] = True

        def control():
            if state["paused"]:
                return "abort"
            return None

        def run():
            try:
                self._run_job(transport, control, progress)
            except Cancelled as exc:
                outcome["cancelled"] = str(exc)

        with transport:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            worker.join(timeout=60)
        self.assertFalse(worker.is_alive())
        self.assertIn("aborted", outcome.get("cancelled", ""))

    def test_abort_before_start_uses_cancelled_flag(self):
        transport = VirtualTransport()
        with transport:
            session = Session(transport)
            printer = ExploreAir2(session, cancelled=lambda: True)
            with self.assertRaises(Cancelled):
                printer.execute(CutJob(polylines=comb(4), wait_mat=False,
                                       wait_go=False))


if __name__ == "__main__":
    unittest.main()
