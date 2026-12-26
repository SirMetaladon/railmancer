"""CROR start distances from switch points and legs, and the search budget."""

import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, track
from railmancer.signalling import (
    _longest_switch_leg,
    _search_distances,
    collect_pieces,
    legs_side_distance,
    plan as _plan,
    points_side_distance,
    search_budget,
    validate,
)

# Captured at import. Other tests replace lines.write_bezier_points.
_WRITE_BEZIER = lines.write_bezier_points


STRAIGHT = {
    "StartDirection": "0fw",
    "EndDirection": "0fw",
    "Move": [-2048, 0, 0],
    "Length": 2048,
    "Radius": 0,
    "GradeLevel": 0,
}
EQUAL_SWITCH = [
    {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": [-1024, 0, 0],
        "Length": 1024,
        "Radius": 0,
        "GradeLevel": 0,
    },
    {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": [-1024, -192, 0],
        "Length": 1024,
        "Radius": 0,
        "GradeLevel": 0,
    },
]
UNEQUAL_SWITCH = [
    {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": [-768, 0, 0],
        "Length": 768,
        "Radius": 0,
        "GradeLevel": 0,
    },
    {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": [-1536, -192, 0],
        "Length": 0,
        "Radius": 0,
        "GradeLevel": 0,
    },
]
LIBRARY = {
    "straight.mdl": STRAIGHT,
    "equal.mdl": EQUAL_SWITCH,
    "unequal.mdl": UNEQUAL_SWITCH,
    "join.mdl": dict(STRAIGHT, Move=[-400, 0, 0], Length=400),
    "foul.mdl": dict(STRAIGHT, Move=[-64, 0, 0], Length=64),
}


def _encode_track(props, library):

    lines.write_bezier_points = _WRITE_BEZIER
    lines.Beziers = []
    for prop in props:
        if not isinstance(prop, dict) or "pos" not in prop:
            continue
        model = str(prop.get("mdl") or "").replace("\\", "/")
        data = library.get(model) if isinstance(library, dict) else None
        if not data:
            continue
        ang = prop.get("ang", (0, 0, 0))
        yaw = float(ang) if isinstance(ang, (int, float)) else float(ang[1])
        track.add_lines_from_track(
            np.asarray(prop["pos"], dtype=float), data, yaw, owner=id(prop)
        )
    lines.encode_lines()


def plan(props, library):

    _encode_track(props, library)
    previous = cfg.CFG.get("signal_system")
    cfg.CFG["signal_system"] = "boss"
    try:
        return _plan(props, library, signal_system="boss")
    finally:
        if previous is None:
            cfg.CFG.pop("signal_system", None)
        else:
            cfg.CFG["signal_system"] = previous


def _straight(origin, model="straight.mdl", visgroup="23"):
    return {"mdl": model, "pos": origin, "ang": (0, 0, 0), "visgroup": visgroup}


def _switch(origin, model, lever):
    return {
        "classname": "tp3_switch",
        "mdl": model,
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": "23",
        "lever": lever,
    }


def _equal_layout():
    return [
        _straight((4096, 0, 0)),
        _switch((2048, 0, 0), "equal.mdl", "switch_1"),
        _straight((1024, 0, 0)),
        _straight((1024, -192, 0)),
    ]


def _unequal_layout():
    return [
        _straight((4096, 0, 0)),
        _switch((2048, 0, 0), "unequal.mdl", "switch_1"),
        _straight((1280, 0, 0)),
        _straight((512, -192, 0)),
    ]


class DistanceConfigTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def test_config_uses_512_from_each_end_and_a_512_search(self):
        self.assertEqual(points_side_distance(), 512.0)
        self.assertEqual(legs_side_distance(), 512.0)
        self.assertEqual(search_budget(), 512.0)
        self.assertEqual(
            cfg.CFG[
                "cror_signal_distance_from_switch_points_when_placed_on_the_points_side"
            ],
            512,
        )
        self.assertEqual(
            cfg.CFG[
                "cror_signal_distance_past_the_longest_switch_leg_when_placed_on_the_legs_side"
            ],
            512,
        )


class PlacementDistanceTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def test_points_side_starts_512_from_the_points(self):
        result = plan(_equal_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        points = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0) and not head.get("diverging")
        )
        self.assertEqual(points["spline_dist"], 512.0)
        self.assertEqual(points["mast"][0], 2560)

    def test_unequal_legs_start_at_the_longest_leg_plus_512(self):
        props = _unequal_layout()
        result = plan(props, LIBRARY)
        self.assertEqual(validate(result), [])
        pieces = collect_pieces(props, LIBRARY, set())
        switch = next(piece for piece in pieces if piece["switch"])
        longest = _longest_switch_leg(switch)
        self.assertGreater(longest, 768.0)
        start = longest + 512.0
        main_leg = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 1)
        )
        div_leg = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 2)
        )
        self.assertAlmostEqual(main_leg["spline_dist"], start, places=3)
        self.assertAlmostEqual(div_leg["spline_dist"], start, places=3)
        self.assertAlmostEqual(main_leg["spline_dist"], div_leg["spline_dist"], places=3)

    def test_merged_legs_side_entrance_uses_the_switch_at_that_port(self):
        # West points at 2048. A 400-unit join merges the two switches.
        # The east legs-side entrances belong to the east switch.
        props = [
            _straight((4096, 0, 0)),
            _switch((2048, 0, 0), "equal.mdl", "west"),
            _straight((1024, 0, 0), model="join.mdl"),
            _switch((624, 0, 0), "unequal.mdl", "east"),
            _straight((-144, 0, 0)),
            _straight((-912, -192, 0)),
            _straight((1024, -192, 0)),
        ]
        result = plan(props, LIBRARY)
        self.assertEqual(validate(result), [])
        pieces = collect_pieces(props, LIBRARY, set())
        east_index, east = next(
            (index, piece)
            for index, piece in enumerate(pieces)
            if piece["switch"] and piece["lever"] == "east"
        )
        start = _longest_switch_leg(east) + 512.0
        east_legs = [
            head
            for head in result["signals"].values()
            if head.get("entrance") in ((east_index, 1), (east_index, 2))
        ]
        self.assertEqual(len(east_legs), 2)
        for head in east_legs:
            self.assertAlmostEqual(head["spline_dist"], start, places=3)


class SearchBudgetTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def test_search_stops_512_past_the_start(self):
        guide = [(0.0, 0.0, 0.0), (4096.0, 0.0, 0.0)]
        found = list(_search_distances(512.0, guide))
        self.assertEqual(found[0], 512.0)
        self.assertEqual(found[-1], 1024.0)
        self.assertTrue(all(distance <= 1024.0 + 1e-6 for distance in found))
        self.assertNotIn(1088.0, found)

    def test_fouled_start_does_not_search_past_512(self):
        props = _equal_layout()
        props.append(_straight((2624, 192, 0), model="foul.mdl", visgroup="9"))
        props.append(_straight((2624, -192, 0), model="foul.mdl", visgroup="9"))
        result = plan(props, LIBRARY)
        self.assertEqual(validate(result), [])
        points = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0) and not head.get("diverging")
        )
        self.assertGreater(points["spline_dist"], 512.0)
        self.assertLessEqual(points["spline_dist"], 1024.0)
