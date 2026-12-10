"""Interlocking signals, and the three carry-over fixes.

The six-switch plant is the hand-built topology: routes, rung layout, the
dwarf at the fouled exit, and one master per destination. Fixtures are
built in code. Nothing is read from an uploaded map.
"""

import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer.signalling import (
    HULL_HALF_WIDTH,
    RAILHEAD_BELOW_ORIGIN,
    _centerline,
    _choose_dwarf_spot,
    _choose_mast_spot,
    _leg_polyline,
    _prune_aligned,
    _rotate_xy,
    _seat_head,
    _xy_seg_dist,
    collect_pieces,
    plan,
    validate,
)


def _route(move):
    return {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": move,
        "Length": 0,
        "Radius": 0,
        "GradeLevel": 0,
    }


def _straight(move, length):
    return {
        "StartDirection": "0fw",
        "EndDirection": "0fw",
        "Move": move,
        "Length": length,
        "Radius": 0,
        "GradeLevel": 0,
    }


# Same chords as the hand-built plant. Skins are only labels.
_LEFT = [_route([-768, 0, 0]), _route([-1536, -192, 0])]
_RIGHT = [_route([-768, 0, 0]), _route([-1536, 192, 0])]
_LIBRARY = {
    "left.mdl": _LEFT,
    "right.mdl": _RIGHT,
    "xover.mdl": _LEFT,
    "short.mdl": _straight([-256, 0, 0], 256),
}


def _switch(model, origin, yaw, lever):
    return {
        "classname": "tp3_switch",
        "mdl": model,
        "pos": origin,
        "ang": (0, yaw, 0),
        "visgroup": "23",
        "lever": lever,
    }


def _plain(origin, yaw):
    return {
        "mdl": "short.mdl",
        "pos": origin,
        "ang": (0, yaw, 0),
        "visgroup": "23",
    }


def _plant():
    # Prop order is the piece index used by entrance and dest ports.
    return [
        _switch("xover.mdl", (64, 192, 0), 0, "sw4"),
        _switch("right.mdl", (-704, 192, 0), 0, "sw6"),
        _switch("xover.mdl", (-1472, 0, 0), 180, "sw5"),
        _switch("left.mdl", (64, 192, 0), -180, "sw1"),
        _switch("left.mdl", (1856, 192, 0), 0, "sw2"),
        _switch("right.mdl", (-704, 0, 0), -180, "sw3"),
        _plain((832, 192, 0), -180),
        _plain((64, 0, 0), -180),
    ]


# (piece index, leg) -> exit letter. Legs: 0 tail, 1 short, 2 long.
_PORT = {
    (1, 2): "A",
    (1, 1): "B",
    (2, 0): "C",
    (5, 2): "I",
    (3, 2): "L",
    (4, 0): "M",
}


