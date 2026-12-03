"""Job status + control files: how the UI window and the job talk.

The job process writes ``<job>.status.json`` (atomic replace, every update)
and polls ``<job>.control.json`` for actions written by the UI:

    {"action": "pause" | "resume" | "abort"}

Both sides treat the files as best-effort: a missing/corrupt file is not an
error. Control actions are one-shot - reading consumes them.
"""

from __future__ import annotations

import json
import os
import time


def _sidecar(job_path, suffix):
    return job_path + suffix


def status_path_for(job_path):
    return _sidecar(job_path, ".status.json")


def control_path_for(job_path):
    return _sidecar(job_path, ".control.json")


class StatusWriter:
    """Merge-and-replace writer for the job status file."""

    def __init__(self, path, **initial):
        self.path = path
        self._data = {"pid": os.getpid(), "started": time.time()}
        self._data.update(initial)
        self.update()

    def update(self, **fields):
        self._data.update(fields)
        tmp = self.path + ".tmp-%d" % os.getpid()
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh)
            os.replace(tmp, self.path)
        except (OSError, TypeError, ValueError):
            pass  # status is best-effort
        finally:
            try:  # never accumulate sidecars after a failed write
                os.remove(tmp)
            except OSError:
                pass  # already moved by replace

    def close(self, **fields):
        self.update(done=True, **fields)


class ControlReader:
    """One-shot reader for the control file the UI writes."""

    def __init__(self, path):
        self.path = path

    def read(self):
        """Return the pending action ('pause'/'resume'/'abort') or None."""
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            os.remove(self.path)
            action = data.get("action")
            return action if action in ("pause", "resume", "abort") else None
        except (OSError, ValueError):
            return None

    def pending_pause(self):
        """True while the UI wants the job paused (non-consuming)."""
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                return json.load(fh).get("action") == "pause"
        except (OSError, ValueError):
            return False
