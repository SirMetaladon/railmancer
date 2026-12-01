"""ABS blocks, signals, and paths on a straight with one switch.

Three signaled pieces meet a switch: the approach, the straight leg, and
the siding. That is three blocks, a signal facing into each end, and a
full-speed normal path plus a restricted thrown path.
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

from railmancer import cfg, vmfpy
from railmancer.signalling import (
    ASPECT_APPROACH,
    ASPECT_CLEAR,
    ASPECT_RESTRICTING,
    ASPECT_STOP,
    LATERAL,
    NODE_SPACING,
    apply,
    aspect,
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
LIBRARY = {"straight.mdl": STRAIGHT, "switch.mdl": SWITCH}


def _straight(origin, visgroup="23", visgroups=None):
    prop = {
        "mdl": "straight.mdl",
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


class AspectTests(unittest.TestCase):

    def test_stop_restricting_clear_and_the_yellow_end(self):

        self.assertEqual(aspect(True, 5, ASPECT_CLEAR), ASPECT_STOP)
        self.assertEqual(aspect(False, 0, ASPECT_CLEAR), ASPECT_STOP)
        self.assertEqual(aspect(False, 1, ASPECT_CLEAR), ASPECT_RESTRICTING)
        self.assertEqual(aspect(False, 5, ASPECT_CLEAR), ASPECT_CLEAR)
        self.assertEqual(aspect(False, 5, ASPECT_APPROACH), ASPECT_CLEAR)
        self.assertEqual(aspect(False, 5, ASPECT_STOP), ASPECT_APPROACH)
        self.assertEqual(aspect(False, 5, None), ASPECT_APPROACH)


class SwitchLayoutTests(unittest.TestCase):

    def test_one_switch_makes_three_blocks_and_both_directions(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        self.assertEqual(result["counts"]["blocks"], 3)
        self.assertEqual(result["counts"]["signals"], 6)
        blocks = {signal["block"] for signal in result["signals"].values()}
        self.assertEqual(blocks, set(result["chains"]))
        for name in result["chains"]:
            governed = [
                signal for signal in result["signals"].values() if signal["block"] == name
            ]
            self.assertEqual(len(governed), 2)

        branched = [paths for paths in result["paths"].values() if len(paths) == 2]
        self.assertEqual(len(branched), 1)
        straight = next(path for path in branched[0] if path["switchlist"] == {"switch_1": False})
        thrown = next(path for path in branched[0] if path["switchlist"] == {"switch_1": True})
        self.assertEqual(straight["speed"], 5)
        self.assertFalse(straight["divergence"])
        self.assertEqual(thrown["speed"], 1)
        self.assertTrue(thrown["divergence"])
        self.assertIn(straight["block"], result["chains"])
        self.assertNotEqual(straight["nextsignal"], thrown["nextsignal"])
        self.assertEqual(
            result["signals"][straight["nextsignal"]]["block"]
            == result["signals"][thrown["nextsignal"]]["block"],
            False,
        )
        # The switch span itself, x from 1024 to 2048 on the main, has no node.
        xs = []
        for text in result["nodes"]:
            x, y, z = (int(part) for part in text.strip("[]").split())
            xs.append(x)
            self.assertEqual((x, y, z), tuple(round(v / 16) * 16 for v in (x, y, z)))
        self.assertTrue(all(x <= 1024 or x >= 2048 for x in xs))
        # 2048 units of straight is an end, a middle, and the other end.
        self.assertIn(3072, xs)
        for chain in result["chains"].values():
            for left, right in zip(chain["Nodes"], chain["Nodes"][1:]):
                self.assertNotEqual(left, right)
            self.assertGreaterEqual(len(chain["Nodes"]), 2)

    def test_unsignaled_leg_is_a_restricted_path_with_no_block(self):

        props = _layout()
        props[3]["visgroup"] = "9"
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(result["counts"]["blocks"], 2)
        branched = next(paths for paths in result["paths"].values() if len(paths) == 2)
        thrown = next(path for path in branched if path["switchlist"]["switch_1"] is True)
        self.assertEqual(thrown["speed"], 1)
        self.assertNotIn("block", thrown)
        self.assertNotIn("nextsignal", thrown)
        self.assertEqual(validate(result), [])

    def test_signaled_handmade_track_joins_trackhammer_track(self):

        props = [
            _straight((2048, 0, 0)),
            _straight((0, 0, 0), visgroup="5", visgroups=["5"]),
            _straight((-2048, 0, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids={"5"})
        self.assertEqual(result["counts"]["blocks"], 1)
        self.assertEqual(result["counts"]["signals"], 2)
        xs = [int(text.strip("[]").split()[0]) for text in result["nodes"]]
        self.assertIn(2048, xs)
        self.assertIn(-2048, xs)
        self.assertNotIn(-4096, xs)
        self.assertLessEqual(max(abs(a - b) for a, b in zip(sorted(xs), sorted(xs)[1:])), NODE_SPACING)

    def test_mast_is_to_the_right_of_travel(self):

        result = plan(_layout(), LIBRARY)
        # Travel toward -X puts the mast on +Y, 128 off the centerline.
        signal = next(
            item
            for item in result["signals"].values()
            if item["pos"][0] == 4096 and item["pos"][1] == LATERAL
        )
        self.assertEqual(signal["pos"][2], 96)
        self.assertEqual(signal["yaw"], 0)
        self.assertEqual(signal["cs_pos"][0], 4096 + 192)
        self.assertEqual(signal["cs_pos"][1], 0)


class OutputTests(unittest.TestCase):

    def setUp(self):

        self._cfg = cfg.CFG
        self._entities = list(vmfpy.Entities)
        self._id = getattr(vmfpy, "ID", 1000)
        cfg.CFG = {"abs_signalling_enabled": True}
        vmfpy.Entities = []

    def tearDown(self):

        cfg.CFG = self._cfg
        vmfpy.Entities = self._entities
        vmfpy.ID = self._id

    def test_files_and_vmf_entities(self):

        result = plan(_layout(), LIBRARY)
        directory = tempfile.mkdtemp()
        written = write_files(directory, "tiny", result)
        for path in written.values():
            with open(path, encoding="utf-8") as handle:
                json.load(handle)
        with open(written["nodes"], encoding="utf-8") as handle:
            nodes = json.load(handle)
        self.assertEqual(len(nodes["NodeChainList"]), 3)
        with open(written["system"], encoding="utf-8") as handle:
            system = json.load(handle)
        self.assertIn('return "Clear"', system["func_text"])
        # The signature still receives CTC. The rule does not test it.
        self.assertNotIn("CTC ==", system["func_text"])
        vmfpy.Entities = list(result["entities"])
        vmfpy.ID = 1000
        text = vmfpy.synthesize_entities(vmfpy.Entities)
        self.assertEqual(text.count('"classname" "tp3_signal_block"'), 3)
        self.assertEqual(text.count('"classname" "tp3_signal_master"'), 6)
        self.assertNotIn('"targetname" "switch_1"', text)
        self.assertIn("switch_1", json.dumps(result["paths"]))
        self.assertIn('"visgroupid" "32"', text)
        self.assertIn('"cs_pos"', text)
        self.assertIn(result["blocks"][0]["name"], text)

    def test_toggle_adds_nothing(self):

        cfg.CFG["abs_signalling_enabled"] = False
        vmfpy.Entities = [_straight((0, 0, 0))]
        before = len(vmfpy.Entities)
        self.assertIsNone(apply("tiny", output_dir=tempfile.mkdtemp(), props=vmfpy.Entities, library=LIBRARY))
        self.assertEqual(len(vmfpy.Entities), before)
