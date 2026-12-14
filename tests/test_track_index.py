"""One track index: prop owner, nearby tracks, and the centerline ABS uses.

Nothing is read from an uploaded map. Props are built in the test.
"""

import math
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, track, vmfpy
from railmancer.consolidate_straights import rebuild_track_lines
from railmancer.signalling import (
    MAST_CLEAR,
    _centerline,
    _choose_dwarf_spot,
    _choose_mast_spot,
    _leg_polyline,
    _nearest_other,
    _track_segments,
    collect_pieces,
)


def _route(move):
    return {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": list(move),
        "Length": 0,
        "Radius": 0,
        "GradeLevel": 0,
    }


def _prop(model, origin):
    return {
        "mdl": model,
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": "23",
    }


class TrackIndexTests(unittest.TestCase):

    def setUp(self):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self._beziers = lines.Beziers
        self._staged = lines.staged_points
        self._entities = list(vmfpy.Entities)
        self._library = dict(track.track_model_library)
        lines.staged_points = []

    def tearDown(self):

        lines.Beziers = self._beziers
        lines.staged_points = self._staged
        vmfpy.Entities[:] = self._entities
        track.track_model_library.clear()
        track.track_model_library.update(self._library)
        lines.encode_lines()

    def _write_pair(self):

        lines.Beziers = []
        lines.write_bezier_points(
            (0.0, 0.0, 0.0),
            (400.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=10,
        )
        lines.write_bezier_points(
            (0.0, 4000.0, 0.0),
            (400.0, 4000.0, 0.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=11,
        )
        lines.encode_lines()

    def test_owners_and_nearby_tracks(self):

        self._write_pair()
        self.assertIsNotNone(lines.track_tree())
        owners = {lines.track_owner(index) for index in range(len(lines.sampled_points))}
        self.assertEqual(owners, {10, 11})
        self.assertEqual(lines.track_polyline(0)[0], (0.0, 0.0, 0.0))
        self.assertEqual(lines.track_polyline(0)[-1], (400.0, 0.0, 0.0))
        self.assertEqual(lines.lines_by_owner[10], [lines.track_polyline(0)])
        self.assertEqual(lines.tracks_near((160.0, 0.0), 1.0), {10})
        self.assertEqual(lines.tracks_near((160.0, 4000.0), 1.0), {11})
        self.assertEqual(lines.tracks_near((160.0, 2000.0), 30.0), set())

    def test_placeholder_is_not_track_and_staged_points_stay_out(self):

        lines.Beziers = []
        lines.encode_lines()
        self.assertIsNone(lines.track_tree())
        self.assertEqual(lines.tracks_near((0.0, 0.0), 100.0), set())
        self.assertEqual(lines.distance_to_track((0.0, 0.0, 0.0)), 0.0)
        self.assertIsNone(lines.track_owner(0))

        self._write_pair()
        before = lines.tracks_near((160.0, 0.0), 1.0)
        lines.stage_points([(160.0, 10.0, 0.0)])
        lines.insert_staged_points()
        self.assertEqual(lines.tracks_near((160.0, 0.0), 1.0), before)
        self.assertEqual(lines.tracks_near((160.0, 10.0), 1.0), set())
        self.assertIsNone(lines.sampled_owner[-1])

    def test_a_short_chord_keeps_both_ends(self):

        lines.Beziers = []
        lines.write_bezier_points(
            (0.0, 0.0, 0.0),
            (16.0, 0.0, 4.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=1,
        )
        lines.encode_lines()
        poly = lines.track_polyline(0)
        self.assertGreaterEqual(len(poly), 2)
        self.assertEqual(poly[0], (0.0, 0.0, 0.0))
        self.assertEqual(poly[-1], (16.0, 0.0, 4.0))

    def test_graded_curve_z_follows_plan_distance(self):

        # t-linear Z sits off the railhead-to-railhead grade. Arc length does not.
        lines.Beziers = []
        lines.write_bezier_points(
            (0.0, 0.0, 0.0),
            (0.0, 800.0, 80.0),
            (1.0, 0.0, 0.0),
            (0.0, -1.0, 0.0),
            owner=1,
        )
        lines.encode_lines()
        poly = lines.track_polyline(0)
        self.assertAlmostEqual(poly[0][2], 0.0)
        self.assertAlmostEqual(poly[-1][2], 80.0)
        for point in poly:
            self.assertGreaterEqual(point[2], -1e-6)
            self.assertLessEqual(point[2], 80.0 + 1e-6)
        # t-linear Z is a different height at mid-parameter. Arc length is not.
        mid_t = lines.bezier_3d(0.5, lines.Beziers[0])
        mid = poly[len(poly) // 2]
        self.assertGreater(abs(mid[2] - float(mid_t[2])), 0.5)

    def test_distance_stays_3d(self):

        lines.Beziers = []
        lines.write_bezier_points(
            (0.0, 40.0, 1000.0),
            (80.0, 40.0, 1000.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=1,
        )
        lines.write_bezier_points(
            (0.0, -80.0, 0.0),
            (80.0, -80.0, 0.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=2,
        )
        lines.encode_lines()
        query = (0.0, 50.0, 0.0)
        brute = min(math.dist(query, point) for point in lines.sampled_points)
        found = lines.distance_to_track(query)
        self.assertAlmostEqual(found, brute, places=6)
        self.assertLess(found, 200.0)
        self.assertGreater(found, 100.0)

    def test_encoded_props_map_onto_piece_centerlines(self):

        straight = "models/trakpak3_rsg/straights/unit_straight.mdl"
        switch = "models/trakpak3_rsg/switches/unit_switch.mdl"
        library = {
            straight: [_route([800, 0, 0])],
            switch: [_route([600, 0, 0]), _route([600, 192, 0])],
        }
        track.track_model_library.clear()
        track.track_model_library.update(library)
        props = [
            _prop(straight, (0.0, 0.0, 0.0)),
            _prop(switch, (800.0, 0.0, 0.0)),
        ]
        vmfpy.Entities[:] = props
        rebuild_track_lines(props)
        lines.encode_lines()
        pieces = collect_pieces(props, library, set())
        self.assertEqual(len(lines.Beziers), 3)
        self.assertEqual(_centerline(pieces[0]), list(lines.track_polyline(0)))
        self.assertEqual(lines.lines_by_owner[id(props[0])], [lines.track_polyline(0)])
        leg_main, _radius = _leg_polyline(pieces[1], 1)
        leg_div, _radius = _leg_polyline(pieces[1], 2)
        self.assertEqual(leg_main, list(lines.track_polyline(1)))
        self.assertEqual(leg_div, list(lines.track_polyline(2)))
        self.assertEqual(
            lines.lines_by_owner[id(props[1])],
            [lines.track_polyline(1), lines.track_polyline(2)],
        )

    def test_indexed_clearance_matches_a_full_scan(self):

        library = {
            "main.mdl": _route([800, 0, 0]),
            "foul.mdl": _route([120, 0, 0]),
            "far.mdl": _route([800, 0, 0]),
        }
        props = [_prop("main.mdl", (0.0, 0.0, 0.0)), _prop("foul.mdl", (0.0, -40.0, 0.0))]
        for index in range(8):
            props.append(_prop("far.mdl", (0.0, 3000.0 + index * 400.0, 0.0)))
        lines.Beziers = []
        for prop in props:
            track.add_lines_from_track(
                np.asarray(prop["pos"], dtype=float),
                library[prop["mdl"]],
                0.0,
                owner=id(prop),
            )
        lines.encode_lines()
        pieces = collect_pieces(props, library, set())
        segments, owners = _track_segments(pieces)
        guide = _centerline(pieces[0])
        face = (1.0, 0.0)
        indexed = _choose_mast_spot(guide, face, segments, owners=owners)
        full = _choose_mast_spot(guide, face, segments)
        self.assertEqual(indexed, full)
        point = (indexed[0][0], indexed[0][1], 0.0)
        brute = _nearest_other(point, segments, guide)
        self.assertAlmostEqual(
            _nearest_other(point, segments, guide, owners, MAST_CLEAR),
            brute,
            places=6,
        )
        self.assertEqual(
            _choose_dwarf_spot(guide, face, segments, owners=owners),
            _choose_dwarf_spot(guide, face, segments),
        )
