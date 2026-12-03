"""Geometry internals: pure helpers plus inkex-guarded selection rules."""

import os
import sys
import unittest

sys.path.insert(0, r"C:\Program Files\Inkscape\share\inkscape\extensions")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    import inkex  # noqa: F401

    HAVE_INKEX = True
except ImportError:  # pragma: no cover
    HAVE_INKEX = False

from cricut_link.geometry import _decimate, _optimize  # noqa: E402


class DecimateTest(unittest.TestCase):
    def test_keeps_final_point_on_open_path(self):
        pts = [(0.0, 0.0), (0.0005, 0.0), (1.0, 2.0), (5.0, 5.0)]
        out = _decimate(pts, 0.01)
        self.assertEqual(out[-1], (5.0, 5.0))

    def test_revisit_of_start_does_not_drop_tail(self):
        # open path that passes back through its start, then continues:
        # the old guard (out[-1] != out[0]) silently truncated the tail
        pts = [(0.0, 0.0), (0.001, 0.0), (0.0, 0.0), (3.0, 3.0)]
        out = _decimate(pts, 0.01)
        self.assertEqual(out[-1], (3.0, 3.0))

    def test_closed_path_not_duplicated(self):
        pts = [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 0.0)]
        out = _decimate(pts, 0.01)
        self.assertEqual(out[0], out[-1])


class OptimizeTest(unittest.TestCase):
    def test_above_threshold_returns_a_copy(self):
        polys = [[(float(i), 0.0), (float(i), 1.0)] for i in range(2001)]
        out = _optimize(polys)
        self.assertIsNot(out, polys)

    def test_park_nearest_first_and_stable(self):
        a = [(9.0, 0.0), (9.0, 1.0)]
        b = [(1.0, 0.0), (1.0, 1.0)]
        out = _optimize([a, b], start=(4.0, 0.0))
        self.assertIs(out[0], b)
        self.assertEqual(out[0][0], (1.0, 0.0))


@unittest.skipUnless(HAVE_INKEX, "needs inkex")
class ReservedSelectionTest(unittest.TestCase):
    """The 'preview never cuts itself' invariant held for GUI selection
    only (insensitive layers). Headless callers pick ids directly."""

    DOC = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        'width="12in" height="12in" viewBox="0 0 12 12">'
        '<g inkscape:groupmode="layer" inkscape:label="Layer 1">'
        '<rect id="art" x="1" y="1" width="1" height="1"/></g>'
        '<g id="pvl" inkscape:groupmode="layer" '
        'inkscape:label="Cricut preview">'
        '<path id="pv" d="M 2 2 L 3 3"/></g></svg>'
    )

    def _load(self, doc=None):
        import io

        return inkex.load_svg(io.StringIO(doc or self.DOC)).getroot()

    def test_selecting_a_path_inside_preview_yields_nothing(self):
        from cricut_link.geometry import extract

        svg = self._load()
        geom = extract(svg, selection=[svg.getElementById("pv")])
        self.assertEqual(geom.polylines, [])
        self.assertTrue(any("internal layer" in w for w in geom.warnings))

    def test_selecting_the_preview_layer_itself_yields_nothing(self):
        from cricut_link.geometry import extract

        svg = self._load()
        geom = extract(svg, selection=[svg.getElementById("pvl")])
        self.assertEqual(geom.polylines, [])
        self.assertTrue(any("internal layer" in w for w in geom.warnings))

    def test_page_mode_descends_real_layers_and_skips_reserved(self):
        from cricut_link.geometry import extract

        svg = self._load()
        geom = extract(svg, area="page")
        self.assertEqual(geom.objects, 1)  # the art rect only

    def test_plain_group_contents_are_flattened(self):
        # contract pin: non-layer groups are yielded as objects and
        # _flatten recurses via superpath (a _walk rewrite during this
        # review briefly changed object counts and the ptc/preview
        # tests caught it)
        from cricut_link.geometry import extract

        doc = self.DOC.replace(
            '<rect id="art" x="1" y="1" width="1" height="1"/>',
            '<g id="grp"><rect x="1" y="1" width="1" height="1"/></g>',
        )
        svg = self._load(doc)
        geom = extract(svg, area="page")
        self.assertEqual(len(geom.polylines), 1)


if __name__ == "__main__":
    unittest.main()
