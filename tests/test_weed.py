"""Weeding outline geometry tests (pure math, no inkex)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cricut_link.weed import (closed_offset, open_offset,  # noqa: E402
                              weed_polylines, weeding_box)


def poly_area(points):
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total / 2.0


def bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


class ClosedOffsetTest(unittest.TestCase):
    def test_square_grows_outward(self):
        square = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0)]
        out = closed_offset(square, 0.1)
        x0, y0, x1, y1 = bbox(out)
        self.assertAlmostEqual(x0, -0.1, places=6)
        self.assertAlmostEqual(y0, -0.1, places=6)
        self.assertAlmostEqual(x1, 1.1, places=6)
        self.assertAlmostEqual(y1, 1.1, places=6)
        self.assertEqual(out[0], out[-1])

    def test_area_grows_by_offset(self):
        square = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0)]
        out = closed_offset(square, 0.1)
        self.assertAlmostEqual(abs(poly_area(out)), 1.44, places=3)

    def test_clockwise_winding_also_grows(self):
        # same square, reversed winding: must still expand, not shrink
        square = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
        out = closed_offset(square, 0.1)
        x0, y0, x1, y1 = bbox(out)
        self.assertAlmostEqual(x0, -0.1, places=6)
        self.assertAlmostEqual(x1, 1.1, places=6)

    def test_triangle_keeps_three_corners(self):
        tri = [(0.0, 0.0), (2.0, 0.0), (1.0, 1.0), (0.0, 0.0)]
        out = closed_offset(tri, 0.1)
        self.assertEqual(len(out), len(tri))
        self.assertGreater(abs(poly_area(out)), abs(poly_area(tri)))


class OpenOffsetTest(unittest.TestCase):
    def test_line_becomes_closed_loop_wider_than_line(self):
        line = [(0.0, 0.0), (2.0, 0.0)]
        out = open_offset(line, 0.1)
        self.assertEqual(out[0], out[-1])
        x0, y0, x1, y1 = bbox(out)
        self.assertAlmostEqual(y0, -0.1, places=6)
        self.assertAlmostEqual(y1, 0.1, places=6)
        self.assertAlmostEqual(x1 - x0, 2.0, places=6)

    def test_two_point_minimum(self):
        self.assertEqual(len(open_offset([(0.0, 0.0)], 0.1)), 1)


class BoxAndAssemblyTest(unittest.TestCase):
    def test_box_surrounds_artwork(self):
        box = weeding_box((1.0, 1.0, 3.0, 2.0), 0.25)
        x0, y0, x1, y1 = bbox(box)
        self.assertAlmostEqual(x0, 0.75, places=6)
        self.assertAlmostEqual(x1, 3.25, places=6)

    def test_weed_polylines_mix(self):
        square = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0), (1.0, 1.0)]
        line = [(3.0, 1.0), (4.0, 1.0)]
        outlines, bbox_ = weed_polylines([square, line], 0.1, box=True)
        # per-shape (2) + box (1)
        self.assertEqual(len(outlines), 3)
        bx0, by0, bx1, by1 = bbox_
        self.assertAlmostEqual(bx0, 1.0)
        self.assertAlmostEqual(bx1, 4.0)
        # the box is the outermost outline
        box_bbox = bbox(outlines[-1])
        self.assertLess(box_bbox[0], bx0)

    def test_no_box_no_per_shape(self):
        square = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0), (1.0, 1.0)]
        outlines, _ = weed_polylines([square], 0.1, box=False, per_shape=False)
        self.assertEqual(len(outlines), 0)

class OpenStrokeOffsetTest(unittest.TestCase):
    """Closure is structural, not area-based: open arcs with a shoelace
    area must get a two-sided island (old code offset them as closed,
    drawing a phantom chord), and straight multi-point strokes were
    silently offset as nothing."""

    def test_open_arc_with_area_gets_island_not_chord(self):
        import math

        arc = [(2.0 + math.cos(i * 0.1), 2.0 + math.sin(i * 0.1))
               for i in range(31)]                # > pi: nonzero area, open
        self.assertNotEqual(arc[0], arc[-1])
        outlines, _ = weed_polylines([arc], 0.1)
        self.assertEqual(len(outlines), 2)        # island + weeding box
        island = outlines[0]
        self.assertEqual(island[0], island[-1])   # island itself is closed
        rs = [math.hypot(x - 2.0, y - 2.0) for x, y in island]  # r=1 arc
        self.assertLess(min(rs), 1.0)             # covers inside edge
        self.assertGreater(max(rs), 1.0)          # and outside edge

    def test_straight_multiline_gets_outline(self):
        line = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]
        outlines, _ = weed_polylines([line], 0.1, box=False)
        self.assertEqual(len(outlines), 1)        # old code: zero outlines


if __name__ == "__main__":
    unittest.main()
