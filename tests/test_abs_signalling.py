"""ABS blocks, signals, and paths on a straight with one switch.

The switch is a one-switch interlocking. The toe holds a double head: top
is the straight leg, lower is the diverging leg. Each heel is its own
master. A plain end of track has no signal. A head that points into a
block which merely ends is green, not lunar. A leg that leaves the network
is a feeler, and the lever starts thrown when that route is the diverging
one.
"""

import json
import math
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

import numpy as np

from railmancer import cfg, lines, track, vmfpy
from railmancer.signalling import (
    ASPECT_FLASHING,
    ASPECT_GREEN,
    ASPECT_LUNAR,
    ASPECT_RED,
    ASPECT_YELLOW,
    HEAD_TOP_Z,
    RAILHEAD_BELOW_ORIGIN,
    SIGNAL_MODEL,
    SPEED_FULL,
    SPEED_RESTRICTED,
    _chord_deviation,
    _head_entity,
    _nodes_by_deviation,
    _nudge_masts,
    apply,
    aspect,
    chord_limit,
    plan as _plan,
    signal_system,
    validate,
    write_files,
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
REFERENCE = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
LIBRARY = {"straight.mdl": STRAIGHT, "switch.mdl": SWITCH, "long.mdl": dict(STRAIGHT, Move=[-8192, 0, 0], Length=8192)}
CURVE = {
    "StartDirection": "0fw",
    "EndDirection": "8lt",
    "Move": [-3072, -3072, 0],
    "Length": 4800,
    "Radius": 3072,
    "GradeLevel": 0,
}


def _straight(origin, model="straight.mdl", visgroup="23", visgroups=None):
    prop = {
        "mdl": model,
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": visgroup,
    }
    if visgroups is not None:
        prop["visgroups"] = visgroups
    return prop


def _layout():
    # Approach ends at the switch point. The main leg continues on y=0.
    # The thrown leg steps to y=-192. All three straights are trackhammer.
    return [
        _straight((4096, 0, 0)),
        {
            "classname": "tp3_switch",
            "mdl": "switch.mdl",
            "pos": (2048, 0, 0),
            "ang": (0, 0, 0),
            "visgroup": "23",
            "lever": "switch_1",
        },
        _straight((1024, 0, 0)),
        _straight((1024, -192, 0)),
    ]


def _nodes(result):
    found = []
    for text in result["nodes"]:
        x, y, z = (int(part) for part in text.strip("[]").split())
        found.append((x, y, z))
    return found


def _at(result, x, y, z):
    pool = list(result["signals"].values()) + list(result["slaves"])
    return next(head for head in pool if head["pos"] == (x, y, z))


class AspectTests(unittest.TestCase):

    def test_red_lunar_yellow_flashing_and_green(self):

        self.assertEqual(aspect(True, SPEED_FULL, ASPECT_GREEN), ASPECT_RED)
        self.assertEqual(aspect(True, SPEED_RESTRICTED, None), ASPECT_RED)
        self.assertEqual(aspect(False, SPEED_RESTRICTED, ASPECT_GREEN), ASPECT_LUNAR)
        self.assertEqual(aspect(False, 0, ASPECT_GREEN), ASPECT_LUNAR)
        self.assertEqual(aspect(False, SPEED_FULL, ASPECT_RED), ASPECT_YELLOW)
        self.assertEqual(aspect(False, SPEED_FULL, ASPECT_LUNAR), ASPECT_YELLOW)
        self.assertEqual(aspect(False, SPEED_FULL, ASPECT_YELLOW), ASPECT_FLASHING)
        self.assertEqual(aspect(False, SPEED_FULL, ASPECT_FLASHING), ASPECT_GREEN)
        self.assertEqual(aspect(False, SPEED_FULL, ASPECT_GREEN), ASPECT_GREEN)
        self.assertEqual(aspect(False, SPEED_FULL, None), ASPECT_GREEN)


class SpacingTests(unittest.TestCase):

    def test_nodes_follow_chord_deviation_not_radius(self):

        self.assertEqual(chord_limit(), 32)
        radius = 3072
        points = []
        for step in range(65):
            angle = step / 64 * math.pi / 2
            points.append((radius * math.cos(angle), radius * math.sin(angle), 0.0))
        nodes = _nodes_by_deviation(points, 32)
        self.assertGreater(len(nodes), 2)
        self.assertLess(len(nodes), 20)
        for left, right in zip(nodes, nodes[1:]):
            span = []
            for point in points:
                along = (point[0] - left[0]) * (right[0] - left[0]) + (point[1] - left[1]) * (
                    right[1] - left[1]
                )
                if along < -1:
                    continue
                span.append(point)
                if abs(point[0] - right[0]) < 1 and abs(point[1] - right[1]) < 1:
                    break
            self.assertLessEqual(_chord_deviation(span), 32.01)

    def test_a_straight_keeps_its_two_ends_and_a_curve_does_not(self):

        straight = plan([_straight((0, 0, 0), model="long.mdl")], LIBRARY)
        self.assertEqual(len(straight["nodes"]), 2)
        curved = plan(
            [_straight((0, 0, 0), model="curve.mdl")],
            {"curve.mdl": CURVE},
        )
        self.assertGreater(len(curved["nodes"]), 2)
        self.assertEqual(validate(curved), [])


class SwitchLayoutTests(unittest.TestCase):

    def test_heads_face_the_train_and_protect_the_far_block(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        self.assertEqual(result["counts"]["blocks"], 3)
        self.assertEqual(result["thrown_levers"], set())
        self.assertEqual(len(result["signals"]), 4)
        self.assertEqual(result["slaves"], [])
        self.assertFalse(any("_out" in name for name in result["signals"]))
        for head in result["signals"].values():
            self.assertEqual(head["kind"], "master")
            self.assertEqual(head["path"]["speed"], SPEED_FULL)
            self.assertNotIn("nextsignal", head["path"])
            self.assertEqual(head["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)

        toe = [head for head in result["signals"].values() if head["entrance"] == (1, 0)]
        self.assertEqual(sorted(head["pos"][2] for head in toe), [96, HEAD_TOP_Z])
        top = next(head for head in toe if head["pos"][2] == HEAD_TOP_Z)
        lower = next(head for head in toe if head["pos"][2] == 96)
        self.assertEqual(top["yaw"], 0)
        self.assertEqual(top["mast"][0], 2112)
        self.assertEqual(top["mast"][1], -128)
        self.assertEqual(lower["mast"], top["mast"])
        # Cab point is on the approach centerline, at the railhead.
        self.assertEqual(top["cs_pos"], (3072, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertEqual(lower["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)
        self.assertFalse(top["path"]["divergence"])
        self.assertTrue(lower["path"]["divergence"])
        self.assertEqual(top["path"]["switchlist"], {})
        self.assertEqual(lower["path"]["switchlist"], {})
        self.assertEqual(top["route_switchlist"], {"switch_1": False})
        self.assertEqual(lower["route_switchlist"], {"switch_1": True})
        self.assertNotEqual(top["path"]["block"], lower["path"]["block"])

        heels = [head for head in result["signals"].values() if head["dest"] == (1, 0)]
        self.assertEqual(len(heels), 2)
        for heel in heels:
            self.assertEqual(heel["yaw"], 180)
            self.assertEqual(heel["kind"], "master")
            self.assertNotIn(heel["path"]["block"], {top["path"]["block"], lower["path"]["block"]})

        xs = [node[0] for node in _nodes(result)]
        self.assertTrue(all(x <= 1024 or x >= 2048 for x in xs))
        # Toe portal is x=2048, heel portal is x=1024. Each block end
        # retreats by the 256 backoff.
        main = [node[0] for node in _nodes(result) if node[1] == 0]
        self.assertIn(2304, main)
        self.assertIn(768, main)
        self.assertNotIn(2048, main)
        self.assertNotIn(1024, main)
        self.assertTrue(all(node[2] == -RAILHEAD_BELOW_ORIGIN for node in _nodes(result)))
        for chain in result["chains"].values():
            self.assertEqual(len(chain["Nodes"]), 2)

    def test_reference_switch_matches_the_hand_built_masts(self):

        routes = track.process_file(REFERENCE)
        library = {"straight.mdl": STRAIGHT, REFERENCE: routes}
        props = [
            _straight((2048, 0, 0)),
            {
                "classname": "tp3_switch",
                "mdl": REFERENCE,
                "pos": (0, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "switch_1",
            },
            _straight((-768, 0, 0)),
            _straight((-1536, -192, 0)),
        ]
        result = plan(props, library)
        self.assertEqual(validate(result), [])
        self.assertEqual(result["slaves"], [])
        heads = list(result["signals"].values())
        top = next(head for head in heads if head["entrance"] == (1, 0) and not head["diverging"])
        lower = next(head for head in heads if head["entrance"] == (1, 0) and head["diverging"])
        main_heel = next(head for head in heads if head["entrance"] == (1, 1))
        div_heel = next(head for head in heads if head["entrance"] == (1, 2))
        self.assertEqual(top["mast"], (64, -128, -16))
        self.assertEqual(top["pos"][2], 152)
        self.assertEqual(lower["pos"][2], 96)
        self.assertEqual(lower["mast"], top["mast"])
        self.assertEqual(top["cs_pos"], (1024, 0, -RAILHEAD_BELOW_ORIGIN))
        self.assertEqual(top["yaw"], 0)
        self.assertEqual(main_heel["mast"], (-832, 128, -16))
        self.assertEqual(main_heel["yaw"], 180)
        self.assertEqual(main_heel["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)
        self.assertEqual(div_heel["kind"], "master")
        self.assertEqual(div_heel["mast"], (-1600, -320, -16))
        self.assertEqual(div_heel["yaw"], 180)

    def test_unsignaled_leg_keeps_the_mast_set_and_a_feeler(self):

        props = _layout()
        props[3]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        self.assertEqual(result["thrown_levers"], set())
        self.assertEqual(sum(1 for block in result["blocks"] if block.get("feeler")), 1)
        self.assertEqual(result["slaves"], [])
        yard = next(
            head
            for head in result["signals"].values()
            if head["path"]["speed"] == SPEED_RESTRICTED and head["path"].get("block")
        )
        feeler = yard["path"]["block"]
        self.assertTrue(any(block["name"] == feeler and block.get("feeler") for block in result["blocks"]))
        # The yard head stands on the signaled toe, not down the unsignaled leg.
        self.assertGreater(yard["pos"][0], 2000)
        far = [
            head
            for head in result["signals"].values()
            if head["pos"][1] < -200 and head["pos"][0] < 400
        ]
        self.assertEqual(far, [])

    def test_only_the_diverging_leg_starts_the_switch_thrown(self):

        props = _layout()
        props[2]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(result["thrown_levers"], {"switch_1"})
        self.assertEqual(result["slaves"], [])
        self.assertTrue(any(block.get("feeler") for block in result["blocks"]))
        self.assertEqual(validate(result), [])

    def test_a_yard_switch_inside_the_feeler_is_one_skipped_walk(self):

        spur = dict(STRAIGHT, Move=[-512, 0, 0], Length=512)
        library = dict(LIBRARY)
        library["spur.mdl"] = spur
        props = _layout()
        props[3]["visgroup"] = "9"
        props[3]["mdl"] = "spur.mdl"
        props.extend(
            [
                {
                    "classname": "tp3_switch",
                    "mdl": "switch.mdl",
                    "pos": (512, -192, 0),
                    "ang": (0, 0, 0),
                    "visgroup": "9",
                    "lever": "yard_1",
                },
                _straight((512 - 1024, -192, 0), visgroup="9"),
                _straight((512 - 1024, -192 - 192, 0), visgroup="9"),
            ]
        )
        result = plan(props, library, signaled_ids=set())
        self.assertEqual(validate(result), [])
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        chain = result["chains"][feeler["name"]]
        self.assertIn(True, chain["Skips"])
        self.assertTrue(any(chain["Nodes"].count(node) > 1 for node in chain["Nodes"]))
        self.assertTrue(all(left != right for left, right in zip(chain["Nodes"], chain["Nodes"][1:])))
        self.assertEqual(len(chain["Skips"]), len(chain["Nodes"]) - 1)

    def test_feeler_length_zero_stays_lunar_without_a_block(self):

        previous = cfg.CFG
        cfg.CFG = {"feeler_length": 0, "block_backoff": 256}
        try:
            props = _layout()
            props[3]["visgroup"] = "9"
            result = plan(props, LIBRARY, signaled_ids=set())
        finally:
            cfg.CFG = previous
        self.assertFalse(any(block.get("feeler") for block in result["blocks"]))
        yard = [
            head
            for head in result["signals"].values()
            if head["path"]["speed"] == SPEED_RESTRICTED and head["pos"][0] > 2000
        ]
        self.assertTrue(yard)
        self.assertNotIn("block", yard[0]["path"])

    def test_close_switches_become_an_interlocking(self):

        short = dict(STRAIGHT, Move=[-256, 0, 0], Length=256)
        library = dict(LIBRARY)
        library["short.mdl"] = short
        props = [
            _straight((4096, 0, 0)),
            {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": (2048, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "switch_a",
            },
            _straight((1024, 0, 0), model="short.mdl"),
            {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": (768, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "switch_b",
            },
            _straight((-256, 0, 0)),
        ]
        result = plan(props, library)
        self.assertEqual(validate(result), [])
        # The short joining straight is inside the interlocking: no detection
        # block there, and a mast at each exit instead of the old warning.
        self.assertEqual(result["counts"]["blocks"], 2)
        self.assertGreater(result["counts"]["signals"], 0)
        self.assertEqual(result["warnings"], [])
        xs = [int(text.strip("[]").split()[0]) for text in result["nodes"]]
        self.assertTrue(xs)
        self.assertTrue(all(x <= 768 or x >= 2048 for x in xs))

    def test_signaled_handmade_track_joins_trackhammer_track(self):

        props = [
            _straight((2048, 0, 0)),
            _straight((0, 0, 0), visgroup="5", visgroups=["5"]),
            _straight((-2048, 0, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids={"5"})
        signaled = [block for block in result["blocks"] if not block.get("feeler")]
        self.assertEqual(len(signaled), 1)
        xs = [node[0] for node in signaled[0]["nodes"]]
        self.assertIn(2048, xs)
        # The dark joint at x=-2048. An unfouled mast stands 64 in, and the
        # block retreats by the 256 backoff, which is further than 64+64.
        self.assertIn(-1792, xs)
        self.assertNotIn(-2048, xs)
        self.assertNotIn(-4096, xs)
        self.assertEqual(len(xs), 2)

    def test_no_signaled_visgroup_is_an_empty_network(self):

        result = plan([_straight((0, 0, 0), visgroup="9")], LIBRARY, signaled_ids=set())
        self.assertEqual(result["counts"]["blocks"], 0)
        self.assertEqual(result["counts"]["signals"], 0)
        self.assertEqual(validate(result), [])


    def test_a_northbound_mast_is_not_mirrored(self):

        # The X-axis layout, turned 90 degrees. Travel is -Y, so the toe
        # heads face +Y. The old yaw was -90, which canted them off the rail.
        # The head's forward offset rotates with that yaw around the mast.
        props = []
        for prop in _layout():
            turned = dict(prop)
            x, y, z = prop["pos"]
            turned["pos"] = (-y, x, z)
            turned["ang"] = (0, 90, 0)
            props.append(turned)
        result = plan(props, LIBRARY)
        self.assertEqual(validate(result), [])
        toes = [head for head in result["signals"].values() if head.get("entrance") == (1, 0)]
        self.assertTrue(toes)
        top = next(head for head in toes if head["slot"] == 0)
        self.assertEqual(top["yaw"], 90)
        self.assertEqual(top["pos"][0], top["mast"][0])
        self.assertGreater(top["pos"][1], top["mast"][1])

    def test_graded_nodes_stay_on_the_railhead(self):

        vmf = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "..",
        )
        # The owner file is not in the repo. The moves below are the ones
        # encoded in its graded straight and 90-degree arc.
        upload = (
            "/home/ubuntu/.cursor/projects/agent-repos-railmancer/uploads/"
            "36da370a0de5bb927301c99fcbd6b846d57b91331cefdbf1e68b7336d8fc7f3b_02ed.vmf"
        )
        if os.path.isfile(upload):
            with open(upload, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            self.assertIn("s4096_0fw_234pg_+4096x00000x+096up.mdl", text)
            self.assertIn("a0fw_8rt_right_236pg_+4096x+4096x+152up.mdl", text)
        grade = dict(STRAIGHT, Move=[-4096, 0, 96], Length=4096, GradeLevel=234)
        arc = dict(
            CURVE,
            Move=[-4096, -4096, 152],
            Length=6400,
            Radius=4096,
            GradeLevel=236,
        )
        straight = plan([_straight((0, 0, 0), model="grade.mdl")], {"grade.mdl": grade})
        # Prop origin grade, then the railhead 8 below it.
        self.assertEqual(
            sorted(node[2] for node in _nodes(straight)),
            [-RAILHEAD_BELOW_ORIGIN, 96 - RAILHEAD_BELOW_ORIGIN],
        )
        curved = plan([_straight((0, 0, 1000), model="arc.mdl")], {"arc.mdl": arc})
        zs = [node[2] for node in _nodes(curved)]
        self.assertGreater(len(zs), 2)
        self.assertEqual(min(zs), 1000 - RAILHEAD_BELOW_ORIGIN)
        self.assertEqual(max(zs), 1152 - RAILHEAD_BELOW_ORIGIN)
        for zed in zs:
            self.assertGreaterEqual(zed, 1000 - RAILHEAD_BELOW_ORIGIN)
            self.assertLessEqual(zed, 1152 - RAILHEAD_BELOW_ORIGIN)

    def test_a_mast_stands_off_the_rail(self):

        piece = {
            "switch": False,
            "signaled": True,
            "positions": [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)],
            "plain": STRAIGHT,
            "yaw": 0.0,
            "radius": 0,
            "ends": ((0, 0), (1, 0)),
            "outward": ((1.0, 0.0), (-1.0, 0.0)),
        }
        head = {
            "mast_key": (1, 0, 0),
            "interlocking": True,
            "face": (1.0, 0.0),
            "guide": [(0.0, 0.0, 0.0), (800.0, 0.0, 0.0)],
            "rail_z": 0.0,
            "rung": HEAD_TOP_Z,
            "head_offset": (16.0, 0.0),
            "slot": 0,
            "mast": (0.0, 0.0, -16.0),
            "pos": (0.0, 0.0, HEAD_TOP_Z),
            "bracket": (0.0, 0.0, HEAD_TOP_Z - 8),
            "yaw": 0,
            "path": {},
        }
        piece["prop"] = piece
        _encode_track([], {})
        lines.Beziers = []
        lines.write_bezier_points(
            (0.0, 0.0, 0.0),
            (800.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (-1.0, 0.0, 0.0),
            owner=id(piece),
        )
        lines.encode_lines()
        _nudge_masts([piece], [head])
        self.assertEqual(head["mast"][1], -128)
        self.assertGreater(head["mast"][0], 0)
        self.assertEqual(head["cs_pos"][2], -RAILHEAD_BELOW_ORIGIN)
        self.assertFalse(head.get("dwarf"))

    def test_signaling_flag_drops_a_parallel_track(self):

        props = [
            _straight((0, 0, 0)),
            _straight((0, -192, 0)),
            _straight((0, -384, 0)),
        ]
        props[2]["signaled"] = False
        result = plan(props, LIBRARY)
        self.assertEqual(result["counts"]["blocks"], 2)
        self.assertTrue(all(node[1] > -300 for node in _nodes(result)))

    def test_feeler_starts_past_the_signaled_switch(self):

        props = _layout()
        props[3]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        feeler = next(block for block in result["blocks"] if block.get("feeler"))
        xs = [node[0] for node in feeler["nodes"]]
        # The diverging leg ends at x=1024. The feeler starts a backoff
        # down that leg, not on the frog.
        self.assertNotIn(2048, xs)
        self.assertNotIn(1024, xs)
        self.assertTrue(all(x <= 1024 - 256 for x in xs))

    def test_interlocking_heads_show_occupancy_on_an_empty_switchlist(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        toe = [head for head in result["signals"].values() if head["entrance"] == (1, 0)]
        self.assertEqual(len(toe), 2)
        blocks = set()
        for head in result["signals"].values():
            self.assertEqual(head["path"]["switchlist"], {})
            self.assertEqual(result["paths"][head["name"]], [head["path"]])
            self.assertTrue(head["path"].get("block"))
        for head in toe:
            blocks.add(head["path"]["block"])
            self.assertTrue(head["route_switchlist"])
            self.assertEqual(aspect(False, head["path"]["speed"], None), ASPECT_GREEN)
            self.assertEqual(aspect(True, head["path"]["speed"], None), ASPECT_RED)
        self.assertEqual(len(blocks), 2)

    def test_upstream_signal_watches_the_lined_head(self):

        # Switch A looks across a long block at switch B. B's diverging leg
        # is a yard feeler, so that mast is two heads. A's main head is the
        # distant signal: the paths follow B, and A's own lever stays off them.
        def lever(origin, name):
            return {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": origin,
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": name,
            }

        props = [
            lever((6144, 0, 0), "switch_a"),
            _straight((5120, 0, 0)),
            _straight((5120, -192, 0)),
            lever((3072, 0, 0), "switch_b"),
            _straight((2048, 0, 0)),
            _straight((2048, -192, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        signals = list(result["signals"].values())
        main = next(
            head
            for head in signals
            if head.get("route_switchlist") == {"switch_b": False} and head.get("face") == (1.0, 0.0)
        )
        yard = next(
            head
            for head in signals
            if head.get("route_switchlist") == {"switch_b": True} and head.get("face") == (1.0, 0.0)
        )
        self.assertEqual(main["path"]["switchlist"], {})
        self.assertEqual(yard["path"]["switchlist"], {})
        self.assertEqual(result["paths"][main["name"]], [main["path"]])
        self.assertEqual(result["paths"][yard["name"]], [yard["path"]])
        self.assertNotIn("nextsignal", main["path"])
        self.assertEqual(aspect(False, main["path"]["speed"], None), ASPECT_GREEN)
        self.assertEqual(aspect(True, main["path"]["speed"], None), ASPECT_RED)
        self.assertEqual(aspect(False, yard["path"]["speed"], None), ASPECT_LUNAR)
        self.assertEqual(aspect(True, yard["path"]["speed"], None), ASPECT_RED)

        upstream = next(
            head
            for head in signals
            if head.get("route_switchlist") == {"switch_a": False} and head.get("face") == (1.0, 0.0)
        )
        paths = result["paths"][upstream["name"]]
        self.assertEqual(
            [(path["switchlist"], path.get("nextsignal")) for path in paths],
            [
                ({"switch_b": False}, main["name"]),
                ({"switch_b": True}, yard["name"]),
                ({}, main["name"]),
            ],
        )
        for path in paths:
            self.assertNotIn("switch_a", path["switchlist"])
            self.assertEqual(path["block"], upstream["path"]["block"])
            self.assertEqual(path["speed"], upstream["path"]["speed"])
            self.assertEqual(path["divergence"], upstream["path"]["divergence"])
        self.assertEqual(upstream["path"]["switchlist"], {})
        self.assertEqual(upstream["path"]["nextsignal"], main["name"])
        master = next(
            entity
            for entity in result["entities"]
            if entity.get("classname") == "tp3_signal_master"
            and entity.get("targetname") == upstream["name"]
        )
        self.assertEqual(master["nextsignal"], main["name"])
        self.assertEqual(master["block"], upstream["path"]["block"])

        def lined(thrown):
            state = {} if thrown is None else {"switch_b": thrown}
            for path in paths:
                if all(state.get(name) == value for name, value in path["switchlist"].items()):
                    return path
            self.fail("no path matched")

        main_path = lined(False)
        yard_path = lined(True)
        self.assertEqual(main_path["nextsignal"], main["name"])
        self.assertEqual(yard_path["nextsignal"], yard["name"])
        self.assertEqual(lined(None)["switchlist"], {})
        self.assertEqual(lined(None)["nextsignal"], main["name"])
        self.assertEqual(
            aspect(False, main_path["speed"], aspect(False, main["path"]["speed"], None)),
            ASPECT_GREEN,
        )
        self.assertEqual(
            aspect(False, yard_path["speed"], aspect(False, yard["path"]["speed"], None)),
            ASPECT_YELLOW,
        )
        self.assertEqual(
            aspect(False, yard_path["speed"], aspect(True, yard["path"]["speed"], None)),
            ASPECT_YELLOW,
        )

        heel = next(
            head
            for head in signals
            if head.get("route_switchlist") == {"switch_b": False} and head.get("face") == (-1.0, 0.0)
        )
        self.assertEqual(result["paths"][heel["name"]], [heel["path"]])
        self.assertEqual(heel["path"]["switchlist"], {})


class OutputTests(unittest.TestCase):

    def setUp(self):

        self._cfg = cfg.CFG
        self._entities = list(vmfpy.Entities)
        self._id = getattr(vmfpy, "ID", 1000)
        cfg.CFG = {"abs_signalling_enabled": True, "abs_data_dir": ""}
        vmfpy.Entities = []

    def tearDown(self):

        cfg.CFG = self._cfg
        vmfpy.Entities = self._entities
        vmfpy.ID = self._id

    def test_files_and_vmf_entities(self):

        result = plan(_layout(), LIBRARY)
        directory = tempfile.mkdtemp()
        written = write_files(directory, "railmancer_512", result)
        self.assertTrue(written["nodes"].endswith(os.path.join("nodes", "railmancer_512.lua")))
        for path in written.values():
            with open(path, encoding="utf-8") as handle:
                json.load(handle)
        with open(written["nodes"], encoding="utf-8") as handle:
            raw = handle.read()
        self.assertIn("\n\t", raw)
        self.assertNotIn("\n  ", raw)
        with open(written["system"], encoding="utf-8") as handle:
            system = json.load(handle)
        self.assertIn('return "Flashing Yellow"', system["func_text"])
        self.assertIn('return "Lunar"', system["func_text"])
        self.assertEqual(system["sigtypes"]["rx"][ASPECT_FLASHING]["bg1"], "5")
        self.assertEqual(system["sigtypes"]["rx"][ASPECT_LUNAR]["bg1"], "3")
        self.assertEqual(system["sigtypes"]["rx"][ASPECT_RED]["bg2"], "1")
        vmfpy.Entities = list(result["entities"])
        vmfpy.ID = 1000
        text = vmfpy.synthesize_entities(vmfpy.Entities)
        self.assertEqual(text.count('"classname" "tp3_signal_block"'), 3)
        self.assertEqual(text.count('"classname" "tp3_signal_master"'), 4)
        mast_keys = [ent.get("group_key") for ent in result["entities"] if ent.get("group_key")]
        self.assertEqual(len(set(mast_keys)), 3)
        self.assertTrue(all(key[0] == "mast" for key in mast_keys))
        self.assertEqual(text.count('"classname" "tp3_signal_slave"'), 0)
        self.assertIn(SIGNAL_MODEL, text)
        self.assertIn("bracket_1_single.mdl", text)
        self.assertNotIn("bracket_1_double.mdl", text)
        self.assertIn("mast_type2_12ft.mdl", text)
        self.assertNotIn('"slave_1"', text)
        self.assertIn('"visgroupid" "32"', text)
        self.assertIn('"cs_pos"', text)
        self.assertNotIn('"targetname" "switch_1"', text)

    def test_thrown_lever_uses_targetstate(self):

        props = _layout()
        props[2]["visgroup"] = "9"
        lever = {
            "classname": "tp3_switch_lever_anim",
            "lever": "switch_1",
            "pos": (0, 0, 0),
            "ang": (0, 0, 0),
            "mdl": "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl",
        }
        vmfpy.Entities = list(props) + [lever]
        directory = tempfile.mkdtemp()
        cfg.CFG["abs_data_dir"] = directory
        _encode_track(props, LIBRARY)
        result = apply("outmap", props=props, library=LIBRARY)
        self.assertEqual(lever["targetstate"], "1")
        self.assertTrue(
            os.path.isfile(os.path.join(directory, "lua", "trakpak3", "nodes", "outmap.lua"))
        )
        vmfpy.Entities = [lever]
        vmfpy.ID = 1000
        text = vmfpy.synthesize_entities(vmfpy.Entities)
        self.assertIn('"targetstate" "1"', text)
        self.assertIn("switch_1", result["thrown_levers"])

    def test_toggle_adds_nothing(self):

        cfg.CFG["abs_signalling_enabled"] = False
        vmfpy.Entities = [_straight((0, 0, 0))]
        before = len(vmfpy.Entities)
        self.assertIsNone(apply("tiny", output_dir=tempfile.mkdtemp(), props=vmfpy.Entities, library=LIBRARY))
        self.assertEqual(len(vmfpy.Entities), before)


def _signal_head(dwarf):

    return {
        "name": "sig_1",
        "yaw": 0.0,
        "pos": (0.0, 0.0, 0.0),
        "cs_pos": (128.0, 0.0, -8.0),
        "path": {},
        "dwarf": dwarf,
    }


class DwarfSignalTests(unittest.TestCase):

    def test_dwarf_rx_bodygroups_light_both_lenses(self):

        types = signal_system()["sigtypes"]
        dwarf = types["dwarf_rx"]
        expected = {
            ASPECT_RED: "1 0",
            ASPECT_LUNAR: "0 3",
            ASPECT_YELLOW: "0 4",
            ASPECT_FLASHING: "0 5",
            ASPECT_GREEN: "0 6",
        }
        for name, body in expected.items():
            self.assertEqual(dwarf[name]["bg1"], body)
            self.assertEqual(dwarf[name]["bg2"], body)
            self.assertEqual(dwarf[name]["bg3"], body)
        rx = types["rx"]
        self.assertEqual(rx[ASPECT_RED]["bg1"], "1")
        self.assertEqual(rx[ASPECT_LUNAR]["bg1"], "3")
        self.assertEqual(rx[ASPECT_YELLOW]["bg1"], "4")
        self.assertEqual(rx[ASPECT_FLASHING]["bg1"], "5")
        self.assertEqual(rx[ASPECT_GREEN]["bg1"], "6")

    def test_dwarf_heads_use_dwarf_rx(self):

        self.assertEqual(_head_entity(_signal_head(False))["sigtype"], "rx")
        self.assertEqual(_head_entity(_signal_head(True))["sigtype"], "dwarf_rx")
