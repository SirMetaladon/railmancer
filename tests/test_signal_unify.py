"""One signal system: plain joints, short joins, long runs, and the manual visgroup."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg
from railmancer.signalling import (
    HULL_CLEAR,
    INTERLOCK_SPAN,
    MAST_CLEAR,
    MAST_OUT,
    RAILHEAD_BELOW_ORIGIN,
    _segments_polyline,
    _snap_point,
    _trim_segments,
    _walk_dark,
    plan,
    validate,
)

STRAIGHT = {
    "StartDirection": "0fw",
    "EndDirection": "0fw",
    "Move": [-2048, 0, 0],
    "Length": 2048,
    "Radius": 0,
    "GradeLevel": 0,
}
SWITCH = [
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
LIBRARY = {
    "straight.mdl": STRAIGHT,
    "switch.mdl": SWITCH,
    "long.mdl": dict(STRAIGHT, Move=[-8192, 0, 0], Length=8192),
    "sliver.mdl": dict(STRAIGHT, Move=[-32, 0, 0], Length=32),
    "span.mdl": dict(STRAIGHT, Move=[-400, 0, 0], Length=400),
}


def _straight(origin, model="straight.mdl", visgroup="23", visgroups=None):
    prop = {"mdl": model, "pos": origin, "ang": (0, 0, 0), "visgroup": visgroup}
    if visgroups is not None:
        prop["visgroups"] = visgroups
    return prop


def _switch(origin, lever, visgroup="23", visgroups=None):
    prop = {
        "classname": "tp3_switch",
        "mdl": "switch.mdl",
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": visgroup,
        "lever": lever,
    }
    if visgroups is not None:
        prop["visgroups"] = visgroups
    return prop


def _nodes(result):
    found = []
    for text in result["nodes"]:
        x, y, z = (int(part) for part in text.strip("[]").split())
        found.append((x, y, z))
    return found


class TrimTests(unittest.TestCase):

    def test_one_point_segments_keep_the_straight(self):
        # _extend drops the shared joint, so later straights are one point
        # and the length is the gap. Trimming that gap used to delete the run.
        segments = [
            ([(0.0, 0.0, 0.0), (128.0, 0.0, 0.0)], 0),
            ([(640.0, 0.0, 0.0)], 0),
            ([(8832.0, 0.0, 0.0)], 0),
        ]
        self.assertGreater(_polyline(segments), 8000)
        trimmed = _trim_segments(segments, 256, False)
        self.assertEqual(len(trimmed), 1)
        self.assertGreater(_polyline(trimmed), 8000)


def _polyline(segments):
    points = _segments_polyline(segments)
    total = 0.0
    for left, right in zip(points, points[1:]):
        total += ((right[0] - left[0]) ** 2 + (right[1] - left[1]) ** 2) ** 0.5
    return total


class PlainJointTests(unittest.TestCase):

    def _pair(self, props, library):
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        entering = result["signals"]["sig_bd_1_in"]
        leaving = result["signals"]["sig_bd_1_out"]
        return result, entering, leaving

    def test_a_dark_end_places_both_signals_mast_out_from_the_joint(self):
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
        ]
        result, entering, leaving = self._pair(props, library)
        self.assertEqual(result["slaves"], [])
        # The signaled straight runs from x=4096 toward the joint at x=2048.
        # Each signal starts 64 from that joint on its own side and faces away.
        self.assertEqual(entering["mast"][0], 2048 - MAST_OUT)
        self.assertEqual(leaving["mast"][0], 2048 + MAST_OUT)
        self.assertEqual(leaving["mast"][0] - entering["mast"][0], 2 * MAST_OUT)
        self.assertEqual(entering["mast"][1], int(MAST_CLEAR))
        self.assertEqual(leaving["mast"][1], -int(MAST_CLEAR))
        self.assertLess(entering["face"][0], 0)
        self.assertGreater(leaving["face"][0], 0)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        # Unfouled mast_dist is 64, so the retreat is the 256 backoff.
        self.assertEqual(min(node[0] for node in signaled["nodes"]), 2048 + 256)
        self.assertEqual(max(node[0] for node in feeler["nodes"]), 2048 - 256)
        self.assertGreater(
            min(node[0] for node in signaled["nodes"]), leaving["mast"][0] + HULL_CLEAR - 1
        )
        self.assertLess(
            max(node[0] for node in feeler["nodes"]), entering["mast"][0] - HULL_CLEAR + 1
        )
        self.assertEqual(entering["path"]["speed"], 5)
        self.assertEqual(leaving["path"]["speed"], 1)
        self.assertEqual(entering["cs_pos"], (1024, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertEqual(leaving["cs_pos"], (3072, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertTrue(all(head["kind"] == "master" for head in result["signals"].values()))

    def test_a_fouled_side_keeps_the_pair_facing_away(self):
        # Dark track 80 off the joint fouls the entering signal's right side
        # for the whole approach. It takes the other side at the same station
        # instead of sharing the leaving mast.
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
            _straight((2048, 80, 0), visgroup="9"),
        ]
        result, entering, leaving = self._pair(props, library)
        self.assertEqual(len(result["signals"]), 2)
        self.assertEqual(leaving["mast"][0] - entering["mast"][0], 2 * MAST_OUT)
        self.assertEqual(entering["mast"][1], leaving["mast"][1])
        self.assertNotEqual(entering["mast"], leaving["mast"])
        self.assertLess(entering["mast"][1], 0)
        self.assertLess(entering["face"][0], 0)
        self.assertGreater(leaving["face"][0], 0)

    def test_a_pushed_mast_pulls_the_block_back_past_it(self):
        # The near right side is fouled. The search walks that side out
        # before it will stand on the left, so the mast moves past 192 and
        # the block end follows mast_dist + hull clearance.
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        foul = dict(STRAIGHT, Move=[-400, 0, 0], Length=400)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        library["foul.mdl"] = foul
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
            _straight((2448, -40, 0), model="foul.mdl", visgroup="9"),
        ]
        result, _entering, leaving = self._pair(props, library)
        portal = 2048
        self.assertGreater(leaving["mast"][0], portal + 192)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        end = min(node[0] for node in signaled["nodes"])
        self.assertEqual(end, max(portal + 256, leaving["mast"][0] + HULL_CLEAR))
        # The foul is only on the block side, so the feeler keeps the backoff.
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        self.assertEqual(max(node[0] for node in feeler["nodes"]), portal - 256)

    def test_block_backoff_is_the_floor_when_the_mast_is_close(self):
        previous = cfg.CFG
        cfg.CFG = {"block_backoff": 512}
        try:
            dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
            library = dict(LIBRARY)
            library["dark.mdl"] = dark
            props = [
                _straight((4096, 0, 0)),
                _straight((2048, 0, 0), visgroup="9"),
            ]
            result, _entering, leaving = self._pair(props, library)
        finally:
            cfg.CFG = previous
        self.assertEqual(leaving["mast"][0], 2048 + MAST_OUT)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        self.assertEqual(min(node[0] for node in signaled["nodes"]), 2048 + 512)
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        self.assertEqual(max(node[0] for node in feeler["nodes"]), 2048 - 512)


class SpanTests(unittest.TestCase):

    def test_a_32_unit_sliver_joins_the_switch(self):
        props = [
            _straight((4096, 0, 0)),
            _switch((2048, 0, 0), "sw"),
            _straight((1024, 0, 0), model="sliver.mdl"),
            _straight((992, 0, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        self.assertEqual(result["slaves"], [])
        toe = [head for head in result["signals"].values() if head.get("entrance") == (1, 0)]
        self.assertEqual(len(toe), 2)
        self.assertEqual(result["warnings"], [])
        xs = [node[0] for node in _nodes(result)]
        # The sliver is x=1024..992. No detection node sits on it.
        self.assertFalse(any(992 < x < 1024 for x in xs))
        self.assertTrue(all(node[2] == -RAILHEAD_BELOW_ORIGIN for node in _nodes(result)))

    def test_a_long_run_does_not_merge(self):
        self.assertEqual(INTERLOCK_SPAN, 512)
        props = [
            _straight((12048, 0, 0)),
            _switch((10000, 0, 0), "west"),
            _straight((8976, 0, 0), model="long.mdl"),
            _switch((784, 0, 0), "east"),
            _straight((-240, 0, 0)),
        ]
        result = plan(props, LIBRARY)
        self.assertEqual(validate(result), [])
        # The 8192 straight stays a block. Each switch keeps its own entrances.
        signaled = [block for block in result["blocks"] if not block.get("feeler")]
        self.assertGreaterEqual(len(signaled), 1)
        long_nodes = [node for node in _nodes(result) if 784 <= node[0] <= 8976]
        self.assertTrue(long_nodes)
        west = {head["dest"][0] for head in result["signals"].values() if head.get("entrance", (None,))[0] == 1}
        east_entrances = {head["entrance"][0] for head in result["signals"].values() if isinstance(head.get("entrance"), tuple) and head["entrance"][0] == 3}
        self.assertIn(3, east_entrances)
        self.assertNotIn(3, west)


class ManualVisgroupTests(unittest.TestCase):

    def test_connected_manual_pieces_are_one_interlocking_without_nodes(self):
        props = [
            _straight((10048, 0, 0)),
            _switch((8000, 0, 0), "a", visgroup="7", visgroups=["7"]),
            _straight((6976, 0, 0), model="long.mdl", visgroup="7", visgroups=["7"]),
            _switch((-1216, 0, 0), "b", visgroup="7", visgroups=["7"]),
            _straight((-2240, 0, 0)),
        ]
        result = plan(props, LIBRARY, signaled_ids=set(), interlocking_ids={"7"})
        self.assertEqual(validate(result), [])
        self.assertEqual(result["slaves"], [])
        xs = [node[0] for node in _nodes(result)]
        # The long manual straight is inside the plant.
        self.assertFalse(any(-1216 < x < 6976 for x in xs))
        self.assertTrue(any(x >= 8000 for x in xs))
        self.assertTrue(any(x <= -2240 for x in xs))
        self.assertGreater(result["counts"]["signals"], 0)


def _plain_piece(origin, far, start_key, end_key):
    return {
        "switch": False,
        "signaled": False,
        "positions": [origin, far],
        "plain": {
            "StartDirection": "0fw",
            "EndDirection": "0fw",
            "Move": [far[0] - origin[0], far[1] - origin[1], far[2] - origin[2]],
            "Length": abs(far[0] - origin[0]) + abs(far[1] - origin[1]),
            "Radius": 0,
            "GradeLevel": 0,
        },
        "yaw": 0.0,
        "radius": 0,
        "ends": (start_key, end_key),
        "outward": ((-1.0, 0.0), (1.0, 0.0)),
    }


class FeelerLengthTests(unittest.TestCase):

    def test_feeler_length_starts_after_the_standoff(self):
        dark = dict(STRAIGHT, Move=[-6000, 0, 0], Length=6000)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), model="dark.mdl", visgroup="9"),
        ]
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        xs = sorted(node[0] for node in feeler["nodes"])
        self.assertEqual(xs[-1], 2048 - 256)
        self.assertEqual(xs[0], 2048 - 256 - 2000)
        self.assertEqual(xs[-1] - xs[0], 2000)

    def test_a_switch_leg_feeler_measures_from_its_own_standoff(self):
        dark = dict(STRAIGHT, Move=[-6000, 0, 0], Length=6000)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _switch((2048, 0, 0), "sw"),
            _straight((1024, 0, 0)),
            _straight((1024, -192, 0), model="dark.mdl", visgroup="9"),
        ]
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        xs = [node[0] for node in feeler["nodes"]]
        self.assertTrue(all(node[1] == -192 for node in feeler["nodes"]))
        self.assertEqual(max(xs), 1024 - 256)
        self.assertEqual(min(xs), 1024 - 256 - 2000)

    def test_a_spur_shorter_than_the_standoff_adds_no_feeler(self):
        dark = dict(STRAIGHT, Move=[-32, 0, 0], Length=32)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), model="dark.mdl", visgroup="9"),
        ]
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        self.assertFalse(any(block.get("feeler") for block in result["blocks"]))
        leaving = result["signals"]["sig_bd_1_out"]
        self.assertEqual(leaving["path"]["speed"], 1)
        self.assertNotIn("block", leaving["path"])

    def test_a_long_dark_chain_is_not_cut_at_64_pieces(self):
        pieces = []
        step = 32
        count = 80
        for index in range(count):
            origin = (-index * step, 0, 0)
            far = (-(index + 1) * step, 0, 0)
            pieces.append(_plain_piece(origin, far, ("j", index), ("j", index + 1)))
        nodes, _skips = _walk_dark(pieces, ("j", 0), None, 10000, set(), fresh=True)
        self.assertGreaterEqual(len(nodes), 2)
        self.assertEqual(nodes[-1][0], -count * step)

    def test_sibling_branches_both_walk_a_rejoined_piece(self):
        toe = ("toe",)
        near = ("near",)
        div = ("div",)
        far = ("far",)
        switch = {
            "switch": True,
            "signaled": False,
            "ends": (toe, near, div),
            "positions": [(0.0, 0.0, 0.0), (-600.0, 0.0, 0.0), (-600.0, -400.0, 0.0)],
            "routes": [
                dict(STRAIGHT, Move=[-600, 0, 0], Length=600),
                dict(STRAIGHT, Move=[-600, -400, 0], Length=800),
            ],
            "yaw": 0.0,
            "radius": 0,
            "lever": "",
        }
        shared = _plain_piece((-600.0, 0.0, 0.0), (-2600.0, 0.0, 0.0), near, far)
        connector = _plain_piece((-600.0, -400.0, 0.0), (-2600.0, 0.0, 0.0), div, far)
        nodes, skips = _walk_dark([switch, shared, connector], toe, None, 8000, set())
        near_xy = _snap_point((-600.0, 0.0, 0.0))
        far_xy = _snap_point((-2600.0, 0.0, 0.0))
        near_hits = [node for node in nodes if node[0] == near_xy[0] and node[1] == near_xy[1]]
        far_hits = [node for node in nodes if node[0] == far_xy[0] and node[1] == far_xy[1]]
        # Each branch reaches the shared straight, so both ends show up twice.
        self.assertGreaterEqual(len(near_hits), 2)
        self.assertGreaterEqual(len(far_hits), 2)
        self.assertIn(True, skips)
