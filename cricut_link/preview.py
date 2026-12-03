"""Draw the toolpath preview onto the Inkscape canvas.

Creates (or replaces) a locked layer named "Cricut preview" containing:

- the mat's printable-area rectangle (grey, dashed)
- cut paths in red, in the order they will be cut
- pen-up travel moves in blue, dashed

The geometry extractor skips layers whose label starts with "Cricut", so the
preview is never cut by accident. Coordinates coming from `geometry` are page
inches; they are written back into the document's user units here.
"""

from __future__ import annotations

from .geometry import RESERVED_LAYER_PREFIX
from .geometry import MAT_SIZES

PREVIEW_LABEL = RESERVED_LAYER_PREFIX + " preview"

MAT_STROKE = "#aaaaaa"
CUT_STROKE = "#e02020"
TRAVEL_STROKE = "#2060e0"


def _page_scale(svg):
    """(uu_per_in_x, uu_per_in_y, vb_x, vb_y) - inverse of geometry's mapping."""
    from .geometry import _page_scale

    ppux, ppuy, vbx, vby, _w, _h = _page_scale(svg)
    return (96.0 / ppux, 96.0 / ppuy, vbx, vby)


def _to_user(pt, sx, sy, vbx, vby):
    return ((pt[0] * sx) + vbx, (pt[1] * sy) + vby)


def add_preview_layer(svg, geom, mat="12x12"):
    """Insert the preview layer; replaces any previous preview layer.

    Geometry is already in page inches and the page origin maps onto the
    mat margin by construction, so no offset argument is needed here.
    """
    import inkex

    remove_preview_layer(svg)

    sx, sy, vbx, vby = _page_scale(svg)
    layer = svg.add(inkex.Group())
    layer.set("{http://www.inkscape.org/namespaces/inkscape}groupmode", "layer")
    layer.set("{http://www.inkscape.org/namespaces/inkscape}label", PREVIEW_LABEL)
    layer.set(
        "{http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd}insensitive", "true"
    )

    # mat printable area
    w, h = MAT_SIZES.get(mat, MAT_SIZES["12x12"])
    rect = inkex.Rectangle()
    rect.set("x", str(vbx))
    rect.set("y", str(vby))
    rect.set("width", str(w * sx))
    rect.set("height", str(h * sy))
    rect.style = {
        "fill": "none",
        "stroke": MAT_STROKE,
        "stroke-width": "1",
        "stroke-dasharray": "4,3",
    }
    layer.add(rect)

    def path_element(d, stroke, dashed=False):
        e = inkex.PathElement()
        e.set("d", d)
        style = {"fill": "none", "stroke": stroke, "stroke-width": "0.5"}
        if dashed:
            style["stroke-dasharray"] = "2,2"
        e.style = style
        layer.add(e)

    # cut paths (page inches -> page user units), then travel between them
    d_template = "M %s"
    previous_end = None
    for pl in geom.polylines:
        pts = [_to_user(p, sx, sy, vbx, vby) for p in pl]
        if previous_end is not None:
            d = d_template % (" ".join("%.3f,%.3f" % p for p in (previous_end, pts[0])))
            path_element(d, TRAVEL_STROKE, dashed=True)
        d = d_template % (" ".join("%.3f,%.3f" % p for p in pts))
        path_element(d, CUT_STROKE)
        previous_end = pts[-1]

    return layer


def remove_preview_layer(svg):
    """Drop any existing preview layer (by label prefix)."""
    for layer in list(svg):
        if isinstance(layer, inkex_group()) and (
            layer.get("inkscape:label") or ""
        ).startswith(PREVIEW_LABEL):
            svg.remove(layer)


def inkex_group():
    import inkex

    return inkex.Group
