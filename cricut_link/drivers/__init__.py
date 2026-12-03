"""Driver layer: transports that move bytes.

A driver only has to satisfy :class:`cricut_link.drivers.base.Transport`:
``write``, ``read_reply``, optional ``drain`` and ``close``. The wire protocol
and printers sit on top and do not care whether the bytes came from USB serial,
Bluetooth SPP or the simulated machine.

Platform dispatch is lazy so importing this package never pulls in
Winsock/kernel32 on POSIX or termios on Windows.
"""

import sys

from .base import Transport
from .discovery import (  # noqa: F401
    bluetooth_mac,
    describe_ports,
    find_cricut_port,
    list_com_ports,
    looks_like_mac,
)


def _serial_class():
    if sys.platform == "win32":
        from .serial import SerialTransport
    else:
        from .posix_serial import SerialTransport
    return SerialTransport


def _rfcomm_class():
    if sys.platform == "win32":
        from .rfcomm import RfcommTransport
        return RfcommTransport
    from .rfcomm import RfcommTransport  # POSIX stub, see below
    return RfcommTransport


def __getattr__(name):
    """Module-level lazy exports: SerialTransport, SerialError, RfcommTransport."""
    if name == "SerialTransport":
        return _serial_class()
    if name == "SerialError":
        if sys.platform == "win32":
            from .serial import SerialError
        else:
            from .posix_serial import SerialError
        return SerialError
    if name == "RfcommTransport":
        return _rfcomm_class()
    raise AttributeError(name)


def open_transport(preferred="auto"):
    """Return a connected Transport for the machine.

    ``preferred`` may be:
      * "auto"      - the discovered Cricut COM port, else RFCOMM to its MAC
      * "virtual"   - the simulated machine (tests, demos, CI)
      * "COM4"      - a specific serial port (POSIX accepts /dev/tty... too)
      * a MAC       - raw RFCOMM channel 6 (optionally "MAC:xx:xx:xx:xx:xx:xx")
    """
    text = (preferred or "auto").strip()
    if text.lower().startswith("mac:"):
        text = text[4:]

    if text.lower() == "virtual":
        from .virtual import VirtualTransport
        return VirtualTransport()

    if looks_like_mac(text):
        return _rfcomm_class()(text)

    if text.lower() not in ("", "auto"):
        return _serial_class()(text)

    port = find_cricut_port("auto")
    if port:
        try:
            return _serial_class()(port)
        except Exception:
            pass                      # fall through to RFCOMM on Windows

    mac = bluetooth_mac()
    if mac:
        return _rfcomm_class()(mac)

    raise RuntimeError("no Cricut found: no serial port and no paired "
                       "Bluetooth MAC")


__all__ = [
    "Transport", "SerialTransport", "SerialError", "RfcommTransport",
    "open_transport", "find_cricut_port", "bluetooth_mac", "list_com_ports",
    "describe_ports", "looks_like_mac",
]
