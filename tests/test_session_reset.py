"""A second run in one process starts from empty module state.

Commenting out link() or the heightmap stage must not raise. The hammer
summary stays quiet when that stage never ran.
"""

import io
import unittest
from contextlib import redirect_stdout

from railmancer import (
    heightmap,
    lines,
    parser,
    sectors,
    tools,
    track,
    trackhammer,
    vmfpy,
)


class SessionResetTests(unittest.TestCase):

    def setUp(self):

        self._lines = (
            list(lines.Beziers),
            list(lines.sampled_points),
            list(lines.staged_points),
        )
        self._sectors = dict(sectors.Sectors)
        self._lookup = dict(sectors.sector_lookup_grid)
        self._entities = list(vmfpy.Entities)
        self._brushes = list(vmfpy.Brushes)
        self._keys = list(vmfpy.Brush_Group_Keys)
        self._base = vmfpy.base_map
        self._heights = dict(trackhammer.HeightTable)
        self._stats = trackhammer.search_stats
        self._lever = parser.lever_id_incrementor
        self._library = dict(track.track_model_library)
        self._valid = dict(track.valid_tracks_cache)
        self._straights = dict(track.track_straight_cache)
        self._ready = heightmap._surface_ready
        self._virgin = heightmap._virgin_written
        self._search = trackhammer._search_ran
        self._init = trackhammer._initialized
        self._clicks = dict(tools.last_click)

    def tearDown(self):

        lines.Beziers[:] = self._lines[0]
        lines.sampled_points[:] = self._lines[1]
        lines.staged_points[:] = self._lines[2]
        sectors.Sectors.clear()
        sectors.Sectors.update(self._sectors)
        sectors.sector_lookup_grid.clear()
        sectors.sector_lookup_grid.update(self._lookup)
        vmfpy.Entities[:] = self._entities
        vmfpy.Brushes[:] = self._brushes
        vmfpy.Brush_Group_Keys[:] = self._keys
        vmfpy.base_map = self._base
        trackhammer.HeightTable.clear()
        trackhammer.HeightTable.update(self._heights)
        trackhammer.search_stats = self._stats
        parser.lever_id_incrementor = self._lever
        track.track_model_library.clear()
        track.track_model_library.update(self._library)
        track.valid_tracks_cache.clear()
        track.valid_tracks_cache.update(self._valid)
        track.track_straight_cache.clear()
        track.track_straight_cache.update(self._straights)
        heightmap._surface_ready = self._ready
        heightmap._virgin_written = self._virgin
        trackhammer._search_ran = self._search
        trackhammer._initialized = self._init
        tools.last_click.clear()
        tools.last_click.update(self._clicks)

    def test_reset_drops_the_previous_run(self):

        lines.Beziers.append((0, 0, 0, 0))
        lines.sampled_points.append((1, 2, 3))
        vmfpy.Entities.append({"classname": "info_null"})
        track.track_model_library["models/test.mdl"] = {"Move": [0, 0, 0]}
        sectors.Sectors["0x0x0"] = {"id": "0x0x0"}
        heightmap._surface_ready = True
        trackhammer._search_ran = True
        sink = io.StringIO()
        with redirect_stdout(sink):
            tools.reset_shared_state()
        self.assertEqual(lines.Beziers, [])
        self.assertEqual(lines.sampled_points, [])
        self.assertEqual(vmfpy.Entities, [])
        self.assertEqual(sectors.Sectors, {})
        self.assertNotIn("models/test.mdl", track.track_model_library)
        self.assertFalse(heightmap.height_surface_ready())
        self.assertFalse(trackhammer._search_ran)

    def test_unlinked_sectors_do_not_crash_the_later_stages(self):

        sectors.Sectors.clear()
        cell = [0]
        grid = [[cell]]
        sectors.Sectors["0x0x0"] = {
            "id": "0x0x0",
            "x": 0,
            "y": 0,
            "neighbors": [],
            "grid": {"minmap": grid, "maxmap": grid, "height": grid},
        }
        self.assertIs(sectors.neighbor_id(sectors.Sectors["0x0x0"], 0), False)
        sink = io.StringIO()
        with redirect_stdout(sink):
            sectors.merge_edges()
        self.assertNotIn("Traceback", sink.getvalue())

    def test_contours_without_a_height_grid_are_skipped(self):

        sectors.Sectors.clear()
        sectors.Sectors["0x0x0"] = {"id": "0x0x0", "grid": {}, "neighbors": []}
        heightmap._surface_ready = False
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.cut_and_fill_sector_heightmaps()
            heightmap.relax_heightmaps()
            heightmap.generate_virgin_terrain()
        text = sink.getvalue()
        self.assertIn("Contours skipped", text)
        self.assertIn("Relax skipped", text)
        self.assertIn("Virgin terrain skipped", text)
        self.assertFalse(heightmap.height_surface_ready())

    def test_travel_summary_is_quiet_when_the_hammer_did_not_run(self):

        trackhammer._search_ran = False
        sink = io.StringIO()
        with redirect_stdout(sink):
            trackhammer.announce_incomplete()
            trackhammer.print_travel_summary()
        self.assertEqual(sink.getvalue(), "")
