"""Inkscape effect: cut the page on a Cricut Explore Air 2 at 1:1.

Install this folder (with ``cricut_link``) under
``%APPDATA%\\inkscape\\extensions\\cricut_cut``; run ``tools/install_extension.ps1``.

By default the cut runs in its own console window so Inkscape is not blocked
while the machine waits for the mat and the Go button.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _ensure_inkex():
    """Inkscape puts inkex on PYTHONPATH; add it for direct/CLI runs."""
    try:
        import inkex  # noqa: F401

        return
    except ImportError:
        pass
    base = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    for cand in (
        os.path.join(base, "share", "inkscape", "extensions"),
        r"C:\Program Files\Inkscape\share\inkscape\extensions",
    ):
        if os.path.isdir(os.path.join(cand, "inkex")) and cand not in sys.path:
            sys.path.insert(0, cand)
            return


_ensure_inkex()

import inkex  # noqa: E402

from cricut_link.geometry import extract  # noqa: E402


def _win_flags(flag):
    """creationflags as a kwarg dict - nonzero flags raise ValueError if
    passed on POSIX, where the plain Popen defaults are what we want."""
    return {"creationflags": flag} if sys.platform == "win32" else {}


TITLE = "Cricut Cut"


def _msg(text, flags=0x40):
    """Message box on Windows, stderr elsewhere (headless)."""
    if os.environ.get("CRICUT_NO_GUI"):
        print(text, file=sys.stderr)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)
    except Exception:
        print(text, file=sys.stderr)


def _summary(geom, mat, offset, warnings):
    x0, y0, x1, y1 = geom.bbox
    lines = [
        "%d objects, %d contours, %d points"
        % (geom.objects, len(geom.polylines), sum(len(p) for p in geom.polylines)),
        "page     %.2f x %.2f in" % (geom.page_w, geom.page_h),
        "artwork  x %.3f..%.3f  y %.3f..%.3f in" % (x0, x1, y0, y1),
        "size     %.3f x %.3f in" % (x1 - x0, y1 - y0),
        "mat      %s, artwork %s" % (mat, "fits" if geom.fits(mat) else "DOES NOT FIT"),
        "machine  x %.3f..%.3f  y %.3f..%.3f in"
        % (x0 + offset, x1 + offset, y0 + offset, y1 + offset),
    ]
    if warnings:
        lines.append("")
        lines.extend("- " + w for w in warnings)
    return "\n".join(lines)


def _job_dir():
    d = os.path.join(tempfile.gettempdir(), "cricut_ink")
    os.makedirs(d, exist_ok=True)
    return d


class CricutCut(inkex.EffectExtension):
    def has_changed(self, ret):
        """Inkscape expects an SVG back; return the document even if untouched."""
        return True

    def add_arguments(self, pars):
        pars.add_argument("--port", default="auto")
        pars.add_argument("--pressure", type=int, default=157)
        pars.add_argument("--mat", default="12x12")
        pars.add_argument("--offset", type=float, default=0.25)
        pars.add_argument("--wait", type=inkex.Boolean, default=True)
        pars.add_argument("--unload", type=inkex.Boolean, default=False)
        pars.add_argument("--repeat", type=inkex.Boolean, default=True)
        pars.add_argument("--console", type=inkex.Boolean, default=False)
        pars.add_argument("--cam", type=inkex.Boolean, default=False)
        pars.add_argument("--background", type=inkex.Boolean, default=True)
        pars.add_argument("--area", default="selection")
        pars.add_argument("--layer", default="")
        pars.add_argument("--tolerance", type=float, default=0.002)
        pars.add_argument("--order", default="optimize")
        pars.add_argument("--dryrun", type=inkex.Boolean, default=False)

    def effect(self):
        opts = self.options
        try:
            geom = extract(
                self.svg,
                selection=list(self.svg.selection.values()),
                area=opts.area,
                layer=(opts.layer or "").strip() or None,
                tolerance=opts.tolerance,
                order=opts.order,
            )
        except Exception as exc:
            _msg("Could not read the drawing:\n\n%s" % exc, 0x10)
            raise

        if not geom.polylines:
            text = "Nothing to cut.\n\nSelect some paths, or switch to Whole page."
            if geom.warnings:
                text += "\n\n" + "\n".join(geom.warnings)
            _msg(text, 0x30)
            raise inkex.AbortExtension("no cut geometry")

        summary = _summary(geom, opts.mat, opts.offset, geom.warnings)

        if opts.dryrun:
            from cricut_link.preview import add_preview_layer

            add_preview_layer(self.svg, geom, mat=opts.mat)
            _msg(summary, 0x40)
            return

        job = {
            "port": opts.port,
            "pressure": int(opts.pressure),
            "offset": float(opts.offset),
            "wait": bool(opts.wait),
            "park": True,
            "repeat": bool(opts.repeat),
            "unload": bool(opts.unload),
            "cam": bool(opts.cam),
            "polylines": geom.polylines,
            "mat": opts.mat,
            "summary": summary,
            "warnings": geom.warnings,
        }
        job_path = os.path.join(
            _job_dir(),
            "job-%s-%d-%s.json"
            % (time.strftime("%Y%m%d-%H%M%S"), os.getpid(), os.urandom(3).hex()),
        )
        with open(job_path, "w", encoding="utf-8") as fh:
            json.dump(job, fh)

        if opts.background:
            try:
                self._spawn(job_path)
                return
            except Exception as exc:
                print(
                    "background launch failed (%s); running here" % exc, file=sys.stderr
                )

        self._run_foreground(job)

    def _spawn(self, job_path):
        python_dir = os.path.dirname(sys.executable or "python")
        pythonw = os.path.join(python_dir, "pythonw.exe")
        windowless = (
            pythonw if os.path.exists(pythonw) else (sys.executable or "python")
        )
        script = os.path.join(HERE, "cricut_cut_job.py")

        if self.options.console:
            # debug mode: visible console with the full log
            python = windowless
            if python.lower().endswith("pythonw.exe"):
                python = python[: -len("pythonw.exe")] + "python.exe"
            subprocess.Popen(
                [python, script, job_path], cwd=HERE, **_win_flags(0x00000010)
            )  # CREATE_NEW_CONSOLE
            return

        # default: no console - the job writes a status file and a small
        # window (cricut_link/ui.py) shows progress and pause/abort
        subprocess.Popen(
            [windowless, script, job_path], cwd=HERE, **_win_flags(0x08000000)
        )  # CREATE_NO_WINDOW
        ui_script = os.path.join(HERE, "cricut_link", "ui.py")
        if not os.path.exists(ui_script):
            ui_script = os.path.join(os.path.dirname(HERE), "cricut_link", "ui.py")
        if os.path.exists(ui_script):
            subprocess.Popen(
                [windowless, ui_script, job_path], cwd=HERE, **_win_flags(0x08000000)
            )

    def _run_foreground(self, job):
        from cricut_link.runner import run_job

        def log(msg):
            print(msg, file=sys.stderr, flush=True)

        try:
            run_job(job, log=log)
        except Exception as exc:
            _msg("Cut failed:\n\n%s" % exc, 0x10)
            raise


if __name__ == "__main__":
    CricutCut().run()
