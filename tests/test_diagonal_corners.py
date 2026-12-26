"""Diagonal corner record, separate from the four orthogonal neighbor slots.

A missing fourth sector at an L is an open corner. A linked path around
either side counts as connected, including a stack that meets on only one
walk. A sector sitting in the diagonal column with no path does not.
"""

import io
import os
import sys
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, sectors

SIZE = 1024


class DiagonalCornerTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        self._size = cfg.CFG["sector_real_size"]
        self._min_height = cfg.CFG["sector_minimum_height"]
        self._cliff = cfg.CFG["sector_connection_maximum_cliff"]
        cfg.CFG["sector_real_size"] = SIZE
        cfg.CFG["sector_minimum_height"] = 16
        cfg.CFG["sector_connection_maximum_cliff"] = 1000
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()

    def tearDown(self):

        cfg.CFG["sector_real_size"] = self._size
        cfg.CFG["sector_minimum_height"] = self._min_height
        cfg.CFG["sector_connection_maximum_cliff"] = self._cliff
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()

    def _plant(self, x, y, floor=0, ceiling=4000):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        return sectors.Sectors[created.pop()]

    def _link(self):

        sink = io.StringIO()
        with redirect_stdout(sink):
            sectors.link()

    def test_neighbors_stay_four_slots_and_the_l_records_an_open_corner(self):

        inner = self._plant(0, 1)
        east = self._plant(1, 1)
        south = self._plant(0, 0)
        self._link()

        self.assertEqual(len(inner["neighbors"]), 4)
        self.assertEqual(len(inner["diagonal_corners"]), 4)
        self.assertEqual(inner["neighbors"][1], east["id"])
        self.assertEqual(inner["neighbors"][2], south["id"])
        # SE of the inner sector is the missing fourth cell.
        self.assertIs(sectors.diagonal_corner_id(inner, 1, -1), False)
        self.assertFalse(sectors.diagonal_corner_connected(inner, 1, -1))
        # The other three corners of the inner sector are outer, not a
        # linked diagonal across a filled cell.
        self.assertIs(inner["diagonal_corners"][0], False)

    def test_a_filled_square_connects_each_diagonal(self):

        sw = self._plant(0, 0)
        se = self._plant(1, 0)
        nw = self._plant(0, 1)
        ne = self._plant(1, 1)
        self._link()

        self.assertEqual(sectors.diagonal_corner_id(sw, 1, 1), ne["id"])
        self.assertEqual(sectors.diagonal_corner_id(ne, -1, -1), sw["id"])
        self.assertEqual(sectors.diagonal_corner_id(nw, 1, -1), se["id"])
        self.assertEqual(sectors.diagonal_corner_id(se, -1, 1), nw["id"])
        self.assertEqual(len(sw["neighbors"]), 4)

    def test_one_linked_walk_is_enough_to_count_as_connected(self):

        sw = self._plant(0, 0)
        se = self._plant(1, 0)
        nw = self._plant(0, 1)
        ne = self._plant(1, 1)
        self._link()
        # Cut the south-then-east walk. East-then-south still reaches SE.
        nw["neighbors"][2] = False
        sw["neighbors"][0] = False
        sw["neighbors"][1] = False
        se["neighbors"][3] = False
        sectors.record_diagonal_corners()

        self.assertEqual(sectors.diagonal_corner_id(nw, 1, -1), se["id"])
        self.assertTrue(sectors.diagonal_corner_connected(nw, 1, -1))

    def test_a_diagonal_sector_with_no_path_is_not_a_connection(self):

        inner = self._plant(0, 1)
        east = self._plant(1, 1)
        south = self._plant(0, 0)
        stranded = self._plant(1, 0, 2500, 4500)
        self._link()

        self.assertEqual(inner["neighbors"][1], east["id"])
        self.assertEqual(inner["neighbors"][2], south["id"])
        self.assertIs(east["neighbors"][2], False)
        self.assertIs(south["neighbors"][1], False)
        self.assertIs(sectors.diagonal_corner_id(inner, 1, -1), False)
        self.assertEqual(stranded["x"], 1)
        self.assertEqual(stranded["y"], 0)

    def test_a_stacked_diagonal_counts_when_any_floor_connects(self):

        inner = self._plant(0, 1, 0, 2000)
        east = self._plant(1, 1, 0, 2000)
        south = self._plant(0, 0, 0, 2000)
        low = self._plant(1, 0, 0, 2000)
        high = self._plant(1, 0, 3200, 5200)
        self._link()

        self.assertEqual(inner["neighbors"][1], east["id"])
        self.assertEqual(east["neighbors"][2], low["id"])
        self.assertEqual(sectors.diagonal_corner_id(inner, 1, -1), low["id"])
        self.assertTrue(sectors.diagonal_corner_connected(inner, 1, -1))
        self.assertIs(high["neighbors"][3], False)
