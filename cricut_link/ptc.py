"""Print-then-cut sheet generator: artwork -> print sheet + cut file.

Takes one or more SVGs, nests them onto a printable sheet, and writes a
matching pair:

    <prefix>.print.svg   what you print (artwork + registration marks + ruler)
    <prefix>.cut.svg     what InkCutter cuts (cut paths at the same positions)

The print/cut pair stays in sync by construction: both are placed with the
same cell offsets, in inches, 1:1 - nothing is scaled.

Registration marks are a PLACEHOLDER until #32 measures a real Design Space
calibration sheet; the geometry is drawn behind ``--marks/--no-marks`` and
its constants are parameters on purpose.

Usage:
    python -m cricut_link.ptc art.svg --out sticker
    python -m cricut_link.ptc a.svg b.svg --sheet 6.75x9.25 --out ptc-sheet
"""

from __future__ import annotations

import math
import os
import sys

# Registration-mark placeholder geometry (inches, from the sheet's top-left
# printable corner). NOT verified against Design Space yet - see #32.
MARK_SQUARE = 0.25  # filled square size
MARK_ARM = 0.4  # L-bracket arm length
MARK_INSET = 0.35

RULER_LENGTH_IN = 100 / 25.4  # 100 mm, the scale check


class NestError(ValueError):
    pass


def nest(sheet_w, sheet_h, items, margin=0.25, gap=0.1):
    """Shelf-pack (w, h) items into the sheet. Returns [(x, y, w, h)].

    Items keep their input order; rows fill left to right, tallest first is
    NOT applied (order stability matters for pairing print/cut cells).
    """
    usable_w = sheet_w - 2 * margin
    usable_h = sheet_h - 2 * margin
    placed = []
    x = y = margin
    row_height = 0.0
    for w, h in items:
        if w > usable_w + 1e-9 or h > usable_h + 1e-9:
            raise NestError(
                "item %.2fx%.2f in does not fit the %.2fx%.2f in "
                "sheet (usable %.2fx%.2f)"
                % (w, h, sheet_w, sheet_h, usable_w, usable_h)
            )
        if x + w > sheet_w - margin + 1e-9:
            # next row
            x = margin
            y += row_height + gap
            row_height = 0.0
        if y + h > sheet_h - margin + 1e-9:
            raise NestError(
                "items do not fit: ran out of sheet after %d of "
                "%d" % (len(placed), len(items))
            )
        placed.append((x, y, w, h))
        x += w + gap
        row_height = max(row_height, h)
    return placed


def ruler_segments(length_in, y):
    """100 mm ruler: main line + 9 cm ticks + end ticks."""
    segs = [(0.0, y, length_in, y)]
    cm = length_in / 10.0
    for i in range(11):
        x = i * cm
        tick = 0.06 if i in (0, 10) else 0.03
        segs.append((x, y, x, y - tick))
    return segs


def _svg_root(w, h):
    import io
    import inkex

    template = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        'width="%fin" height="%fin" viewBox="0 0 %.6f %.6f"/>' % (w, h, w, h)
    )
    doc = inkex.load_svg(io.StringIO(template))
    return doc, doc.getroot()


def _layer(root, label):
    import inkex

    layer = root.add(inkex.Group())
    layer.set("{http://www.inkscape.org/namespaces/inkscape}groupmode", "layer")
    layer.set("{http://www.inkscape.org/namespaces/inkscape}label", label)
    return layer


def _line(layer, x1, y1, x2, y2, stroke="#000000", width=0.02, dashed=False):
    import inkex

    e = inkex.PathElement()
    e.set("d", "M %.4f,%.4f L %.4f,%.4f" % (x1, y1, x2, y2))
    style = {"fill": "none", "stroke": stroke, "stroke-width": str(width)}
    if dashed:
        style["stroke-dasharray"] = "0.05,0.05"
    e.style = style
    layer.add(e)
    return e


def _rect(layer, x, y, w, h, fill="none", stroke="#000000", width=0.02):
    import inkex

    e = inkex.Rectangle()
    e.set("x", "%.4f" % x)
    e.set("y", "%.4f" % y)
    e.set("width", "%.4f" % w)
    e.set("height", "%.4f" % h)
    e.style = {"fill": fill, "stroke": stroke, "stroke-width": str(width)}
    layer.add(e)
    return e


def draw_marks(layer):
    """PLACEHOLDER registration marks (see #32): square + L-bracket."""
    o = MARK_INSET
    _rect(layer, o, o, MARK_SQUARE, MARK_SQUARE, fill="#000000", stroke="#000000")
    _line(layer, o + MARK_SQUARE + 0.15, o, o + MARK_SQUARE + 0.15 + MARK_ARM, o)
    _line(layer, o + MARK_SQUARE + 0.15, o, o + MARK_SQUARE + 0.15, o + MARK_ARM)


def draw_ruler(layer, sheet_h, margin):
    y = sheet_h - margin - 0.1
    x0 = margin
    for x1, y1, x2, y2 in ruler_segments(RULER_LENGTH_IN, y):
        _line(layer, x0 + x1, y1, x0 + x2, y2, stroke="#888888", width=0.015)
    import inkex

    label = inkex.TextElement()
    label.set("x", "%.4f" % (x0 + RULER_LENGTH_IN + 0.1))
    label.set("y", "%.4f" % (y + 0.04))
    label.text = "100 mm"
    # sheet viewBox is in inches: a plain number is user units, so
    # "8px" here would render an 8-inch label
    label.style = {"font-size": "%.4f" % (8.0 / 96.0), "fill": "#888888"}
    layer.add(label)


