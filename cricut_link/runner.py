"""Execute a cut job (as produced by the Inkscape extension).

A job is a plain dict/JSON:

    {
      "port": "auto" | "COM4" | "AA:BB:CC:DD:EE:FF",
      "pressure": 157,
      "offset": 0.25,
      "wait": true,          # wait for mat + Go button
      "park": true,
      "repeat": true,        # blink Load/Eject when done; Go repeats
      "unload": false,       # eject the mat as soon as the cut finishes
      "cam": false,          # stream head positions into the status file
      "polylines": [[[x, y], ...], ...]   # page inches, top-left origin
    }

The runner picks a driver (serial or RFCOMM), builds the printer for the
machine and hands it the job. It knows nothing about SVG.
"""

from __future__ import annotations

import json
import os
import sys
import time

from .drivers import bluetooth_mac, find_cricut_port, open_transport
from .locking import machine_lock, resolve_machine_key
from .printers import Cancelled, CutJob, CutResult, ExploreAir2, Unloaded
from .wire import Session


def load_job(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _pause_if_interactive():
    """Hold a real console open for a human; no-op when detached or captured.

    The exception type when stdin is unusable varies by host: EOFError when
    closed, RuntimeError under pythonw, OSError under test capture.
    """
    try:
        if sys.stdin is None or not sys.stdin.isatty():
            return
        input("Press Enter to close.")
    except (EOFError, OSError, RuntimeError, ValueError):
        pass


def run_job(
    job, log=print, progress=None, cancelled=None, control=None, position_cb=None
):
    """Connect, handshake, cut. Returns a CutResult, raises on failure.

    ``control`` is an optional callable returning a pending UI action
    ('pause'/'resume'/'abort') or None - see cricut_link.control.
    ``position_cb(x, y)`` receives live head samples (machine inches) when the
    caller wants them (CricutCam, job["cam"]).
    """
    polylines = job.get("polylines") or []
    if not polylines:
        raise ValueError("job has no polylines")

    offset = float(job.get("offset", 0.25))
    machine = [[(x + offset, y + offset) for (x, y) in pl] for pl in polylines]

    wait = bool(job.get("wait", True))
    cut_job = CutJob(
        polylines=machine,
        pressure=int(job.get("pressure", 157)),
        wait_mat=wait,
        wait_go=wait,
        park=bool(job.get("park", True)),
        repeat=bool(job.get("repeat", True)),
        unload=bool(job.get("unload", False)),
    )

    log(
        "pressure %d, offset %.3f in, %d polylines%s"
        % (
            cut_job.pressure,
            offset,
            len(polylines),
            ", repeat after cut" if cut_job.repeat else "",
        )
    )

    port = job.get("port", "auto")
    if (
        (not port or str(port).lower() == "auto")
        and find_cricut_port("auto") is None
        and bluetooth_mac() is None
    ):
        raise RuntimeError(
            "no Cricut found. Pair the machine (Bluetooth) or plug in USB, "
            "then check `python -m cricut_link.probe list`."
        )

    # One choke point for the per-machine lock: plugin, CLI, context menu,
    # MCP and watch folder all end up here.
    key = resolve_machine_key(port)
    with machine_lock(key, log=log):
        with open_transport(port) as transport:
            log("driver: %s" % transport.name)
            session = Session(transport, log=log)
            printer = ExploreAir2(
                session,
                log=log,
                progress=progress,
                cancelled=cancelled or (lambda: False),
                control=control,
                position_cb=position_cb,
            )
            try:
                result = printer.execute(cut_job)
            except Cancelled:
                # abort semantics the console/UI promise from every cancel
                # path: stop the queue and clear the lights, then surface
                printer.abort_and_lights_off()
                raise
    return result


def main(job_path):
    """Console entry point: run a job file and keep errors visible.

    Also writes <job>.status.json for the UI window and honours
    <job>.control.json (pause/resume/abort) - the UI is optional; when the
    files are absent everything degrades to the plain console flow.
    """
    from .control import ControlReader, StatusWriter, control_path_for, status_path_for

    job = load_job(job_path)
    status = StatusWriter(status_path_for(job_path), job=os.path.basename(job_path))
    control = ControlReader(control_path_for(job_path))
    started = time.time()

    def log(msg):
        status.update(last_log=msg)
        print("[%7.2fs] %s" % (time.time() - started, msg), flush=True)

    def progress(done, total):
        status.update(frames_done=done, frames_total=total, phase="cutting")
        if total > 1:
            print("  frame %d/%d" % (done, total), flush=True)

    def cancelled():
        return control.read() == "abort"

    position_cb = None
    if job.get("cam"):

        def position_cb(x, y):
            status.update(x=round(x, 4), y=round(y, 4))

    try:
        result = run_job(
            job,
            log=log,
            progress=progress,
            cancelled=cancelled,
            control=control.read,
            position_cb=position_cb,
        )
        status.close(phase="done", result=str(result))
        print("\n%s" % ("Cut finished." if result.cuts else "Finished."))
        _pause_if_interactive()
        return 0
    except (Unloaded, Cancelled):
        status.close(phase="stopped", error="stopped")
        print("\nStopped.")
        return 130
    except KeyboardInterrupt:
        status.close(phase="stopped", error="cancelled")
        print("\nCancelled.")
        return 130
    except Exception as exc:
        status.close(phase="failed", error=str(exc))
        import traceback

        traceback.print_exc()
        print("\nERROR: %s" % exc)
        _pause_if_interactive()
        return 1
