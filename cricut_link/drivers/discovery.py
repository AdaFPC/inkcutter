"""Find a Cricut on this machine. No port is opened during discovery.

Windows: PnP/CIM via PowerShell (USB VID 0x20D3, or the paired machine's
BTHENUM entry). POSIX: /dev/serial/by-id and ttyUSB/ttyACM, with udevadm for
vendor detection and bluetoothctl for the paired MAC.
"""

from __future__ import annotations

import re
import subprocess
import sys

if sys.platform == "win32":
    import winreg                                        # noqa: F401

CRICUT_VID = 0x20D3
BT_SERVICE = "00001101-0000-1000-8000-00805F9B34FB"
BT_VID_PID = "VID&00010039_PID&5056"

_MAC_RE = re.compile(r"DEV_([0-9A-Fa-f]{12})")
_MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]?){5}[0-9A-Fa-f]{2}$")

_cache = None


def list_com_ports():
    """Active serial endpoints as (name, description) pairs."""
    if sys.platform == "win32":
        return _list_com_ports_windows()
    from .posix_serial import candidate_ports
    return [(p, "serial device") for p in candidate_ports()]


def _list_com_ports_windows():
    ports = []
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return ports
    try:
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
            except OSError:
                break
            ports.append((value, name))
            i += 1
    finally:
        key.Close()
    return sorted(set(ports))


def pnp_table():
    """COMxx -> (friendly name, instance id) via CIM. Windows only."""
    global _cache
    if sys.platform != "win32":
        return {}
    if _cache is not None:
        return _cache
    ps = (
        "Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.Name -match '\\(COM\\d+\\)' } | "
        "ForEach-Object { $_.Name + '|' + $_.DeviceID }"
    )
    table = {}
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=25,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        ).stdout
    except Exception:
        _cache = table
        return table
    for line in out.splitlines():
        if "|" not in line:
            continue
        name, devid = line.split("|", 1)
        for token in name.replace("(", " ").replace(")", " ").split():
            if token.upper().startswith("COM"):
                table[token.upper()] = (name.strip(), devid.strip())
    _cache = table
    return table


def is_cricut_port(com):
    if sys.platform == "win32":
        name, devid = pnp_table().get(str(com).upper(), ("", ""))
        blob = (name + " " + devid).upper()
        return ("20D3" in blob) or (BT_VID_PID.upper() in blob) or ("CRICUT" in blob)
    from .posix_serial import is_cricut_device
    return is_cricut_device(str(com))


def find_cricut_port(preferred="auto"):
    """Return a serial endpoint, or None. ``preferred`` may be a port name."""
    if preferred and str(preferred).lower() not in ("", "auto"):
        return str(preferred)

    if sys.platform == "win32":
        for com in pnp_table():
            if is_cricut_port(com):
                return com

    ports = [c for c, _ in list_com_ports()]
    flagged = [c for c in ports if is_cricut_port(c)]
    if len(flagged) == 1:
        return flagged[0]
    if len(ports) == 1:
        return ports[0]
    return None


def bluetooth_mac():
    """MAC of the paired Cricut, if the OS knows one."""
    if sys.platform == "win32":
        for _com, (_name, devid) in pnp_table().items():
            m = _MAC_RE.search(devid)
            if m:
                mac = m.group(1).upper()
                return ":".join(mac[i:i + 2] for i in range(0, 12, 2))
        return None
    try:
        out = subprocess.run(["bluetoothctl", "devices"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if "cricut" in line.lower():
            m = _MAC.search(line)
            if m:
                mac = m.group(1).upper()
                return ":".join(mac[i:i + 2] for i in range(0, 12, 2))
    return None


def looks_like_mac(text):
    return bool(_MAC.match((text or "").strip()))


def describe_ports():
    lines = []
    table = pnp_table() if sys.platform == "win32" else {}
    for com, dev in list_com_ports():
        name, _devid = table.get(com.upper(), ("", "")) if table else ("", dev)
        tag = "  <-- Cricut" if is_cricut_port(com) else ""
        lines.append("%-24s %s%s" % (com, name or dev, tag))
    return lines
