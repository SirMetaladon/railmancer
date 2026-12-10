"""River-basin rules, scene-wall distance, and a sector-border sample.

No map is built. The automaton tests are arrays. The wall and seam tests
plant two sectors the same way the height-field tests do.
"""

import math
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import basin, cfg, heightmap, lines, noisefield, sectors, terrain


class AutomatonTests(unittest.TestCase):

    def _step(self, wet, flow, source, seed_dist, tolerance=0.2, gain=1.0, max_distance=1.0e9):

        return basin.automaton_step(
            wet, flow, source, seed_dist, tolerance, gain, max_distance
        )

    def test_birth_needs_three_wet_neighbors_and_low_flow(self):

        wet = np.zeros((5, 5), dtype=bool)
        wet[0, 1] = wet[0, 2] = wet[0, 3] = True
        wet[4, 4] = True  # isolated, so the round has a death to spend
        flow = np.zeros((5, 5))
        source = np.ones((5, 5))
        dist = np.zeros((5, 5))
        updated, stats = self._step(wet, flow, source, dist)

        # (1, 2) sits under the three wet cells. The two beside it see only two.
        self.assertTrue(updated[1, 2])
        self.assertFalse(updated[1, 1])
        self.assertFalse(updated[1, 3])
        self.assertEqual(stats["births"], 1)
        self.assertGreaterEqual(stats["deaths"], 1)
        # The speck died in this same round; the birth still counted it.
        self.assertFalse(updated[4, 4])

        blocked = np.array(flow)
        blocked[1, 2] = 5.0
        updated, stats = self._step(wet, blocked, source, dist)
        self.assertFalse(updated[1, 2])
        self.assertEqual(stats["births"], 0)

        short = np.zeros((5, 5), dtype=bool)
        short[0, 1] = short[0, 2] = True
        short[4, 4] = True
        updated, _stats = self._step(short, flow, source, dist)
        self.assertFalse(updated[1, 1])
        self.assertFalse(updated[1, 2])

    def test_death_from_isolation_or_high_flow(self):

        line = np.zeros((3, 5), dtype=bool)
        line[1, 1] = line[1, 2] = line[1, 3] = True
        flow = np.zeros((3, 5))
        source = np.ones((3, 5))
        dist = np.zeros((3, 5))
        updated, stats = self._step(line, flow, source, dist, gain=0.0)
        # Ends have one wet neighbor. The middle has two, and the flow is low.
        self.assertFalse(updated[1, 1])
        self.assertFalse(updated[1, 3])
        self.assertTrue(updated[1, 2])
        self.assertEqual(stats["deaths"], 2)
        self.assertEqual(stats["births"], 0)

        block = np.ones((3, 3), dtype=bool)
        flow = np.zeros((3, 3))
        source = np.zeros((3, 3))
        dist = np.zeros((3, 3))
        flow[1, 1] = 0.5
        updated, _stats = self._step(block, flow, source, dist, tolerance=0.2, gain=0.0)
        self.assertFalse(updated[1, 1])
        self.assertTrue(updated[0, 0])
        self.assertTrue(updated[1, 0])

        flow[1, 1] = 0.2
        updated, _stats = self._step(block, flow, source, dist, tolerance=0.2, gain=0.0)
        self.assertTrue(updated[1, 1])

    def test_gain_caps_births_and_prefers_more_neighbors(self):

        wet = np.zeros((10, 10), dtype=bool)
        wet[3:6, 3:6] = True
        wet[2, 3] = wet[2, 5] = wet[1, 4] = True
        for x in range(0, 10, 2):
            wet[8, x] = True
        flow = np.full((10, 10), 1.0)
        source = np.full((10, 10), 10.0)
        dist = np.zeros((10, 10))
        counts = basin.neighbor_counts(wet)
        # (2, 4) has six wet neighbors. The other openings have three.
        # Give (2, 4) the worse flow so neighbor count, not flow, decides.
        self.assertGreater(int(counts[2, 4]), 3)
        flow[2, 4] = 4.0
        flow[3, 2] = 0.0

        updated, stats = self._step(wet, flow, source, dist, gain=1.0)
        self.assertEqual(stats["deaths"], 5)
        self.assertEqual(stats["cap"], 5)
        self.assertEqual(stats["births"], 5)
        born = updated & ~wet
        skipped = (~wet) & (counts >= 3) & ~born
        self.assertTrue(born[2, 4])
        self.assertTrue(np.any(skipped))
        self.assertGreaterEqual(int(counts[born].min()), int(counts[skipped].max()))

        updated, stats = self._step(wet, flow, source, dist, gain=1.3)
        self.assertEqual(stats["cap"], int(math.floor(5 * 1.3)))
        self.assertEqual(stats["births"], stats["cap"])
        self.assertEqual(stats["wet"], int(wet.sum()) - stats["deaths"] + stats["births"])

    def test_birth_budget_grows_without_deaths_and_prefers_low_flow(self):

        # Nothing dies, so the gain cap cannot grow the block. A per-round
        # budget can, and "flow" spends it on the lower shore cell.
        wet = np.zeros((7, 7), dtype=bool)
        wet[2:5, 2:5] = True
        flow = np.ones((7, 7))
        flow[1, 3] = 0.0
        flow[3, 1] = 0.2
        source = np.full((7, 7), 0.5)
        dist = np.zeros((7, 7))
        updated, stats = self._step(wet, flow, source, dist, tolerance=2.0, gain=1.3)
        self.assertEqual(stats["deaths"], 0)
        self.assertEqual(stats["births"], 0)

        updated, stats = basin.automaton_step(
            wet,
            flow,
            source,
            dist,
            2.0,
            1.3,
            1.0e9,
            birth_budget=1,
            prefer="flow",
        )
        self.assertEqual(stats["cap"], 1)
        self.assertEqual(stats["births"], 1)
        self.assertTrue(updated[1, 3])
        self.assertFalse(updated[3, 1])
        self.assertTrue(np.array_equal(updated[2:5, 2:5], wet[2:5, 2:5]))

    def test_hard_cap_blocks_cells_far_from_the_seeds(self):

        wet = np.zeros((5, 8), dtype=bool)
        wet[1, 1] = wet[1, 2] = wet[1, 3] = True
        wet[4, 4] = True
        flow = np.zeros((5, 8))
        source = np.ones((5, 8))
        dist = np.zeros((5, 8))
        dist[0, 2] = 5000.0
        updated, stats = self._step(wet, flow, source, dist, gain=1.0, max_distance=128.0)
        # (0, 2) and (2, 2) both have three wet neighbors. Only the near one may birth.
        self.assertFalse(updated[0, 2])
        self.assertTrue(updated[2, 2])
        self.assertEqual(stats["births"], 1)

        # A wet cell that has wandered past the cap dries even with neighbors.
        far = np.ones((3, 3), dtype=bool)
        far_dist = np.full((3, 3), 1000.0)
        updated, stats = self._step(
            far, np.zeros((3, 3)), np.ones((3, 3)), far_dist, gain=0.0, max_distance=128.0
        )
        self.assertEqual(int(updated.sum()), 0)
        self.assertEqual(stats["deaths"], 9)

    def test_nearby_bands_merge_and_distant_bands_stay_apart(self):

        cell = 128.0
        wet = np.zeros((12, 28), dtype=bool)
        wet[4, 2:8] = True
        wet[6, 2:8] = True
        wet[4, 20:26] = True
        for x in range(0, 12, 2):
            wet[10, x] = True
        seeds = np.zeros_like(wet)
        seeds[4, 2:8] = True
        seeds[6, 2:8] = True
        seeds[4, 20:26] = True
        flow = np.zeros(wet.shape)
        source = np.ones(wet.shape)
        seed_dist = basin._seed_distance(seeds, cell)
        updated, history = basin.run_automaton(
            wet,
            flow,
            source,
            seed_dist,
            rounds=4,
            tolerance=0.2,
            gain=1.0,
            max_distance=4 * cell,
        )
        self.assertTrue(history)
        # The row between the two near bands is wet. The gap between the
        # near group and the far band is still dry, and nothing crossed
        # the Euclidean cap.
        self.assertTrue(np.any(updated[5, 2:8]))
        self.assertFalse(np.any(updated[:, 12:16]))
        too_far = seed_dist > 4 * cell
        self.assertFalse(np.any(updated[too_far]))
        self.assertGreater(int(updated[4:7, 2:8].sum()), 0)
        self.assertGreater(int(updated[4, 20:26].sum()), 0)


