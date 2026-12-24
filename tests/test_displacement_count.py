"""Displacement brushes per sector side.

Power stays 3. The count follows displacement_target_size, and every
edge stays on the 16-unit grid.
"""

import io
import os
import unittest
from contextlib import redirect_stdout

from railmancer import cfg, heightmap, sectors, tools, vmfpy
from railmancer.compile import compile_sectors_to_brushes, displacement_subdivisions

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DisplacementCountTests(unittest.TestCase):

    def test_shipped_sector_is_three_by_three(self):

        # 3264 / 1088 = 3 exactly, and 3264 / 16 = 204 is divisible by 3.
        self.assertEqual(displacement_subdivisions(3264, 1088), 3)

    def test_non_divisor_snaps_onto_the_16_grid(self):

        # 3200 / 16 = 200 cells. round(3200 / 1088) = 3, and 200 % 3 != 0.
        # Among divisors, 4 pieces of 800 are closer to 1088 than 2 of 1600.
        count = displacement_subdivisions(3200, 1088)
        self.assertEqual(count, 4)
        self.assertEqual((3200 // 16) % count, 0)
        self.assertEqual(3200 / count, 800)
        self.assertEqual(800 % 16, 0)

    def test_one_piece_when_the_target_is_the_whole_sector(self):

        self.assertEqual(displacement_subdivisions(3264, 3264), 1)
        self.assertEqual(displacement_subdivisions(3264, 100000), 1)


class DisplacementSkipTests(unittest.TestCase):

    # Shells compile either way. Displacement brushes wait until cut-and-fill
    # has written a height surface.

    def setUp(self):

        if "Biomes" not in cfg.CFG:
            sink = io.StringIO()
            with redirect_stdout(sink):
                cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self._cfg = {
            key: cfg.CFG[key]
            for key in ("noise_grid_per_sector", "displacement_target_size")
        }
        self._ready = heightmap._surface_ready
        self._clicks = dict(tools.last_click)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Brushes.clear()
        vmfpy.Brush_Group_Keys.clear()
        cfg.CFG["noise_grid_per_sector"] = 2
        cfg.CFG["displacement_target_size"] = 100000

    def tearDown(self):

        cfg.CFG.update(self._cfg)
        heightmap._surface_ready = self._ready
        tools.last_click.clear()
        tools.last_click.update(self._clicks)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Brushes.clear()
        vmfpy.Brush_Group_Keys.clear()

    def _plant(self):

        sectors.new_sector(0, 0, 0, 4000)
        sector = next(iter(sectors.Sectors.values()))
        sector["neighbors"] = [False, False, False, False]
        sector["points"] = []
        sector["kdtree"] = None

    def _kinds(self):

        return [brush[6] for brush in vmfpy.Brushes]

    def test_shells_without_a_height_surface(self):

        self._plant()
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
            self.assertFalse(heightmap.height_surface_ready())
            compile_sectors_to_brushes()
        kinds = self._kinds()
        # An open side is a wall brush tagged "ceiling". One floor, one
        # ceiling, four sides: shells only.
        self.assertEqual(kinds.count("floor"), 1)
        self.assertEqual(kinds.count("ceiling"), 5)
        self.assertNotIn("displacement", kinds)
        self.assertEqual(len(kinds), 6)
        self.assertIn("Brushes ready, no heightmap", sink.getvalue())

    def test_displacements_after_contours(self):

        self._plant()
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
            heightmap.cut_and_fill_sector_heightmaps()
            self.assertTrue(heightmap.height_surface_ready())
            vmfpy.Brushes.clear()
            vmfpy.Brush_Group_Keys.clear()
            compile_sectors_to_brushes()
        kinds = self._kinds()
        self.assertEqual(kinds.count("floor"), 1)
        self.assertEqual(kinds.count("ceiling"), 5)
        self.assertEqual(kinds.count("displacement"), 1)
        self.assertEqual(len(kinds), 7)
        self.assertIn("Brushes and displacements ready", sink.getvalue())
