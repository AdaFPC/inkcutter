"""Canvas preview tests: layer creation, replacement, and the no-self-cut rule."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, r"C:\Program Files\Inkscape\share\inkscape\extensions")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    import inkex                                                # noqa: F401
    HAVE_INKEX = True
except ImportError:                                             # pragma: no cover
    HAVE_INKEX = False

from cricut_link.geometry import extract                        # noqa: E402
from cricut_link.preview import (add_preview_layer,             # noqa: E402
                                 remove_preview_layer)

INK = "{http://www.inkscape.org/namespaces/inkscape}"
SODI = "{http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd}"

DOC = """<svg xmlns="http://www.w3.org/2000/svg"
   xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
   width="12in" height="12in" viewBox="0 0 12 12">
  <g inkscape:groupmode="layer" inkscape:label="Cut Layer">
    <rect x="1" y="1" width="1" height="1"/>
  </g>
</svg>"""


def make_svg():
    fd, path = tempfile.mkstemp(suffix=".svg")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(DOC)
    svg = inkex.load_svg(path).getroot()
    os.remove(path)
    return svg


@unittest.skipUnless(HAVE_INKEX, "inkex not available")
class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.svg = make_svg()

    def test_layer_created_locked_and_labelled(self):
        geom = extract(self.svg, area="page")
        layer = add_preview_layer(self.svg, geom)
        self.assertEqual(layer.get(INK + "label"), "Cricut preview")
        self.assertEqual(layer.get(SODI + "insensitive"), "true")
        tags = [el.tag.split("}")[-1] for el in layer]
        self.assertIn("rect", tags)         # mat outline
        self.assertIn("path", tags)         # cut + travel

    def test_repreview_replaces_previous(self):
        geom = extract(self.svg, area="page")
        add_preview_layer(self.svg, geom)
        add_preview_layer(self.svg, geom)
        previews = [el for el in self.svg
                    if (el.get(INK + "label") or "").startswith("Cricut")]
        self.assertEqual(len(previews), 1)

    def test_preview_layer_is_never_cut(self):
        geom1 = extract(self.svg, area="page")
        add_preview_layer(self.svg, geom1)
        geom2 = extract(self.svg, area="page")   # preview now in the document
        self.assertEqual(geom1.objects, geom2.objects)
        self.assertEqual(len(geom1.polylines), len(geom2.polylines))

    def test_remove_preview(self):
        geom = extract(self.svg, area="page")
        add_preview_layer(self.svg, geom)
        remove_preview_layer(self.svg)
        previews = [el for el in self.svg
                    if (el.get(INK + "label") or "").startswith("Cricut")]
        self.assertEqual(len(previews), 0)

    def test_preview_coordinates_match_artwork(self):
        geom = extract(self.svg, area="page")
        layer = add_preview_layer(self.svg, geom)
        paths = [el for el in layer if el.tag.endswith("path")]
        self.assertTrue(paths)
        # 12in page with viewBox 0 0 12 12: one user unit IS one inch
        d = paths[0].get("d")
        self.assertIn("1.000,1.000", d)
        self.assertIn("2.000,2.000", d)


if __name__ == "__main__":
    unittest.main()
