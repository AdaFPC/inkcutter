"""Windows context-menu entry point: right-click an SVG -> Cricut.

    python cricut_link/shell.py preview <file.svg>   # dry run, machine off OK
    python cricut_link/shell.py cut <file.svg>       # spawns the job console

Runs under Inkscape's bundled Python (SVG parsing needs inkex). The context
menu installer (tools/install_context_menu.ps1) points the registry at this
file; `cut` reuses the same job console the Inkscape plugin spawns, so the
machine ritual and the per-machine lock apply unchanged.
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


def _load_svg(path):
    _ensure_inkex()
    import inkex

    document = inkex.load_svg(path)
    return document.getroot()


def _ensure_inkex():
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
    raise SystemExit("inkex not found; run this with Inkscape's bundled Python")


def build_summary(geom, offset=0.25):
    x0, y0, x1, y1 = geom.bbox
    return (
        "%d objects, %d contours, %d points\n"
        "page     %.2f x %.2f in\n"
        "artwork  x %.3f..%.3f  y %.3f..%.3f in\n"
        "size     %.3f x %.3f in\n"
        "machine  x %.3f..%.3f  y %.3f..%.3f in (offset %.2f)"
        % (
            geom.objects,
            len(geom.polylines),
            sum(len(p) for p in geom.polylines),
            geom.page_w,
            geom.page_h,
            x0,
            x1,
            y0,
            y1,
            x1 - x0,
            y1 - y0,
            x0 + offset,
            x1 + offset,
            y0 + offset,
            y1 + offset,
            offset,
        )
    )


def do_preview(path, offset=0.25):
    from cricut_link.geometry import extract

    svg = _load_svg(path)
    geom = extract(svg, area="page", order="optimize")
    if not geom.polylines:
        _show("Nothing to cut in:\n%s" % path, error=True)
        return 1
    text = "Cricut preview: %s\n\n%s" % (os.path.basename(path),
                                         build_summary(geom, offset))
    if geom.warnings:
        text += "\n\n" + "\n".join("- " + w for w in geom.warnings)
    if not geom.fits("12x12"):
        text += "\n\nWARNING: does not fit a 12x12 mat"
    _show(text)
    return 0


def do_cut(path, offset=0.25, pressure=None):
    from cricut_link.geometry import extract

    svg = _load_svg(path)
    geom = extract(svg, area="page", order="optimize")
    if not geom.polylines:
        _show("Nothing to cut in:\n%s" % path, error=True)
        return 1
    if pressure is None:
        raw = os.environ.get("CRICUT_DEFAULT_PRESSURE", "157")
        try:
            pressure = int(raw)
        except ValueError:
            _show("bad CRICUT_DEFAULT_PRESSURE value: %r" % raw, error=True)
            return 2

    job = {
        "port": "auto",
        "pressure": pressure,
        "offset": offset,
        "wait": True,
        "park": True,
        "repeat": False,
        "unload": False,
        "polylines": geom.polylines,
        "mat": "12x12",
        "summary": build_summary(geom, offset),
    }
    job_dir = os.path.join(tempfile.gettempdir(), "cricut_ink")
    os.makedirs(job_dir, exist_ok=True)
    # pid + random suffix: a per-second name would collide and clobber
    job_path = os.path.join(
        job_dir, "job-%s-%d-%s.json"
        % (time.strftime("%Y%m%d-%H%M%S"), os.getpid(), os.urandom(3).hex()))
    with open(job_path, "w", encoding="utf-8") as fh:
        json.dump(job, fh)

    console = _job_console()
    python = _console_python()
    popen_kw = {}
    if sys.platform == "win32":
        popen_kw["creationflags"] = 0x00000010  # CREATE_NEW_CONSOLE
    subprocess.Popen(
        [python, console, job_path], cwd=os.path.dirname(console), **popen_kw
    )
    return 0


def _job_console():
    candidates = [
        os.path.join(os.path.dirname(HERE), "cricut_cut_job.py"),  # installed
        os.path.join(os.path.dirname(HERE), "inkscape", "cricut_cut_job.py"),
    ]
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    raise SystemExit("cricut_cut_job.py not found next %s" % HERE)


def _console_python():
    python = sys.executable or "python"
    if python.lower().endswith("pythonw.exe"):
        python = python[: -len("pythonw.exe")] + "python.exe"
    return python


def _show(text, error=False):
    if os.environ.get("CRICUT_NO_GUI"):
        print(text)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Cricut", 0x10 if error else 0x40)
    except Exception:
        print(text, file=sys.stderr)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    mode, path = argv[1], os.path.abspath(argv[2])
    if not os.path.exists(path):
        _show("File not found:\n%s" % path, error=True)
        return 1
    if mode == "preview":
        return do_preview(path)
    if mode == "cut":
        return do_cut(path)
    print("unknown mode %r" % mode)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
