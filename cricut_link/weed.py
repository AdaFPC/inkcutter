"""Weeding outline generator: offset outlines around cut paths.

Vinyl weeding is easier when excess material is split into islands: each cut
shape gets an outline slightly outside it, and the whole design gets a box.
This module is pure geometry - the CLI writes the outlines back into the SVG
as a normal (cuttable) layer.

Algorithms are deliberately simple (miter offsets, no self-intersection
clipping); limits are documented on the CLI and in the issue.
"""

from __future__ import annotations

import math
import os
import sys

WEED_LAYER_LABEL = "Weeding outline"

_EPS = 1e-9


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _norm(v):
    length = math.hypot(v[0], v[1])
    if length < _EPS:
        return (0.0, 0.0)
    return (v[0] / length, v[1] / length)


def _shoelace(points):
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total


def _outward_normals(points, closed=True):
    """Per-edge outward unit normals for a Y-down polygon."""
    sign = 1.0 if _shoelace(points) >= 0 else -1.0
    normals = []
    n = len(points)
    count = n if closed else n - 1
    for i in range(count):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < _EPS:
            normals.append((0.0, 0.0))
            continue
        # for shoelace-positive winding in Y-down, (dy, -dx) points outward
        normals.append((sign * dy / length, -sign * dx / length))
    return normals


def _miter_point(p, n1, n2, dist):
    bx, by = n1[0] + n2[0], n1[1] + n2[1]
    length = math.hypot(bx, by)
    if length < _EPS:
        return (p[0] + n1[0] * dist, p[1] + n1[1] * dist)
    bx, by = bx / length, by / length
    cos_half = max(0.2, bx * n1[0] + by * n1[1])  # clamp sharp spikes
    scale = dist / cos_half
    return (p[0] + bx * scale, p[1] + by * scale)


def closed_offset(points, dist):
    """Outward offset of a closed polygon (list of (x, y))."""
    if len(points) < 3:
        return list(points)
    if points[0] == points[-1]:
        points = points[:-1]
    normals = _outward_normals(points, closed=True)
    out = []
    n = len(points)
    for i in range(n):
        n1 = normals[(i - 1) % n]
        n2 = normals[i]
        out.append(_miter_point(points[i], n1, n2, dist))
    out.append(out[0])
    return out


def open_offset(points, dist):
    """Offset both sides of an open stroke; returns a closed loop."""
    if len(points) < 2:
        return list(points)
    edge_normals = _outward_normals(points, closed=False)
    normals = []
    for i in range(len(points)):
        adjacent = []
        if i > 0 and edge_normals[i - 1] != (0.0, 0.0):
            adjacent.append(edge_normals[i - 1])
        if i < len(edge_normals) and edge_normals[i] != (0.0, 0.0):
            adjacent.append(edge_normals[i])
        if not adjacent:
            adjacent = [(0.0, 0.0)]
        ax = sum(n[0] for n in adjacent)
        ay = sum(n[1] for n in adjacent)
        normals.append(_norm((ax, ay)))
    left, right = [], []
    for p, (nx, ny) in zip(points, normals):
        left.append((p[0] + nx * dist, p[1] + ny * dist))
        right.append((p[0] - nx * dist, p[1] - ny * dist))
    loop = left + list(reversed(right))
    loop.append(loop[0])
    return loop


def remove_weed_layers(svg):
    """Drop existing 'Weeding outline' layers so reruns stay idempotent."""
    label = "{http://www.inkscape.org/namespaces/inkscape}label"
    for el in list(svg):
        if el.get(label) == WEED_LAYER_LABEL:
            svg.remove(el)


def weeding_box(bbox, margin):
    """Rectangle around the artwork bbox, `margin` inches out."""
    x0, y0, x1, y1 = bbox
    x0, y0 = x0 - margin, y0 - margin
    x1, y1 = x1 + margin, y1 + margin
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def weed_polylines(polylines, offset, box=True, per_shape=True):
    """Build the weeding geometry for extracted page-inch polylines.

    Returns (outlines, bbox) where outlines is a list of closed polylines.
    """
    outlines = []
    xs = [p[0] for pl in polylines for p in pl]
    ys = [p[1] for pl in polylines for p in pl]
    bbox = (min(xs), min(ys), max(xs), max(ys))
    if per_shape:
        for pl in polylines:
            # closure is structural (inkex superpaths repeat their closing
            # point), not area-based: an open arc with a shoelace area is
            # still a stroke and must get a two-sided island, not a chord
            if len(pl) > 2 and pl[0] == pl[-1]:
                outlines.append(closed_offset(pl, offset))
            elif len(pl) >= 2:
                outlines.append(open_offset(pl, offset))
    if box:
        outlines.append(weeding_box(bbox, offset))
    return outlines, bbox


# ------------------------------------------------------------------------ CLI
def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(
        description="Add weeding outlines to an SVG (in place safe: writes a "
        "new file unless --in-place)."
    )
    ap.add_argument("svg")
    ap.add_argument("-o", "--out", help="output path (default: <in>.weeding.svg)")
    ap.add_argument(
        "--offset",
        type=float,
        default=0.12,
        help="outline distance from the cut, inches (0.12)",
    )
    ap.add_argument(
        "--no-box",
        action="store_true",
        help="skip the weeding box around the whole design",
    )
    ap.add_argument(
        "--no-per-shape", action="store_true", help="skip per-shape outlines, box only"
    )
    ap.add_argument(
        "--in-place",
        action="store_true",
        help="add to the input file instead of a new one",
    )
    args = ap.parse_args(argv)

    _ensure_inkex()
    import inkex
    from .geometry import extract
    from .preview import _page_scale

    svg = inkex.load_svg(args.svg).getroot()
    geom = extract(svg, area="page", order="document")
    if not geom.polylines:
        raise SystemExit("nothing to weed in %s" % args.svg)

    outlines, _ = weed_polylines(
        geom.polylines,
        args.offset,
        box=not args.no_box,
        per_shape=not args.no_per_shape,
    )

    sx, sy, vbx, vby = _page_scale(svg)
    remove_weed_layers(svg)          # re-running must not stack outlines
    layer = svg.add(inkex.Group())
    layer.set("{http://www.inkscape.org/namespaces/inkscape}groupmode", "layer")
    layer.set("{http://www.inkscape.org/namespaces/inkscape}label", WEED_LAYER_LABEL)

    for outline in outlines:
        pts = [((x * sx) + vbx, (y * sy) + vby) for x, y in outline]
        e = inkex.PathElement()
        e.set("d", "M " + " ".join("%.3f,%.3f" % p for p in pts))
        e.style = {"fill": "none", "stroke": "#000000", "stroke-width": "0.5"}
        layer.add(e)

    out = args.svg if args.in_place else (args.out or args.svg + ".weeding.svg")
    # temp file + replace: a crash mid-write must never truncate the input
    tmp = out + ".tmp-%d" % os.getpid()
    try:
        svg.getroottree().write(tmp, xml_declaration=True, encoding="utf-8")
        os.replace(tmp, out)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass                      # already moved by replace
    print("%s: %d outlines written to %s" % (WEED_LAYER_LABEL, len(outlines), out))
    return 0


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


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:] if len(sys.argv) > 1 else None))
