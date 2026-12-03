"""Driver layer: transports that move bytes.

A driver only has to satisfy :class:`cricut_link.drivers.base.Transport`:
``write``, ``read_reply``, optional ``drain`` and ``close``. The wire protocol
and printers sit on top and do not care whether the bytes came from USB serial,
Bluetooth SPP or a test harness.
"""

from .base import Transport
from .discovery import (  # noqa: F401
    bluetooth_mac,
    describe_ports,
    find_cricut_port,
    list_com_ports,
    looks_like_mac,
)
from .rfcomm import RfcommTransport
from .serial import SerialError, SerialTransport


def open_transport(preferred="auto"):
    """Return a connected Transport for the machine.

    ``preferred`` may be:
      * "auto"      - the discovered Cricut COM port, else RFCOMM to its MAC
      * "virtual"   - the simulated machine (tests, demos, CI)
      * "COM4"      - a specific serial port
      * a MAC       - raw RFCOMM channel 6 (optionally "MAC:xx:xx:xx:xx:xx:xx")
    """
    text = (preferred or "auto").strip()
    if text.lower().startswith("mac:"):
        text = text[4:]

    if text.lower() == "virtual":
        from .virtual import VirtualTransport
        return VirtualTransport()

    if looks_like_mac(text):
        return RfcommTransport(text)

    if text.lower() not in ("", "auto"):
        return SerialTransport(text.upper())

    port = find_cricut_port("auto")
    if port:
        try:
            return SerialTransport(port)
        except SerialError:
            pass                      # fall through to RFCOMM

    mac = bluetooth_mac()
    if mac:
        return RfcommTransport(mac)

    raise SerialError("no Cricut found: no COM port and no paired Bluetooth MAC")


__all__ = [
    "Transport", "SerialTransport", "SerialError", "RfcommTransport",
    "open_transport", "find_cricut_port", "bluetooth_mac", "list_com_ports",
    "describe_ports", "looks_like_mac",
]