class SceneWallTests(unittest.TestCase):

    SIZE = 2400

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        self._size = cfg.CFG["sector_real_size"]
        self._min_height = cfg.CFG["sector_minimum_height"]
        cfg.CFG["sector_real_size"] = self.SIZE
        cfg.CFG["sector_minimum_height"] = 16

    def tearDown(self):

        cfg.CFG["sector_real_size"] = self._size
        cfg.CFG["sector_minimum_height"] = self._min_height
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()

    def _plant(self, x, y):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, 0, 8000)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        return data

    def test_edge_distance_uses_scene_walls_not_internal_borders(self):

        left = self._plant(0, 0)
        right = self._plant(1, 0)
        # North, east, south, west. The shared side is linked both ways.
        left["neighbors"] = [False, right["id"], False, False]
        right["neighbors"] = [False, False, False, left["id"]]

        border_x = float(self.SIZE)
        mid_y = self.SIZE / 2.0
        linked = basin.distance_to_scene_walls(border_x, mid_y)
        # North and south walls are half a sector away. The shared side is not one.
        self.assertAlmostEqual(linked, mid_y, delta=1.0)
        inside = basin.distance_to_scene_walls(self.SIZE - 100.0, mid_y)
        self.assertGreater(inside, 1000.0)

        left["neighbors"] = [False, False, False, False]
        right["neighbors"] = [False, False, False, False]
        unlinked = basin.distance_to_scene_walls(border_x, mid_y)
        self.assertAlmostEqual(unlinked, 0.0, delta=1.0)
        self.assertAlmostEqual(
            basin.distance_to_scene_walls(self.SIZE - 100.0, mid_y), 100.0, delta=1.0
        )


