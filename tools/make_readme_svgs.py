"""Regenerate the README visual assets under assets/readme/ (stdlib only).

    python3 tools/make_readme_svgs.py [--out assets/readme]

Files produced:

    hero.svg             animated, self-contained (CSS keyframes, reduced-motion
                         aware); the static base state IS the complete composition
    architecture-*.svg   light/dark theme-following pair (GitHub Primer values)
    ritual-*.svg         light/dark pair for the button-ritual state flow

Design truth: the hero shows a real toolpath. Cut order comes from the
project's own ``cricut_link.geometry._optimize`` (loaded directly from source
so Windows-only package imports are irrelevant), and the red / blue / grey
color roles mirror ``cricut_link/preview.py`` (MAT_STROKE, CUT_STROKE,
TRAVEL_STROKE), lightened to GitHub display shades so strokes stay legible on
a dark panel.

Coordinates are inches on the 12x12 mat's printable area (11.5 x 11.5 in, page
origin at its top-left corner). The blade parks at (4.0, 0.0), matching
``geometry._optimize``'s start point.
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import sys
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
MIDDOT = "\u00b7"  # ·
ARROW = "\u2192"  # -> glyph


def _load_repo_optimize() -> Callable[..., list[list[tuple[float, float]]]]:
    """Import ``_optimize`` from cricut_link/geometry.py without package init.

    Loading the module file directly avoids ``cricut_link/__init__``, which
    pulls in Windows-only transport imports that are irrelevant here.
    """
    path = REPO_ROOT / "cricut_link" / "geometry.py"
    spec = importlib.util.spec_from_file_location("_inkcutter_geometry", path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = (
        module  # required: dataclass machinery resolves via sys.modules
    )
    try:
        spec.loader.exec_module(module)
        return module._optimize  # type: ignore[attr-defined]  # noqa: SLF001
    finally:
        del sys.modules[spec.name]


# ----------------------------------------------------------------------- palettes
HERO = {
    "bg": "#0d1117",
    "edge": "#3d444d",
    "fg": "#f0f6fc",
    "sub": "#c9d1d9",
    "muted": "#9198a1",
    "grid": "#f0f6fc",  # drawn at low opacity
    "mat": "#818b98",
    "cut": "#ff5a52",  # preview.py #e02020, lit shade for dark panels
    "travel": "#4da3ff",  # preview.py #2060e0, lit shade for dark panels
}

LIGHT = {
    "fg": "#1f2328",
    "sub": "#424a53",
    "muted": "#59636e",
    "mat": "#818b98",
    "cut": "#cf222e",  # preview.py red, GitHub light-page shade
    "travel": "#0969da",  # preview.py blue, GitHub light-page shade
    "border": "#d1d9e0",
    "box": "#f6f8fa",
}

DARK = {
    "fg": "#f0f6fc",
    "sub": "#c9d1d9",
    "muted": "#9198a1",
    "mat": "#7d8590",
    "cut": "#ff7b72",  # red family, readable dark-page shade
    "travel": "#4493f8",
    "border": "#3d444d",
    "box": "#161b22",
}

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

LOOP_S = 6.0  # total loop, seconds
DRAW_END = 44.0  # % of the loop spent plotting
HOLD_START = 76.0  # % where the settled plot starts fading
HOLD_END = 86.0  # % where the plot is fully faded


# ---------------------------------------------------------------------- helpers
def _bezier(
    p0: tuple[float, float],
    c0: tuple[float, float],
    c1: tuple[float, float],
    p1: tuple[float, float],
    steps: int = 26,
) -> list[tuple[float, float]]:
    """Sample a cubic bezier into a polyline (geometry.py flattens likewise)."""
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * c0[0] + 3 * mt * t**2 * c1[0] + t**3 * p1[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * c0[1] + 3 * mt * t**2 * c1[1] + t**3 * p1[1]
        pts.append((x, y))
    return pts


def _arc(
    cx: float, cy: float, r: float, a0: float, a1: float, steps: int = 24
) -> list[tuple[float, float]]:
    """Sample a circular arc in degrees, y-down (SVG) space."""
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _chain(*parts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Concatenate polyline fragments, dropping duplicated joints."""
    out: list[tuple[float, float]] = []
    for part in parts:
        if out and part and out[-1] == part[0]:
            part = part[1:]
        out.extend(part)
    return out


