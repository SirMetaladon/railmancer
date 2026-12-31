"""Stand models follow the side of the turnout."""

import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, parser, tools, track, vmfparse, vmfpy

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
WYE = (
    "models/trakpak3_rsg/switches/wyes/"
    "w0fw_1lt_1rt_r2048_+0704x-0096_+0704x+0096_mn.mdl"
)


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _stand_models():
    collapses = [ent for ent in vmfpy.get_entities() if isinstance(ent, list)]
    stand = next(
        ent for ent in collapses if ent[1]["classname"] == "tp3_switch_lever_anim"
    )
    return stand[1]["mdl"], stand[2]["mdl"]


class SwitchStandModelTests(unittest.TestCase):

    def setUp(self):
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")
        parser.lever_id_incrementor = 0

    def tearDown(self):
        tools.reset_shared_state()

    def _place(self, model, yaw=0):
        parser.add_entity_to_new_map(
            {
                "pos": (0.0, 0.0, 0.0),
                "mdl": model,
                "skin": "0",
                "ang": (0.0, float(yaw), 0.0),
            },
            track.process_file(model, announce=False),
        )
        return _stand_models()

    def test_left_turnout(self):
        self.assertEqual(self._place(TURNOUT_LEFT), (RIGHT, LEFT))

    def test_right_turnout(self):
        self.assertEqual(self._place(TURNOUT_RIGHT), (LEFT, RIGHT))

    def test_reversed_turnout(self):
        self.assertEqual(self._place(TURNOUT_LEFT, 180), (RIGHT, LEFT))

    def test_wye_unchanged(self):
        self.assertEqual(self._place(WYE), (RIGHT, RIGHT))

    def test_kept_stand_swaps_only_the_model(self):
        source = (
            "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
            "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
            "entity\n{\n"
            '\t"id" "10"\n\t"classname" "tp3_switch"\n'
            f'\t"model" "{TURNOUT_LEFT}"\n'
            '\t"origin" "0 0 0"\n\t"angles" "0 0 0"\n'
            '\t"lever" "yard_switch"\n\t"skin" "0"\n'
            "\teditor\n\t{\n\t\t\"visgroupshown\" \"1\"\n\t\t\"visgroupautoshown\" \"1\"\n\t}\n"
            "}\n"
            "entity\n{\n"
            '\t"id" "11"\n\t"classname" "tp3_switch_lever_anim"\n'
            f'\t"model" "{RIGHT}"\n'
            '\t"origin" "-110 100 -17.5"\n\t"angles" "0 12 0"\n'
            '\t"targetname" "yard_switch"\n\t"linked_stand" "other"\n\t"skin" "0"\n'
            "\teditor\n\t{\n\t\t\"visgroupshown\" \"1\"\n\t\t\"visgroupautoshown\" \"1\"\n\t}\n"
            "}\n"
            "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
        )
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "in.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        _quiet(parser.import_track, path)
        output = _quiet(vmfpy.assemble_vmf)
        stand = None
        for block in vmfparse.parse_blocks(output):
            if block.name != "entity" or block.close_brace < 0:
                continue
            keys = vmfparse.read_keys(
                output[vmfparse.line_start(output, block.start) : block.close_brace + 1]
            )
            if keys.get("classname") == "tp3_switch_lever_anim":
                stand = keys
        self.assertEqual(stand["model"], LEFT)
        self.assertEqual(stand["origin"], "-110 100 -17.5")
        self.assertEqual(stand["angles"], "0 12 0")
        self.assertEqual(stand["targetname"], "yard_switch")
        self.assertEqual(stand["linked_stand"], "other")
        self.assertEqual(stand["id"], "11")


if __name__ == "__main__":
    unittest.main()