class SectorSeamTests(unittest.TestCase):

    SIZE = 2400
    SPAN = 9

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        self._saved_points = list(lines.sampled_points)
        self._cfg = {
            "sector_real_size": cfg.CFG["sector_real_size"],
            "noise_grid_per_sector": cfg.CFG["noise_grid_per_sector"],
            "sector_minimum_height": cfg.CFG["sector_minimum_height"],
        }
        cfg.CFG["sector_real_size"] = self.SIZE
        cfg.CFG["noise_grid_per_sector"] = self.SPAN
        cfg.CFG["sector_minimum_height"] = 16
        self.terrain = terrain.get()
        self._saved_terrain = dict(self.terrain)
        self.terrain["seed"] = 2
        self.terrain["virgin_terrain"] = "basin"
        self.terrain["height_terrain_minimum_to_floor"] = 0
        self.terrain["height_terrain_minimum_to_ceiling"] = 0

    def tearDown(self):

        self.terrain.clear()
        self.terrain.update(self._saved_terrain)
        cfg.CFG.update(self._cfg)
        lines.sampled_points = self._saved_points
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        basin.last_debug = None

    def _plant(self, x, y):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, 0, 16000)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        return data

    def test_flow_grid_matches_point_samples(self):

        spec = {
            "scale": 4000.0,
            "anisotropy": 0.65,
            "octaves": 2,
            "persistence": 0.55,
            "warp": 0.2,
            "rotation_sectors": 3.0,
            "seed_offset": 71,
        }
        xs = np.array([0.0, 400.0, -800.0, 1500.0])
        ys = np.array([100.0, -200.0, 500.0, 40.0])
        grid = noisefield.sample_spec(spec, 3, xs, ys, 0.0)
        for x, y, value in zip(xs, ys, np.asarray(grid).reshape(-1)):
            point = noisefield.sample_spec(spec, 3, float(x), float(y), 0.0)
            self.assertAlmostEqual(point, float(value), places=5)

    def test_height_is_the_same_field_across_a_sector_border(self):

        left = self._plant(0, 0)
        right = self._plant(1, 0)
        left["neighbors"] = [False, right["id"], False, False]
        right["neighbors"] = [False, False, False, left["id"]]
        # A rail down the shared border, so both sectors are in one basin.
        points = []
        z = 400.0
        y = -200.0
        while y <= self.SIZE * 2 + 200.0:
            points.append((float(self.SIZE), y, z))
            y += 80.0
        lines.sampled_points = points

        heightmap.generate_sector_heightmaps()
        sectors.merge_edges()
        basin.apply(self.terrain)
        debug = basin.last_debug
        self.assertIsNotNone(debug)
        settings = debug["settings"]
        origin_x, origin_y = debug["origin"]
        cell = debug["cell"]
        fine = cell / basin._FINE_FACTOR

        def expected(sector, noise_x, noise_y):
            real_x, real_y = heightmap.convert_noise_to_real_pos(
                noise_x, noise_y, sector
            )
            water = basin._sample(debug["water"], origin_x, origin_y, cell, real_x, real_y)
            flow = basin._sample(debug["flow"], origin_x, origin_y, cell, real_x, real_y)
            slope = basin._sample(debug["slope"], origin_x, origin_y, cell, real_x, real_y)
            distance = basin._sample(
                debug["distance"], origin_x, origin_y, fine, real_x, real_y
            )
            wetness = basin._sample(
                debug["wetness"], origin_x, origin_y, fine, real_x, real_y
            )
            value = basin.height_from_samples(
                water, distance, wetness, flow, slope, settings
            )
            lo, hi = heightmap._node_limits(sector, noise_x, noise_y, self.terrain)
            return tools_clamp(value, lo, hi), real_x, real_y

        span = len(left["grid"]["height"])
        for noise_y in range(span):
            left_value, left_x, left_y = expected(left, span - 1, noise_y)
            right_value, right_x, right_y = expected(right, 0, noise_y)
            self.assertAlmostEqual(left_x, right_x, delta=0.01)
            self.assertAlmostEqual(left_y, right_y, delta=0.01)
            self.assertAlmostEqual(
                left["grid"]["height"][span - 1][noise_y][0], left_value, delta=0.05
            )
            self.assertAlmostEqual(
                right["grid"]["height"][0][noise_y][0], right_value, delta=0.05
            )
            self.assertAlmostEqual(left_value, right_value, delta=0.05)

        # One step inside each sector is the same world field, not a
        # sector-local copy that jumps at the border.
        for noise_x, sector in ((span - 2, left), (1, right)):
            value, _x, _y = expected(sector, noise_x, span // 2)
            self.assertAlmostEqual(
                sector["grid"]["height"][noise_x][span // 2][0], value, delta=0.05
            )


def tools_clamp(value, lo, hi):

    return min(max(value, min(lo, hi)), max(lo, hi))


if __name__ == "__main__":
    unittest.main()
