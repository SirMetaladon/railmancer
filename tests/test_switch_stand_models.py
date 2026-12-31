"""Left and right switch-stand models follow the side of the turnout.

The first collapse candidate is local -Y, the second local +Y. A left-hand
turnout diverges toward -Y, a right-hand turnout toward +Y. The candidate
on the diverging side uses the right-hand stand. The candidate on the
straight side uses the left-hand stand. A reversed turnout keeps that
local pairing. A wye has no clear hand, so both candidates stay right.
A kept stand, and the standalone tool, swap only a wrong-hand model.
"""

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

import numpy as np

import standmodels
from railmancer import cfg, parser, settings, tools, track, vmfparse, vmfpy
from railmancer.switches import (
    add_switch_stand,
    correct_switch_stand_models,
    place_transition,
)

RIGHT = "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl"
LEFT = "models/trakpak3_us/switchstands/bethlehem_51a_left.mdl"
TURNOUT_LEFT = (
    "models/trakpak3_rsg/switches/turnouts/r2048/"
    "t0fw_1lt_left_+0768x00000_+0704x-0096_mn.mdl"
)
TURNOUT_RIGHT = (
    "models/trakpak3_rsg/switches/turnouts/r2048/"
    "t0fw_1rt_right_+0768x00000_+0704x+0096_mn.mdl"
)
SIDING_LEFT = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
WYE = (
    "models/trakpak3_rsg/switches/wyes/"
    "w0fw_1lt_1rt_r2048_+0704x-0096_+0704x+0096_mn.mdl"
)
GRAVEL = "models/trakpak3_common/ballast/ballast_pile_switch.mdl"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _entity(ent_id, classname, model, origin, angles="0 0 0", extra=""):
    return (
        "entity\n"
        "{\n"
        f'\t"id" "{ent_id}"\n'
        f'\t"classname" "{classname}"\n'
        f"{extra}"
        f'\t"model" "{model}"\n'
        f'\t"origin" "{origin}"\n'
        f'\t"angles" "{angles}"\n'
        '\t"skin" "0"\n'
        "\teditor\n"
        "\t{\n"
        '\t\t"visgroupshown" "1"\n'
        '\t\t"visgroupautoshown" "1"\n'
        "\t}\n"
        "}\n"
    )


