"""SVG document -> machine polylines (inches, top-left origin, Y down).

Design philosophy: **the page is the sheet**. A point at (x, y) on the page is
cut at that point on the mat (plus the mat's printable margin, see ``offset``).
Nothing is re-cropped, re-centred or rescaled.

Coordinates coming out of here are *page* inches. The cut job adds the
``offset`` (0.25 in for Cricut mats) to get machine inches.

Requires Inkscape's bundled ``inkex``; nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass, field

INK = "{http://www.inkscape.org/namespaces/inkscape}"

# Usable page area for the common mats, inches (the mat's printable margin is
# 0.25 in on each side; the page origin maps onto the margin corner).
MAT_SIZES = {
    "12x12": (11.5, 11.5),
    "12x24": (11.5, 23.5),
}

DEFAULT_OFFSET = 0.25
DEFAULT_TOLERANCE = 0.002  # inches; ~0.05 mm chord error

# Layers whose label starts with this are never cut (the toolpath preview
# and other tool-generated layers live there).
RESERVED_LAYER_PREFIX = "Cricut"


@dataclass
class Geometry:
    polylines: list = field(default_factory=list)  # page inches
    bbox: tuple = (0.0, 0.0, 0.0, 0.0)
    page_w: float = 0.0
    page_h: float = 0.0
    warnings: list = field(default_factory=list)
    objects: int = 0

    def to_machine(self, offset=DEFAULT_OFFSET):
        ox = oy = float(offset)
        return [[(x + ox, y + oy) for (x, y) in pl] for pl in self.polylines]

    def fits(self, mat="12x12"):
        w, h = MAT_SIZES.get(mat, MAT_SIZES["12x12"])
        x0, y0, x1, y1 = self.bbox
        return x0 >= -1e-6 and y0 >= -1e-6 and x1 <= w + 1e-6 and y1 <= h + 1e-6


# --------------------------------------------------------------------- helpers
def _is_layer(el):
    return isinstance(el, inkex_group()) and el.get(INK + "groupmode") == "layer"


def inkex_group():
    import inkex

    return inkex.Group


def _layer_label(el):
    return el.get(INK + "label")


def _in_layer(el, name):
    n = el.getparent()
    while n is not None:
        if _is_layer(n) and (_layer_label(n) or "") == name:
            return True
        n = n.getparent()
    return False


def _is_reserved_layer(el):
    return _is_layer(el) and (_layer_label(el) or "").startswith(RESERVED_LAYER_PREFIX)


def _walk(container):
    """Yield drawable objects, descending through layers but not groups.

    Note: in inkex, Group subclasses ShapeElement - plain groups pass the
    filter and land in the else-branch, where _flatten recurses into them
    via superpath. Only layers are descended here; layers reserved for the
    tool (label starting with RESERVED_LAYER_PREFIX) are skipped entirely -
    the preview must never cut itself.
    """
    import inkex

    for child in container:
        if not isinstance(child, inkex.ShapeElement):
            continue
        if _is_layer(child):
            if _is_reserved_layer(child):
                continue
            # items inside layer groups are separate objects
            yield from _walk(child)
        else:
            yield child


def _in_reserved(el):
    """True when el sits inside a tool-reserved layer (preview etc.)."""
    n = el.getparent()
    while n is not None:
        if _is_reserved_layer(n):
            return True
        n = n.getparent()
    return False


def _topmost(selection):
    """Drop selected elements whose ancestor is also selected."""
    ids = {id(el) for el in selection}
    out = []
    for el in selection:
        n = el.getparent()
        nested = False
        while n is not None:
            if id(n) in ids:
                nested = True
                break
            n = n.getparent()
        if not nested:
            out.append(el)
    return out


def _page_scale(svg):
    """Return (ppux, ppuy, vb_x, vb_y, page_w_in, page_h_in).

    ``ppu`` is page pixels per SVG user unit; 96 px = 1 inch.
    """
    vb = svg.get_viewbox() or [0, 0, 0, 0]
    vb_w = vb[2] or svg.viewport_width or 1.0
    vb_h = vb[3] or svg.viewport_height or 1.0
    ppux = (svg.viewport_width or vb_w) / vb_w
    ppuy = (svg.viewport_height or vb_h) / vb_h
    return (
        ppux,
        ppuy,
        vb[0] or 0.0,
        vb[1] or 0.0,
        (svg.viewport_width or vb_w) / 96.0,
        (svg.viewport_height or vb_h) / 96.0,
    )


def _bezier(p0, c0, c1, p1, t):
    mt = 1.0 - t
    a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
    return (
        a * p0[0] + b * c0[0] + c * c1[0] + d * p1[0],
        a * p0[1] + b * c0[1] + c * c1[1] + d * p1[1],
    )


def _segments(p0, c0, c1, p1, tol):
    if tol <= 0:
        return 8
    ddx = max(abs(p0[0] - 2 * c0[0] + c1[0]), abs(c0[0] - 2 * c1[0] + p1[0]))
    ddy = max(abs(p0[1] - 2 * c0[1] + c1[1]), abs(c0[1] - 2 * c1[1] + p1[1]))
    dd = (ddx * ddx + ddy * ddy) ** 0.5
    n = int((0.75 * dd / tol) ** 0.5 + 0.999)
    return max(1, min(64, n))


def _decimate(points, min_seg):
    if not points:
        return points
    out = [points[0]]
    for p in points[1:]:
        dx = p[0] - out[-1][0]
        dy = p[1] - out[-1][1]
        if dx * dx + dy * dy >= min_seg * min_seg:
            out.append(p)
    if len(out) > 1 and out[-1] != points[-1]:
        out.append(points[-1])
    return out


def _flatten(el, ppux, ppuy, vbx, vby, tol, min_seg):
    """Element -> list of polylines in page inches."""
    path = el.get_path()
    if path is None:
        return []
    path = path.transform(el.composed_transform())
    csp = path.to_superpath()

    def to_in(p):
        # Superpath points are [x, y] lists in inkex 1.4, Vector2d in some
        # versions, and plain complex in older ones.
        if hasattr(p, "x") and hasattr(p, "y"):
            x, y = p.x, p.y
        elif isinstance(p, (list, tuple)):
            x, y = p[0], p[1]
        else:
            x, y = p.real, p.imag
        return ((x - vbx) * ppux / 96.0, (y - vby) * ppuy / 96.0)

    polys = []
    for sub in csp:
        if len(sub) < 2:
            continue
        pts = [to_in(sub[0][1])]
        for i in range(len(sub) - 1):
            p0 = to_in(sub[i][1])
            c0 = to_in(sub[i][2])
            c1 = to_in(sub[i + 1][0])
            p1 = to_in(sub[i + 1][1])
            n = _segments(p0, c0, c1, p1, tol)
            for k in range(1, n + 1):
                pts.append(_bezier(p0, c0, c1, p1, k / n))
        pts = _decimate(pts, min_seg)
        if len(pts) >= 2:
            polys.append(pts)
    return polys


def _optimize(polylines, start=(4.0, 0.0)):
    """Nearest-neighbour ordering, flipping polylines to start at the near end."""
    if len(polylines) > 2000:
        return list(polylines)
    remaining = list(range(len(polylines)))
    out = []
    cx, cy = start
    while remaining:
        best = None
        for i in remaining:
            pl = polylines[i]
            ax, ay = pl[0]
            bx, by = pl[-1]
            da = (ax - cx) ** 2 + (ay - cy) ** 2
            db = (bx - cx) ** 2 + (by - cy) ** 2
            if best is None or min(da, db) < best[0]:
                best = (min(da, db), i, da <= db)
        _, i, forward = best
        pl = polylines[i]
        if not forward:
            pl = list(reversed(pl))
        out.append(pl)
        cx, cy = pl[-1]
        remaining.remove(i)
    return out


# ----------------------------------------------------------------------- entry
def extract(
    svg,
    selection=None,
    area="selection",
    layer=None,
    tolerance=DEFAULT_TOLERANCE,
    order="optimize",
    min_segment=0.002,
):
    """Build cut geometry.

    area: "selection" | "page" | "all" (alias of "page")
    layer: only objects inside the layer with this label (optional)
    order: "optimize" (shortest travel) | "document"
    """
    import inkex

    ppux, ppuy, vbx, vby, page_w, page_h = _page_scale(svg)
    geom = Geometry(page_w=page_w, page_h=page_h)

    if area == "selection":
        chosen = _topmost(list(selection or []))
        if not chosen:
            geom.warnings.append("nothing selected - falling back to the whole page")
            area = "page"

    objects = []
    if area == "selection":
        for el in chosen:
            if _is_reserved_layer(el):
                geom.warnings.append(
                    "'%s' is an internal layer - its contents are never cut"
                    % (_layer_label(el) or "")
                )
                continue
            if _is_layer(el):
                objects.extend(_walk(el))
            elif _in_reserved(el):
                geom.warnings.append("selection sits on an internal layer - skipped")
                continue
            else:
                objects.append(el)
    else:
        objects = list(_walk(svg))

    if layer:
        filtered = []
        for el in objects:
            if _in_layer(el, layer) or (_is_layer(el) and _layer_label(el) == layer):
                filtered.append(el)
        if not filtered:
            geom.warnings.append("no objects found on layer '%s'" % layer)
        objects = filtered

    polys = []
    text_seen = False
    for el in objects:
        if not el.is_visible():
            continue
        if isinstance(el, inkex.TextElement):
            text_seen = True
            continue
        try:
            got = _flatten(el, ppux, ppuy, vbx, vby, tolerance, min_segment)
        except Exception as exc:  # unsupported element / broken path
            geom.warnings.append("skipped %s: %s" % (el.typename, exc))
            continue
        if got:
            polys.extend(got)
            geom.objects += 1

    if text_seen:
        geom.warnings.append("live text is not cut - run Path > Object to Path first")

    if order == "optimize":
        polys = _optimize(polys)

    geom.polylines = polys
    if polys:
        xs = [p[0] for pl in polys for p in pl]
        ys = [p[1] for pl in polys for p in pl]
        geom.bbox = (min(xs), min(ys), max(xs), max(ys))
    return geom
