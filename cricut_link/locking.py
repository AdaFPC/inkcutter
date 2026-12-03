"""Per-machine job lock, shared by every spawn point.

The machine link is exclusive, and jobs can be started from several places
(Inkscape plugin, CLI, context menu, MCP server, watch folder). The lock is
keyed on the *machine* (COM port or Bluetooth MAC), not the process, so two
tools resolving the same machine serialize.

Lock files live under the lock directory (override with CRICUT_LOCK_DIR,
used by tests) as ``<machine-key>.lock`` containing JSON:

    {"pid": 1234, "machine": "COM4", "started": 1712345678.0}

A lock is stale when the owning PID no longer exists, or when it is older
than MAX_LOCK_AGE (a generous upper bound on one job). Stale locks are broken
automatically, with a note in the log.
"""

from __future__ import annotations

import json
import os
import sys
import time

MAX_LOCK_AGE = 2 * 60 * 60  # seconds; nobody cuts longer than this


class MachineBusy(RuntimeError):
    """Another process holds the machine lock."""


def lock_directory():
    base = os.environ.get("CRICUT_LOCK_DIR")
    if not base:
        base = os.path.join(os.path.expandvars("%TEMP%"), "cricut_ink", "locks")
    os.makedirs(base, exist_ok=True)
    return base


def machine_key(target):
    """Normalise a transport target into a filesystem-safe lock key."""
    text = str(target or "unknown").strip()
    if text.lower().startswith("mac:"):
        text = text[4:]
    digits = "".join(c for c in text if c.isalnum())
    if text.lower().startswith("rfcomm"):
        return "bt-" + digits[-12:]
    if len(digits) == 12 and not text.upper().startswith("COM"):
        # a Bluetooth MAC in any spelling: AA:BB:.., AA-BB-.., AABBCCDDEEFF
        return "bt-" + digits.upper()
    return "com-" + "".join(c for c in text.upper() if c.isalnum())


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False  # no such process
        except PermissionError:
            return True  # exists, owned by someone else
        except OSError:
            return True  # cannot tell; assume alive
        return True
    try:
        if os.name == "posix":
            os.kill(pid, 0)                   # signal 0 = existence check
            return True
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if not handle:
            return False  # no such process
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True  # cannot tell; assume alive
        finally:
            kernel32.CloseHandle(handle)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                           # exists but not ours to signal
    except Exception:
        return True  # cannot tell; assume alive


def _read_lock(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return None
        return data
    except (OSError, ValueError):
        return None


def _write_lock(path, machine):
    payload = {"pid": os.getpid(), "machine": machine, "started": time.time()}
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp, path)  # atomic on same volume
    return payload


def describe_holder(data):
    if not data:
        return "(unreadable lock)"
    pid = data.get("pid")
    age = max(0, int(time.time() - data.get("started", time.time())))
    mins = age // 60
    return "pid %s on %s, held %d min" % (pid, data.get("machine", "?"), mins)


def try_acquire(target, log=None):
    """Acquire the lock for `target` or return None if busy."""
    log = log or (lambda m: None)
    key = machine_key(target)
    path = os.path.join(lock_directory(), key + ".lock")
    data = _read_lock(path)
    if data:
        age = time.time() - data.get("started", 0)
        stale = (not _pid_alive(data.get("pid"))) or age > MAX_LOCK_AGE
        if stale:
            why = (
                "dead pid"
                if not _pid_alive(data.get("pid"))
                else "age %.0f min" % (age / 60)
            )
            log("breaking stale lock for %s (%s)" % (target, why))
            try:
                os.remove(path)
            except OSError:
                return None
        else:
            return None
    try:
        payload = _write_lock(path, str(target))
    except OSError as exc:
        log("cannot write lock for %s: %s" % (target, exc))
        return None
    log("machine lock acquired: %s (pid %d)" % (target, payload["pid"]))
    return path


def release(path, log=None):
    if not path:
        return
    try:
        os.remove(path)
        if log:
            log("machine lock released")
    except OSError:
        pass


def holder_info(target):
    path = os.path.join(lock_directory(), machine_key(target) + ".lock")
    return describe_holder(_read_lock(path))


def resolve_machine_key(port="auto"):
    """Resolve a port spec to a machine key without opening the machine."""
    from .drivers.discovery import bluetooth_mac, find_cricut_port, looks_like_mac

    text = (port or "auto").strip()
    if text.lower().startswith("mac:"):
        text = text[4:]
    if looks_like_mac(text):
        return machine_key(text)
    if text.lower() not in ("", "auto"):
        return machine_key(text)
    com = find_cricut_port("auto")
    if com:
        return machine_key(com)
    mac = bluetooth_mac()
    if mac:
        return machine_key(mac)
    return machine_key("unknown")


class machine_lock:
    """Context manager: acquire the per-machine lock or raise MachineBusy.

    wait_seconds > 0 polls for release instead of failing immediately.
    """

    def __init__(self, target, wait_seconds=0.0, poll=0.5, log=None):
        self.target = target
        self.wait_seconds = wait_seconds
        self.poll = poll
        self.log = log or (lambda m: None)
        self.path = None

    def __enter__(self):
        deadline = time.monotonic() + max(0.0, self.wait_seconds)
        while True:
            self.path = try_acquire(self.target, log=self.log)
            if self.path:
                return self
            if time.monotonic() >= deadline:
                raise MachineBusy(
                    "machine %s is busy: %s" % (self.target, holder_info(self.target))
                )
            time.sleep(self.poll)

    def __exit__(self, *exc):
        release(self.path, log=self.log)
        self.path = None
        return False
