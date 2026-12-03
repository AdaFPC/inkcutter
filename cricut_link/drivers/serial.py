"""Serial driver: Win32 COM port via ctypes.

The Cricut Explore Air 2 exposes the same byte stream over USB CDC (a real COM
port, VID 0x20D3) and Bluetooth Classic SPP (Windows creates a COM port that is
a phantom until the RFCOMM link is up).

No third-party dependency: plain CreateFile/ReadFile/WriteFile.
"""

import ctypes
import time
from ctypes import wintypes

from .base import Transport

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

PURGE_TXCLEAR = 0x0004
PURGE_RXCLEAR = 0x0008


class DCB(ctypes.Structure):
    _fields_ = [
        ("DCBlength", wintypes.DWORD),
        ("BaudRate", wintypes.DWORD),
        ("flags", wintypes.DWORD),  # packed bitfield
        ("wReserved", wintypes.WORD),
        ("XonLim", wintypes.WORD),
        ("XoffLim", wintypes.WORD),
        ("ByteSize", wintypes.BYTE),
        ("Parity", wintypes.BYTE),
        ("StopBits", wintypes.BYTE),
        ("XonChar", ctypes.c_char),
        ("XoffChar", ctypes.c_char),
        ("ErrorChar", ctypes.c_char),
        ("EofChar", ctypes.c_char),
        ("EvtChar", ctypes.c_char),
        ("wReserved1", wintypes.WORD),
    ]


class COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [
        ("ReadIntervalTimeout", wintypes.DWORD),
        ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
        ("ReadTotalTimeoutConstant", wintypes.DWORD),
        ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
        ("WriteTotalTimeoutConstant", wintypes.DWORD),
    ]


kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.GetCommState.argtypes = [wintypes.HANDLE, ctypes.POINTER(DCB)]
kernel32.SetCommState.argtypes = [wintypes.HANDLE, ctypes.POINTER(DCB)]
kernel32.SetCommTimeouts.argtypes = [wintypes.HANDLE, ctypes.POINTER(COMMTIMEOUTS)]
kernel32.PurgeComm.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]
kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]


class SerialError(RuntimeError):
    pass


class SerialTransport(Transport):
    """An open COM port at 115200 8N1."""

    def __init__(self, port_name, baud=115200):
        self.port_name = port_name
        self.name = port_name
        self.handle = kernel32.CreateFileW(
            "\\\\.\\" + port_name,
            GENERIC_READ | GENERIC_WRITE,
            0,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if self.handle == INVALID_HANDLE_VALUE:
            raise SerialError(
                "cannot open %s (error %d) - in use or not present"
                % (port_name, ctypes.get_last_error())
            )
        dcb = DCB()
        dcb.DCBlength = ctypes.sizeof(DCB)
        if not kernel32.GetCommState(self.handle, ctypes.byref(dcb)):
            self.close()
            raise SerialError("GetCommState failed")
        dcb.BaudRate = baud
        dcb.ByteSize = 8
        dcb.Parity = 0  # NOPARITY
        dcb.StopBits = 0  # ONESTOPBIT
        # fBinary=1, fDtrControl=1, fRtsControl=1
        dcb.flags = 1 | (1 << 4) | (1 << 12)
        if not kernel32.SetCommState(self.handle, ctypes.byref(dcb)):
            self.close()
            raise SerialError(
                "SetCommState failed (error %d)" % ctypes.get_last_error()
            )

        t = COMMTIMEOUTS()
        # Return as soon as there is a gap between bytes.
        t.ReadIntervalTimeout = 60
        t.ReadTotalTimeoutMultiplier = 0
        t.ReadTotalTimeoutConstant = 200
        t.WriteTotalTimeoutMultiplier = 0
        t.WriteTotalTimeoutConstant = 2000
        if not kernel32.SetCommTimeouts(self.handle, ctypes.byref(t)):
            self.close()
            raise SerialError(
                "SetCommTimeouts failed (error %d)" % ctypes.get_last_error()
            )
        time.sleep(0.15)
        self.drain()

    def write(self, data: bytes):
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("write expects bytes")
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        written = wintypes.DWORD(0)
        if not kernel32.WriteFile(
            self.handle, buf, len(data), ctypes.byref(written), None
        ):
            raise SerialError("WriteFile failed (error %d)" % ctypes.get_last_error())
        if written.value != len(data):
            raise SerialError("short write %d/%d" % (written.value, len(data)))

    def read_reply(self, max_ms=1000) -> bytes:
        """Read until a byte gap or the deadline."""
        out = bytearray()
        deadline = time.monotonic() + max_ms / 1000.0
        chunk = ctypes.create_string_buffer(512)
        got = wintypes.DWORD(0)
        while time.monotonic() < deadline:
            ok = kernel32.ReadFile(self.handle, chunk, 512, ctypes.byref(got), None)
            if not ok:
                raise SerialError(
                    "ReadFile failed (error %d)" % ctypes.get_last_error()
                )
            if got.value:
                out += chunk.raw[: got.value]
            elif out:
                break
        return bytes(out)

    def read_at_least(self, need, max_ms=1000) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + max_ms / 1000.0
        chunk = ctypes.create_string_buffer(512)
        got = wintypes.DWORD(0)
        while len(out) < need and time.monotonic() < deadline:
            ok = kernel32.ReadFile(self.handle, chunk, 512, ctypes.byref(got), None)
            if not ok:
                raise SerialError(
                    "ReadFile failed (error %d)" % ctypes.get_last_error()
                )
            if got.value:
                out += chunk.raw[: got.value]
        return bytes(out)

    def drain(self):
        kernel32.PurgeComm(self.handle, PURGE_RXCLEAR | PURGE_TXCLEAR)

    def close(self):
        if getattr(self, "handle", INVALID_HANDLE_VALUE) not in (
            None,
            INVALID_HANDLE_VALUE,
        ):
            kernel32.CloseHandle(self.handle)
            self.handle = INVALID_HANDLE_VALUE