def _map(*bodies):
    return (
        "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
        "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
        + "".join(bodies)
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


def _blocks(text, classname=None):
    found = []
    for block in vmfparse.parse_blocks(text):
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[vmfparse.line_start(text, block.start) : block.close_brace + 1]
        keys = vmfparse.read_keys(body)
        if classname and keys.get("classname") != classname:
            continue
        found.append(keys)
    return found


def _stand_pair():
    collapses = [ent for ent in vmfpy.get_entities() if isinstance(ent, list)]
    return next(
        ent for ent in collapses if ent[1]["classname"] == "tp3_switch_lever_anim"
    )


class SwitchStandModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")

    def setUp(self):
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")
        parser.lever_id_incrementor = 0

    def tearDown(self):
        tools.reset_shared_state()

    def _place_import(self, model, yaw):
        data = track.process_file(model, announce=False)
        parser.add_entity_to_new_map(
            {
                "pos": (0.0, 0.0, 0.0),
                "mdl": model,
                "skin": "0",
                "ang": (0.0, float(yaw), 0.0),
            },
            data,
        )
        return _stand_pair()

    def _assert_pair(self, stand, first, second, yaw, start="0fw"):
        self.assertEqual(stand[1]["mdl"], first)
        self.assertEqual(stand[2]["mdl"], second)
        angle = float(yaw) + track.direction_to_angle(start)
        expected1 = tools.rot3(np.array([-110.0, -100.0, -17.5]), angle)
        expected2 = tools.rot3(np.array([-110.0, 100.0, -17.5]), angle)
        self.assertTrue(np.allclose(stand[1]["pos"], expected1))
        self.assertTrue(np.allclose(stand[2]["pos"], expected2))
        self.assertEqual(stand[1]["ang"], (0, angle, 0))
        self.assertEqual(stand[2]["ang"], (0, 180 + angle, 0))

    def test_left_turnout_uses_right_stand_on_the_diverging_side(self):
        stand = self._place_import(TURNOUT_LEFT, 0)
        self._assert_pair(stand, RIGHT, LEFT, 0)

    def test_right_turnout_uses_right_stand_on_the_diverging_side(self):
        stand = self._place_import(TURNOUT_RIGHT, 0)
        self._assert_pair(stand, LEFT, RIGHT, 0)

    def test_reversed_left_turnout_keeps_the_local_pairing(self):
        stand = self._place_import(TURNOUT_LEFT, 180)
        self._assert_pair(stand, RIGHT, LEFT, 180)

    def test_reversed_right_turnout_keeps_the_local_pairing(self):
        stand = self._place_import(TURNOUT_RIGHT, 180)
        self._assert_pair(stand, LEFT, RIGHT, 180)

    def test_wye_keeps_the_right_stand_on_both_candidates(self):
        stand = self._place_import(WYE, 0)
        self._assert_pair(stand, RIGHT, RIGHT, 0)

    def test_generator_right_siding_and_reversed_shrink_pick_by_side(self):
        track_create = track.create_straight
        track.create_straight = lambda *_args, **_kwargs: None
        try:
            place_transition((0.0, 0.0, 0.0), "0fw", 0, (0, 0), (0, 1))
            grown = [
                ent
                for ent in vmfpy.get_entities()
                if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
            ]
            self.assertEqual(len(grown), 1)
            self.assertIn("_right_", grown[0]["mdl"])
            stand = _stand_pair()
            self.assertEqual(stand[1]["mdl"], LEFT)
            self.assertEqual(stand[2]["mdl"], RIGHT)

            tools.reset_shared_state()
            cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
            _quiet(track.build_track_library, "", ".mdl")
            parser.lever_id_incrementor = 0
            place_transition((0.0, 0.0, 0.0), "0fw", 0, (0, 1), (0, 0))
            shrunk = [
                ent
                for ent in vmfpy.get_entities()
                if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
            ]
            self.assertEqual(len(shrunk), 1)
            # Reverse flips the placed hand, so the local pairing follows
            # the model that was actually written.
            stand = _stand_pair()
            if "_left_" in shrunk[0]["mdl"]:
                self.assertEqual(stand[1]["mdl"], RIGHT)
                self.assertEqual(stand[2]["mdl"], LEFT)
            else:
                self.assertIn("_right_", shrunk[0]["mdl"])
                self.assertEqual(stand[1]["mdl"], LEFT)
                self.assertEqual(stand[2]["mdl"], RIGHT)
            self.assertEqual(float(shrunk[0]["ang"][1]) % 360, 180.0)
        finally:
            track.create_straight = track_create

    def test_direct_call_without_a_model_keeps_both_right(self):
        add_switch_stand((0.0, 0.0, 0.0), 0, "0fw", "switch_1")
        stand = _stand_pair()
        self.assertEqual(stand[1]["mdl"], RIGHT)
        self.assertEqual(stand[2]["mdl"], RIGHT)


class KeptStandCorrectionTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")

    def setUp(self):
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")

    def tearDown(self):
        tools.reset_shared_state()

    def _import_write(self, text):
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "in.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        _quiet(parser.import_track, path)
        output = _quiet(vmfpy.assemble_vmf)
        return output

    def _kept_map(self, stand_model, stand_origin, angles="0 0 0"):
        return _map(
            _entity(
                "10",
                "tp3_switch",
                SIDING_LEFT,
                "0 0 0",
                angles,
                '\t"lever" "yard_switch"\n',
            ),
            _entity(
                "11",
                "tp3_switch_lever_anim",
                stand_model,
                stand_origin,
                "0 12 0",
                '\t"targetname" "yard_switch"\n'
                '\t"targetstate" "0"\n'
                '\t"linked_stand" "other"\n',
            ),
            _entity("12", "prop_static", GRAVEL, "-110 0 0", "0 192 0"),
        )

    def test_kept_wrong_hand_stand_swaps_only_the_model(self):
        # Left-hand siding, stand on local -Y: diverging side wants right.
        source = self._kept_map(LEFT, "-110 -100 -17.5")
        output = self._import_write(source)
        stands = _blocks(output, "tp3_switch_lever_anim")
        self.assertEqual(len(stands), 1)
        stand = stands[0]
        self.assertEqual(stand["id"], "11")
        self.assertEqual(stand["targetname"], "yard_switch")
        self.assertEqual(stand["origin"], "-110 -100 -17.5")
        self.assertEqual(stand["angles"], "0 12 0")
        self.assertEqual(stand["linked_stand"], "other")
        self.assertEqual(stand["model"], RIGHT)
        switches = _blocks(output, "tp3_switch")
        self.assertEqual(switches[0]["id"], "10")
        self.assertEqual(switches[0]["origin"], "0 0 0")

    def test_kept_stand_on_the_straight_side_becomes_left(self):
        source = self._kept_map(RIGHT, "-110 100 -17.5")
        output = self._import_write(source)
        stand = _blocks(output, "tp3_switch_lever_anim")[0]
        self.assertEqual(stand["origin"], "-110 100 -17.5")
        self.assertEqual(stand["angles"], "0 12 0")
        self.assertEqual(stand["model"], LEFT)

    def test_reversed_kept_turnout_uses_the_rotated_side(self):
        # Yaw 180: local -Y is world +Y. Diverging side of a left turnout.
        source = self._kept_map(LEFT, "110 100 -17.5", "0 180 0")
        output = self._import_write(source)
        stand = _blocks(output, "tp3_switch_lever_anim")[0]
        self.assertEqual(stand["origin"], "110 100 -17.5")
        self.assertEqual(stand["model"], RIGHT)

    def test_flag_off_keeps_the_wrong_hand_model(self):
        cfg.CFG[
            "correct_kept_switch_stand_model_hand_to_match_the_side_of_the_turnout"
        ] = False
        source = self._kept_map(LEFT, "-110 -100 -17.5")
        output = self._import_write(source)
        stand = _blocks(output, "tp3_switch_lever_anim")[0]
        self.assertEqual(stand["model"], LEFT)
        self.assertEqual(stand["origin"], "-110 -100 -17.5")
        self.assertEqual(stand["linked_stand"], "other")


class StandModelsToolTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def _run(self, source):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "old_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        before = open(input_path, "rb").read()
        real_get = settings.get

        def get(key):
            if key == "vmf_output_dir":
                return work
            return real_get(key)

        log = io.StringIO()
        with patch.object(settings, "get", get), redirect_stdout(log):
            code = standmodels.main([input_path])
        after = open(input_path, "rb").read()
        output_path = os.path.join(work, "old_map_standmodels.vmf")
        output = ""
        if os.path.isfile(output_path):
            with open(output_path, encoding="utf-8") as handle:
                output = handle.read()
        return {
            "code": code,
            "before": before,
            "after": after,
            "output": output,
            "output_path": output_path,
            "log": log.getvalue(),
        }

    def test_tool_swaps_wrong_hand_models_and_leaves_the_input(self):
        source = _map(
            _entity(
                "10",
                "tp3_switch",
                TURNOUT_RIGHT,
                "-184 -150 2",
                extra='\t"lever" "right_switch"\n',
            ),
            _entity(
                "11",
                "tp3_switch",
                TURNOUT_LEFT,
                "-180 -866 2",
                extra='\t"lever" "left_switch"\n',
            ),
            # Right turnout, straight side (-Y): should become left.
            _entity(
                "21",
                "tp3_switch_lever_anim",
                RIGHT,
                "-294 -250 -17.5",
                extra='\t"targetname" "right_switch"\n',
            ),
            # Right turnout, diverging side (+Y): already right.
            _entity(
                "22",
                "tp3_switch_lever_anim",
                RIGHT,
                "-294 -50 -17.5",
                "0 -180 0",
                extra='\t"targetname" "right_switch"\n',
            ),
            # Left turnout, diverging side (-Y): already right.
            _entity(
                "23",
                "tp3_switch_lever_anim",
                RIGHT,
                "-290 -966 -17.5",
                extra='\t"targetname" "left_switch"\n',
            ),
            # Left turnout, straight side (+Y): should become left.
            _entity(
                "24",
                "tp3_switch_lever_anim",
                RIGHT,
                "-290 -766 -17.5",
                "0 -180 0",
                extra='\t"targetname" "left_switch"\n',
            ),
        )
        result = self._run(source)
        self.assertEqual(result["code"], 0)
        self.assertEqual(result["before"], result["after"])
        self.assertTrue(os.path.isfile(result["output_path"]))
        stands = {
            item["id"]: item
            for item in _blocks(result["output"], "tp3_switch_lever_anim")
        }
        self.assertEqual(stands["21"]["model"], LEFT)
        self.assertEqual(stands["21"]["origin"], "-294 -250 -17.5")
        self.assertEqual(stands["22"]["model"], RIGHT)
        self.assertEqual(stands["22"]["angles"], "0 -180 0")
        self.assertEqual(stands["23"]["model"], RIGHT)
        self.assertEqual(stands["24"]["model"], LEFT)
        self.assertEqual(stands["24"]["targetname"], "left_switch")
        self.assertIn("right_switch", result["log"])
        self.assertIn("left_switch", result["log"])
        self.assertIn("Swapped 2 switch stand models.", result["log"])
        self.assertIn("The input VMF was not modified.", result["log"])

    def test_shared_function_matches_the_tool(self):
        source = _map(
            _entity(
                "10",
                "tp3_switch",
                SIDING_LEFT,
                "0 0 0",
                extra='\t"lever" "yard_switch"\n',
            ),
            _entity(
                "11",
                "tp3_switch_lever_anim",
                RIGHT,
                "-110 100 -17.5",
                extra='\t"targetname" "yard_switch"\n',
            ),
        )
        text, swaps = correct_switch_stand_models(source)
        self.assertEqual(len(swaps), 1)
        self.assertEqual(swaps[0]["new"], LEFT)
        self.assertIn(LEFT, text)
        self.assertNotIn(RIGHT, text)


if __name__ == "__main__":
    unittest.main()