def build_pair(
    sources,
    sheet="6.75x9.25",
    margin=0.35,
    gap=0.15,
    marks=True,
    ruler=True,
    out_prefix="ptc-sheet",
):
    """Build the print/cut pair. sources: [(path, polylines, bbox, in_per_uu)].

    Returns (print_path, cut_path, placements).
    """
    import inkex

    try:
        w_str, h_str = sheet.lower().split("x")
        sheet_w, sheet_h = float(w_str), float(h_str)
    except ValueError:
        raise SystemExit('bad sheet %r: want "WxH" in inches, e.g. 6.75x9.25' % sheet)

    cells = nest(
        sheet_w,
        sheet_h,
        [(b[2] - b[0], b[3] - b[1]) for (_p, _pl, b, _s) in sources],
        margin=margin,
        gap=gap,
    )

    print_doc, print_root = _svg_root(sheet_w, sheet_h)
    cut_doc, cut_root = _svg_root(sheet_w, sheet_h)
    art_layer = _layer(print_root, "Artwork")
    marks_layer = _layer(print_root, "PTC marks")
    cut_layer = _layer(cut_root, "Cut")

    placements = []
    for (path, polylines, bbox, scale), (cx, cy, cw, ch) in zip(sources, cells):
        dx = cx - bbox[0]
        dy = cy - bbox[1]
        placements.append(
            {"source": path, "cell": (cx, cy, cw, ch), "offset": (dx, dy)}
        )

        # print sheet: clone the artwork, mapped source units -> sheet inches
        src_doc = inkex.load_svg(path)
        src_root = src_doc.getroot()
        sx, sy, vbx, vby = scale
        group = inkex.Group()
        group.set(
            "transform",
            "translate(%.6f,%.6f) scale(%.8f,%.8f) "
            "translate(%.6f,%.6f)" % (dx, dy, sx, sy, -vbx, -vby),
        )
        for child in list(src_root):
            if child.tag.endswith("}metadata") or child.tag.endswith("}namedview"):
                continue
            group.append(child)
        art_layer.add(group)

        # cut file: polylines shifted by the same cell offset, in inches
        for pl in polylines:
            pts = [((x + dx), (y + dy)) for (x, y) in pl]
            d = "M " + " ".join("%.4f,%.4f" % p for p in pts)
            e = inkex.PathElement()
            e.set("d", d)
            e.style = {"fill": "none", "stroke": "#000000", "stroke-width": "0.02"}
            cut_layer.add(e)

    if marks:
        draw_marks(marks_layer)
    if ruler:
        draw_ruler(marks_layer, sheet_h, margin)

    # sheet border on the cut file: visual only, in a reserved layer so the
    # extractor never cuts it
    border_layer = _layer(cut_root, "Cricut sheet border")
    _rect(border_layer, 0, 0, sheet_w, sheet_h, stroke="#bbbbbb", width=0.01)

    print_path = out_prefix + ".print.svg"
    cut_path = out_prefix + ".cut.svg"
    print_doc.write(print_path)
    cut_doc.write(cut_path)
    return print_path, cut_path, placements


# ------------------------------------------------------------------------ CLI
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


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(
        description="Build a print-then-cut pair: nested print sheet + cut file."
    )
    ap.add_argument("svgs", nargs="+")
    ap.add_argument(
        "--sheet", default="6.75x9.25", help="printable sheet in inches (6.75x9.25)"
    )
    ap.add_argument("--margin", type=float, default=0.35)
    ap.add_argument("--gap", type=float, default=0.15)
    ap.add_argument("--out", default="ptc-sheet", help="output prefix")
    ap.add_argument(
        "--no-marks",
        action="store_true",
        help="skip the (placeholder) registration marks",
    )
    ap.add_argument(
        "--no-ruler", action="store_true", help="skip the 100 mm scale-check ruler"
    )
    args = ap.parse_args(argv)

    _ensure_inkex()
    from .geometry import extract

    sources = []
    for path in args.svgs:
        if not os.path.exists(path):
            raise SystemExit("not found: %s" % path)
        svg = _load_root(path)
        geom = extract(svg, area="page", order="document")
        if not geom.polylines:
            raise SystemExit("no cut geometry in %s" % path)
        _ppux, _ppuy, vbx, vby, _pw, _ph = _page_scale(svg)
        # scale factor user-units -> inches (the cut file is the ground truth
        # at ppux CSS px per uu; 96 CSS px per inch). Passing 96/ppux instead
        # of ppux/96 rescales the print sheet by (ppux/96)^2.
        sources.append(
            (
                os.path.abspath(path),
                geom.polylines,
                geom.bbox,
                (_ppux / 96.0, _ppuy / 96.0, vbx, vby),
            )
        )

    print_path, cut_path, placements = build_pair(
        sources,
        sheet=args.sheet,
        margin=args.margin,
        gap=args.gap,
        marks=not args.no_marks,
        ruler=not args.no_ruler,
        out_prefix=args.out,
    )

    print("print : %s" % print_path)
    print("cut   : %s" % cut_path)
    for p in placements:
        cx, cy, cw, ch = p["cell"]
        print(
            "  %s at (%.2f, %.2f) %.2fx%.2f in"
            % (os.path.basename(p["source"]), cx, cy, cw, ch)
        )
    print("Print at 100% scale - the 100 mm ruler must measure 100 mm.")
    print(
        "Then cut <prefix>.cut.svg with InkCutter. Marks are a placeholder "
        "until #32 measures the real ones."
    )
    return 0


def _load_root(path):
    _ensure_inkex()
    import inkex

    return inkex.load_svg(path).getroot()


def _page_scale(svg):
    from .geometry import _page_scale

    return _page_scale(svg)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else None))
