"""POSIX serial driver: termios, no third-party packages.

Same Transport contract as the Windows driver (write / read_reply / drain /
close). The read semantics match the machine's reply pattern: block for up
to VTIME (200 ms), return as soon as a byte gap appears.
"""

from __future__ import annotations

import fcntl
import glob
import os
import subprocess
import termios
import time

from .base import Transport


class SerialError(RuntimeError):
    pass


_BAUD = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
    230400: termios.B230400,
}


class SerialTransport(Transport):
    """An open POSIX serial port at 115200 8N1."""

    def __init__(self, port_name, baud=115200):
        if baud not in _BAUD:
            raise SerialError(
                "unsupported baud %r (supported: %s)"
                % (baud, ", ".join(str(b) for b in sorted(_BAUD)))
            )
        self.port_name = self._resolve(port_name)
        self.name = self.port_name
        # O_NONBLOCK so a device waiting on DCD cannot hang the open; the
        # flag is cleared immediately after (reads still use VTIME).
        self.fd = os.open(self.port_name, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            try:
                fl = fcntl.fcntl(self.fd, fcntl.F_GETFL)
                fcntl.fcntl(self.fd, fcntl.F_SETFL, fl & ~os.O_NONBLOCK)
            except OSError:
                pass
            attrs = termios.tcgetattr(self.fd)
            iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
            # raw mode (cfmakeraw equivalent)
            iflag &= ~(
                termios.IGNBRK
                | termios.BRKINT
                | termios.PARMRK
                | termios.ISTRIP
                | termios.INLCR
                | termios.IGNCR
                | termios.ICRNL
                | termios.IXON
            )
            oflag &= ~termios.OPOST
            lflag &= ~(
                termios.ECHO
                | termios.ECHONL
                | termios.ICANON
                | termios.ISIG
                | termios.IEXTEN
            )
            cflag &= ~(termios.CSIZE | termios.PARENB)
            cflag |= termios.CS8 | termios.CLOCAL | termios.CREAD
            cflag = (cflag & ~termios.CBAUD) | _BAUD.get(baud, termios.B115200)
            cc[termios.VMIN] = 0
            cc[termios.VTIME] = 2  # 200 ms inter-byte gap
            termios.tcsetattr(
                self.fd,
                termios.TCSANOW,
                [iflag, oflag, cflag, lflag, ispeed, ospeed, cc],
            )
            time.sleep(0.15)
            self.drain()
        except Exception:
            os.close(self.fd)
            raise

    @staticmethod
    def _resolve(port_name):
        name = str(port_name)
        if name.startswith("/"):
            return name
        return "/dev/" + name

    def write(self, data: bytes):
        view = memoryview(bytes(data))
        while view:
            written = os.write(self.fd, view)
            view = view[written:]

    def read_reply(self, max_ms=1000) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + max_ms / 1000.0
        while time.monotonic() < deadline:
            chunk = os.read(self.fd, 512)  # blocks up to VTIME
            if chunk:
                out += chunk
            elif out:
                break  # byte gap: reply complete
        return bytes(out)

    def drain(self):
        termios.tcflush(self.fd, termios.TCIFLUSH)

    def close(self):
        if getattr(self, "fd", -1) not in (-1, None):
            os.close(self.fd)
            self.fd = -1


def candidate_ports():
    """Serial device paths worth probing, best first."""
    out = []
    by_id = "/dev/serial/by-id"
    if os.path.isdir(by_id):
        out += sorted(os.path.join(by_id, entry) for entry in os.listdir(by_id))
    out += sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
    return out


def is_cricut_device(path):
    """Best-effort Cricut detection: VID 0x20D3 in the by-id name or udevadm."""
    if "20d3" in os.path.realpath(path).lower() or "20d3" in path.lower():
        return True
    try:
        out = subprocess.run(
            ["udevadm", "info", "-q", "property", "-n", path],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except Exception:
        return False
    return _udev_blob_is_cricut(out)


def _udev_blob_is_cricut(text):
    """True when a udevadm property dump names the Cricut USB vendor.

    udevadm prints properties with a lowercase hex value; compare whole
    blob lowercased (the needle once kept its digits lowercase while the
    blob was uppercased, so it could never match).
    """
    return "id_vendor_id=20d3" in text.lower()
