"""The job window: progress, pause/resume/abort, no console.

    pythonw cricut_link/ui.py <job.json>

Reads <job>.status.json (written by the job process) and writes
<job>.control.json (read by the job). Stdlib tkinter; runs under
pythonw so no console appears. The window closes itself when the job
finishes or fails.
"""

from __future__ import annotations

import json
import os
import sys

from .control import control_path_for, status_path_for

JOB_SUMMARY_MAX = 6


def _write_action(control_path, action):
    try:
        with open(control_path, "w", encoding="utf-8") as fh:
            json.dump({"action": action}, fh)
    except OSError:
        pass


def run_window(job_path):
    import tkinter as tk
    from tkinter import ttk

    status_path = status_path_for(job_path)
    control_path = control_path_for(job_path)

    root = tk.Tk()
    root.title("InkCutter")
    root.attributes("-topmost", True)
    root.resizable(False, True)

    phase_var = tk.StringVar(value="starting")
    frames_var = tk.StringVar(value="")
    log_var = tk.StringVar(value="")
    err_var = tk.StringVar(value="")

    frame = ttk.Frame(root, padding=10)
    frame.grid(sticky="nsew")

    ttk.Label(frame, textvariable=phase_var,
              font=("Segoe UI", 11, "bold")).grid(row=0, column=0, sticky="w")
    ttk.Label(frame, textvariable=frames_var).grid(row=0, column=1, sticky="e")

    summary = tk.Text(frame, height=JOB_SUMMARY_MAX, width=64,
                      background="#f6f6f6", relief="flat")
    summary.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(6, 6))

    ttk.Label(frame, textvariable=log_var,
              font=("Segoe UI", 9)).grid(row=2, column=0, columnspan=2, sticky="w")
    err_label = ttk.Label(frame, textvariable=err_var, foreground="#c02020",
                          wraplength=480)
    err_label.grid(row=3, column=0, columnspan=2, sticky="w")

    buttons = ttk.Frame(frame)
    buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(8, 0))

    state = {"closed": False}

    def send(action):
        _write_action(control_path, action)

    pause_btn = ttk.Button(buttons, text="Pause", command=lambda: send("pause"))
    resume_btn = ttk.Button(buttons, text="Resume", command=lambda: send("resume"))
    abort_btn = ttk.Button(buttons, text="Abort", command=lambda: send("abort"))
    close_btn = ttk.Button(buttons, text="Close", command=root.destroy)
    pause_btn.grid(row=0, column=0, padx=2)
    resume_btn.grid(row=0, column=1, padx=2)
    abort_btn.grid(row=0, column=2, padx=2)
    close_btn.grid(row=0, column=3, padx=2)

    def refresh():
        if state["closed"]:
            return
        data = {}
        try:
            with open(status_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            pass
        phase = data.get("phase", "starting")
        done, total = data.get("frames_done", 0), data.get("frames_total", 0)
        phase_var.set(phase if phase != "cutting" else "cutting %d/%d" % (done, total))
        if total:
            frames_var.set("%d/%d frames" % (done, total))
        log_var.set(data.get("last_log", ""))
        err_var.set(data.get("error", "") or "")
        if "summary" in data and not summary.get("1.0", "end-1c").strip():
            summary.insert("1.0", data["summary"])
        if data.get("done"):
            state["closed"] = True
            for b in (pause_btn, resume_btn, abort_btn):
                b.state(["disabled"])
            root.after(4000, root.destroy)          # let the user read it
            return
        if phase in ("stopped", "failed"):
            state["closed"] = True
            for b in (pause_btn, resume_btn):
                b.state(["disabled"])
            return
        root.after(400, refresh)

    refresh()
    root.mainloop()


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    run_window(os.path.abspath(argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