class PlantTests(unittest.TestCase):

    def setUp(self):
        self.result = plan(_plant(), _LIBRARY)
        self.heads = list(self.result["signals"].values()) + list(self.result["slaves"])

    def _at(self, entrance):
        return [head for head in self.heads if _PORT[head["entrance"]] == entrance]

    def _routes(self, entrance):
        return {_PORT[head["dest"]] for head in self._at(entrance)}

    def test_routes_and_no_nodes_inside(self):
        self.assertEqual(validate(self.result), [])
        self.assertEqual(self.result["warnings"], [])
        self.assertEqual(self.result["counts"]["blocks"], 0)
        self.assertEqual(self.result["counts"]["nodes"], 0)
        self.assertEqual(self._routes("L"), {"A", "B", "C"})
        self.assertEqual(self._routes("M"), {"A", "B", "C"})
        self.assertEqual(self._routes("I"), {"C"})
        self.assertEqual(self._routes("C"), {"I", "M", "L"})
        self.assertEqual(self._routes("A"), {"L", "M"})
        self.assertEqual(self._routes("B"), {"M", "L"})

    def test_rung_layout_matches_the_plant(self):
        def placed(entrance, dest):
            return next(head for head in self._at(entrance) if _PORT[head["dest"]] == dest)

        # L: top A, left B, left C one rung lower. Both left heads share the offset.
        top, left_b, left_c = placed("L", "A"), placed("L", "B"), placed("L", "C")
        self.assertEqual(top["slot"], 0)
        self.assertEqual(top["pos"][2], 152)
        self.assertEqual((left_b["pos"][2], left_c["pos"][2]), (96, 40))
        self.assertEqual(left_b["pos"][:2], left_c["pos"][:2])
        self.assertEqual(top["mast"], left_b["mast"])
        self.assertEqual(top["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)

        # M: top B, right A, left C, both diverging on the second rung.
        self.assertEqual(placed("M", "B")["pos"][2], 152)
        self.assertEqual(placed("M", "A")["slot"], 1)
        self.assertEqual(placed("M", "C")["slot"], -1)
        self.assertEqual(placed("M", "A")["pos"][2], 96)
        self.assertEqual(placed("M", "C")["pos"][2], 96)

        # I is one head, and the mast stands off the rail on the right.
        only = self._at("I")
        self.assertEqual(len(only), 1)
        self.assertEqual(only[0]["pos"][2], 152)
        self.assertLess(only[0]["mast"][1], -192)
        self.assertEqual(only[0]["kind"], "master")

        # C has no straight exit, so the two nearer heads share the top rung.
        self.assertFalse(any(head["slot"] == 0 for head in self._at("C")))
        self.assertEqual(placed("C", "I")["pos"][2], 152)
        self.assertEqual(placed("C", "M")["pos"][2], 152)
        self.assertEqual(placed("C", "L")["pos"][2], 96)
        self.assertEqual(placed("C", "I")["mast"], placed("C", "M")["mast"])

        # A: top L, side M, one mast.
        self.assertEqual(placed("A", "L")["slot"], 0)
        self.assertEqual(placed("A", "M")["pos"][2], 96)
        self.assertEqual(placed("A", "L")["mast"], placed("A", "M")["mast"])

    def test_every_head_is_its_own_master(self):
        self.assertEqual(self.result["slaves"], [])
        self.assertTrue(self.heads)
        for head in self.heads:
            self.assertEqual(head["kind"], "master")
            self.assertIn(head["name"], self.result["paths"])
            self.assertEqual(head["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)

    def test_b_stands_off_the_rail(self):
        heads = self._at("B")
        self.assertTrue(heads)
        self.assertTrue(all(not head.get("dwarf") for head in heads))
        self.assertLess(heads[0]["mast"][1], 192)

    def test_each_signal_is_one_editor_group(self):
        keys = {head["group_key"] for head in self.heads}
        self.assertEqual(len(keys), 6)
        for entity in self.result["entities"]:
            if entity.get("group_key"):
                self.assertIn(entity["group_key"], keys)
                self.assertEqual(entity["group_key"][0], "mast")
        self.assertIn("bracket_1_single.mdl", " ".join(entity.get("mdl", "") for entity in self.result["entities"]))
        self.assertNotIn("bracket_1_double.mdl", " ".join(entity.get("mdl", "") for entity in self.result["entities"]))
        dwarfs = [entity for entity in self.result["entities"] if "dwarf_rx" in entity.get("mdl", "")]
        self.assertEqual(dwarfs, [])


class DwarfClearanceTests(unittest.TestCase):

    def test_a_fouled_mast_search_puts_the_dwarf_off_the_rails(self):
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        # Rails 40 either side foul every 128 offset and leave a 64-96 gap.
        segments = [
            guide,
            [(0.0, -40.0, 0.0), (800.0, -40.0, 0.0)],
            [(0.0, 40.0, 0.0), (800.0, 40.0, 0.0)],
        ]
        self.assertIsNone(_choose_mast_spot(guide, (1.0, 0.0), segments))
        spot = _choose_dwarf_spot(guide, (1.0, 0.0), segments)
        self.assertIsNotNone(spot)
        point, _aim = spot
        self.assertGreater(abs(point[1]), 48)
        nearest = min(
            _xy_seg_dist(point, left, right)
            for segment in segments
            for left, right in zip(segment, segment[1:])
        )
        self.assertGreaterEqual(nearest, HULL_HALF_WIDTH)


class MastSearchTests(unittest.TestCase):

    def test_a_pushed_back_right_spot_beats_the_left(self):
        # The near right is fouled. The left is clear at 64. The search still
        # walks the right side out along the rail before it considers the left.
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        segments = [
            [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)],
            [(0.0, -40.0, 0.0), (100.0, -40.0, 0.0)],
        ]
        spot = _choose_mast_spot(guide, (1.0, 0.0), segments)
        self.assertIsNotNone(spot)
        mast, _tangent = spot
        self.assertLess(mast[1], 0)
        self.assertGreater(mast[0], 140)


class FeelerWalkTests(unittest.TestCase):

    def test_a_leg_arrival_follows_the_tail(self):
        # A's diverging leg meets a leg of unsignaled B. B's other leg comes
        # back to the main. The feeler leaves through B's tail.
        library = {
            "a.mdl": [_route([-1536, 0, 0]), _route([-3600, -800, 0])],
            "b.mdl": [_route([-1600, 0, 0]), _route([1000, 800, 0])],
            "st.mdl": _straight([-2048, 0, 0], 2048),
            "tail.mdl": _straight([-1200, 0, 0], 1200),
        }
        props = [
            {"mdl": "st.mdl", "pos": (2048, 0, 0), "ang": (0, 0, 0), "visgroup": "23"},
            {
                "mdl": "a.mdl",
                "pos": (0, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "sw_a",
            },
            {"mdl": "st.mdl", "pos": (-1536, 0, 0), "ang": (0, 0, 0), "visgroup": "23"},
            {
                "mdl": "b.mdl",
                "pos": (-2000, -800, 0),
                "ang": (0, 0, 0),
                "visgroup": "9",
                "lever": "sw_b",
            },
            {"mdl": "tail.mdl", "pos": (-2000, -800, 0), "ang": (0, 0, 0), "visgroup": "9"},
        ]
        result = plan(props, library, signaled_ids=set())
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        pieces = collect_pieces(props, library, set())
        origin = next(piece for piece in pieces if piece.get("lever") == "sw_a")
        rails = [_leg_polyline(origin, leg)[0] for leg in (1, 2)]
        for piece in pieces:
            if piece["signaled"] and not piece["switch"]:
                rails.append(_centerline(piece))
        for node in feeler["nodes"]:
            nearest = min(
                _xy_seg_dist(node, left, right)
                for rail in rails
                for left, right in zip(rail, rail[1:])
            )
            self.assertGreater(nearest, HULL_HALF_WIDTH)
        self.assertTrue(any(node[0] < -2200 and node[1] == -800 for node in feeler["nodes"]))
        self.assertTrue(all(node[1] < -400 for node in feeler["nodes"]))


class CarryOverTests(unittest.TestCase):

    def test_head_orbit_is_not_snapped_at_15_or_45(self):
        for yaw in (15, 45):
            placed = {
                "mast": (10.0, 20.0, -16.0),
                "pos": (0.0, 0.0, 152.0),
                "yaw": yaw,
                "head_offset": (16.0, 0.0),
                "bracket": (10.0, 20.0, 144.0),
            }
            _seat_head(placed)
            expect = _rotate_xy(16, 0, yaw)
            delta = (placed["pos"][0] - placed["mast"][0], placed["pos"][1] - placed["mast"][1])
            self.assertAlmostEqual(delta[0], expect[0], places=6)
            self.assertAlmostEqual(delta[1], expect[1], places=6)
            self.assertGreater(abs(delta[0]), 1)
            self.assertGreater(abs(delta[1]), 1)

    def test_prune_keeps_a_node_that_is_close_to_only_one_neighbor(self):
        kept = _prune_aligned([(0, 0, 0), (4000, 0, 0), (4100, 0, 0)], 32)
        self.assertEqual(kept, [(0, 0, 0), (4000, 0, 0), (4100, 0, 0)])
        dropped = _prune_aligned([(0, 0, 0), (50, 0, 0), (100, 0, 0)], 32)
        self.assertEqual(dropped, [(0, 0, 0), (100, 0, 0)])
