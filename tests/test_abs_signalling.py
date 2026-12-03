"""ABS blocks, signals, and paths on a straight with one switch.

The switch's toe holds a double head: top is the straight leg, lower is the
diverging leg. The two heels are one signal, master on the main and a slave
on the siding. A plain end has an entrance signal and a lunar signal. Switch
position is not part of the path. A leg that leaves the network is not
signaled: the other two legs become one block, and the lever starts thrown
when that route is the diverging one.
"""

import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, track, vmfpy
from railmancer.signalling import (
    ASPECT_FLASHING,
    ASPECT_GREEN,
    ASPECT_LUNAR,
    ASPECT_RED,
    ASPECT_YELLOW,
    CURVE_SPACING_MIN,
    HEAD_TOP_Z,
    LATERAL,
    SIGNAL_MODEL,
    SPEED_FULL,
    SPEED_RESTRICTED,
    apply,
    aspect,
    curve_spacing,
    plan,
    validate,
    write_files,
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

    def test_radius_over_three_on_the_grid_with_a_floor(self):

        self.assertEqual(curve_spacing(2048), CURVE_SPACING_MIN)
        self.assertEqual(CURVE_SPACING_MIN, 768)
        self.assertEqual(curve_spacing(3072), 1024)
        self.assertEqual(curve_spacing(4096), 1360)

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
        # Toe double head, heel master, three entrances, three lunar exits.
        self.assertEqual(len(result["signals"]), 9)
        self.assertEqual(len(result["slaves"]), 1)

        toe = [
            head
            for head in result["signals"].values()
            if head["pos"][0] == 2048 + 64 + 16 and head["pos"][1] == LATERAL
        ]
        self.assertEqual(sorted(head["pos"][2] for head in toe), [96, HEAD_TOP_Z])
        top = next(head for head in toe if head["pos"][2] == HEAD_TOP_Z)
        lower = next(head for head in toe if head["pos"][2] == 96)
        self.assertEqual(top["yaw"], 0)
        self.assertEqual(top["cs_pos"], (2048 + 1024, 0, HEAD_TOP_Z))
        self.assertEqual(lower["cs_pos"], (2048 + 1024, 0, 96))
        self.assertFalse(top["path"]["divergence"])
        self.assertTrue(lower["path"]["divergence"])
        self.assertEqual(top["path"]["switchlist"], {})
        self.assertEqual(lower["path"]["switchlist"], {})
        self.assertEqual(top["path"]["speed"], SPEED_FULL)
        self.assertNotEqual(top["path"]["block"], lower["path"]["block"])

        master = next(
            head
            for head in result["signals"].values()
            if head["mast"] == (1024 - 64, LATERAL, -16)
        )
        slave = result["slaves"][0]
        self.assertEqual(master["yaw"], 180)
        self.assertEqual(master["cs_pos"][0], 1024 - 1024)
        self.assertEqual(master["cs_pos"][1], 0)
        self.assertEqual(slave["name"], master["name"] + "_slave")
        self.assertEqual(slave["mast"], (1024 - 64, -192 - LATERAL, -16))
        self.assertEqual(abs(slave["yaw"]), 180)
        # The heel protects the approach, which is neither leg the toe heads protect.
        self.assertNotIn(
            master["path"]["block"],
            {top["path"]["block"], lower["path"]["block"]},
        )
        self.assertEqual(master["slave_names"], [slave["name"]])

        xs = [node[0] for node in _nodes(result)]
        self.assertTrue(all(x <= 1024 or x >= 2048 for x in xs))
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
        top = _at(result, 80, 96, 152)
        lower = _at(result, 80, 96, 96)
        master = _at(result, -848, 96, 152)
        slave = _at(result, -1616, -288, 152)
        self.assertEqual(top["mast"], (64, 96, -16))
        self.assertEqual(top["bracket"][2], 144)
        self.assertEqual(top["cs_pos"], (1024, 0, 152))
        self.assertEqual(top["yaw"], 0)
        self.assertEqual(lower["cs_pos"], (1024, 0, 96))
        self.assertEqual(master["mast"], (-832, 96, -16))
        self.assertEqual(master["bracket"][2], 142)
        self.assertEqual(master["cs_pos"], (-1792, 0, 152))
        self.assertEqual(master["yaw"], 180)
        self.assertEqual(slave["kind"], "slave")
        self.assertEqual(slave["mast"], (-1600, -288, -16))
        self.assertEqual(slave["name"], master["name"] + "_slave")
        self.assertIn("sig_sb_", top["name"])
        self.assertIn("sig_sb_", lower["name"])

    def test_unsignaled_leg_is_a_straight_through_block(self):

        props = _layout()
        props[3]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(result["counts"]["blocks"], 1)
        self.assertEqual(result["thrown_levers"], set())
        self.assertEqual(result["slaves"], [])
        self.assertTrue(all(not path["switchlist"] for paths in result["paths"].values() for path in paths))
        self.assertTrue(any(path["speed"] == SPEED_RESTRICTED for paths in result["paths"].values() for path in paths))
        ys = {node[1] for node in _nodes(result)}
        self.assertEqual(ys, {0})
        self.assertEqual(len(result["nodes"]), 2)
        self.assertEqual(validate(result), [])

    def test_only_the_diverging_leg_starts_the_switch_thrown(self):

        props = _layout()
        props[2]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(result["counts"]["blocks"], 1)
        self.assertEqual(result["thrown_levers"], {"switch_1"})
        self.assertEqual(result["slaves"], [])
        self.assertEqual(validate(result), [])

    def test_signaled_handmade_track_joins_trackhammer_track(self):

        props = [
            _straight((2048, 0, 0)),
            _straight((0, 0, 0), visgroup="5", visgroups=["5"]),
            _straight((-2048, 0, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids={"5"})
        self.assertEqual(result["counts"]["blocks"], 1)
        xs = [node[0] for node in _nodes(result)]
        self.assertIn(2048, xs)
        self.assertIn(-2048, xs)
        self.assertNotIn(-4096, xs)
        self.assertEqual(len(xs), 2)

    def test_no_signaled_visgroup_is_an_empty_network(self):

        result = plan([_straight((0, 0, 0), visgroup="9")], LIBRARY, signaled_ids=set())
        self.assertEqual(result["counts"]["blocks"], 0)
        self.assertEqual(result["counts"]["signals"], 0)
        self.assertEqual(validate(result), [])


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
        self.assertEqual(text.count('"classname" "tp3_signal_master"'), 9)
        self.assertEqual(text.count('"classname" "tp3_signal_slave"'), 1)
        self.assertIn(SIGNAL_MODEL, text)
        self.assertIn("bracket_1_double.mdl", text)
        self.assertIn("mast_type2_12ft.mdl", text)
        self.assertIn('"slave_1"', text)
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
