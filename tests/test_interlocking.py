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

import numpy as np

from railmancer import cfg, lines, track
from railmancer.track import move_in_trackspace
from railmancer.signalling import (
    DWARF_ALONG,
    DWARF_CLEAR,
    HULL_HALF_WIDTH,
    MAST_CLEAR,
    RAILHEAD_BELOW_ORIGIN,
    _apply_dwarf,
    _centerline,
    _choose_dwarf_spot,
    _choose_mast_spot,
    _dwarf_head_xys,
    _leg_polyline,
    _place_interlocking_group,
    _prune_aligned,
    _rotate_xy,
    _seat_head,
    _xy_seg_dist,
    collect_pieces,
    plan as _plan,
    validate,
)


def _encode_track(props, library):

    if "line_maximum_poll_point_distance" not in cfg.CFG:
        extra = dict(cfg.CFG)
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        cfg.CFG.update(extra)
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


def plan(props, library, signaled_ids=None, interlocking_ids=None):

    _encode_track(props, library)
    return _plan(
        props, library, signaled_ids=signaled_ids, interlocking_ids=interlocking_ids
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
        self.heads = list(self.result["signals"].values())

    def _at(self, entrance):
        return [head for head in self.heads if _PORT[head["entrance"]] == entrance]

    def _routes(self, entrance):
        return {_PORT[head["dest"]] for head in self._at(entrance)}

    def test_routes_and_no_nodes_inside(self):
        self.assertEqual(validate(self.result), [])
        self.assertEqual(self.result["warnings"], [])
        self.assertEqual(self.result["counts"]["blocks"], 0)
        self.assertEqual(self.result["counts"]["nodes"], 0)
        # C is sw5's toe at (-1472, 0), tied only to sw4's diverging leg,
        # inside the plant. I is sw3's free diverging end at (832, -192).
        # Its route ends on that toe, so I has no head.
        self.assertEqual(self._routes("L"), {"A", "B"})
        self.assertEqual(self._routes("M"), {"A", "B"})
        self.assertEqual(self._routes("A"), {"L", "M"})
        self.assertEqual(self._routes("B"), {"L", "M"})
        self.assertEqual(self._at("C"), [])
        self.assertEqual(self._at("I"), [])

    def test_rung_layout_matches_the_plant(self):
        def placed(entrance, dest):
            return next(head for head in self._at(entrance) if _PORT[head["dest"]] == dest)

        # L: top A, left B. They share the mast.
        top, left_b = placed("L", "A"), placed("L", "B")
        self.assertEqual(top["slot"], 0)
        self.assertEqual(top["pos"][2], 152)
        self.assertEqual(left_b["slot"], -1)
        self.assertEqual(left_b["pos"][2], 96)
        self.assertEqual(top["mast"], left_b["mast"])
        self.assertEqual(top["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)

        # M: top B, right A.
        self.assertEqual(placed("M", "B")["slot"], 0)
        self.assertEqual(placed("M", "B")["pos"][2], 152)
        self.assertEqual(placed("M", "A")["slot"], 1)
        self.assertEqual(placed("M", "A")["pos"][2], 96)
        self.assertEqual(placed("M", "B")["mast"], placed("M", "A")["mast"])

        # A: top L, side M, one mast.
        self.assertEqual(placed("A", "L")["slot"], 0)
        self.assertEqual(placed("A", "M")["pos"][2], 96)
        self.assertEqual(placed("A", "L")["mast"], placed("A", "M")["mast"])

    def test_every_head_is_its_own_master(self):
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
        self.assertEqual(len(keys), 4)
        for entity in self.result["entities"]:
            if entity.get("group_key"):
                self.assertIn(entity["group_key"], keys)
                self.assertEqual(entity["group_key"][0], "mast")
        self.assertIn("bracket_1_single.mdl", " ".join(entity.get("mdl", "") for entity in self.result["entities"]))
        self.assertNotIn("bracket_1_double.mdl", " ".join(entity.get("mdl", "") for entity in self.result["entities"]))
        dwarfs = [entity for entity in self.result["entities"] if "dwarf_rx" in entity.get("mdl", "")]
        self.assertEqual(dwarfs, [])


def _rail(y0, y1=None, x1=800.0):
    y1 = y0 if y1 is None else y1
    return [(0.0, y0, 0.0), (x1, y1, 0.0)]


def _head(guide, slot=0, entrance=("plant", 1), ordinal=0):
    return {
        "mast_key": entrance,
        "entrance": entrance,
        "face": (1.0, 0.0),
        "guide": guide,
        "rail_z": 0.0,
        "rung": 152.0,
        "head_offset": (16.0, 0.0),
        "slot": slot,
        "ordinal": ordinal,
        "mast": (0.0, 0.0, -16.0),
        "pos": (0.0, 0.0, 152.0),
        "bracket": (0.0, 0.0, 144.0),
        "yaw": 0.0,
        "path": {},
    }


def _nearest(point, segments):
    return min(
        _xy_seg_dist(point, left, right)
        for segment in segments
        for left, right in zip(segment, segment[1:])
    )


class DwarfClearanceTests(unittest.TestCase):

    def test_a_fouled_mast_search_puts_the_dwarf_off_the_rails(self):
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        # 170 either side fouls every 128 mast and leaves the tie edge clear.
        segments = [guide, _rail(-170.0), _rail(170.0)]
        self.assertIsNone(_choose_mast_spot(guide, (1.0, 0.0), segments))
        spot = _choose_dwarf_spot(guide, (1.0, 0.0), segments)
        self.assertIsNotNone(spot)
        point, _aim, _dist = spot
        self.assertAlmostEqual(point[1], 96.0)
        self.assertGreaterEqual(_nearest(point, segments), DWARF_CLEAR)


class SearchOrderTests(unittest.TestCase):

    def setUp(self):
        self.guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        self.face = (1.0, 0.0)

    def test_right_mast_before_a_nearer_left(self):
        # Covered below with a full foul; the pushed-back case is MastSearchTests.
        # Face +X, so the train travels -X and its right side is +Y.
        segments = [self.guide, _rail(40.0, x1=100.0)]
        spot = _choose_mast_spot(self.guide, self.face, segments)
        self.assertIsNotNone(spot)
        mast, _aim, _dist = spot
        self.assertGreater(mast[1], 0)
        self.assertGreater(mast[0], 140)

    def test_left_mast_when_the_right_side_never_clears(self):
        segments = [self.guide, _rail(40.0)]
        spot = _choose_mast_spot(self.guide, self.face, segments)
        mast, _aim, _dist = spot
        self.assertEqual(mast, (64, -128))
        self.assertGreaterEqual(_nearest(mast, segments), MAST_CLEAR - 1e-3)

    def test_right_dwarf_before_the_left(self):
        segments = [self.guide, _rail(-170.0), _rail(170.0)]
        self.assertIsNone(_choose_mast_spot(self.guide, self.face, segments))
        point, _aim, _dist = _choose_dwarf_spot(self.guide, self.face, segments)
        self.assertAlmostEqual(point[1], 96.0)
        self.assertGreaterEqual(_nearest(point, segments), DWARF_CLEAR)

    def test_left_dwarf_when_the_right_side_cannot_hold_one(self):
        # y=40 fouls every right dwarf. y=-160 fouls the left mast, not the
        # left dwarf at the tie edge.
        segments = [self.guide, _rail(40.0), _rail(-160.0)]
        self.assertIsNone(_choose_mast_spot(self.guide, self.face, segments))
        point, _aim, _dist = _choose_dwarf_spot(self.guide, self.face, segments)
        self.assertAlmostEqual(point[1], -96.0)
        self.assertGreaterEqual(_nearest(point, segments), DWARF_CLEAR)

    def test_a_nook_steps_inward_before_walking_on(self):
        # The near right tie edge is fouled. 80 fits there. A clear 96
        # further along does not win.
        segments = [self.guide, [(0.0, 150.0, 0.0), (120.0, 150.0, 0.0)]]
        point, _aim, _dist = _choose_dwarf_spot(self.guide, self.face, segments)
        self.assertEqual(point, (64.0, 80.0))


class DwarfHeadClearanceTests(unittest.TestCase):

    def test_an_outer_head_inside_64_rejects_the_spot(self):
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        # Center at 96 clears the rail at 170 (74). The outer head, 16
        # closer, is at 112 and must reject that spot.
        segments = [guide, _rail(170.0)]
        point, aim, _dist = _choose_dwarf_spot(guide, (1.0, 0.0), segments, head_count=3)
        self.assertAlmostEqual(point[1], 80.0)
        heads = _dwarf_head_xys(point, aim, 3)
        self.assertEqual(len(heads), 3)
        for head in heads:
            self.assertGreaterEqual(_nearest(head, segments), DWARF_CLEAR)


class ClearanceErrorTests(unittest.TestCase):

    def test_no_legal_spot_warns_and_keeps_the_head(self):
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        segments = [guide, _rail(-50.0), _rail(50.0)]
        group = [
            _head(guide, slot=slot, entrance=("plant", 7), ordinal=index)
            for index, slot in enumerate((-1, 0, 1))
        ]
        warnings = []
        _place_interlocking_group(group, segments, warnings=warnings)
        self.assertEqual(len(warnings), 1)
        text = warnings[0]
        self.assertIn("('plant', 7)", text)
        self.assertIn("station (64.0, 0.0)", text)
        self.assertIn("heads 3", text)
        self.assertRegex(text, r"nearest clearance \d+\.\d+")
        self.assertIn("128", text)
        self.assertIn("64", text)
        self.assertEqual(len(group), 3)
        for head in group:
            self.assertFalse(head.get("dwarf"))
            self.assertEqual((head["mast"][0], head["mast"][1]), (64, 128))

    def test_tight_spot_plants_the_largest_clearance(self):
        # Rails at ±100 foul every mast (128 off) and every dwarf. The dwarf
        # at the tie edge still clears more than the mast, so that dwarf is
        # planted and the entrance keeps its head.
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        segments = [guide, _rail(-100.0), _rail(100.0)]
        group = [_head(guide, entrance=("tight", 2))]
        warnings = []
        _place_interlocking_group(group, segments, warnings=warnings)
        self.assertEqual(len(group), 1)
        head = group[0]
        self.assertTrue(head.get("dwarf"))
        self.assertEqual((head["mast"][0], head["mast"][1]), (64.0, 64.0))
        self.assertEqual(len(warnings), 1)
        text = warnings[0]
        self.assertIn("('tight', 2)", text)
        self.assertIn("station (64.0, 0.0)", text)
        self.assertIn("nearest clearance 36.00", text)
        self.assertIn("heads 1", text)
        self.assertIn("no mast", text)


class DiagonalSidingTests(unittest.TestCase):

    def test_opposite_masts_and_not_dwarves(self):
        # 4rt parallels sit 144*sqrt(2) apart. The outside mast is exactly
        # 128 off the tangent, then the 16-grid pulls the first station
        # inside the rail. A later station on that same side still clears.
        straight = move_in_trackspace(4096, "4rt", 0)
        main = move_in_trackspace(512, "4rt", 0)
        div = move_in_trackspace(1024, "4rt", -1)

        def piece(move):
            return {
                "StartDirection": "4rt",
                "EndDirection": "4rt",
                "Move": list(move),
                "Length": 0,
                "Radius": 2048,
                "GradeLevel": 0,
            }

        library = {
            "approach.mdl": piece(straight),
            "main.mdl": piece(straight),
            "div.mdl": piece(straight),
            "switch.mdl": [piece(main), piece(div)],
        }
        props = [
            {
                "mdl": "approach.mdl",
                "pos": (-straight[0], -straight[1], 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
            },
            {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": (0, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "sw",
            },
            {"mdl": "main.mdl", "pos": main, "ang": (0, 0, 0), "visgroup": "23"},
            {"mdl": "div.mdl", "pos": div, "ang": (0, 0, 0), "visgroup": "23"},
        ]
        result = plan(props, library)
        pieces = collect_pieces(props, library, set())
        segments = []
        for piece_row in pieces:
            if piece_row["switch"]:
                segments.append(_leg_polyline(piece_row, 1)[0])
                segments.append(_leg_polyline(piece_row, 2)[0])
            else:
                segments.append(_centerline(piece_row))
        heels = [
            head
            for head in result["signals"].values()
            if head["entrance"] in ((1, 1), (1, 2))
        ]
        self.assertEqual(len(heels), 2)
        sides = []
        direction = (-1.0, 1.0)
        for head in heels:
            self.assertFalse(head.get("dwarf"))
            clearance = _nearest(head["mast"], segments)
            self.assertGreaterEqual(clearance, MAST_CLEAR - 1e-3)
            self.assertLess(clearance, MAST_CLEAR + 16.0)
            origin = head["guide"][0]
            dx = head["mast"][0] - origin[0]
            dy = head["mast"][1] - origin[1]
            sides.append(direction[0] * dy - direction[1] * dx)
        self.assertLess(sides[0] * sides[1], 0)

    def test_a_dark_curve_is_the_guide_not_a_straight_ray(self):
        straight = {
            "StartDirection": "0fw",
            "EndDirection": "0fw",
            "Move": [-2048, 0, 0],
            "Length": 2048,
            "Radius": 0,
            "GradeLevel": 0,
        }
        switch = [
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
        curve = {
            "StartDirection": "0fw",
            "EndDirection": "8lt",
            "Move": [-1500, -800, 0],
            "Length": 2000,
            "Radius": 2048,
            "GradeLevel": 0,
        }
        library = {"straight.mdl": straight, "switch.mdl": switch, "curve.mdl": curve}
        props = [
            {"mdl": "straight.mdl", "pos": (4096, 0, 0), "ang": (0, 0, 0), "visgroup": "23"},
            {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": (2048, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "sw",
            },
            {"mdl": "straight.mdl", "pos": (1024, 0, 0), "ang": (0, 0, 0), "visgroup": "23"},
            {"mdl": "curve.mdl", "pos": (1024, -192, 0), "ang": (0, 0, 0), "visgroup": "9"},
        ]
        result = plan(props, library)
        div = next(head for head in result["signals"].values() if head["entrance"] == (1, 2))
        self.assertFalse(div.get("dwarf"))
        guide = div["guide"]
        self.assertGreater(len(guide), 2)
        mid = guide[len(guide) // 2]
        self.assertGreater(_xy_seg_dist(mid, guide[0], guide[-1]), 5.0)

    def test_own_curve_chords_do_not_reject_the_mast(self):
        arc = {
            "StartDirection": "0fw",
            "EndDirection": "8lt",
            "Move": [-3072, -3072, 0],
            "Length": 4800,
            "Radius": 3072,
            "GradeLevel": 0,
        }
        prop = {"mdl": "arc.mdl", "pos": (0.0, 0.0, 0.0), "ang": (0, 0, 0)}
        piece = {
            "switch": False,
            "plain": arc,
            "positions": [(0.0, 0.0, 0.0), (-3072.0, -3072.0, 0.0)],
            "yaw": 0.0,
            "prop": prop,
        }
        _encode_track([prop], {"arc.mdl": arc})
        curve = _centerline(piece)
        spot = _choose_mast_spot(curve, (-1.0, 0.0), [curve])
        self.assertIsNotNone(spot)
        self.assertGreaterEqual(_nearest(spot[0], [curve]), MAST_CLEAR - 1e-3)


class DwarfPlinthTests(unittest.TestCase):

    def _plant(self, slots, face):
        group = [{"slot": slot, "ordinal": index} for index, slot in enumerate(slots)]
        _apply_dwarf(group, (0.0, 0.0), face, 0.0)
        ordered = sorted(group, key=lambda head: head["slot"])
        return ordered, ordered[0]["dwarf_brush"]

    def test_heads_are_centered_and_the_plinth_shrinks_with_them(self):
        one, brush = self._plant([0], (1.0, 0.0))
        self.assertEqual([head["head_offset"][1] for head in one], [0.0])
        self.assertAlmostEqual(brush["x1"] - brush["x0"], DWARF_ALONG)
        self.assertAlmostEqual(brush["y1"] - brush["y0"], 16.0)

        two, brush = self._plant([0, 1], (1.0, 0.0))
        self.assertEqual([head["head_offset"][1] for head in two], [-8.0, 8.0])
        self.assertAlmostEqual(brush["y1"] - brush["y0"], 32.0)

        three, brush = self._plant([-1, 0, 1], (1.0, 0.0))
        self.assertEqual([head["head_offset"][1] for head in three], [-16.0, 0.0, 16.0])
        self.assertAlmostEqual(brush["y1"] - brush["y0"], 48.0)
        self.assertAlmostEqual(brush["x1"] - brush["x0"], DWARF_ALONG)

    def test_a_diagonal_plinth_is_the_aabb_of_the_same_footprint(self):
        _ordered, brush = self._plant([0], (math.sqrt(2) / 2.0, math.sqrt(2) / 2.0))
        half = 8.0
        along = (math.sqrt(2) / 2.0, math.sqrt(2) / 2.0)
        right = (along[1], -along[0])
        xs = []
        ys = []
        for along_step in (-DWARF_ALONG / 2.0, DWARF_ALONG / 2.0):
            for side_step in (-half, half):
                xs.append(along[0] * along_step + right[0] * side_step)
                ys.append(along[1] * along_step + right[1] * side_step)
        self.assertAlmostEqual(brush["x1"] - brush["x0"], max(xs) - min(xs), places=4)
        self.assertAlmostEqual(brush["y1"] - brush["y0"], max(ys) - min(ys), places=4)
        span = brush["x1"] - brush["x0"]
        self.assertGreater(span, DWARF_ALONG)
        self.assertLess(span, 30.0)


class MastSearchTests(unittest.TestCase):

    def test_a_pushed_back_right_spot_beats_the_left(self):
        # The near right is fouled. The left is clear at 64. The search still
        # walks the right side out along the rail before it considers the left.
        guide = [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)]
        segments = [
            [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)],
            [(0.0, 40.0, 0.0), (100.0, 40.0, 0.0)],
        ]
        spot = _choose_mast_spot(guide, (1.0, 0.0), segments)
        self.assertIsNotNone(spot)
        mast, _tangent, _dist = spot
        self.assertGreater(mast[1], 0)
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
        # A's diverging curve meets B at (-3600, -800) and stays beside that
        # leg for a long way, so the standoff node is still near the curve.
        # The feeler must leave down the tail, not back up the other leg.
        self.assertTrue(all(node[0] > -3600 + 200 for node in feeler["nodes"]))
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
