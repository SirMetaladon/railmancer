"""Track-piece bounding-box corners in the sector fit.

A fake studio box stands in for a model file. The centerline stays in one
column. A box corner that lands in the next column is what grows that
sector when the flag is on.
"""

import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, lines, sectors, settings, vmfpy
from tests.test_model_bounds import make_mdl

FLAG = "sector_fit_include_each_track_piece_bounding_box_eight_corners"
MODEL = "models/trakpak3_rsg/straights/s0128_0fw_0pg_+0128x00000x0000.mdl"
# Origin sits well inside column 0. The 700-unit copies stay in that column.
ORIGIN = (200.0, 200.0, 0.0)
# Local box reaches past the sector edge at x = 3264.
HULL_MIN = (-40.0, -40.0, -20.0)
HULL_MAX = (3200.0, 40.0, 40.0)


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


class SectorTrackBoundsTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        self._saved_flag = cfg.CFG[FLAG]
        self._saved_env = os.environ.get("RAILMANCER_MODEL_SEARCH_PATHS")
        self._saved_local = settings.LOCAL_PATH
        self._folder = tempfile.TemporaryDirectory()
        settings.LOCAL_PATH = os.path.join(self._folder.name, "missing-settings.json")
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        vmfpy.Entities.clear()
        lines.sampled_points = [[ORIGIN[0], ORIGIN[1], ORIGIN[2]]]
        vmfpy.Entities.append(
            {"pos": ORIGIN, "mdl": MODEL, "ang": (0.0, 0.0, 0.0)}
        )
        cfg.CFG[FLAG] = True

    def tearDown(self):

        cfg.CFG[FLAG] = self._saved_flag
        settings.LOCAL_PATH = self._saved_local
        if self._saved_env is None:
            os.environ.pop("RAILMANCER_MODEL_SEARCH_PATHS", None)
        else:
            os.environ["RAILMANCER_MODEL_SEARCH_PATHS"] = self._saved_env
        self._folder.cleanup()
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        vmfpy.Entities.clear()
        lines.sampled_points = []

    def _mount_box(self, hull_min=HULL_MIN, hull_max=HULL_MAX):

        path = os.path.join(self._folder.name, *MODEL.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(make_mdl(hull_min, hull_max, hull_min, hull_max))
        os.environ["RAILMANCER_MODEL_SEARCH_PATHS"] = self._folder.name

    def _fit(self):

        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        _quiet(sectors.build_fit)

    def test_config_default_is_on(self):

        self.assertTrue(cfg.get(FLAG))

    def test_box_corner_fits_the_column_the_centerline_missed(self):

        self._mount_box()
        self._fit()
        self.assertTrue(sectors.sector_lookup_grid.get("0x0"))
        self.assertTrue(
            sectors.sector_lookup_grid.get("1x0"),
            "the box corner past x=3264 should grow column 1",
        )

    def test_flag_off_leaves_the_centerline_fit(self):

        self._mount_box()
        cfg.CFG[FLAG] = False
        self._fit()
        self.assertTrue(sectors.sector_lookup_grid.get("0x0"))
        self.assertFalse(sectors.sector_lookup_grid.get("1x0"))

    def test_missing_model_falls_back_to_the_centerline(self):

        os.environ.pop("RAILMANCER_MODEL_SEARCH_PATHS", None)
        self._fit()
        self.assertTrue(sectors.sector_lookup_grid.get("0x0"))
        self.assertFalse(sectors.sector_lookup_grid.get("1x0"))
        corners = _quiet(sectors.track_piece_bounding_box_corners)
        self.assertEqual(corners, [])

    def test_yaw_turns_the_box_onto_the_other_axis(self):

        self._mount_box()
        vmfpy.Entities[0]["ang"] = (0.0, 90.0, 0.0)
        # Positive yaw maps local +X to world +Y, so the long side now
        # crosses y = 3264 instead of x = 3264.
        self._fit()
        self.assertTrue(sectors.sector_lookup_grid.get("0x0"))
        self.assertTrue(sectors.sector_lookup_grid.get("0x1"))
        self.assertFalse(sectors.sector_lookup_grid.get("1x0"))

    def test_eight_corners_are_the_world_aabb(self):

        self._mount_box()
        corners = _quiet(sectors.track_piece_bounding_box_corners)
        self.assertGreaterEqual(len(corners), 8)
        box_corners = corners[:8]
        xs = sorted({round(point[0], 5) for point in box_corners})
        ys = sorted({round(point[1], 5) for point in box_corners})
        zs = sorted({round(point[2], 5) for point in box_corners})
        self.assertEqual(xs, [ORIGIN[0] + HULL_MIN[0], ORIGIN[0] + HULL_MAX[0]])
        self.assertEqual(ys, [ORIGIN[1] + HULL_MIN[1], ORIGIN[1] + HULL_MAX[1]])
        self.assertEqual(zs, [ORIGIN[2] + HULL_MIN[2], ORIGIN[2] + HULL_MAX[2]])

    def test_a_box_wider_than_two_sectors_fits_the_middle_column(self):

        # Corners at x=160 and x=7000 land in columns 0 and 2. Column 1
        # is only covered by a point inside the box.
        self._mount_box(hull_max=(6800.0, 40.0, 40.0))
        corners = _quiet(sectors.track_piece_bounding_box_corners)
        corner_columns = {
            sectors.convert_real_to_sector_xy(point) for point in corners[:8]
        }
        self.assertNotIn((1, 0), corner_columns)
        self._fit()
        self.assertTrue(sectors.sector_lookup_grid.get("0x0"))
        self.assertTrue(
            sectors.sector_lookup_grid.get("1x0"),
            "the middle column of a wide box should grow a sector",
        )
        self.assertTrue(sectors.sector_lookup_grid.get("2x0"))
