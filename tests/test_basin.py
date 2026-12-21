"""River-basin rules, scene-wall distance, and per-sector grids.

No map is built. The automaton tests are arrays. The wall and seam tests
plant sectors the same way the height-field tests do.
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

    def _plant(self, x, y, floor=0, ceiling=16000):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        return data

    def _lay(self, sector, z, x0=0.0, x1=None, y=None):

        if x1 is None:
            x1 = float(self.SIZE)
        if y is None:
            y = self.SIZE / 2.0
        points = []
        x = float(x0)
        while x <= float(x1) + 1.0e-6:
            points.append((x, float(y), float(z)))
            x += 80.0
        sector["points"] = points
        sectors.build_kdtree_for_sector(sector)

    def _apply(self):

        heightmap.generate_sector_heightmaps()
        sectors.merge_edges()
        basin.apply(self.terrain)

    def _quiet(self, **over):

        self.terrain.update(
            {
                "basin_rounds": 0,
                "basin_seed_radius": 600,
                "basin_water_blur": 0,
                "basin_mask_blur": 0,
                "basin_slope_min_deg": 0,
                "basin_slope_max_deg": 0,
                "basin_flow_height": 0,
                "basin_noise_amplitude": 0,
                "basin_edge_amplitude": 0,
                "basin_valley_noise_amplitude": 0,
                "basin_floodplain_depth": 0,
                "basin_rim_height": 0,
                "basin_rim_fade": 0,
                "basin_trackside_relief": 0,
                "basin_bowl_height": 0,
                "basin_bowl_fade": 0,
                "basin_trackside_reach": 0,
                "seed": 2,
            }
        )
        self.terrain.update(over)

    def _wet_values(self, sector):

        wet = sector["grid"]["basin_wet"]
        height = sector["grid"]["height"]
        found = []
        span = len(wet)
        for x in range(span):
            for y in range(span):
                if wet[x][y][0] >= 0.5:
                    found.append(height[x][y][0])
        return found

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

    def test_defaults_are_minus_16_and_valley_72(self):

        settings = basin.resolve_settings({})
        self.assertEqual(settings["water_offset"], -16.0)
        self.assertEqual(settings["valley_noise_amplitude"], 72.0)
        loaded = basin.resolve_settings(terrain.get())
        self.assertEqual(loaded["water_offset"], -16.0)
        self.assertEqual(loaded["valley_noise_amplitude"], 72.0)
        self.assertEqual(loaded["low_flow_flat"], 1.10)
        self.assertEqual(loaded["low_flow_hill"], 1.45)
        self.assertEqual(loaded["plain_height"], 24.0)
        self.assertEqual(loaded["ceiling_knee"], 0.6)
        self.assertEqual(loaded["floodplain_depth"], 180.0)
        self.assertEqual(loaded["shore_blend"], 720.0)
        self.assertEqual(loaded["rim_height"], 0.0)
        self.assertEqual(loaded["rim_fade"], 2800.0)
        self.assertEqual(loaded["trackside_relief"], 500.0)
        self.assertEqual(loaded["bowl_height"], 1180.0)
        self.assertEqual(loaded["bowl_fade"], 1600.0)
        self.assertEqual(loaded["trackside_reach"], 0.0)
        custom = basin.resolve_settings(
            {"basin_water_offset": -40, "basin_valley_noise_amplitude": 10}
        )
        self.assertEqual(custom["water_offset"], -40.0)
        self.assertEqual(custom["valley_noise_amplitude"], 10.0)
        missing = basin.resolve_settings({})
        self.assertEqual(missing["low_flow_flat"], 0.0)
        self.assertEqual(missing["low_flow_hill"], 0.0)
        self.assertEqual(missing["plain_height"], 32.0)
        self.assertEqual(missing["ceiling_knee"], 0.0)
        self.assertEqual(missing["floodplain_depth"], 0.0)
        self.assertEqual(missing["rim_height"], 0.0)
        self.assertEqual(missing["rim_fade"], 0.0)
        self.assertEqual(missing["trackside_relief"], 0.0)
        self.assertEqual(missing["bowl_height"], 0.0)
        self.assertEqual(missing["bowl_fade"], 0.0)
        self.assertEqual(missing["trackside_reach"], 0.0)
        self.assertFalse(basin.free_terrain_enabled(missing))

    def test_stacked_layers_keep_separate_basins(self):

        # Same column, different floors, no link. The upper layer must not
        # become wet just because the lower one has a rail, and each layer's
        # water follows its own points.
        lower = self._plant(0, 0, 0, 8000)
        upper = self._plant(0, 0, 2000, 8000)
        self._lay(lower, 4000.0)
        self._quiet()
        self._apply()

        self.assertGreater(self._wet_count(lower), 0)
        self.assertEqual(self._wet_count(upper), 0)
        mid = self.SPAN // 2
        self.assertAlmostEqual(lower["grid"]["basin_water"][mid][mid][0], 4000.0, delta=1.0)
        self.assertAlmostEqual(upper["grid"]["basin_water"][mid][mid][0], 0.0, delta=1.0)
        self.assertIsNot(
            lower["grid"]["basin_wet"][mid][mid],
            upper["grid"]["basin_wet"][mid][mid],
        )

        self._lay(upper, 5200.0)
        self._apply()
        self.assertAlmostEqual(lower["grid"]["basin_water"][mid][mid][0], 4000.0, delta=1.0)
        self.assertAlmostEqual(upper["grid"]["basin_water"][mid][mid][0], 5200.0, delta=1.0)
        self.assertGreater(self._wet_count(upper), 0)

        # Same rail height, different layer. The bed noise is sampled at the
        # sector floor, so the two wet surfaces are not the same field.
        self._lay(lower, 4000.0)
        self._lay(upper, 4000.0)
        self._quiet(basin_valley_noise_amplitude=72)
        self._apply()
        gap = 0.0
        span = len(lower["grid"]["height"])
        for x in range(span):
            for y in range(span):
                if lower["grid"]["basin_wet"][x][y][0] < 0.5:
                    continue
                if upper["grid"]["basin_wet"][x][y][0] < 0.5:
                    continue
                gap = max(
                    gap,
                    abs(
                        lower["grid"]["height"][x][y][0]
                        - upper["grid"]["height"][x][y][0]
                    ),
                )
        self.assertGreater(gap, 1.0)

    def test_wet_riverbed_is_not_flat(self):

        sector = self._plant(0, 0)
        self._lay(sector, 4000.0)
        self._quiet(basin_valley_noise_amplitude=72)
        self._apply()
        wet = self._wet_values(sector)
        self.assertGreaterEqual(len(wet), 3)
        self.assertGreater(max(wet) - min(wet), 8.0)

        self._quiet(basin_valley_noise_amplitude=0)
        self._apply()
        flat = self._wet_values(sector)
        self.assertGreaterEqual(len(flat), 3)
        self.assertLess(max(flat) - min(flat), 0.05)
        self.assertAlmostEqual(flat[0], 4000.0 - 16.0, delta=0.05)

    def test_linked_edge_carries_the_basin_across(self):

        left = self._plant(0, 0)
        right = self._plant(1, 0)
        left["neighbors"] = [False, right["id"], False, False]
        right["neighbors"] = [False, False, False, left["id"]]
        # Rail only on the left, up against the shared wall.
        self._lay(left, 4000.0, x0=self.SIZE - 400.0, x1=float(self.SIZE))
        self._quiet()
        self._apply()

        span = len(left["grid"]["height"])
        mid = span // 2
        spacing = self.SIZE / (span - 1)
        self.assertIs(
            left["grid"]["height"][span - 1][mid],
            right["grid"]["height"][0][mid],
        )
        self.assertIs(
            left["grid"]["basin_water"][span - 1][mid],
            right["grid"]["basin_water"][0][mid],
        )
        self.assertGreaterEqual(left["grid"]["basin_wet"][span - 1][mid][0], 0.5)
        self.assertAlmostEqual(
            right["grid"]["basin_water"][span // 2][mid][0], 4000.0, delta=1.0
        )
        shore = right["grid"]["basin_shore"][1][mid][0]
        self.assertGreater(shore, spacing * 0.5)
        self.assertLess(shore, spacing * 1.5)
        expected = 4000.0 - 16.0
        self.assertAlmostEqual(left["grid"]["height"][span - 2][mid][0], expected, delta=0.05)
        self.assertAlmostEqual(right["grid"]["height"][1][mid][0], expected, delta=0.05)

    def test_unlinked_wall_still_raises_flow(self):

        sector = self._plant(0, 0)
        self._quiet(basin_edge_amplitude=1.15, basin_edge_fade=4096)
        self._apply()
        span = len(sector["grid"]["basin_flow"])
        corner = sector["grid"]["basin_flow"][0][0][0]
        center = sector["grid"]["basin_flow"][span // 2][span // 2][0]
        self.assertGreater(corner, center + 0.2)

    def _wet_count(self, sector):

        wet = sector["grid"]["basin_wet"]
        return sum(cell[0] >= 0.5 for row in wet for cell in row)


class LowCountryAndKneeTests(unittest.TestCase):

    def _mask_settings(self, **over):

        settings = {
            "low_flow_flat": 1.05,
            "low_flow_hill": 1.40,
            "plain_height": 32.0,
        }
        settings.update(over)
        return settings

    def test_low_flow_flattens_tall_extra_and_never_lifts_low_banks(self):

        settings = self._mask_settings()
        self.assertAlmostEqual(
            basin.apply_low_country_mask(200.0, 1.05, settings), 32.0
        )
        self.assertAlmostEqual(
            basin.apply_low_country_mask(200.0, 0.4, settings), 32.0
        )
        # A bank already below the plain stays where it is.
        self.assertAlmostEqual(
            basin.apply_low_country_mask(12.0, 0.4, settings), 12.0
        )
        self.assertAlmostEqual(
            basin.apply_low_country_mask(32.0, 1.05, settings), 32.0
        )

    def test_high_flow_leaves_extra_unchanged_and_mid_flow_blends(self):

        settings = self._mask_settings()
        extra = 200.0
        self.assertAlmostEqual(
            basin.apply_low_country_mask(extra, 1.40, settings), extra
        )
        self.assertAlmostEqual(
            basin.apply_low_country_mask(extra, 2.0, settings), extra
        )
        mid_flow = 1.225
        low = (1.40 - mid_flow) / (1.40 - 1.05)
        blended = basin.apply_low_country_mask(extra, mid_flow, settings)
        expected = low * 32.0 + (1.0 - low) * extra
        self.assertAlmostEqual(blended, expected)
        self.assertGreater(blended, 32.0)
        self.assertLess(blended, extra)
        nearer_flat = basin.apply_low_country_mask(extra, 1.10, settings)
        nearer_hill = basin.apply_low_country_mask(extra, 1.30, settings)
        self.assertLess(nearer_flat, blended)
        self.assertGreater(nearer_hill, blended)

    def test_ceiling_knee_leaves_short_extra_and_compresses_tall_extra(self):

        settings = {"ceiling_knee": 0.6}
        for headroom in (100.0, 800.0, 4000.0):
            knee_h = 0.6 * headroom
            self.assertAlmostEqual(
                basin.apply_ceiling_knee(knee_h, headroom, settings), knee_h
            )
            self.assertAlmostEqual(
                basin.apply_ceiling_knee(knee_h * 0.5, headroom, settings),
                knee_h * 0.5,
            )
            tall = knee_h + 250.0
            compressed = basin.apply_ceiling_knee(tall, headroom, settings)
            rem = 0.4 * headroom
            expected = knee_h + rem * (1.0 - math.exp(-(tall - knee_h) / rem))
            self.assertAlmostEqual(compressed, expected)
            self.assertGreater(compressed, knee_h)
            self.assertLess(compressed, headroom)
            taller = basin.apply_ceiling_knee(tall + 400.0, headroom, settings)
            self.assertGreater(taller, compressed)
            self.assertLess(taller, headroom)

    def test_missing_keys_disable_both_features(self):

        settings = basin.resolve_settings({})
        extra = 180.0
        self.assertAlmostEqual(
            basin.apply_low_country_mask(extra, 0.2, settings), extra
        )
        self.assertAlmostEqual(
            basin.apply_low_country_mask(12.0, 0.2, settings), 12.0
        )
        self.assertAlmostEqual(
            basin.apply_ceiling_knee(extra, 200.0, settings), extra
        )
        self.assertAlmostEqual(
            basin.apply_ceiling_knee(extra, 4000.0, settings), extra
        )
        off_knee = basin.resolve_settings({"basin_ceiling_knee": 1.0})
        self.assertAlmostEqual(
            basin.apply_ceiling_knee(extra, 200.0, off_knee), extra
        )


class EdgeBowlAndTracksideTests(unittest.TestCase):

    def _settings(self, **over):

        settings = basin.resolve_settings(
            {
                "basin_trackside_relief": 400,
                "basin_bowl_height": 820,
                "basin_bowl_fade": 1700,
                "basin_trackside_reach": 720,
                "basin_noise_amplitude": 1.7,
                "basin_shore_blend": 320,
                "basin_low_flow_flat": 1.05,
                "basin_low_flow_hill": 1.40,
                "basin_plain_height": 32,
                "basin_ceiling_knee": 0.6,
            }
        )
        settings.update(over)
        return settings

    def test_bowl_weight_is_full_on_the_wall_and_fades_inland(self):

        settings = self._settings()
        self.assertAlmostEqual(basin.bowl_weight(0.0, 200.0, settings), 1.0)
        inland = basin.bowl_weight(1700.0, 200.0, settings)
        self.assertAlmostEqual(inland, 0.0)
        mid = basin.bowl_weight(850.0, 200.0, settings)
        self.assertGreater(mid, 0.2)
        self.assertLess(mid, 0.8)
        nearer = basin.bowl_weight(300.0, 200.0, settings)
        self.assertGreater(nearer, mid)
        # Past the track corridor the far rise turns on even inland of a wall,
        # weaker than the wall rim so a hole in a loop is not a full mesa.
        far = basin.bowl_weight(4000.0, 2600.0, settings)
        self.assertGreater(far, 0.25)
        self.assertLess(far, 0.45)
        beside = basin.bowl_weight(4000.0, 200.0, settings)
        self.assertAlmostEqual(beside, 0.0)
        wall_only = self._settings(trackside_reach=0.0)
        self.assertAlmostEqual(basin.bowl_weight(4000.0, 2600.0, wall_only), 0.0)

    def test_trackside_relief_goes_below_and_above_the_water(self):

        settings = self._settings()
        low = basin.trackside_extra(0.2, -0.4, 900.0, settings)
        high = basin.trackside_extra(1.7, 0.6, 900.0, settings)
        self.assertLess(low, 0.0)
        self.assertGreater(high, 0.0)
        self.assertGreater(high, low)
        # On the shore the fade is still closed, so the waterline stays joined.
        self.assertAlmostEqual(
            basin.trackside_extra(1.7, 0.6, 0.0, settings), 0.0
        )

    def test_low_flow_mask_still_flattens_positive_trackside_extra(self):

        settings = self._settings()
        # High grit can push a low-flow cell above the plain. The mask pulls
        # that extra back down, and a fill already below the plain stays put.
        lifted = basin.trackside_extra(0.4, 1.0, 1200.0, settings)
        self.assertLessEqual(lifted, 32.0 + 1.0e-6)
        fill = basin.trackside_extra(0.2, -1.0, 1200.0, settings)
        self.assertLess(fill, 0.0)

    def test_bowl_overrides_trackside_on_the_rim_and_passes_the_knee(self):

        settings = self._settings()
        rim = basin.free_dry_extra(900.0, 200.0, 0.0, 0.2, 0.0, settings)
        self.assertGreater(rim, 300.0)
        inland = basin.free_dry_extra(900.0, 200.0, 4000.0, 0.2, -0.4, settings)
        self.assertLess(inland, 0.0)
        compressed = basin.apply_ceiling_knee(rim, 400.0, settings)
        self.assertLess(compressed, 400.0)
        self.assertGreater(compressed, 0.6 * 400.0)
        # Negative extra is already under the knee and stays a fill.
        self.assertAlmostEqual(
            basin.apply_ceiling_knee(-80.0, 400.0, settings), -80.0
        )

    def test_missing_keys_keep_the_shore_rise(self):

        settings = basin.resolve_settings({})
        self.assertFalse(basin.free_terrain_enabled(settings))
        extra = basin._dry_extra(800.0, 1.2, 0.5, settings)
        self.assertGreater(extra, 0.0)
        live = self._settings()
        self.assertTrue(basin.free_terrain_enabled(live))


class EdgeBowlSectorTests(unittest.TestCase):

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

    def _plant(self):

        before = set(sectors.Sectors)
        sectors.new_sector(0, 0, 0, 16000)
        created = set(sectors.Sectors) - before
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        y = self.SIZE / 2.0
        points = []
        x = 0.0
        while x <= float(self.SIZE) + 1.0e-6:
            points.append((x, float(y), 4000.0))
            x += 80.0
        data["points"] = points
        sectors.build_kdtree_for_sector(data)
        return data

    def test_rim_sits_above_the_rail_and_trackside_can_drop_below_water(self):

        sector = self._plant()
        self.terrain.update(
            {
                "basin_rounds": 0,
                "basin_seed_radius": 200,
                "basin_water_blur": 0,
                "basin_mask_blur": 0,
                "basin_valley_noise_amplitude": 72,
                "basin_edge_amplitude": 0,
                "basin_trackside_relief": 400,
                "basin_bowl_height": 820,
                "basin_bowl_fade": 700,
                "basin_trackside_reach": 0,
                "basin_ceiling_knee": 0.6,
                "seed": 2,
            }
        )
        heightmap.generate_sector_heightmaps()
        sectors.merge_edges()
        basin.apply(self.terrain)

        span = len(sector["grid"]["height"])
        mid = span // 2
        water = 4000.0 - 16.0
        corner = sector["grid"]["height"][0][0][0]
        self.assertGreater(corner, 4000.0)
        # A dry node beside the rail, inland of the short sector's walls.
        beside = None
        for y in range(span):
            if sector["grid"]["basin_wet"][mid][y][0] >= 0.5:
                continue
            shore = sector["grid"]["basin_shore"][mid][y][0]
            if shore < 200.0:
                continue
            beside = sector["grid"]["height"][mid][y][0]
            break
        self.assertIsNotNone(beside)
        heights = [
            sector["grid"]["height"][x][y][0]
            for x in range(span)
            for y in range(span)
            if sector["grid"]["basin_wet"][x][y][0] < 0.5
        ]
        self.assertTrue(any(value < 4000.0 for value in heights))
        self.assertGreater(max(heights) - min(heights), 80.0)


class ShoreFadeAndRimTests(unittest.TestCase):

    def _settings(self, **over):

        settings = basin.resolve_settings(
            {
                "basin_shore_blend": 320,
                "basin_slope_min_deg": 5,
                "basin_slope_max_deg": 5,
                "basin_slope_run": 1280,
                "basin_flow_height": 640,
                "basin_low_flow_flat": 1.05,
                "basin_low_flow_hill": 1.40,
                "basin_plain_height": 32,
                "basin_rim_height": 280,
                "basin_rim_fade": 3200,
                "basin_ceiling_knee": 0.6,
            }
        )
        settings.update(over)
        return settings

    def test_shore_fade_delays_the_immediate_climb(self):

        settings = self._settings(rim_height=0.0, rim_fade=0.0)
        near = 80.0
        fade = basin.shore_fade(near, settings)
        rise = basin.rise_from_shore(near, 0.0, settings)
        extra = basin._dry_extra(near, 1.6, 0.0, settings)
        self.assertGreater(fade, 0.0)
        self.assertLess(fade, 0.4)
        self.assertGreater(rise, 4.0)
        # High flow still hills, but the climb and the hill both wait on the fade.
        self.assertAlmostEqual(extra, fade * (rise + 1.6 * 640.0))
        self.assertLess(extra, rise + 1.6 * 640.0)
        far = basin._dry_extra(4000.0, 1.6, 0.0, settings)
        far_rise = basin.rise_from_shore(4000.0, 0.0, settings)
        self.assertAlmostEqual(far, far_rise + 1.6 * 640.0, delta=2.0)

    def test_low_flow_near_shore_can_sit_on_the_plain_or_a_dip(self):

        settings = self._settings(rim_height=0.0, rim_fade=0.0)
        extra = basin._dry_extra(120.0, 0.4, 0.0, settings)
        self.assertLessEqual(extra, 32.0)
        water = 1000.0 - 16.0
        height = basin.height_from_samples(water, 120.0, 0.0, 0.4, 0.0, settings)
        self.assertLessEqual(height, water + 32.0)
        # Valley noise is applied later; a wet cell stays on the water line.
        wet = basin.height_from_samples(water, 0.0, 1.0, 0.4, 0.0, settings)
        self.assertAlmostEqual(wet, water)

    def test_rim_lifts_the_wall_and_leaves_the_interior(self):

        settings = self._settings()
        self.assertAlmostEqual(basin.rim_lift(0.0, settings), 280.0)
        self.assertAlmostEqual(basin.rim_lift(1600.0, settings), 140.0)
        self.assertAlmostEqual(basin.rim_lift(3200.0, settings), 0.0)
        self.assertAlmostEqual(basin.rim_lift(8000.0, settings), 0.0)
        self.assertAlmostEqual(basin.rim_lift(float("inf"), settings), 0.0)
        inland = basin._dry_extra(200.0, 0.4, 0.0, settings, edge_dist=8000.0)
        wall = basin._dry_extra(200.0, 0.4, 0.0, settings, edge_dist=0.0)
        self.assertAlmostEqual(wall, inland + 280.0)
        # Low-country still flattens the inland extra; the rim is added after.
        self.assertLessEqual(inland, 32.0)

    def test_rim_respects_the_ceiling_knee_and_missing_keys_stay_off(self):

        settings = self._settings()
        extra = basin._dry_extra(200.0, 0.4, 0.0, settings, edge_dist=0.0)
        headroom = 200.0
        kneed = basin.apply_ceiling_knee(extra, headroom, settings)
        self.assertLess(kneed, headroom)
        self.assertGreater(kneed, 0.6 * headroom)
        off = basin.resolve_settings({})
        self.assertAlmostEqual(basin.rim_lift(0.0, off), 0.0)
        plain = basin._dry_extra(200.0, 1.6, 0.0, off, edge_dist=0.0)
        bare = basin._dry_extra(200.0, 1.6, 0.0, off)
        self.assertAlmostEqual(plain, bare)

    def test_unlinked_wall_height_sits_above_the_interior_plain(self):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        saved = {
            "sector_real_size": cfg.CFG["sector_real_size"],
            "noise_grid_per_sector": cfg.CFG["noise_grid_per_sector"],
            "sector_minimum_height": cfg.CFG["sector_minimum_height"],
        }
        terrain_block = terrain.get()
        saved_terrain = dict(terrain_block)
        try:
            cfg.CFG["sector_real_size"] = 2400
            cfg.CFG["noise_grid_per_sector"] = 9
            cfg.CFG["sector_minimum_height"] = 16
            before = set(sectors.Sectors)
            sectors.new_sector(0, 0, 0, 16000)
            sector = sectors.Sectors[(set(sectors.Sectors) - before).pop()]
            sector["neighbors"] = [False, False, False, False]
            sector["points"] = []
            y = 1200.0
            points = []
            x = 0.0
            while x <= 2400.0 + 1.0e-6:
                points.append((x, y, 4000.0))
                x += 80.0
            sector["points"] = points
            sectors.build_kdtree_for_sector(sector)
            terrain_block.update(
                {
                    "basin_rounds": 0,
                    "basin_seed_radius": 200,
                    "basin_water_blur": 0,
                    "basin_mask_blur": 0,
                    "basin_slope_min_deg": 5,
                    "basin_slope_max_deg": 5,
                    "basin_flow_height": 0,
                    "basin_noise_amplitude": 0,
                    "basin_edge_amplitude": 0,
                    "basin_valley_noise_amplitude": 0,
                    "basin_low_flow_flat": 1.05,
                    "basin_low_flow_hill": 1.40,
                    "basin_plain_height": 32,
                    "basin_rim_height": 280,
                    "basin_rim_fade": 3200,
                    "basin_trackside_relief": 0,
                    "basin_bowl_height": 0,
                    "basin_bowl_fade": 0,
                    "basin_trackside_reach": 0,
                    "basin_ceiling_knee": 0.6,
                    "basin_floodplain_depth": 0,
                    "seed": 2,
                }
            )
            heightmap.generate_sector_heightmaps()
            sectors.merge_edges()
            basin.apply(terrain_block)
            span = len(sector["grid"]["height"])
            mid = span // 2
            wall = sector["grid"]["height"][0][0][0]
            # Inland of the rail, still well inside the sector.
            inland = sector["grid"]["height"][mid][mid][0]
            self.assertGreater(wall, inland + 40.0)
            self.assertGreater(wall, 4000.0)
        finally:
            terrain_block.clear()
            terrain_block.update(saved_terrain)
            cfg.CFG.update(saved)
            sectors.Sectors.clear()
            sectors.sector_lookup_grid.clear()
            basin.last_debug = None


class FloodplainDepthTests(unittest.TestCase):

    def _settings(self, **over):

        settings = {
            "low_flow_flat": 1.05,
            "low_flow_hill": 1.40,
            "plain_height": 32.0,
            "floodplain_depth": 180.0,
        }
        settings.update(over)
        return settings

    def test_low_flow_drops_the_water_line_and_high_flow_keeps_it(self):

        settings = self._settings()
        water = 4000.0
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 1.05, settings), water - 180.0
        )
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 0.4, settings), water - 180.0
        )
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 1.40, settings), water
        )
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 2.2, settings), water
        )

    def test_mid_flow_blends_the_drop_and_zero_depth_is_off(self):

        settings = self._settings()
        water = 2500.0
        mid_flow = 1.225
        low = (1.40 - mid_flow) / (1.40 - 1.05)
        dropped = basin.apply_floodplain_depth(water, mid_flow, settings)
        self.assertAlmostEqual(dropped, water - 180.0 * low)
        self.assertLess(dropped, water)
        self.assertGreater(dropped, water - 180.0)
        nearer_flat = basin.apply_floodplain_depth(water, 1.10, settings)
        nearer_hill = basin.apply_floodplain_depth(water, 1.30, settings)
        self.assertLess(nearer_flat, dropped)
        self.assertGreater(nearer_hill, dropped)
        off = self._settings(floodplain_depth=0.0)
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 0.2, off), water
        )
        missing = basin.resolve_settings({})
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 0.2, missing), water
        )
        mask_off = basin.resolve_settings({"basin_floodplain_depth": 180})
        self.assertAlmostEqual(
            basin.apply_floodplain_depth(water, 0.2, mask_off), water
        )


class FloodplainSectorTests(unittest.TestCase):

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

    def _plant(self, x, y, floor=0, ceiling=16000):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        return data

    def _lay(self, sector, z):

        points = []
        x = 0.0
        y = self.SIZE / 2.0
        while x <= float(self.SIZE) + 1.0e-6:
            points.append((x, float(y), float(z)))
            x += 80.0
        sector["points"] = points
        sectors.build_kdtree_for_sector(sector)

    def _quiet(self, **over):

        self.terrain.update(
            {
                "basin_rounds": 0,
                "basin_seed_radius": 600,
                "basin_water_blur": 0,
                "basin_mask_blur": 0,
                "basin_slope_min_deg": 0,
                "basin_slope_max_deg": 0,
                "basin_flow_height": 0,
                "basin_noise_amplitude": 0,
                "basin_edge_amplitude": 0,
                "basin_valley_noise_amplitude": 0,
                "basin_low_flow_flat": 1.05,
                "basin_low_flow_hill": 1.40,
                "basin_plain_height": 32.0,
                "basin_ceiling_knee": 0.6,
                "basin_floodplain_depth": 180.0,
                "basin_rim_height": 0,
                "basin_rim_fade": 0,
                "basin_trackside_relief": 0,
                "basin_bowl_height": 0,
                "basin_bowl_fade": 0,
                "basin_trackside_reach": 0,
                "seed": 2,
            }
        )
        self.terrain.update(over)

    def test_low_flow_floodplain_sits_below_the_rail(self):

        sector = self._plant(0, 0)
        self._lay(sector, 4000.0)
        self._quiet()
        heightmap.generate_sector_heightmaps()
        sectors.merge_edges()
        basin.apply(self.terrain)
        mid = self.SPAN // 2
        wet_height = sector["grid"]["height"][mid][mid][0]
        # Quiet flow is 0, so the floodplain takes the full drop. The wet
        # bed is the dropped water line, well below the rail.
        self.assertAlmostEqual(wet_height, 4000.0 - 16.0 - 180.0, delta=0.05)
        self.assertLess(wet_height, 4000.0 - 24.0)
        # basin_water stays the rail table. The drop is a height-stage step.
        self.assertAlmostEqual(
            sector["grid"]["basin_water"][mid][mid][0], 4000.0, delta=1.0
        )

    def test_high_flow_wall_stays_above_the_dropped_floodplain(self):

        sector = self._plant(0, 0)
        self._lay(sector, 4000.0)
        # Land noise is off, so flow is only the unlinked-wall rise. An
        # amplitude past the hill threshold keeps the wall on the old water
        # line, while the interior stays a full floodplain.
        self._quiet(
            basin_edge_amplitude=2.0,
            basin_edge_fade=800,
            basin_flow_height=640,
            basin_floodplain_depth=180.0,
        )
        heightmap.generate_sector_heightmaps()
        sectors.merge_edges()
        basin.apply(self.terrain)
        span = len(sector["grid"]["height"])
        mid = span // 2
        interior = sector["grid"]["height"][mid][mid][0]
        corner = sector["grid"]["height"][0][0][0]
        self.assertLess(interior, 4000.0 - 24.0)
        self.assertGreater(corner, 4000.0)
        self.assertGreater(corner, interior + 180.0)
        self.assertGreaterEqual(sector["grid"]["basin_flow"][0][0][0], 1.40)
        self.assertLess(sector["grid"]["basin_flow"][mid][mid][0], 1.05)


if __name__ == "__main__":
    unittest.main()
