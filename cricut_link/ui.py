"""The job window: progress, pause/resume/abort, live cut canvas.

    pythonw cricut_link/ui.py <job.json>

Reads <job>.status.json (written by the job process) and writes
<job>.control.json (read by the job). Stdlib tkinter; runs under
pythonw so no console appears. When the job carries toolpath data
("cam": true and "polylines"), the window draws the cut path from the
job's polylines and moves the head marker as position samples arrive. The window closes
itself when the job finishes or fails.
"""

from __future__ import annotations

import json
import os
import sys

# launched as a script (pythonw cricut_link/ui.py) from the Inkscape plugin
# and as a module from tests; bootstrap first, then absolute imports
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cricut_link.control import control_path_for, status_path_for  # noqa: E402

JOB_SUMMARY_MAX = 6
CANVAS = 320
CANVAS_PAD = 14


def cam_transform(polylines, offset, width=CANVAS, height=CANVAS, pad=CANVAS_PAD):
    """Map machine inches -> canvas pixels (Y already points down)."""
    pts = [(x + offset, y + offset) for pl in polylines for (x, y) in pl]
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    span_x = max(max(xs) - min(xs), 0.25)
    span_y = max(max(ys) - min(ys), 0.25)
    scale = min((width - 2 * pad) / span_x, (height - 2 * pad) / span_y)
    ox = pad + (width - 2 * pad - span_x * scale) / 2 - min(xs) * scale
    oy = pad + (height - 2 * pad - span_y * scale) / 2 - min(ys) * scale
    return scale, ox, oy


def to_canvas(pt, transform):
    scale, ox, oy = transform
    return (pt[0] * scale + ox, pt[1] * scale + oy)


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

    job = {}
    try:
        with open(job_path, "r", encoding="utf-8") as fh:
            job = json.load(fh)
    except (OSError, ValueError):
        pass
    polylines = job.get("polylines") or []
    offset = float(job.get("offset", 0.25))
    transform = cam_transform(polylines, offset) if polylines else None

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

    ttk.Label(frame, textvariable=phase_var, font=("Segoe UI", 11, "bold")).grid(
        row=0, column=0, sticky="w"
    )
    ttk.Label(frame, textvariable=frames_var).grid(row=0, column=1, sticky="e")

    row = 1
    canvas = head = None
    if transform:
        canvas = tk.Canvas(
            frame,
            width=CANVAS,
            height=CANVAS,
            background="#101418",
            highlightthickness=0,
        )
        canvas.grid(row=row, column=0, columnspan=2, pady=(6, 6))
        row += 1
        for pl in polylines:
            pts = [to_canvas((x + offset, y + offset), transform) for (x, y) in pl]
            if len(pts) >= 2:
                canvas.create_line(
                    " ".join("%.1f,%.1f" % p for p in pts), fill="#e05050", width=1
                )
        head = canvas.create_oval(-10, -10, 10, 10, fill="#40e080", outline="")

    summary = tk.Text(
        frame, height=JOB_SUMMARY_MAX, width=64, background="#f6f6f6", relief="flat"
    )
    summary.grid(row=row, column=0, columnspan=2, sticky="nsew", pady=(6, 6))
    row += 1

    ttk.Label(frame, textvariable=log_var, font=("Segoe UI", 9)).grid(
        row=row, column=0, columnspan=2, sticky="w"
    )
    row += 1
    err_label = ttk.Label(
        frame, textvariable=err_var, foreground="#c02020", wraplength=480
    )
    err_label.grid(row=row, column=0, columnspan=2, sticky="w")
    row += 1

    buttons = ttk.Frame(frame)
    buttons.grid(row=row, column=0, columnspan=2, sticky="e", pady=(8, 0))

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

    def move_head(data):
        if head is None or transform is None:
            return
        try:
            x, y = float(data.get("x")), float(data.get("y"))
        except (TypeError, ValueError):
            return
        cx, cy = to_canvas((x, y), transform)
        canvas.coords(head, cx - 4, cy - 4, cx + 4, cy + 4)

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
        move_head(data)
        if data.get("done"):
            state["closed"] = True
            for b in (pause_btn, resume_btn, abort_btn):
                b.state(["disabled"])
            root.after(4000, root.destroy)  # let the user read it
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
