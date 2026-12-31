"""Loading-gauge stop against synthetic sector wall brushes.

No map is built. Sectors are planted with new_sector, linked, and a
straight sample is swept through the shared side. The three cases are a
blocking full wall, a passable partial-wall hole, and a partial wall
whose hole is too short for the gauge.
"""

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, lines, sectors, tools
import check_wall_clearance

SIZE = 3264
SWITCH = "stop_compile_when_sector_wall_brush_intersects_track_loading_gauge"
HEIGHT = "loading_gauge_height_above_the_rail_for_sector_wall_brushes"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class LoadingGaugeWallTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        if cfg.get(HEIGHT) != 200:
            raise AssertionError("loading gauge height default")
        if cfg.get(SWITCH) is not True:
            raise AssertionError("loading gauge stop default")

    def setUp(self):

        self._saved = {
            SWITCH: cfg.CFG[SWITCH],
            HEIGHT: cfg.CFG[HEIGHT],
            "sector_real_size": cfg.CFG["sector_real_size"],
        }
        cfg.CFG["sector_real_size"] = SIZE
        cfg.CFG[SWITCH] = True
        cfg.CFG[HEIGHT] = 200
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        lines.Beziers = []
        lines.sampled_points = []
        lines.staged_points = []
        tools.reset_log_state()

    def tearDown(self):

        cfg.CFG.update(self._saved)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        sectors.scenery_sector_ids.clear()
        lines.Beziers = []
        lines.sampled_points = []
        lines.staged_points = []
        tools.reset_log_state()

    def _plant(self, x, y, floor, ceiling):

        sectors.new_sector(x, y, floor, ceiling)
        return sectors.Sectors[f"{x}x{y}x{int(floor / 16)}"]

    def _link(self):

        _quiet(sectors.link)

    def _cross(self, z):

        # Mid-sector in Y, crossing the shared east/west side at x = SIZE.
        y = SIZE * 0.5
        return [[(SIZE - 400.0, y, float(z)), (SIZE + 400.0, y, float(z))]]

    def test_envelope_reuses_fit_distance_and_track_depth(self):

        envelope = sectors.loading_gauge_envelope()
        self.assertEqual(
            envelope["half_width"],
            float(cfg.get("sector_minimum_track_to_edge_distance")),
        )
        self.assertEqual(
            envelope["depth"], float(cfg.get("sector_minimum_track_depth"))
        )
        self.assertEqual(envelope["height"], 200.0)

    def test_full_wall_across_the_track_stops(self):

        # Floor gap past the cliff limit, so the shared side stays a full
        # wall. The deep sector is the Cascadia-style swallow: its ceiling
        # sits above the rail while its floor is far below.
        left = self._plant(0, 0, -432, 976)
        right = self._plant(1, 0, -2864, 976)
        self._link()
        self.assertFalse(sectors.neighbor_id(left, 1))
        self.assertFalse(sectors.neighbor_id(right, 3))
        hits = sectors.loading_gauge_wall_hits(self._cross(-101))
        self.assertTrue(hits)
        self.assertEqual(hits[0]["kind"], "full")
        text = sectors._format_loading_gauge_hit(hits[0])
        self.assertIn(left["id"], text)
        self.assertIn(right["id"], text)
        self.assertIn("ground hint", text)
        self.assertIn("move or hide that ground hint", text)
        sink = io.StringIO()
        with redirect_stdout(sink):
            with self.assertRaises(SystemExit):
                sectors.stop_if_wall_cuts_loading_gauge(self._cross(-101))
        printed = sink.getvalue()
        self.assertIn("Loading gauge blocked", printed)
        self.assertIn("Compile stopped before the VMF write", printed)

    def test_partial_wall_hole_that_fits_the_gauge_passes(self):

        left = self._plant(0, 0, -320, 1600)
        right = self._plant(1, 0, 0, 1920)
        self._link()
        self.assertEqual(sectors.neighbor_id(left, 1), right["id"])
        hits = sectors.loading_gauge_wall_hits(self._cross(400))
        self.assertEqual(hits, [])
        sink = io.StringIO()
        with redirect_stdout(sink):
            result = sectors.stop_if_wall_cuts_loading_gauge(self._cross(400))
        self.assertEqual(result, [])

    def test_partial_wall_too_low_for_the_gauge_stops(self):

        left = self._plant(0, 0, -320, 1200)
        right = self._plant(1, 0, -320, 2000)
        self._link()
        self.assertEqual(sectors.neighbor_id(left, 1), right["id"])
        # Rail at 1100, gauge top 1300, hole top 1200.
        hits = sectors.loading_gauge_wall_hits(self._cross(1100))
        self.assertTrue(hits)
        self.assertEqual(hits[0]["kind"], "partial")
        text = sectors._format_loading_gauge_hit(hits[0])
        self.assertIn("too low for the loading gauge", text)
        self.assertIn("raise the lower ceiling", text)
        self.assertNotIn("ground hint", text)
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                sectors.stop_if_wall_cuts_loading_gauge(self._cross(1100))

    def test_near_miss_inside_the_sector_does_not_stop(self):

        self._plant(0, 0, -320, 1600)
        self._link()
        # Center of the sector, farther from every wall than the envelope.
        y = SIZE * 0.5
        curve = [[(SIZE * 0.5, y, 400.0), (SIZE * 0.5 + 128.0, y, 400.0)]]
        hits = sectors.loading_gauge_wall_hits(curve)
        self.assertEqual(hits, [])
        stats = _quiet(sectors.measure_wall_clearance, curve)
        self.assertGreater(stats["min"], 700)

    def test_switch_off_does_not_stop(self):

        self._plant(0, 0, -432, 976)
        self._plant(1, 0, -2864, 976)
        self._link()
        cfg.CFG[SWITCH] = False
        sink = io.StringIO()
        with redirect_stdout(sink):
            result = sectors.stop_if_wall_cuts_loading_gauge(self._cross(-101))
        self.assertEqual(result, [])
        self.assertNotIn("Loading gauge blocked", sink.getvalue())

    def test_wall_brushes_match_full_and_partial_compile_rules(self):

        left = self._plant(0, 0, -320, 1600)
        right = self._plant(1, 0, 0, 1920)
        self._link()
        walls = sectors.sector_wall_brushes()
        kinds = {(wall["sector"]["id"], wall["slot"], wall["kind"]) for wall in walls}
        self.assertIn((left["id"], 1, "partial"), kinds)
        self.assertIn((right["id"], 3, "partial"), kinds)
        self.assertIn((left["id"], 0, "full"), kinds)
        shared_full = [
            wall
            for wall in walls
            if wall["kind"] == "full"
            and (
                (wall["sector"]["id"] == left["id"] and wall["slot"] == 1)
                or (wall["sector"]["id"] == right["id"] and wall["slot"] == 3)
            )
        ]
        self.assertEqual(shared_full, [])

    def test_checker_inserts_staged_ground_hints(self):

        def hint(solid_id, x):
            return (
                "\tsolid\n\t{\n"
                f'\t\t"id" "{solid_id}"\n'
                "\t\tside\n\t\t{\n"
                f'\t\t\t"id" "{solid_id}1"\n'
                '\t\t\t"plane" "(0 0 0) (1 0 0) (1 1 0)"\n'
                '\t\t\t"material" "HINT"\n'
                "\t\t\tvertices_plus\n\t\t\t{\n"
                f'\t\t\t\t"v" "{x} 0 0"\n'
                f'\t\t\t\t"v" "{x + 64} 0 0"\n'
                f'\t\t\t\t"v" "{x + 64} 64 0"\n'
                f'\t\t\t\t"v" "{x} 64 0"\n'
                "\t\t\t}\n"
                "\t\t}\n"
                "\t\teditor\n\t\t{\n"
                '\t\t\t"visgroupid" "187"\n'
                "\t\t}\n"
                "\t}\n"
            )

        text = (
            "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
            "visgroups\n{\n"
            "\tvisgroup\n\t{\n"
            '\t\t"name" "groundhints"\n'
            '\t\t"visgroupid" "187"\n'
            '\t\t"color" "0 180 0"\n'
            "\t}\n"
            "}\n"
            "world\n{\n"
            '\t"id" "1"\n'
            '\t"classname" "worldspawn"\n'
            '\t"skyname" "sky_test"\n'
            + hint("1", 512)
            + "}\n"
            "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
        )
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".vmf", delete=False, encoding="utf-8"
        )
        try:
            handle.write(text)
            handle.close()
            sink = io.StringIO()
            with redirect_stdout(sink):
                code = check_wall_clearance.main(
                    ["check_wall_clearance.py", handle.name]
                )
            self.assertEqual(code, 0)
            xs = {int(point[0]) for point in lines.sampled_points}
            self.assertIn(512, xs)
            self.assertTrue(lines.staged_points)
        finally:
            os.unlink(handle.name)
