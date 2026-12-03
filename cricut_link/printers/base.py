"""Printer layer: what a machine can do, independent of how bytes arrive.

A printer consumes :class:`CutJob` objects and drives one machine. Everything
above this layer (plugin, CLI) should only talk to printers.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field


@dataclass
class CutJob:
    """Geometry plus job options. Coordinates are machine inches."""

    polylines: list = field(default_factory=list)
    pressure: int = 157
    wait_mat: bool = True
    wait_go: bool = True
    park: bool = True
    repeat: bool = False        # wait for Go to cut again / Load to unload
    unload: bool = False        # eject the mat as soon as the cut finishes


@dataclass
class CutResult:
    cuts: int = 0
    repeats: int = 0
    unloaded: bool = False
    paused: bool = False
    position: tuple = None
    reason: str = ""


class Unloaded(Exception):
    """The user pressed Load/Eject mid-job; the mat is (being) ejected."""


class Cancelled(Exception):
    """The job was cancelled (Ctrl+C / external stop)."""


class Printer(abc.ABC):
    """One machine. Implementations drive it over a :class:`wire.Session`."""

    name = "printer"
    machine_type = None

    def __init__(self, session, log=None, progress=None, cancelled=None,
                 poll_ms=0.12, control=None):
        self.session = session
        self.log = log or (lambda m: None)
        self.progress = progress or (lambda done, total: None)
        self.cancelled = cancelled or (lambda: False)
        self.poll = poll_ms
        # control(): returns a pending action ('pause'/'resume'/'abort') or
        # None - the UI window uses it to drive the job (issue #12)
        self.control = control

    @abc.abstractmethod
    def execute(self, job: CutJob) -> CutResult:
        """Run a job, honouring the machine's button ritual."""
