"""Pairing / machine-management window.

    pythonw -m cricut_link.pair

Shows what this PC can see (COM ports, paired Cricut, RFCOMM MAC), opens the
OS Bluetooth settings for pairing new machines, and lets you test a machine
(status, dial, carriage position) without cutting anything.

Stdlib tkinter + the existing discovery code; no machine link is opened
unless you press Test.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading



def collect_inventory():
    """Human-readable inventory lines. Never opens a machine."""
    from .drivers import bluetooth_mac, describe_ports, find_cricut_port
    lines = list(describe_ports())
    lines.append("")
    lines.append("auto -> %s" % (find_cricut_port("auto") or "(none)"))
    mac = bluetooth_mac()
    if mac:
        lines.append("paired Cricut MAC: %s (RFCOMM channel 6)" % mac)
    else:
        lines.append("paired Cricut MAC: (none known to Windows)")
    return lines


def open_bluetooth_settings():
    """OS-specific jump to the Bluetooth pairing UI.

    Returns a label for what was opened, or None when nothing could be.
    """
    if sys.platform == "win32":
        os.startfile("ms-settings:bluetooth")          # noqa: S606
        return "ms-settings:bluetooth"
    if sys.platform == "darwin":
        rc = subprocess.run(
            ["open", "/System/Library/PreferencePanes/Bluetooth.prefPane"],
            capture_output=True).returncode
        return "Bluetooth.prefPane" if rc == 0 else None
    if shutil.which("bluetoothctl"):
        # discoverable blocks without backgrounding; detach the process
        # rather than hiding a shell operator in os.system
        subprocess.Popen(["bluetoothctl", "discoverable", "on"],
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return "bluetoothctl pairing mode"
    return None


def test_machine(target, log=None):
    """Read-only check of one machine; returns report text."""
    from .drivers import open_transport
    from .locking import machine_lock
    from .wire import Session
    lines = []
    with machine_lock(target, wait_seconds=10, log=log or (lambda m: None)):
        with open_transport(target) as transport:
            lines.append("transport : %s" % transport.name)
            session = Session(transport)
            ui = session.interface_state()
            if len(ui) >= 6 and ui[0] == 0x73:
                lines.append("lights    : 0x%02x (mat %s)"
                             % (ui[1], "loaded" if ui[1] & 0x10 else "not loaded"))
                lines.append("buttons   : 0x%02x" % ui[2])
                lines.append("dial      : %d" % ui[5])
            dial = session.dial()
            if dial is not None:
                lines.append("dial query: %d" % dial)
            pos = session.position()
            lines.append("position  : %s" % (
                "(%.3f, %.3f) in" % pos if pos else "no reply"))
    return "\n".join(lines)


def run_window():
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("InkCutter - machines")
    root.attributes("-topmost", True)
    root.resizable(False, True)

    frame = ttk.Frame(root, padding=10)
    frame.grid(sticky="nsew")

    list_var = tk.StringVar(value="")
    listbox = tk.Listbox(frame, listvariable=list_var, width=72, height=8,
                         background="#f6f6f6", relief="flat")
    listbox.grid(row=0, column=0, columnspan=3, sticky="nsew")

    port_var = tk.StringVar(value="auto")
    ttk.Label(frame, text="Test target:").grid(row=1, column=0, sticky="w")
    ttk.Entry(frame, textvariable=port_var, width=24).grid(row=1, column=1,
                                                           sticky="w")

    report = tk.Text(frame, height=8, width=72, background="#101418",
                     foreground="#d0f0d0", relief="flat")
    report.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=(6, 6))

    state = {"busy": False}

    def refresh():
        list_var.set(value=collect_inventory())

    def do_refresh():
        if not state["busy"]:
            refresh()

    def do_pair():
        try:
            how = open_bluetooth_settings()
        except Exception as exc:  # noqa: BLE001  - startfile can refuse
            report.insert("end", "Could not open Bluetooth settings: %s\n\n"
                                 % exc)
            report.see("end")
            return
        if how:
            report.insert("end", "Opened the OS Bluetooth settings (%s). "
                                 "Pair the machine there, then Refresh.\n\n"
                          % how)
        else:
            report.insert("end", "No Bluetooth settings UI found on this "
                                 "system - pair it yourself, then Refresh.\n\n")
        report.see("end")

    def do_test():
        if state["busy"]:
            return
        target = port_var.get().strip() or "auto"
        state["busy"] = True
        report.insert("end", "testing %s ...\n" % target)
        report.see("end")

        def work():
            try:
                text = test_machine(target)
            except Exception as exc:               # noqa: BLE001
                text = "FAILED: %s" % exc
            state["busy"] = False
            try:
                root.after(0, lambda: (report.insert("end", text + "\n\n"),
                                       report.see("end")))
            except Exception:  # noqa: BLE001  - window closed mid-test
                pass

        threading.Thread(target=work, daemon=True).start()

    ttk.Button(frame, text="Refresh", command=do_refresh).grid(
        row=3, column=0, sticky="w")
    ttk.Button(frame, text="Pair new device...", command=do_pair).grid(
        row=3, column=1, sticky="w")
    ttk.Button(frame, text="Test (read-only)", command=do_test).grid(
        row=3, column=2, sticky="e")

    refresh()
    root.mainloop()




def main(argv=None):
    run_window()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
