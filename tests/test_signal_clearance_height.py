"""Height-aware signal clearance against the shared track KD-tree."""

import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, track
from railmancer import signalling
from railmancer.signalling import (
    _choose_mast_spot,
    _remember_signal_point,
    _spot_clear,
    clearance_height,
    mast_lateral,
)


STRAIGHT = {
    "StartDirection": "0fw",
    "EndDirection": "0fw",
    "Move": [-2048, 0, 0],
    "Length": 2048,
    "Radius": 0,
    "GradeLevel": 0,
}
LIBRARY = {"straight.mdl": STRAIGHT}


def _prop(origin, visgroup="23"):
    return {
        "mdl": "straight.mdl",
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": visgroup,
    }


def _encode(props):
    lines.Beziers = []
    for prop in props:
        track.add_lines_from_track(
            np.asarray(prop["pos"], dtype=float),
            LIBRARY[prop["mdl"]],
            0.0,
            owner=id(prop),
        )
    lines.encode_lines()


class SignalClearanceHeightTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self._placed = list(signalling._PLACED_SIGNAL_POINTS)
        signalling._PLACED_SIGNAL_POINTS.clear()
        lines.reset_track_index()
        lines.Beziers = []
        lines.sampled_points = []
        lines.staged_points = []

    def tearDown(self):
        signalling._PLACED_SIGNAL_POINTS[:] = self._placed
        lines.reset_track_index()
        lines.Beziers = []
        lines.sampled_points = []
        lines.staged_points = []

    def test_config_default_is_256(self):
        self.assertEqual(
            cfg.get(
                "cror_signal_clearance_maximum_height_difference_from_the_station_track"
            ),
            256,
        )
        self.assertEqual(clearance_height(), 256.0)

    def test_same_level_neighbor_rejects_the_spot(self):
        _encode([_prop((0.0, 0.0, 0.0)), _prop((0.0, 200.0, 0.0))])
        station = (0.0, 0.0, 0.0)
        ok, _clearance = _spot_clear((0.0, mast_lateral()), mast_lateral(), station)
        self.assertFalse(ok)

    def test_stacked_neighbor_does_not_reject_the_spot(self):
        _encode([_prop((0.0, 0.0, 0.0)), _prop((0.0, 200.0, 2000.0))])
        station = (0.0, 0.0, 0.0)
        ok, _clearance = _spot_clear((0.0, mast_lateral()), mast_lateral(), station)
        self.assertTrue(ok)

    def test_height_window_uses_the_station_not_a_dropped_z(self):
        _encode([_prop((0.0, 0.0, -15483.0)), _prop((0.0, 200.0, -509.0))])
        low = (0.0, 0.0, -15483.0)
        high = (0.0, 0.0, -509.0)
        spot = (0.0, mast_lateral())
        self.assertTrue(_spot_clear(spot, mast_lateral(), low)[0])
        self.assertFalse(_spot_clear(spot, mast_lateral(), high)[0])

    def test_earlier_signal_still_rejects_on_plan_distance(self):
        _encode([_prop((0.0, 0.0, 0.0))])
        station = (0.0, 0.0, 0.0)
        spot = (0.0, mast_lateral())
        self.assertTrue(_spot_clear(spot, mast_lateral(), station)[0])
        _remember_signal_point(spot, 0.0)
        self.assertFalse(_spot_clear(spot, mast_lateral(), station)[0])
        self.assertEqual(lines.staged_points[-1][2], 0.0)

    def test_search_keeps_a_mast_when_the_only_neighbor_is_stacked(self):
        props = [
            _prop((0.0, 0.0, 0.0)),
            _prop((0.0, 200.0, 2000.0)),
            _prop((0.0, -200.0, 2000.0)),
        ]
        _encode(props)
        guide = list(lines.track_polyline(0))
        spot = _choose_mast_spot(guide, (1.0, 0.0), [guide])
        self.assertIsNotNone(spot)
        mast, _aim, _dist = spot
        self.assertAlmostEqual(abs(mast[1]), mast_lateral())

    def test_tree_query_keeps_z(self):
        _encode([_prop((0.0, 0.0, 0.0)), _prop((0.0, 200.0, 2000.0))])
        nearby = lines.track_points_near((0.0, 200.0), 16.0)
        heights = {round(point[2], 3) for point in nearby}
        self.assertIn(2000.0, heights)
        self.assertTrue(all(len(point) == 3 for point in nearby))
