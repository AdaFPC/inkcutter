"""Printer layer: machine behaviour (motion, buttons, ritual).

Add a printer here when a new machine family is understood. Everything above
this layer only ever sees :class:`CutJob` and :class:`CutResult`.
"""

from .base import Cancelled, CutJob, CutResult, Printer, Unloaded
from .explore_air2 import ExploreAir2, MachineState

PRINTERS = {
    ExploreAir2.machine_type: ExploreAir2,
}


def printer_for(machine_type):
    """Printer class for a Design Space machine type id, if we know one."""
    return PRINTERS.get(machine_type)


__all__ = [
    "Printer", "CutJob", "CutResult", "Cancelled", "Unloaded",
    "ExploreAir2", "MachineState", "PRINTERS", "printer_for",
]
