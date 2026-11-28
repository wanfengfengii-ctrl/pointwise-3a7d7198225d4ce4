import unittest

from fabric.geometry import Rect, all_disjoint, contains_rect, overlaps_rect, subtract_rect
from fabric.seams import (any_seam_crosses, seam_crosses_rect, seams_for_cut,
                          split_rect_by_seams)


class GeometryTests(unittest.TestCase):
    def test_rect_relations(self):
        left = Rect(0, 0, 2, 4)
        right = Rect(2, 0, 2, 4)
        self.assertFalse(overlaps_rect(left, right))  # touching boundaries are disjoint
        self.assertTrue(contains_rect(Rect(0, 0, 4, 4), left))
        self.assertFalse(contains_rect(left, right))
        self.assertTrue(all_disjoint((left, right)))

    def test_subtract_full_width_cut_leaves_bottom(self):
        piece = Rect(0, 0, 2, 4)
        remainders = subtract_rect(piece, Rect(0, 0, 2, 2))
        self.assertEqual(remainders, (Rect(0, 2, 2, 2),))

    def test_subtract_interior_cut_partitions_sides(self):
        piece = Rect(0, 0, 4, 4)
        remainders = subtract_rect(piece, Rect(1, 1, 2, 2))
        self.assertTrue(all_disjoint(remainders))
        # cut area 4 plus the four surrounding remainders cover the whole 16 cells.
        self.assertEqual(sum(r.area for r in remainders) + 4, piece.area)


class SeamTests(unittest.TestCase):
    def test_horizontal_seam_spans_whole_piece(self):
        seams = seams_for_cut(Rect(0, 0, 2, 4), Rect(0, 0, 2, 2))
        self.assertEqual(len(seams), 1)
        seam = seams[0]
        self.assertEqual(seam.orientation, 'horizontal')
        self.assertEqual(seam.at, 2)
        self.assertEqual((seam.x0, seam.x1), (0, 2))
        self.assertEqual((seam.y0, seam.y1), (0, 4))
        self.assertTrue(seam_crosses_rect(seam, Rect(0, 0, 2, 4)))

    def test_seam_blocks_rejoining_neighbours(self):
        piece = Rect(0, 0, 2, 4)
        seams = seams_for_cut(piece, Rect(0, 0, 2, 2))
        # The whole original region now contains an internal seam: not one whole piece.
        self.assertTrue(any_seam_crosses(seams, Rect(0, 0, 2, 4)))
        # Neither separated side is crossed by the blade line internally.
        self.assertFalse(any_seam_crosses(seams, Rect(0, 0, 2, 2)))
        self.assertFalse(any_seam_crosses(seams, Rect(0, 2, 2, 2)))

    def test_vertical_seam_for_full_height_cut(self):
        seams = seams_for_cut(Rect(0, 0, 4, 2), Rect(0, 0, 2, 2))
        self.assertEqual([s.orientation for s in seams], ['vertical'])
        self.assertEqual(seams[0].at, 2)
        self.assertTrue(any_seam_crosses(seams, Rect(0, 0, 4, 2)))

    def test_split_rect_by_seams(self):
        seams = seams_for_cut(Rect(0, 0, 2, 4), Rect(0, 0, 2, 2))
        cells = split_rect_by_seams(Rect(0, 0, 2, 4), seams)
        self.assertEqual(cells, (Rect(0, 0, 2, 2), Rect(0, 2, 2, 2)))


if __name__ == '__main__':
    unittest.main()
