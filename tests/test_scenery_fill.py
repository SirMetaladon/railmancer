"""Scenery-sector flood-fill on a synthetic grid.

No map is built. Fitted columns are planted with new_sector, then
fill_scenery and drop_unlinked_scenery are called directly.
"""

import os
import sys
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, sectors
from railmancer.build_sheds import find_slots

# Heights build_fit gives a rail at z=0, and the stacked pair for z=0
# beside z=1800. Stored floors are those units / 16.
LOW_FLOOR = -304
LOW_CEILING = 4896
STACK_LOW_CEILING = 1456
STACK_HIGH_FLOOR = 1488
STACK_HIGH_CEILING = 6688


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


class SceneryFillTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        self._saved = {
            key: cfg.CFG[key]
            for key in (
                "sector_scenery_manhattan",
                "sector_scenery_neighbors",
                "sector_minimum_height",
                "sector_connection_maximum_cliff",
                "sectors_per_map",
            )
        }
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        cfg.CFG["sector_minimum_height"] = 1200
        cfg.CFG["sector_connection_maximum_cliff"] = 2000

    def tearDown(self):

        cfg.CFG.update(self._saved)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()

    def _plant(self, x, y, floor, ceiling):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        return sectors.Sectors[created.pop()]

    def _column_ids(self, x, y):

        return list(sectors.sector_lookup_grid.get(f"{x}x{y}", ()))

    def _fill_link_drop(self, spawn_box=None):

        added = _quiet(sectors.fill_scenery, spawn_box=spawn_box)
        _quiet(sectors.link)
        dropped = _quiet(sectors.drop_unlinked_scenery)
        return added, dropped

    def test_config_defaults(self):

        self.assertEqual(cfg.get("sector_scenery_manhattan"), 1)
        self.assertEqual(cfg.get("sector_scenery_neighbors"), 3)

    def test_both_knobs_off_matches_fitted_map(self):

        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        before = dict(sectors.sector_lookup_grid)
        cfg.CFG["sector_scenery_manhattan"] = 0
        cfg.CFG["sector_scenery_neighbors"] = 0
        added, dropped = self._fill_link_drop()
        self.assertEqual(added, 0)
        self.assertEqual(dropped, 0)
        self.assertEqual(sectors.sector_lookup_grid, before)
        self.assertEqual(len(sectors.Sectors), 1)

    def test_manhattan_default_fills_adjacent_empty_column(self):

        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        added, dropped = self._fill_link_drop()
        self.assertGreater(added, 0)
        self.assertEqual(dropped, 0)
        self.assertTrue(self._column_ids(1, 0))
        self.assertTrue(self._column_ids(0, 1))
        self.assertFalse(self._column_ids(1, 1), "manhattan 1 must not fill a diagonal")
        filled = sectors.Sectors[self._column_ids(1, 0)[0]]
        self.assertEqual(filled["floor"] * 16, LOW_FLOOR)
        self.assertEqual(filled["floor"] * 16 % 16, 0)
        self.assertEqual(filled["ceiling"] * 16 % 16, 0)
        self.assertGreaterEqual(
            (filled["ceiling"] - filled["floor"]) * 16,
            cfg.get("sector_minimum_height"),
        )
        self.assertTrue(any(filled["neighbors"]))

    def test_single_pass_does_not_count_newly_filled_columns(self):

        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        self._fill_link_drop()
        self.assertTrue(self._column_ids(1, 0))
        self.assertFalse(
            self._column_ids(2, 0),
            "a newly filled column must not seed a second ring",
        )

    def test_neighbor_count_fills_a_hole_when_manhattan_is_off(self):

        for x, y in ((0, 0), (2, 0), (1, 1), (1, -1)):
            self._plant(x, y, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 0
        cfg.CFG["sector_scenery_neighbors"] = 3
        added, dropped = self._fill_link_drop()
        self.assertGreaterEqual(added, 1)
        self.assertEqual(dropped, 0)
        self.assertTrue(self._column_ids(1, 0), "hole with four neighbors should fill")
        self.assertFalse(
            self._column_ids(0, 1),
            "a side column with fewer than three neighbors stays empty",
        )

    def test_either_knob_is_enough(self):

        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 4
        added, _dropped = self._fill_link_drop()
        self.assertGreater(added, 0)
        self.assertTrue(self._column_ids(1, 0))

    def test_stacked_neighbors_make_one_scenery_sector_per_band(self):

        self._plant(0, 0, LOW_FLOOR, STACK_LOW_CEILING)
        self._plant(0, 0, STACK_HIGH_FLOOR, STACK_HIGH_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        added, dropped = self._fill_link_drop()
        self.assertEqual(dropped, 0)
        stacked = [
            sectors.Sectors[sector_id] for sector_id in self._column_ids(1, 0)
        ]
        self.assertEqual(len(stacked), 2, "one scenery sector per elevation band")
        stacked.sort(key=lambda sector: sector["floor"])
        lower, upper = stacked
        self.assertEqual(lower["floor"] * 16, LOW_FLOOR)
        self.assertEqual(lower["ceiling"] * 16, STACK_LOW_CEILING)
        self.assertEqual(upper["floor"] * 16, STACK_HIGH_FLOOR)
        self.assertEqual(upper["ceiling"] * 16, STACK_HIGH_CEILING)
        self.assertLessEqual(
            lower["ceiling"] * 16,
            upper["floor"] * 16 - 32,
        )
        self.assertGreaterEqual(
            (lower["ceiling"] - lower["floor"]) * 16,
            cfg.get("sector_minimum_height"),
        )
        self.assertGreaterEqual(
            (upper["ceiling"] - upper["floor"]) * 16,
            cfg.get("sector_minimum_height"),
        )
        self.assertTrue(any(lower["neighbors"]))
        self.assertTrue(any(upper["neighbors"]))
        self.assertGreaterEqual(added, 2)

    def test_does_not_fill_a_level_that_already_has_a_sector(self):

        planted = self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        neighbor = self._plant(1, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        self._fill_link_drop()
        self.assertEqual(self._column_ids(0, 0), [planted["id"]])
        self.assertEqual(self._column_ids(1, 0), [neighbor["id"]])

    def test_fills_free_space_below_a_sector_in_an_occupied_column(self):

        neighbor = self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        high = self._plant(1, 0, 6000, 11200)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        added, dropped = self._fill_link_drop()
        self.assertEqual(dropped, 0)
        self.assertGreaterEqual(added, 1)
        self.assertEqual(high["floor"] * 16, 6000)
        self.assertEqual(high["ceiling"] * 16, 11200)
        filled = [
            sectors.Sectors[sector_id]
            for sector_id in self._column_ids(1, 0)
            if sector_id != high["id"]
        ]
        self.assertEqual(len(filled), 1)
        scenery = filled[0]
        self.assertEqual(scenery["floor"] * 16, LOW_FLOOR)
        self.assertLessEqual(scenery["ceiling"] * 16, 6000 - 32)
        self.assertGreaterEqual(
            (scenery["ceiling"] - scenery["floor"]) * 16,
            cfg.get("sector_minimum_height"),
        )
        self.assertTrue(sectors.sectors_are_connected(scenery, neighbor))
        self.assertTrue(any(scenery["neighbors"]))
        self.assertEqual(scenery["floor"] * 16 % 16, 0)
        self.assertEqual(scenery["ceiling"] * 16 % 16, 0)

    def test_fills_a_gap_between_sectors_in_an_occupied_column(self):

        low = self._plant(1, 0, LOW_FLOOR, STACK_LOW_CEILING)
        high = self._plant(1, 0, 6000, 11200)
        neighbor = self._plant(0, 0, 2000, 4000)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        added, dropped = self._fill_link_drop()
        self.assertEqual(dropped, 0)
        self.assertGreaterEqual(added, 1)
        self.assertEqual(low["floor"] * 16, LOW_FLOOR)
        self.assertEqual(high["floor"] * 16, 6000)
        filled = [
            sectors.Sectors[sector_id]
            for sector_id in self._column_ids(1, 0)
            if sector_id not in (low["id"], high["id"])
        ]
        self.assertEqual(len(filled), 1)
        scenery = filled[0]
        self.assertEqual(scenery["floor"] * 16, 2000)
        self.assertGreaterEqual(scenery["floor"] * 16, STACK_LOW_CEILING + 32)
        self.assertLessEqual(scenery["ceiling"] * 16, 6000 - 32)
        self.assertTrue(sectors.sectors_are_connected(scenery, neighbor))
        self.assertTrue(any(scenery["neighbors"]))

    def test_level_neighbor_count_ignores_neighbors_at_another_height(self):

        self._plant(1, 0, 6000, 11200)
        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        self._plant(2, 0, LOW_FLOOR, LOW_CEILING)
        self._plant(1, 1, 6000, 11200)
        self._plant(1, -1, 6000, 11200)
        cfg.CFG["sector_scenery_manhattan"] = 0
        cfg.CFG["sector_scenery_neighbors"] = 3
        self._fill_link_drop()
        filled = [
            sectors.Sectors[sector_id]
            for sector_id in self._column_ids(1, 0)
            if sectors.Sectors[sector_id].get("scenery")
        ]
        self.assertFalse(
            filled,
            "two low neighbors must not fill the low band when the neighbor knob needs three",
        )

    def test_stays_inside_the_sector_grid_window(self):

        half = cfg.get("sectors_per_map") / 2
        edge = None
        for index in range(-12, 13):
            if abs(index + 0.5) <= half:
                edge = index
        self.assertIsNotNone(edge)
        self._plant(edge, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        self._fill_link_drop()
        outside = edge + 1 if edge >= 0 else edge - 1
        self.assertTrue(sectors._column_outside_grid(outside, 0))
        self.assertFalse(self._column_ids(outside, 0))

    def test_spawn_blocks_only_its_own_height_range(self):

        self._plant(0, 0, LOW_FLOOR, STACK_LOW_CEILING)
        self._plant(0, 0, STACK_HIGH_FLOOR, STACK_HIGH_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        size = cfg.get("sector_real_size")
        # Column (1, 0) sits on x = size .. 2*size. Spawn covers the lower band.
        spawn_box = (
            size,
            size * 2,
            0,
            size,
            LOW_FLOOR,
            STACK_LOW_CEILING,
        )
        added, dropped = self._fill_link_drop(spawn_box=spawn_box)
        self.assertEqual(dropped, 0)
        stacked = [
            sectors.Sectors[sector_id] for sector_id in self._column_ids(1, 0)
        ]
        self.assertEqual(len(stacked), 1)
        kept = stacked[0]
        self.assertEqual(kept["floor"] * 16, STACK_HIGH_FLOOR)
        self.assertGreaterEqual(kept["floor"] * 16, STACK_LOW_CEILING)
        self.assertGreaterEqual(added, 1)

        # A band wholly above the spawn box is allowed in the same column.
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        self._plant(0, 0, LOW_FLOOR, STACK_LOW_CEILING)
        self._plant(0, 0, STACK_HIGH_FLOOR, STACK_HIGH_CEILING)
        spawn_below = (
            size,
            size * 2,
            0,
            size,
            LOW_FLOOR - 2000,
            LOW_FLOOR - 16,
        )
        self._fill_link_drop(spawn_box=spawn_below)
        self.assertEqual(len(self._column_ids(1, 0)), 2)

    def test_unlinked_scenery_sector_is_dropped_after_linking(self):

        fitted = self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        _quiet(sectors.fill_scenery)
        scenery_id = self._column_ids(1, 0)[0]
        scenery = sectors.Sectors[scenery_id]
        # Push the filled sector past the cliff so link() cannot attach it.
        scenery["floor"] = fitted["floor"] + 400
        scenery["ceiling"] = scenery["floor"] + 200
        _quiet(sectors.link)
        self.assertFalse(any(scenery["neighbors"]))
        dropped = _quiet(sectors.drop_unlinked_scenery)
        self.assertGreaterEqual(dropped, 1)
        self.assertNotIn(scenery_id, sectors.Sectors)
        self.assertIn(fitted["id"], sectors.Sectors)
        self.assertFalse(self._column_ids(1, 0))

    def test_sheds_see_filled_columns_as_occupied(self):

        self._plant(0, 0, LOW_FLOOR, LOW_CEILING)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 0
        self._fill_link_drop()
        size = cfg.get("sector_real_size")
        slots = find_slots(
            8,
            size,
            cfg.get("build_shed_height"),
            sectors_per_map=int(cfg.get("sectors_per_map")),
        )
        occupied_origins = {
            (sector["x"] * size, sector["y"] * size) for sector in sectors.Sectors.values()
        }
        for x0, y0, _z0 in slots:
            self.assertNotIn((x0, y0), occupied_origins)

    def test_defaults_on_a_small_ring_and_hole(self):

        # 3x3 fitted ring with a hole at (1, 1), plus one stacked column.
        ring = (
            (0, 0),
            (1, 0),
            (2, 0),
            (0, 1),
            (2, 1),
            (0, 2),
            (1, 2),
            (2, 2),
        )
        for x, y in ring:
            if (x, y) == (1, 0):
                self._plant(x, y, LOW_FLOOR, STACK_LOW_CEILING)
                self._plant(x, y, STACK_HIGH_FLOOR, STACK_HIGH_CEILING)
            else:
                self._plant(x, y, LOW_FLOOR, LOW_CEILING)
        fitted_count = len(sectors.Sectors)
        cfg.CFG["sector_scenery_manhattan"] = 1
        cfg.CFG["sector_scenery_neighbors"] = 3
        added, dropped = self._fill_link_drop()
        self.assertEqual(dropped, 0)
        self.assertTrue(self._column_ids(1, 1), "the hole should fill")
        hole = [sectors.Sectors[sector_id] for sector_id in self._column_ids(1, 1)]
        self.assertEqual(len(hole), 2, "the hole copies both stacked bands")
        self.assertEqual(len(sectors.Sectors), fitted_count + added)
        for sector_id in sectors.scenery_sector_ids:
            sector = sectors.Sectors[sector_id]
            self.assertTrue(any(sector["neighbors"]), sector_id)
            self.assertEqual(sector["floor"] * 16 % 16, 0)
            self.assertEqual(sector["ceiling"] * 16 % 16, 0)
