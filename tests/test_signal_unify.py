"""One signal system: plain joints, short joins, long runs, and the manual visgroup."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer.signalling import (
    INTERLOCK_SPAN,
    RAILHEAD_BELOW_ORIGIN,
    _segments_polyline,
    _trim_segments,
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

    def test_a_dark_end_gets_two_signals_on_the_signaled_side(self):
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
        ]
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        self.assertEqual(result["slaves"], [])
        heads = list(result["signals"].values())
        self.assertEqual(len(heads), 2)
        names = {head["name"] for head in heads}
        self.assertIn("sig_bd_1_in", names)
        self.assertIn("sig_bd_1_out", names)
        entering = next(head for head in heads if head["name"] == "sig_bd_1_in")
        leaving = next(head for head in heads if head["name"] == "sig_bd_1_out")
        # The signaled straight runs from x=4096 toward x=2048. Both masts
        # stand on that side of the joint at x=2048.
        self.assertGreater(entering["mast"][0], 2048)
        self.assertGreater(leaving["mast"][0], 2048)
        self.assertLess(entering["face"][0], 0)
        self.assertGreater(leaving["face"][0], 0)
        self.assertEqual(entering["path"]["speed"], 5)
        self.assertEqual(leaving["path"]["speed"], 1)
        self.assertEqual(entering["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)
        self.assertEqual(leaving["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)
        self.assertTrue(any(block.get("feeler") for block in result["blocks"]))
        self.assertTrue(all(head["kind"] == "master" for head in heads))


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
