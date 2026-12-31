"""Scatter placement and the in-tree Perlin field.

Scatter is a seeded density of (x, y, z). Full sky walls get more trees and
keep each model's box off the wall. Partial walls are not part of that.
Perlin replaces the `noise` package: same call, deterministic from `base`.
"""

import math
import os
import random
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, compile, heightmap, perlin, sectors, terrain, vmfpy

SIZE = 2400


class PerlinTests(unittest.TestCase):

    def test_same_base_is_the_same_field_and_a_scalar_matches_the_array(self):

        a = perlin.pnoise3(0.2, -0.4, 0.7, octaves=2, base=3)
        b = perlin.pnoise3(0.2, -0.4, 0.7, octaves=2, base=3)
        other = perlin.pnoise3(0.2, -0.4, 0.7, octaves=2, base=4)
        self.assertEqual(a, b)
        self.assertNotEqual(a, other)

        xs = [0.0, 0.2, 1.3]
        ys = [-0.4, 0.5, 2.0]
        zs = [0.7, 0.1, -1.0]
        grid = perlin.pnoise3(xs, ys, zs, octaves=3, persistence=0.5, lacunarity=2.0, base=9)
        for index in range(3):
            self.assertEqual(
                float(grid[index]),
                perlin.pnoise3(xs[index], ys[index], zs[index], octaves=3, base=9),
            )

    def test_range_is_near_zero_and_a_step_is_continuous(self):

        values = [
            perlin.pnoise3(x * 0.17, y * 0.13, 0.2, octaves=1, base=1)
            for x in range(-8, 9)
            for y in range(-8, 9)
        ]
        self.assertGreater(max(values), 0.2)
        self.assertLess(min(values), -0.2)
        self.assertLess(abs(sum(values) / len(values)), 0.25)
        for value in values:
            self.assertLess(abs(value), 1.25)

        left = perlin.pnoise3(1.0, 1.0, 1.0, base=2)
        right = perlin.pnoise3(1.001, 1.0, 1.0, base=2)
        self.assertLess(abs(left - right), 0.02)

    def test_an_extra_octave_moves_the_value_and_stays_bounded(self):

        one = perlin.pnoise3(0.4, 0.6, 0.1, octaves=1, base=5)
        two = perlin.pnoise3(0.4, 0.6, 0.1, octaves=2, persistence=0.5, base=5)
        self.assertNotEqual(one, two)
        samples = [
            perlin.pnoise3(i * 0.3, 0.2, -0.4, octaves=4, persistence=0.5, base=5)
            for i in range(20)
        ]
        self.assertTrue(all(abs(sample) < 2.0 for sample in samples))


class ScatterTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Entities.clear()
        self.terrain = terrain.get()
        self._saved = dict(self.terrain)
        self._saved_models = {
            path: dict(model) for path, model in terrain.biome()["models"].items()
        }
        self._saved_size = cfg.CFG["sector_real_size"]
        self._saved_span = cfg.CFG["noise_grid_per_sector"]
        cfg.CFG["sector_real_size"] = SIZE
        cfg.CFG["noise_grid_per_sector"] = 5
        self.terrain.update(
            {
                "seed": 7,
                "maximum_models_per_1kx1k": 40,
                "density_edge_multiplier": 6,
                "density_edge_width": 600,
                "density_edge_cutoff": 0,
                "wall_clearance": 64,
                "tree_hard_distance": 128,
                "tree_fade_distance": 128,
                "detail_amplitude": 0,
                "terrace_distance": 0,
                "height_terrain_minimum_to_floor": 0,
                "height_terrain_minimum_to_ceiling": 0,
            }
        )

    def tearDown(self):

        self.terrain.clear()
        self.terrain.update(self._saved)
        models = terrain.biome()["models"]
        models.clear()
        models.update(self._saved_models)
        cfg.CFG["sector_real_size"] = self._saved_size
        cfg.CFG["noise_grid_per_sector"] = self._saved_span
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Entities.clear()

    def _sector(self, x, y, floor=0, ceiling=4000):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        data = sectors.Sectors[(set(sectors.Sectors) - before).pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        return data

    def _one_model(self, wall=80, track=80, base=20, weight=1):

        models = terrain.biome()["models"]
        models.clear()
        models["models/test/tree.mdl"] = {
            "weight": weight,
            "clearance_from_full_sector_walls": wall,
            "clearance_from_track": track,
            "base_radius": base,
            "steepness": 999,
            "grouping": "tree",
        }

    def _flat_heights(self):

        heightmap.generate_sector_heightmaps()

    def _props(self):

        return [entity for entity in vmfpy.Entities if isinstance(entity, dict)]

    def test_full_wall_keeps_the_box_inside_and_props_keep_their_spacing(self):

        # East side is a real neighbor, so that edge is not a sky wall.
        # The other three are. Wall clearance is 80 plus the 16-unit sky
        # brush. Spacing uses the smaller base_radius of 20.
        west = self._sector(0, 0)
        east = self._sector(1, 0)
        west["neighbors"][1] = east["id"]
        east["neighbors"][3] = west["id"]
        self._one_model(wall=80, track=80, base=20)
        self._flat_heights()
        compile.scatter_placables()
        props = [prop for prop in self._props() if prop["sector_id"] == west["id"]]
        self.assertGreater(len(props), 5)
        need = 80 + 16
        positions = []
        for prop in props:
            x, y, _z = prop["pos"]
            positions.append((x, y))
            self.assertGreaterEqual(x - 0, need)
            self.assertGreaterEqual(y - 0, need)
            self.assertGreaterEqual(SIZE - y, need)
            # The shared east edge is not a full wall, so it is not inset.
            self.assertLess(x, SIZE)
        for i, a in enumerate(positions):
            for b in positions[i + 1 :]:
                self.assertGreaterEqual(math.hypot(a[0] - b[0], a[1] - b[1]), 20)
        self.assertEqual(len(positions), len(set(positions)))

        vmfpy.Entities.clear()
        compile.scatter_placables()
        again = [
            prop["pos"]
            for prop in self._props()
            if prop["sector_id"] == west["id"]
        ]
        self.assertEqual(again, [prop["pos"] for prop in props])

    def test_density_boosts_a_full_wall_and_ignores_a_partial_one(self):

        sector = self._sector(0, 0)
        sector["neighbors"] = ["north-id", False, False, False]
        center = compile.density_at(SIZE * 0.5, SIZE * 0.5, 0, sector)
        near_full = compile.density_at(SIZE - 200, SIZE * 0.5, 0, sector)
        in_cutoff = compile.density_at(SIZE - 10, SIZE * 0.5, 0, sector)
        near_partial = compile.density_at(SIZE * 0.5, SIZE - 200, 0, sector)
        self.terrain["density_edge_cutoff"] = 80
        in_cutoff = compile.density_at(SIZE - 10, SIZE * 0.5, 0, sector)
        self.assertAlmostEqual(center, 1.0)
        self.assertGreater(near_full, center + 1.0)
        self.assertEqual(in_cutoff, 0.0)
        self.assertAlmostEqual(near_partial, 1.0)

    def test_a_fractional_sector_is_not_rounded_down_to_nothing(self):

        # 200-unit sector with no sky walls. 40 trees per 1k square is 1.6
        # expected. Over many seeds the mean stays near 1.6, not 1 or 0.
        cfg.CFG["sector_real_size"] = 200
        self.terrain["maximum_models_per_1kx1k"] = 40
        self.terrain["density_edge_multiplier"] = 0
        self.terrain["density_edge_width"] = 0
        self.terrain["density_edge_cutoff"] = 0
        self._one_model(wall=1, track=1, base=1)
        counts = []
        for seed in range(40):
            self.terrain["seed"] = seed
            sectors.Sectors.clear()
            sectors.sector_lookup_grid.clear()
            vmfpy.Entities.clear()
            sector = self._sector(0, 0)
            sector["neighbors"] = ["n", "e", "s", "w"]
            self._flat_heights()
            compile.scatter_placables()
            counts.append(len(self._props()))
        mean = sum(counts) / len(counts)
        self.assertGreater(mean, 1.1)
        self.assertLess(mean, 2.2)
        self.assertGreater(max(counts), 1)

    def test_full_wall_rejects_inside_clearance_from_full_sector_walls(self):

        # No bounds, hull, or bbox. The wall clearance is the per-model
        # clearance_from_full_sector_walls, not base_radius or track clearance.
        sector = self._sector(0, 0)
        model = {
            "clearance_from_full_sector_walls": 200,
            "clearance_from_track": 40,
            "base_radius": 40,
        }
        clearance = compile._horizontal_extent(model, self.terrain)
        self.assertEqual(clearance, 200)
        need = 200 + 16
        mid = SIZE * 0.5
        self.assertFalse(compile._clears_full_walls(need - 1, mid, sector, clearance))
        self.assertFalse(compile._clears_full_walls(mid, need - 1, sector, clearance))
        self.assertFalse(compile._clears_full_walls(SIZE - (need - 1), mid, sector, clearance))
        self.assertFalse(compile._clears_full_walls(mid, SIZE - (need - 1), sector, clearance))
        self.assertTrue(compile._clears_full_walls(need, mid, sector, clearance))
        self.assertTrue(compile._clears_full_walls(mid, need, sector, clearance))
        # A linked side is a partial wall. The same inset is not required.
        sector["neighbors"][1] = "east-id"
        self.assertTrue(compile._clears_full_walls(SIZE - 10, mid, sector, clearance))
        # A missing per-model key falls back to the terrain wall_clearance.
        self.assertEqual(
            compile._horizontal_extent({"base_radius": 40}, self.terrain),
            64,
        )

    def test_open_diagonal_keeps_the_canopy_and_boosts_the_corner(self):

        inner = self._sector(0, 1)
        east = self._sector(1, 1)
        south = self._sector(0, 0)
        inner["neighbors"] = [False, east["id"], south["id"], False]
        east["neighbors"] = [False, False, False, inner["id"]]
        south["neighbors"] = [inner["id"], False, False, False]
        clearance = 80
        need = clearance + 16
        corner_x = float(SIZE)
        corner_y = float(SIZE)
        self.assertFalse(
            compile._clears_full_walls(
                corner_x - (need - 1), corner_y + (need - 1), inner, clearance
            )
        )
        self.assertTrue(
            compile._clears_full_walls(
                corner_x - need, corner_y + need, inner, clearance
            )
        )
        # Linked diagonal: the same corner is interior and stays open.
        diag = self._sector(1, 0)
        inner["neighbors"] = [False, east["id"], south["id"], False]
        east["neighbors"] = [False, False, diag["id"], inner["id"]]
        south["neighbors"] = [inner["id"], diag["id"], False, False]
        diag["neighbors"] = [east["id"], False, False, south["id"]]
        self.assertTrue(
            compile._clears_full_walls(
                corner_x - (need - 1), corner_y + (need - 1), inner, clearance
            )
        )

        inner["neighbors"] = [False, east["id"], south["id"], False]
        east["neighbors"] = [False, False, False, inner["id"]]
        south["neighbors"] = [inner["id"], False, False, False]
        self.terrain["density_edge_cutoff"] = 80
        self.terrain["density_edge_width"] = 600
        self.terrain["density_edge_multiplier"] = 6
        inside = compile.density_at(corner_x - 800, corner_y + 800, 0, inner)
        near = compile.density_at(corner_x - 120, corner_y + 120, 0, inner)
        cutoff = compile.density_at(corner_x - 20, corner_y + 20, 0, inner)
        self.assertAlmostEqual(inside, 1.0)
        self.assertGreater(near, inside + 1.0)
        self.assertEqual(cutoff, 0.0)

    def test_spacing_follows_base_radius(self):

        # Wall and track clearances stay large. Two props may sit closer
        # than those values, but not closer than base_radius. The larger of
        # the two stumps is the gap, same comparison as before.
        self.terrain["maximum_models_per_1kx1k"] = 400
        self.terrain["density_edge_multiplier"] = 0
        self.terrain["density_edge_width"] = 0
        sector = self._sector(0, 0)
        sector["neighbors"] = ["n", "e", "s", "w"]
        self._one_model(wall=400, track=400, base=40)
        self._flat_heights()
        compile.scatter_placables()
        positions = [prop["pos"][:2] for prop in self._props()]
        self.assertGreater(len(positions), 8)
        closest = None
        for i, a in enumerate(positions):
            for b in positions[i + 1 :]:
                gap = math.hypot(a[0] - b[0], a[1] - b[1])
                self.assertGreaterEqual(gap, 40)
                closest = gap if closest is None else min(closest, gap)
        self.assertIsNotNone(closest)
        self.assertLess(closest, 400)

        spacing = compile._Spacing()
        spacing.add(0.0, 0.0, 40.0)
        # The gap is the larger of the two base_radius values.
        self.assertTrue(spacing.blocks(30.0, 0.0, 20.0))
        self.assertFalse(spacing.blocks(50.0, 0.0, 20.0))

    def test_wall_and_track_clearances_act_independently(self):

        sector = self._sector(0, 0)
        mid = SIZE * 0.5
        sector["points"] = [(float(x), mid, 0.0) for x in range(0, SIZE + 1, 16)]
        sectors.build_kdtree_for_sector(sector)
        rng = random.Random(1)
        hard = float(self.terrain["tree_hard_distance"])

        wide_wall = {
            "clearance_from_full_sector_walls": 200,
            "clearance_from_track": 20,
            "base_radius": 20,
        }
        self.assertEqual(compile._horizontal_extent(wide_wall, self.terrain), 200)
        self.assertFalse(compile._clears_full_walls(200, mid, sector, 200))
        self.assertTrue(compile._clears_full_walls(216, mid, sector, 200))
        # Track keep-out is clearance_from_track plus tree_hard_distance.
        self.assertTrue(
            compile._track_blocks(mid, mid + 20 + hard, wide_wall, sector, self.terrain, rng)
        )
        self.assertFalse(
            compile._track_blocks(
                mid, mid + 20 + hard + 1, wide_wall, sector, self.terrain, rng
            )
        )

        wide_track = {
            "clearance_from_full_sector_walls": 20,
            "clearance_from_track": 200,
            "base_radius": 20,
        }
        self.assertEqual(compile._horizontal_extent(wide_track, self.terrain), 20)
        self.assertTrue(compile._clears_full_walls(36, 36, sector, 20))
        self.assertFalse(compile._clears_full_walls(35, 36, sector, 20))
        self.assertTrue(
            compile._track_blocks(mid, mid + 200 + hard, wide_track, sector, self.terrain, rng)
        )
        self.assertFalse(
            compile._track_blocks(
                mid, mid + 200 + hard + 1, wide_track, sector, self.terrain, rng
            )
        )

        # Scatter: a large wall clearance does not push props off the track
        # by that same amount, and a large track clearance does not push
        # them off the wall by that same amount.
        self.terrain["maximum_models_per_1kx1k"] = 400
        self.terrain["density_edge_multiplier"] = 0
        self.terrain["density_edge_width"] = 0
        self.terrain["tree_fade_distance"] = 128

        def scatter_with(wall, track):
            sectors.Sectors.clear()
            sectors.sector_lookup_grid.clear()
            vmfpy.Entities.clear()
            data = self._sector(0, 0)
            data["points"] = [(float(x), mid, 0.0) for x in range(0, SIZE + 1, 16)]
            sectors.build_kdtree_for_sector(data)
            self._one_model(wall=wall, track=track, base=20)
            self._flat_heights()
            compile.scatter_placables()
            return [prop["pos"][:2] for prop in self._props()]

        wall_heavy = scatter_with(200, 20)
        self.assertGreater(len(wall_heavy), 5)
        wall_need = 200 + 16
        track_need = 20 + hard
        nearest_track = None
        for x, y in wall_heavy:
            self.assertGreaterEqual(x, wall_need)
            self.assertGreaterEqual(y, wall_need)
            self.assertGreaterEqual(SIZE - x, wall_need)
            self.assertGreaterEqual(SIZE - y, wall_need)
            dist = abs(y - mid)
            self.assertGreater(dist, track_need)
            nearest_track = dist if nearest_track is None else min(nearest_track, dist)
        self.assertLess(nearest_track, wall_need)

        track_heavy = scatter_with(20, 200)
        self.assertGreater(len(track_heavy), 5)
        wall_need = 20 + 16
        track_need = 200 + hard
        nearest_wall = None
        for x, y in track_heavy:
            dist_track = abs(y - mid)
            self.assertGreater(dist_track, track_need)
            edge = min(x, y, SIZE - x, SIZE - y)
            self.assertGreaterEqual(edge, wall_need)
            nearest_wall = edge if nearest_wall is None else min(nearest_wall, edge)
        self.assertLess(nearest_wall, track_need)
