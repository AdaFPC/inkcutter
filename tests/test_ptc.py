"""Print-then-cut sheet generator tests (nesting math + pair round-trip)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, r"C:\Program Files\Inkscape\share\inkscape\extensions")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    import inkex  # noqa: F401

    HAVE_INKEX = True
except ImportError:  # pragma: no cover
    HAVE_INKEX = False

from cricut_link.geometry import extract  # noqa: E402
from cricut_link.ptc import (
    NestError,
    build_pair,
    nest,  # noqa: E402
    ruler_segments,
)

INK = "{http://www.inkscape.org/namespaces/inkscape}"

SRC = """<svg xmlns="http://www.w3.org/2000/svg" width="6in" height="6in"
   viewBox="0 0 6 6">
  <rect x="1" y="1" width="1" height="1"/>
  <circle cx="4" cy="4" r="0.5"/>
</svg>"""


class NestTest(unittest.TestCase):
    def test_two_items_side_by_side(self):
        placed = nest(6.75, 9.25, [(2, 1), (2, 1)], margin=0.35, gap=0.15)
        self.assertEqual(len(placed), 2)
        (x1, y1, w1, _), (x2, y2, w2, _) = placed
        self.assertEqual((x1, y1), (0.35, 0.35))
        self.assertAlmostEqual(x2, x1 + w1 + 0.15)
        self.assertEqual(y2, y1)

    def test_row_wraps(self):
        placed = nest(6.75, 9.25, [(3, 1), (3, 1), (3, 1)], margin=0.35, gap=0.1)
        self.assertEqual(len(placed), 3)
        # 3.45+3 > 6.4, so each of items 2 and 3 wraps to its own row
        self.assertGreater(placed[1][1], placed[0][1])
        self.assertGreater(placed[2][1], placed[1][1])

    def test_oversized_item_raises(self):
        with self.assertRaises(NestError):
            nest(6.75, 9.25, [(10, 1)], margin=0.35)

    def test_full_sheet_raises(self):
        with self.assertRaises(NestError):
            nest(2, 2, [(1, 1)] * 5, margin=0.1, gap=0.1)

    def test_ruler_segments(self):
        segs = ruler_segments(100 / 25.4, 1.0)
        self.assertEqual(segs[0], (0.0, 1.0, 100 / 25.4, 1.0))
        self.assertEqual(len(segs), 12)  # main line + 11 ticks


@unittest.skipUnless(HAVE_INKEX, "inkex not available")
class BuildPairTest(unittest.TestCase):
    def setUp(self):
        fd, self.src = tempfile.mkstemp(suffix=".svg")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(SRC)
        self.out = os.path.join(tempfile.gettempdir(), "ptc-test")

    def tearDown(self):
        for suffix in ("", ".print.svg", ".cut.svg"):
            p = self.out + suffix
            if suffix and os.path.exists(p):
                os.remove(p)
        os.remove(self.src)

    def test_pair_round_trip(self):
        svg = inkex.load_svg(self.src).getroot()
        geom = extract(svg, area="page", order="document")
        _ppux, _ppuy, vbx, vby, _pw, _ph = inkex_scale(svg)
        sources = [
            (
                self.src,
                geom.polylines,
                geom.bbox,
                (96.0 / _ppux, 96.0 / _ppuy, vbx, vby),
            )
        ]
        print_path, cut_path, placements = build_pair(
            sources, sheet="6.75x9.25", out_prefix=self.out
        )

        self.assertTrue(os.path.exists(print_path))
        self.assertTrue(os.path.exists(cut_path))

        # cut geometry sits at the nested cell position
        cut_svg = inkex.load_svg(cut_path).getroot()
        cut_geom = extract(cut_svg, area="page", order="document")
        self.assertEqual(len(cut_geom.polylines), len(geom.polylines))
        cx, cy, _w, _h = placements[0]["cell"]
        first = cut_geom.polylines[0][0]
        self.assertAlmostEqual(
            first[0], geom.bbox[0] - geom.bbox[0] + 0.35 + 1e-9, places=3
        )
        self.assertAlmostEqual(first[1], geom.bbox[1] - geom.bbox[1] + 0.35, places=3)

        # print sheet: artwork cloned + marks + ruler
        print_svg = inkex.load_svg(print_path).getroot()
        layers = {el.get(INK + "label") for el in print_svg}
        self.assertIn("Artwork", layers)
        self.assertIn("PTC marks", layers)
        cut_labels = {el.get(INK + "label") for el in cut_svg}
        self.assertNotIn("PTC marks", cut_labels)

    def test_scale_check(self):
        # a 1-inch square must still be 1 inch on the pair
        svg = inkex.load_svg(self.src).getroot()
        geom = extract(svg, area="page", order="document")
        _ppux, _ppuy, vbx, vby, _pw, _ph = inkex_scale(svg)
        sources = [
            (
                self.src,
                geom.polylines,
                geom.bbox,
                (96.0 / _ppux, 96.0 / _ppuy, vbx, vby),
            )
        ]
        _p, cut_path, _pl = build_pair(sources, out_prefix=self.out)
        cut_geom = extract(inkex.load_svg(cut_path).getroot(), area="page")
        xs = [p[0] for pl in cut_geom.polylines for p in pl]
        ys = [p[1] for pl in cut_geom.polylines for p in pl]
        # source artwork spans x 1..4.5, y 1..4.5 -> 3.5 in both axes, 1:1
        # (the flattened circle adds ~0.0006 chord error)
        self.assertAlmostEqual(max(xs) - min(xs), 3.5, places=2)
        self.assertAlmostEqual(max(ys) - min(ys), 3.5, places=2)


def inkex_scale(svg):
    from cricut_link.geometry import _page_scale

    return _page_scale(svg)


@unittest.skipUnless(HAVE_INKEX, "needs inkex")
class MillimetreSourceTest(unittest.TestCase):
    """Print transform must match the cut ground truth when the source uses
    mm user units. The inch-only fixtures hid a reciprocal scale bug:
    ppux/96 was passed as 96/ppux, inflating print artwork by (ppux/96)^2."""

    SRC_MM = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" '
        'height="100mm" viewBox="0 0 100 100">'
        '<rect x="10" y="10" width="30" height="30"/></svg>'
    )

    def test_print_scale_matches_inches(self):
        import re
        from cricut_link.ptc import main as ptc_main

        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "art.svg")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(self.SRC_MM)
            ptc_main([src, "--sheet", "12x12", "--out", os.path.join(d, "o")])
            with open(os.path.join(d, "o.print.svg"), encoding="utf-8") as fh:
                print_svg = fh.read()
        m = re.search(r"matrix\(([\d.]+) ", print_svg)
        self.assertIsNotNone(m, print_svg[:400])
        factor = float(m.group(1))
        self.assertAlmostEqual(factor, 1.0 / 25.4, delta=1e-4)
        # the ruler label is in an inch viewBox: a raw 8 would be 8 inches
        self.assertNotIn('"font-size": "8px"', print_svg)


if __name__ == "__main__":
    unittest.main()