def _comb(
    x: float, y: float, height: float, lines: int, gap: float
) -> list[list[tuple[float, float]]]:
    """Vertical strokes - same shape as cricut_link/testcut.py comb()."""
    return [[(x + i * gap, y), (x + i * gap, y + height)] for i in range(lines)]


def _seg_len(pts: list[tuple[float, float]]) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _n(v: float) -> str:
    """Compact number formatting for path data."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _d(
    pts: list[tuple[float, float]],
    fx: Callable[[float], float],
    fy: Callable[[float], float],
) -> str:
    return "M " + " L ".join(f"{_n(fx(x))} {_n(fy(y))}" for x, y in pts)


def _text(
    x: float,
    y: float,
    s: str,
    *,
    fill: str,
    size: int,
    mono: bool = False,
    weight: str = "",
    anchor: str = "",
    ls: str = "",
    indent: str = "  ",
) -> str:
    cls = ' class="mono"' if mono else ""
    attrs = "".join(
        [
            f' x="{_n(x)}" y="{_n(y)}" fill="{fill}" font-size="{size}"',
            f' font-weight="{weight}"' if weight else "",
            f' text-anchor="{anchor}"' if anchor else "",
            f' letter-spacing="{ls}"' if ls else "",
        ]
    )
    return f"{indent}<text{cls}{attrs}>{s}</text>"


# --------------------------------------------------------------------------- hero
def _design_page() -> list[list[tuple[float, float]]]:
    """The artwork as polylines in printable-area inches.

    An ink drop (the project's namesake) with two shine arcs, plus a comb of
    test strokes below it - the same pattern ``cricut_link.testcut`` uses to
    exercise pausing mid-cut.
    """
    cx, cy, r = 5.75, 5.15, 1.5
    apex = (cx, cy - 2.3 * r)
    a_right = math.degrees(math.atan2(-0.47, 0.88))
    a_left = math.degrees(math.atan2(-0.47, -0.88))
    p_right = (cx + 0.88 * r, cy - 0.47 * r)
    p_left = (cx - 0.88 * r, cy - 0.47 * r)

    drop = _chain(
        _bezier(
            apex,
            (cx + 0.40 * r, cy - 1.82 * r),
            (cx + 0.98 * r, cy - 1.02 * r),
            p_right,
        )[:-1],
        _arc(cx, cy, r, a_right, a_left + 360.0)[:-1],
        _bezier(
            p_left, (cx - 0.98 * r, cy - 1.02 * r), (cx - 0.40 * r, cy - 1.82 * r), apex
        ),
    )
    shine_big = _arc(cx - 0.30 * r, cy - 0.10 * r, 0.60 * r, 150.0, 235.0)
    shine_small = _arc(cx - 0.34 * r, cy - 0.06 * r, 0.30 * r, 160.0, 225.0)
    comb = _comb(cx - 1.10, 8.35, 1.0, 5, 0.55)
    return [drop, shine_big, shine_small, *comb]


def _hero_svg() -> str:
    W, H = 1200, 380
    mat_x, mat_y, mat_side = 856, 42, 293.25  # 11.5 in * 25.5 units/in
    s = mat_side / 11.5
    park = (4.0, 0.0)

    def mx(xi: float) -> float:
        return mat_x + xi * s

    def my(yi: float) -> float:
        return mat_y + yi * s

    ordered = _load_repo_optimize()(_design_page(), start=park)

    # Sequence exactly as preview.py add_preview_layer draws it: for each
    # polyline a pen-up travel from the previous end, then the cut itself.
    elements: list[dict] = []
    prev_end: tuple[float, float] = park
    for pl in ordered:
        travel = [prev_end, pl[0]]
        if _seg_len(travel) > 0.02:
            elements.append({"kind": "travel", "pts": travel})
        elements.append({"kind": "cut", "pts": pl})
        prev_end = pl[-1]

    total = sum(_seg_len(e["pts"]) for e in elements) or 1.0
    acc = 0.0
    for e in elements:
        length = _seg_len(e["pts"])
        e["p0"] = acc / total * DRAW_END
        e["p1"] = (acc + length) / total * DRAW_END
        acc += length

    # ---- animation CSS, gated on prefers-reduced-motion (static = fallback)
    sel: list[str] = []
    kf: list[str] = []
    for i, e in enumerate(elements, 1):
        s0, s1 = round(e["p0"], 2), round(e["p1"], 2)
        if e["kind"] == "cut":
            sel.append(
                f"      #cut{i} {{ animation: d{i} {LOOP_S}s linear infinite; }}"
            )
            kf.append(
                f"      @keyframes d{i} {{0%,{s0}%{{stroke-dashoffset:1}}"
                f"{s1}%,100%{{stroke-dashoffset:0}}}}"
            )
        else:
            sel.append(
                f"      #trav{i} {{ animation: v{i} {LOOP_S}s linear infinite; }}"
            )
            kf.append(
                f"      @keyframes v{i} {{0%,{s0}%{{opacity:0}}"
                f"{round(s0 + 1.0, 2)}%,100%{{opacity:1}}}}"
            )

    ride_end = round(DRAW_END, 2)
    guide_pts = [park] + [pt for e in elements for pt in e["pts"]]
    blade = (
        '        #blade { display: block; offset-path: path("'
        + _d(guide_pts, mx, my)
        + '");'
        " offset-distance: 0%; offset-rotate: 0deg;"
        f" animation: ride {LOOP_S}s linear infinite, peek {LOOP_S}s linear infinite; }}"
    )
    media = [
        "  <style>",
        "    @media (prefers-reduced-motion: no-preference) {",
        f"      #plot {{ animation: plot-fade {LOOP_S}s linear infinite; }}",
        *sel,
        *kf,
        f"      @keyframes plot-fade {{0%,{HOLD_START}%{{opacity:1}}"
        f"{HOLD_END}%,100%{{opacity:0}}}}",
        '      @supports (offset-path: path("M 0 0")) {',
        "        #blade-static { display: none; }",
        blade,
        f"        @keyframes ride {{0%{{offset-distance:0%}}{ride_end}%{{offset-distance:100%}}"
        "100%{offset-distance:100%}}",
        f"        @keyframes peek {{0%{{opacity:0}}2%,{round(ride_end - 2, 2)}%{{opacity:1}}"
        f"{round(ride_end + 2, 2)}%,100%{{opacity:0}}}}",
        "      }",
        "    }",
        "  </style>",
    ]
    base_css = [
        "  <style>",
        f"    text {{ font-family: {SANS}; }}",
        f"    .mono {{ font-family: {MONO}; }}",
        f"    .cutpath {{ fill: none; stroke: {HERO['cut']}; stroke-width: 2.2;"
        " stroke-dasharray: 1; stroke-dashoffset: 0; }}",
        f"    .travel {{ fill: none; stroke: {HERO['travel']}; stroke-width: 1.4;"
        " stroke-dasharray: 3.4 3.4; }}",
        "    #blade { display: none; }",
        "  </style>",
    ]

    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"'
        f' viewBox="0 0 {W} {H}" role="img" aria-labelledby="htitle hdesc">',
        '  <title id="htitle">InkCutter: cut SVG artwork from Inkscape on a Cricut'
        " Explore Air 2</title>",
        '  <desc id="hdesc">A toolpath board: red cut paths in job order, blue dashed'
        " pen-up travel moves and the grey dashed 11.5 by 11.5 inch mat rectangle."
        " The artwork is an ink drop with a comb of test strokes, plotted by the"
        " project's own cut-order optimizer starting at the park point (4.0, 0.0).</desc>",
        *base_css,
        *media,
        f'  <rect width="{W}" height="{H}" rx="24" fill="{HERO["bg"]}"'
        f' stroke="{HERO["edge"]}" stroke-width="1"/>',
        '  <g id="title-block">',
        _text(
            56,
            78,
            f"INKSCAPE + CRICUT {MIDDOT} LOCAL WIRE PROTOCOL",
            fill=HERO["muted"],
            size=19,
            mono=True,
            ls="2",
        ),
        _text(54, 148, "InkCutter", fill=HERO["fg"], size=64, weight="700", ls="-1"),
        _text(
            56,
            196,
            "Cut SVG artwork from Inkscape directly on a",
            fill=HERO["sub"],
            size=24,
        ),
        _text(
            56,
            228,
            "Cricut Explore Air 2. The page is the sheet.",
            fill=HERO["sub"],
            size=24,
        ),
        _text(
            56,
            272,
            f"NO DESIGN SPACE  {MIDDOT}  NO ACCOUNT  {MIDDOT}  NO CLOUD",
            fill=HERO["muted"],
            size=19,
            mono=True,
            ls="1.5",
        ),
        "  </g>",
        '  <g id="legend">',
        f'    <line x1="56" y1="312" x2="98" y2="312" stroke="{HERO["cut"]}" stroke-width="2.2"/>',
        _text(108, 318, "cut paths, job order", fill=HERO["muted"], size=18, mono=True),
        f'    <line x1="56" y1="342" x2="98" y2="342" stroke="{HERO["travel"]}"'
        ' stroke-width="1.6" stroke-dasharray="3.4 3.4"/>',
        _text(108, 348, "pen-up travel", fill=HERO["muted"], size=18, mono=True),
        _text(
            300,
            348,
            f"v0.3.0 {MIDDOT} Explore Air 2 (HELIUM2)",
            fill=HERO["muted"],
            size=18,
            mono=True,
        ),
        "  </g>",
        '  <g id="board">',
    ]
    for i in range(12):
        gx, gy = _n(mx(i)), _n(my(i))
        out.append(
            f'    <line x1="{gx}" y1="{mat_y}" x2="{gx}" y2="{_n(mat_y + mat_side)}"'
            f' stroke="{HERO["grid"]}" stroke-opacity="0.05"/>'
        )
        out.append(
            f'    <line x1="{mat_x}" y1="{gy}" x2="{_n(mat_x + mat_side)}" y2="{gy}"'
            f' stroke="{HERO["grid"]}" stroke-opacity="0.05"/>'
        )
    out.append(
        f'    <rect x="{mat_x}" y="{mat_y}" width="{_n(mat_side)}" height="{_n(mat_side)}"'
        f' fill="none" stroke="{HERO["mat"]}" stroke-width="1.4" stroke-dasharray="6 4"/>'
    )
    out.append('    <g id="plot">')
    for i, e in enumerate(elements, 1):
        if e["kind"] == "cut":
            # paint as presentation attributes so the asset survives a
            # renderer that strips <style>; media CSS animates over them
            out.append(
                f'      <path id="cut{i}" class="cutpath" pathLength="1"'
                f' fill="none" stroke="{HERO["cut"]}" stroke-width="2.2"'
                f' stroke-dasharray="1" d="{_d(e["pts"], mx, my)}"/>'
            )
        else:
            out.append(
                f'      <path id="trav{i}" class="travel" fill="none"'
                f' stroke="{HERO["travel"]}" stroke-width="1.4"'
                f' stroke-dasharray="3.4 3.4" d="{_d(e["pts"], mx, my)}"/>'
            )
    px, py = mx(park[0]), my(park[1])
    out.append(
        f'      <circle id="blade-static" cx="{_n(px)}" cy="{_n(py)}" r="5.5"'
        f' fill="{HERO["fg"]}"/>'
    )
    out.append(f'      <circle id="blade" cx="0" cy="0" r="5.5" fill="{HERO["fg"]}"/>')
    out.append("    </g>")
    out.append(
        f'      <circle cx="{_n(px)}" cy="{_n(py)}" r="9.5" fill="none"'
        f' stroke="{HERO["muted"]}" stroke-width="1.4"/>'
    )
    out.append(
        _text(
            px - 14,
            py + 32,
            "park (4.0, 0.0)",
            fill=HERO["muted"],
            size=18,
            mono=True,
            indent="    ",
        )
    )
    out.append("  </g>")
    out.append("</svg>")
    return "\n".join(out)


# ------------------------------------------------------------------- architecture
def _arch_svg(theme: dict[str, str]) -> str:
    W, H = 1200, 580
    fg, muted, border, box = theme["fg"], theme["muted"], theme["border"], theme["box"]
    cut, travel = theme["cut"], theme["travel"]

    def card(
        x: float, y: float, w: float, h: float, title: str, sub: str, accent: str = ""
    ) -> str:
        return "\n".join(
            [
                f'    <rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" rx="12"'
                f' fill="{box}" stroke="{accent or border}"'
            f' stroke-width="{1.8 if accent else 1.2}"/>',
                f'    <text x="{_n(x + 18)}" y="{_n(y + 36)}" fill="{fg}" font-size="21"'
                f' font-weight="600">{title}</text>',
                f'    <text class="mono" x="{_n(x + 18)}" y="{_n(y + 64)}" fill="{muted}"'
                f' font-size="18">{sub}</text>',
            ]
        )

    def vdown(x: float, y1: float, y2: float, label: str) -> str:
        return "\n".join(
            [
                f'    <line x1="{_n(x)}" y1="{_n(y1)}" x2="{_n(x)}" y2="{_n(y2 - 4)}"'
                f' stroke="{muted}" stroke-width="1.8" marker-end="url(#arr-m)"/>',
                f'    <text class="mono" x="{_n(x + 16)}" y="{_n((y1 + y2) / 2 + 6)}"'
                f' fill="{muted}" font-size="18">{label}</text>',
            ]
        )

    col_x, col_w = 84, 640
    spine_x, spine_w = 812, 348
    rows = [24, 130, 236, 342, 462]  # layers, then the machine card
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"'
        f' viewBox="0 0 {W} {H}" role="img" aria-labelledby="atitle adesc">',
        '  <title id="atitle">InkCutter architecture: three layers around one wire</title>',
        '  <desc id="adesc">The plugin layer turns the Inkscape page into a job dict and never'
        " touches opcodes. The printer layer turns the job into motion and the button ritual."
        " The driver layer only moves bytes: serial COM, raw Bluetooth RFCOMM channel 6, or"
        " the virtual machine. The shared wire module - framing, key derivation and the NewAES"
        " session - sits between printer and driver, over encrypted frames. The driver writes"
        " to the Explore Air 2 over Bluetooth SPP or USB CDC.</desc>",
        "  <defs>",
        f'    <marker id="arr-m" viewBox="0 0 10 10" refX="8.5" refY="5"'
        ' markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{muted}"/></marker>',
        f'    <marker id="arr-w" viewBox="0 0 10 10" refX="8.5" refY="5"'
        ' markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{travel}"/></marker>',
        "  </defs>",
        f"  <style>text {{ font-family: {SANS}; }} .mono {{ font-family: {MONO}; }}</style>",
        '  <g id="layers">',
        card(
            col_x,
            rows[0],
            col_w,
            84,
            "Inkscape page",
            f"SVG selection {MIDDOT} 1:1 page inches",
        ),
        card(
            col_x,
            rows[1],
            col_w,
            84,
            f"PLUGIN {MIDDOT} inkscape/cricut_cut.*",
            f"SVG {ARROW} job dict {MIDDOT} never touches opcodes",
            travel,
        ),
        card(
            col_x,
            rows[2],
            col_w,
            84,
            f"PRINTER {MIDDOT} cricut_link/printers/explore_air2.py",
            f"CutJob {ARROW} CutResult {MIDDOT} motion + button ritual",
            travel,
        ),
        card(
            col_x,
            rows[3],
            col_w,
            84,
            f"DRIVER {MIDDOT} cricut_link/drivers",
            f"serial (COM) {MIDDOT} rfcomm ch6 {MIDDOT} virtual",
            travel,
        ),
        card(
            col_x,
            rows[4],
            col_w,
            84,
            f"EXPLORE AIR 2 (HELIUM2) {MIDDOT} machine type 10",
            f"blade in A {MIDDOT} mat under the roller",
            cut,
        ),
        "  </g>",
        '  <g id="flow">',
        vdown(col_x + 120, rows[0] + 84, rows[1], "selection + page"),
        vdown(col_x + 120, rows[1] + 84, rows[2], "job dict (runner glues)"),
        vdown(col_x + 120, rows[2] + 84, rows[3], "write() / read_reply()"),
        vdown(col_x + 120, rows[3] + 84, rows[4], "BT SPP ch6 / USB CDC"),
        "  </g>",
        '  <g id="wire">',
        f'    <rect x="{spine_x}" y="{rows[2]}" width="{spine_w}" height="186" rx="12"'
        f' fill="{box}" stroke="{border}" stroke-width="1.2" stroke-dasharray="5 4"/>',
        f'    <text x="{_n(spine_x + 18)}" y="{_n(rows[2] + 36)}" fill="{fg}" font-size="21"'
        f' font-weight="600">WIRE {MIDDOT} cricut_link/wire.py</text>',
        f'    <text class="mono" x="{_n(spine_x + 18)}" y="{_n(rows[2] + 64)}" fill="{muted}"'
        f' font-size="18">framing + NewAES session</text>',
        f'    <text class="mono" x="{_n(spine_x + 18)}" y="{_n(rows[2] + 92)}" fill="{muted}"'
        f' font-size="18">KEK by machine type</text>',
        f'    <text class="mono" x="{_n(spine_x + 18)}" y="{_n(rows[2] + 128)}" fill="{muted}"'
        ' font-size="18">called by the printer</text>',
        f'    <text class="mono" x="{_n(spine_x + 18)}" y="{_n(rows[2] + 152)}" fill="{muted}"'
        ' font-size="18">feeds the driver</text>',
        f'    <line x1="{_n(col_x + col_w)}" y1="{_n(rows[2] + 42)}" x2="{_n(spine_x - 4)}"'
        f' y2="{_n(rows[2] + 42)}" stroke="{travel}" stroke-width="1.8" marker-end="url(#arr-w)"/>',
        f'    <line x1="{_n(spine_x - 4)}" y1="{_n(rows[3] + 42)}" x2="{_n(col_x + col_w + 4)}"'
        f' y2="{_n(rows[3] + 42)}" stroke="{travel}" stroke-width="1.8" marker-end="url(#arr-w)"/>',
        "  </g>",
        _text(
            40,
            H - 12,
            f"new machine = a printers/ module + profile {MIDDOT} new transport = a"
            " drivers/ module",
            fill=muted,
            size=18,
            mono=True,
        ),
        "</svg>",
    ]
    return "\n".join(parts)


def _ritual_svg(theme: dict[str, str]) -> str:
    W, H = 1200, 396
    fg, muted, border, box = theme["fg"], theme["muted"], theme["border"], theme["box"]
    cut, travel = theme["cut"], theme["travel"]

    def state(
        x: float, y: float, w: float, title: str, sub: str, hot: bool = False
    ) -> str:
        h = 84
        return "\n".join(
            [
                f'    <rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{h}" rx="12"'
                f' fill="{box}" stroke="{travel if hot else border}"'
            f' stroke-width="{2 if hot else 1.2}"/>',
                f'    <text x="{_n(x + w / 2)}" y="{_n(y + 36)}" text-anchor="middle" fill="{fg}"'
                f' font-size="21" font-weight="600">{title}</text>',
                f'    <text class="mono" x="{_n(x + w / 2)}" y="{_n(y + 62)}" text-anchor="middle"'
                f' fill="{muted}" font-size="18">{sub}</text>',
            ]
        )

    def edge(
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        label: str,
        color: str,
        bend: float = 0.0,
        ldx: float = 0.0,
        ldy: float = 0.0,
    ) -> str:
        if bend:
            cxm, cym = (x1 + x2) / 2, (y1 + y2) / 2 + bend
            mid = f"M {_n(x1)} {_n(y1)} Q {_n(cxm)} {_n(cym)} {_n(x2)} {_n(y2)}"
            lx, ly = cxm + ldx, cym + ldy
        else:
            mid = f"M {_n(x1)} {_n(y1)} L {_n(x2)} {_n(y2)}"
            lx, ly = (x1 + x2) / 2 + ldx, (y1 + y2) / 2 + ldy
        arrow_id = "t" if color == travel else "c" if color == cut else "m"
        return "\n".join(
            [
                f'    <path d="{mid}" fill="none" stroke="{color}" stroke-width="1.8"'
                f' marker-end="url(#rarr-{arrow_id})"/>',
                f'    <text class="mono" x="{_n(lx)}" y="{_n(ly)}" text-anchor="middle"'
                f' fill="{color}" font-size="18" font-weight="600">{label}</text>',
            ]
        )

    y = 96  # main row top
    line = y + 42  # arrow row midline
    py2 = 234  # second row top
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"'
        f' viewBox="0 0 {W} {H}" role="img" aria-labelledby="rtitle rdesc">',
        '  <title id="rtitle">The button ritual, replicated exactly</title>',
        '  <desc id="rdesc">A sent job makes the machine blink Load until it sees the mat, then'
        " blink Go. Pressing Go cuts. Go while cutting pauses; the queued vectors drain and"
        " the head stops within seconds; Go resumes. Load/Eject while paused aborts. When the"
        " last vector lands the machine blinks Load/Eject; Go repeats the same cut, and"
        " Load/Eject ejects the mat.</desc>",
        "  <defs>",
        f'    <marker id="rarr-m" viewBox="0 0 10 10" refX="8.5" refY="5"'
        ' markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{muted}"/></marker>',
        f'    <marker id="rarr-t" viewBox="0 0 10 10" refX="8.5" refY="5"'
        ' markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{travel}"/></marker>',
        f'    <marker id="rarr-c" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7"'
        f' markerHeight="7" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="{cut}"/></marker>',
        "  </defs>",
        f"  <style>text {{ font-family: {SANS}; }} .mono {{ font-family: {MONO}; }}</style>",
        '  <g id="states">',
        state(36, y, 136, "Job sent", "handshake ok"),
        state(212, y, 160, "Blinks LOAD", "until mat grips"),
        state(412, y, 140, "Blinks GO", "waiting"),
        state(590, y, 160, "CUTTING", "streaming", True),
        state(800, y, 220, "Blinks LOAD/EJECT", "all vectors done"),
        state(590, py2, 160, "PAUSED", "queue drained", True),
        state(212, py2, 170, "Eject mat", "abort if paused"),
        "  </g>",
        '  <g id="edges">',
        edge(172, line, 208, line, "mat?", muted, ldy=-14),
        edge(372, line, 408, line, "seen", muted, ldy=-14),
        edge(552, line, 586, line, "Go", travel, ldy=-14),
        edge(750, line, 796, line, "done", muted, ldy=-14),
        edge(630, y + 84, 630, py2 - 4, "Go", travel, ldx=56, ldy=-9),
        edge(690, py2 - 4, 690, y + 84, "Go", travel, ldx=-50, ldy=13),
        edge(586, py2 + 42, 386, py2 + 42, "Load/Eject", cut, ldy=-12),
        edge(900, y - 4, 700, y - 4, "Go", travel, bend=-34, ldy=-6),
        # done -> eject: routed under the PAUSED box
        f'    <path d="M 830 {y + 84} C 830 368, 292 372, 292 {py2 + 88}" fill="none"'
        ' stroke="{}" stroke-width="1.8" marker-end="url(#rarr-c)"/>'.format(cut),
        f'    <text class="mono" x="560" y="340" text-anchor="middle" fill="{cut}"'
        ' font-size="18" font-weight="600">Load/Eject</text>',
        "  </g>",
        _text(
            36,
            386,
            "pause = flow control: refills stop when the queue drains (~2 vectors)",
            fill=muted,
            size=18,
            mono=True,
        ),
        "</svg>",
    ]
    return "\n".join(parts)




# --------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate README SVG assets.")
    ap.add_argument("--out", default=str(REPO_ROOT / "assets" / "readme"))
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    files = {
        "hero.svg": _hero_svg(),
        "architecture-light.svg": _arch_svg(LIGHT),
        "architecture-dark.svg": _arch_svg(DARK),
        "ritual-light.svg": _ritual_svg(LIGHT),
        "ritual-dark.svg": _ritual_svg(DARK),
    }
    for name, content in files.items():
        (out / name).write_text(content, encoding="utf-8")
        print(f"wrote {out / name} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
