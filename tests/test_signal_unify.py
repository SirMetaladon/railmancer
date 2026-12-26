"""One signal system: plain joints, short joins, long runs, and the manual visgroup."""

import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, track
from railmancer.signalling import (
    HULL_CLEAR,
    MAST_CLEAR,
    MAST_OUT,
    RAILHEAD_BELOW_ORIGIN,
    _segments_polyline,
    _snap_point,
    _trim_segments,
    interlock_span,
    min_block_length,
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
    previous = cfg.CFG.get("signal_system")
    cfg.CFG["signal_system"] = "boss"
    try:
        return _plan(
            props,
            library,
            signaled_ids=signaled_ids,
            interlocking_ids=interlocking_ids,
            signal_system="boss",
        )
    finally:
        if previous is None:
            cfg.CFG.pop("signal_system", None)
        else:
            cfg.CFG["signal_system"] = previous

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
        # The signaled straight runs from x=4096 toward the joint at x=2048.
        # Each signal starts 64 from that joint on its own side and faces away.
        self.assertEqual(entering["mast"][0], 2048 - MAST_OUT)
        self.assertEqual(leaving["mast"][0], 2048 + MAST_OUT)
        self.assertEqual(leaving["mast"][0] - entering["mast"][0], 2 * MAST_OUT)
        # Entering faces the dark (-X): that train travels +X, right is -Y.
        # Leaving faces the block (+X): that train travels -X, right is +Y.
        self.assertEqual(entering["mast"][1], -int(MAST_CLEAR))
        self.assertEqual(leaving["mast"][1], int(MAST_CLEAR))
        self.assertEqual(entering["cs_pos"][0], 960)
        self.assertEqual(leaving["cs_pos"][0], 3136)
        self.assertLess(entering["face"][0], 0)
        self.assertGreater(leaving["face"][0], 0)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        # Nodes stop at the signal, 64 from the joint.
        self.assertEqual(min(node[0] for node in signaled["nodes"]), 2048 + 64)
        self.assertEqual(max(node[0] for node in feeler["nodes"]), 2048 - 64)
        self.assertEqual(entering["path"]["speed"], 5)
        self.assertEqual(leaving["path"]["speed"], 1)
        self.assertEqual(entering["cs_pos"], (960, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertEqual(leaving["cs_pos"], (3136, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertTrue(all(head["kind"] == "master" for head in result["signals"].values()))

    def test_a_fouled_side_keeps_the_pair_facing_away(self):
        # Dark track 80 off the joint, on the entering train's right (-Y).
        # That side is fouled for the whole approach, so the entering signal
        # takes the other side at the same station instead of sharing the
        # leaving mast.
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
            _straight((2048, -80, 0), visgroup="9"),
        ]
        result, entering, leaving = self._pair(props, library)
        self.assertEqual(len(result["signals"]), 2)
        self.assertNotEqual(entering["mast"], leaving["mast"])
        self.assertGreater(entering["mast"][1], 0)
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
            _straight((2448, 40, 0), model="foul.mdl", visgroup="9"),
        ]
        result, _entering, leaving = self._pair(props, library)
        portal = 2048
        self.assertGreaterEqual(leaving["mast"][0], portal + 64)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        end = min(node[0] for node in signaled["nodes"])
        self.assertAlmostEqual(end, leaving["mast"][0], delta=16)
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        self.assertEqual(max(node[0] for node in feeler["nodes"]), portal - 64)

    def test_nodes_stop_at_the_plain_joint_signal(self):
        dark = dict(STRAIGHT, Move=[-2048, 0, 0], Length=2048)
        library = dict(LIBRARY)
        library["dark.mdl"] = dark
        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
        ]
        result, _entering, leaving = self._pair(props, library)
        self.assertEqual(leaving["mast"][0], 2048 + MAST_OUT)
        signaled = next(block for block in result["blocks"] if not block.get("feeler"))
        self.assertEqual(min(node[0] for node in signaled["nodes"]), 2048 + 64)
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        self.assertEqual(max(node[0] for node in feeler["nodes"]), 2048 - 64)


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
        points = [head for head in result["signals"].values() if head.get("entrance") == (1, 0)]
        self.assertEqual(len(points), 2)
        self.assertEqual(result["warnings"], [])
        xs = [node[0] for node in _nodes(result)]
        # The sliver is x=1024..992. It stays inside the interlocking, and
        # the adjacent chains invade it.
        signaled = [block for block in result["blocks"] if not block.get("feeler")]
        self.assertTrue(
            any(node[0] <= 1024 for block in signaled for node in block["nodes"])
        )
        self.assertTrue(all(node[2] == -RAILHEAD_BELOW_ORIGIN for node in _nodes(result)))

    def test_a_long_run_does_not_merge(self):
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

    def test_connected_manual_pieces_are_one_interlocking_invaded_from_both_ends(self):
        props = [
            _straight((10048, 0, 0)),
            _switch((8000, 0, 0), "a", visgroup="7", visgroups=["7"]),
            _straight((6976, 0, 0), model="long.mdl", visgroup="7", visgroups=["7"]),
            _switch((-1216, 0, 0), "b", visgroup="7", visgroups=["7"]),
            _straight((-2240, 0, 0)),
        ]
        result = plan(props, LIBRARY, signaled_ids=set(), interlocking_ids={"7"})
        self.assertEqual(validate(result), [])
        xs = [node[0] for node in _nodes(result)]
        # The long manual straight stays inside the plant. Both outer
        # blocks invade it until they meet the far entrance node.
        self.assertTrue(any(x >= 8000 for x in xs))
        self.assertTrue(any(x <= -2240 for x in xs))
        signaled = [block for block in result["blocks"] if not block.get("feeler")]
        self.assertEqual(len(signaled), 2)
        west = next(block for block in signaled if any(node[0] >= 8000 for node in block["nodes"]))
        east = next(block for block in signaled if any(node[0] <= -2240 for node in block["nodes"]))
        self.assertTrue(any(node[0] <= -2240 for node in west["nodes"]))
        self.assertTrue(any(node[0] >= 8000 for node in east["nodes"]))
        self.assertGreater(result["counts"]["signals"], 0)


def _switches_joined_by(length):
    # West points at 2048, main-leg end at 1024. The joining straight runs
    # `length` units from that end to the east points.
    east = 1024 - length
    library = dict(LIBRARY)
    library["mid.mdl"] = dict(STRAIGHT, Move=[-length, 0, 0], Length=length)
    props = [
        _straight((4096, 0, 0)),
        _switch((2048, 0, 0), "west"),
        _straight((1024, 0, 0), model="mid.mdl"),
        _switch((east, 0, 0), "east"),
        _straight((east - 1024, 0, 0)),
    ]
    return props, library, east


def _signaled_blocks(result):
    return [block for block in result["blocks"] if not block.get("feeler")]


def _middle_blocks(result, east):
    return [
        block
        for block in _signaled_blocks(result)
        if any(east <= node[0] <= 1024 for node in block["nodes"])
    ]


class BlockLengthTests(unittest.TestCase):

    def test_default_merge_threshold_is_the_interlocking_span(self):
        self.assertEqual(min_block_length(), 1024)
        self.assertEqual(interlock_span(), 1024)

    def test_nine_hundred_merges_and_twelve_hundred_stays_a_block(self):
        short, library, east = _switches_joined_by(900)
        merged = plan(short, library)
        self.assertEqual(validate(merged), [])
        self.assertEqual(len(_signaled_blocks(merged)), 2)
        merged_blocks = _signaled_blocks(merged)
        self.assertTrue(any(node[0] <= east for node in merged_blocks[0]["nodes"]))
        self.assertTrue(any(node[0] >= 2048 for node in merged_blocks[0]["nodes"]))
        self.assertTrue(any(node[0] <= east for node in merged_blocks[1]["nodes"]))
        self.assertTrue(any(node[0] >= 2048 for node in merged_blocks[1]["nodes"]))

        long, library, east = _switches_joined_by(1200)
        separate = plan(long, library)
        self.assertEqual(validate(separate), [])
        self.assertEqual(len(_signaled_blocks(separate)), 3)
        self.assertTrue(_middle_blocks(separate, east))

    def test_config_shifts_the_merge_threshold(self):
        previous = cfg.CFG
        try:
            cfg.CFG = {
                "signaled_stretch_shorter_than_this_is_one_interlocking": 2048
            }
            self.assertEqual(interlock_span(), 2048)
            props, library, east = _switches_joined_by(1600)
            raised = plan(props, library)
            self.assertEqual(validate(raised), [])
            raised_blocks = _signaled_blocks(raised)
            self.assertEqual(len(raised_blocks), 2)
            for block in raised_blocks:
                self.assertTrue(any(node[0] <= east for node in block["nodes"]))
                self.assertTrue(any(node[0] >= 2048 for node in block["nodes"]))
        finally:
            cfg.CFG = previous
