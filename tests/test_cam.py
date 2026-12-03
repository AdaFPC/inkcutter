"""CricutCam tests: position sampling and the canvas transform."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link.control import status_path_for                   # noqa: E402
from cricut_link.drivers.virtual import VirtualTransport          # noqa: E402
from cricut_link.printers import ExploreAir2                      # noqa: E402
from cricut_link.printers.base import CutJob                      # noqa: E402
from cricut_link.runner import main as run_main                   # noqa: E402
from cricut_link.ui import cam_transform, to_canvas               # noqa: E402


def comb(lines=40):
    return [[(1.0 + i * 0.15, 1.0), (1.0 + i * 0.15, 2.0)] for i in range(lines)]


class CamTransformTest(unittest.TestCase):
    def test_maps_inside_canvas(self):
        t = cam_transform(comb(10), 0.25)
        self.assertIsNotNone(t)
        scale, ox, oy = t
        self.assertGreater(scale, 0)
        for pl in comb(10):
            for (x, y) in pl:
                cx, cy = to_canvas((x + 0.25, y + 0.25), t)
                self.assertGreaterEqual(cx, 0)
                self.assertLessEqual(cx, 320)
                self.assertGreaterEqual(cy, 0)
                self.assertLessEqual(cy, 320)

    def test_empty_toolpath_returns_none(self):
        self.assertIsNone(cam_transform([], 0.25))

    def test_y_is_not_flipped(self):
        # machine Y grows downward, like the canvas
        t = cam_transform([[(1.0, 1.0), (1.0, 3.0)]], 0.25)
        top = to_canvas((1.25, 1.25), t)
        bottom = to_canvas((1.25, 3.25), t)
        self.assertLess(top[1], bottom[1])


class PositionSamplingTest(unittest.TestCase):
    def test_printer_streams_positions(self):
        transport = VirtualTransport()
        samples = []

        def on_position(x, y):
            samples.append((x, y))

        with transport:
            from cricut_link.wire import Session as WireSession
            session = WireSession(transport)
            printer = ExploreAir2(session, position_cb=on_position)
            printer.execute(CutJob(polylines=comb(40), pressure=157,
                                   wait_mat=False, wait_go=False,
                                   repeat=False))
        self.assertGreater(len(samples), 3)
        xs = [s[0] for s in samples]
        self.assertGreater(max(xs), min(xs))     # the head actually moved

    def test_runner_cam_flag_writes_status_positions(self):
        tmp = os.environ.get("TEMP") or tempfile.gettempdir()
        job_dir = os.path.join(tmp, "cricut_ink")
        os.makedirs(job_dir, exist_ok=True)
        job_path = os.path.join(job_dir, "job-camtest.json")
        job = {"port": "virtual", "pressure": 157, "offset": 0.25,
               "wait": False, "repeat": False, "unload": False, "cam": True,
               "polylines": comb(20)}
        with open(job_path, "w", encoding="utf-8") as fh:
            json.dump(job, fh)

        worker = threading.Thread(target=lambda: run_main(job_path),
                                  daemon=True)
        worker.start()
        saw_xy = False
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with open(status_path_for(job_path), encoding="utf-8") as fh:
                    data = json.load(fh)
                if "x" in data and "y" in data:
                    saw_xy = True
                if data.get("done"):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        worker.join(timeout=30)
        self.assertTrue(saw_xy, "status file never carried a position sample")


if __name__ == "__main__":
    unittest.main()
