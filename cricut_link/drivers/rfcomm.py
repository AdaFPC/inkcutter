"""Bluetooth Classic driver: raw RFCOMM socket over Winsock (AF_BTH).

Windows pairs the machine and exposes a COM port, but that port is a phantom
until an RFCOMM link exists. Connecting a socket straight to the machine's MAC
on channel 6 brings the link up, and the byte stream is then identical to USB.

This mirrors what Design Space's `bluetooth_serial_transport` does.
"""

import ctypes
import sys
import time
from ctypes import wintypes

from .base import Transport

if sys.platform == "win32":
    ws2 = ctypes.WinDLL("Ws2_32", use_last_error=True)

AF_BTH = 32
SOCK_STREAM = 1
BTHPROTO_RFCOMM = 3
SOL_SOCKET = 0xFFFF
SO_RCVTIMEO = 0x1006
SO_SNDTIMEO = 0x1005
WSAEALREADY = 10022
WSAEWOULDBLOCK = 10035
WSAETIMEDOUT = 10060
SD_BOTH = 2


class SOCKADDR_BTH(ctypes.Structure):
    _layout_ = "ms"  # Winsock struct; explicit since _pack_ is deprecated (3.19)
    _pack_ = 1
    _fields_ = [
        ("addressFamily", ctypes.c_ushort),
        ("btAddr", ctypes.c_ulonglong),
        ("serviceClassId", ctypes.c_ubyte * 16),
        ("port", ctypes.c_ulong),
    ]


class WSADATA(ctypes.Structure):
    _fields_ = [
        ("wVersion", wintypes.WORD),
        ("wHighVersion", wintypes.WORD),
        ("szDescription", ctypes.c_char * 257),
        ("szSystemStatus", ctypes.c_char * 129),
        ("iMaxSockets", ctypes.c_ushort),
        ("iMaxUdpDg", ctypes.c_ushort),
        ("lpVendorInfo", ctypes.c_char_p),
    ]


if sys.platform == "win32":
    ws2.WSAStartup.argtypes = [wintypes.WORD, ctypes.POINTER(WSADATA)]
    ws2.WSACleanup.restype = ctypes.c_int
    ws2.socket.restype = ctypes.c_size_t
    ws2.socket.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    ws2.connect.restype = ctypes.c_int
    ws2.connect.argtypes = [ctypes.c_size_t, ctypes.POINTER(SOCKADDR_BTH), ctypes.c_int]
    ws2.send.restype = ctypes.c_int
    ws2.send.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    ws2.recv.restype = ctypes.c_int
    ws2.recv.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    ws2.closesocket.argtypes = [ctypes.c_size_t]
    ws2.setsockopt.restype = ctypes.c_int
    ws2.setsockopt.argtypes = [
        ctypes.c_size_t,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    ws2.shutdown.restype = ctypes.c_int
    ws2.shutdown.argtypes = [ctypes.c_size_t, ctypes.c_int]
    ws2.WSAGetLastError.restype = ctypes.c_int

_wsa_started = False


def _ensure_wsa():
    global _wsa_started
    if not _wsa_started:
        data = WSADATA()
        if ws2.WSAStartup(0x0202, ctypes.byref(data)) != 0:
            raise OSError("WSAStartup failed (error %d)" % ws2.WSAGetLastError())
        _wsa_started = True


def mac_to_addr(mac: str) -> int:
    digits = "".join(c for c in mac if c.isalnum())
    if len(digits) != 12:
        raise ValueError("bad Bluetooth MAC %r" % mac)
    return int(digits, 16)


class RfcommTransport(Transport):
    """RFCOMM (SPP) to a MAC, channel 6 by default (Windows)."""

    def __init__(self, mac: str, channel: int = 6, timeout_ms: int = 8000):
        if sys.platform != "win32":
            raise NotImplementedError(
                "RFCOMM on this platform is tracked in issue #18 - use the "
                "Bluetooth COM port, or plug in USB."
            )
        _ensure_wsa()
        self.mac = mac.upper()
        self.channel = channel
        self.name = "rfcomm://%s/%d" % (self.mac, channel)
        self.sock = ws2.socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM)
        if self.sock in (0, ctypes.c_size_t(-1).value):
            raise OSError("socket(AF_BTH) failed (error %d)" % ws2.WSAGetLastError())

        one = wintypes.DWORD(200)  # 200 ms receive timeout
        if (
            ws2.setsockopt(
                self.sock,
                SOL_SOCKET,
                SO_RCVTIMEO,
                ctypes.byref(one),
                ctypes.sizeof(one),
            )
            != 0
        ):
            self._fail_close("setsockopt(SO_RCVTIMEO)")
        snd = wintypes.DWORD(2000)
        if (
            ws2.setsockopt(
                self.sock,
                SOL_SOCKET,
                SO_SNDTIMEO,
                ctypes.byref(snd),
                ctypes.sizeof(snd),
            )
            != 0
        ):
            self._fail_close("setsockopt(SO_SNDTIMEO)")

        addr = SOCKADDR_BTH()
        addr.addressFamily = AF_BTH
        addr.btAddr = mac_to_addr(mac)
        addr.port = channel  # RFCOMM channel
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            if ws2.connect(self.sock, ctypes.byref(addr), ctypes.sizeof(addr)) == 0:
                break
            err = ws2.WSAGetLastError()
            if (
                err not in (WSAEWOULDBLOCK, WSAEALREADY, WSAETIMEDOUT)
                or time.monotonic() > deadline
            ):
                self._fail_close("connect to %s ch%d" % (self.mac, channel))
            time.sleep(0.2)
        time.sleep(0.2)

    def _fail_close(self, where):
        """One exit for every failed path: close the socket, then raise."""
        err = ws2.WSAGetLastError()
        try:
            ws2.closesocket(self.sock)
        finally:
            self.sock = 0
        raise OSError("RFCOMM %s failed (error %d)" % (where, err))

    def write(self, data: bytes):
        view = memoryview(bytes(data))
        while view:
            n = ws2.send(self.sock, bytes(view), len(view), 0)
            if n < 0:
                raise OSError("send failed (error %d)" % ws2.WSAGetLastError())
            view = view[n:]

    def read_reply(self, max_ms=1000) -> bytes:
        out = bytearray()
        deadline = time.monotonic() + max_ms / 1000.0
        buf = ctypes.create_string_buffer(512)
        while time.monotonic() < deadline:
            n = ws2.recv(self.sock, buf, 512, 0)
            if n > 0:
                out += buf.raw[:n]
            elif n == 0:
                break  # peer closed
            elif ws2.WSAGetLastError() in (WSAETIMEDOUT, WSAEWOULDBLOCK):
                if out:
                    break  # idle gap: reply is complete
            else:
                raise OSError("recv failed (error %d)" % ws2.WSAGetLastError())
        return bytes(out)

    def close(self):
        if getattr(self, "sock", 0):
            ws2.shutdown(self.sock, SD_BOTH)
            ws2.closesocket(self.sock)
            self.sock = 0
