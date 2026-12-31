"""Regenerating a map keeps a turnout that already has a matching stand.

A stand is matched to a turnout by lever name: the switch ``lever`` and
the stand ``targetname``. The kept switch and stand stay as they were,
including a ``_dv`` model, ``linked_stand``, and a hand-placed origin.
When the kept-stand correction is on, only a wrong-hand stand model is
swapped. Only a turnout with no stand of that name is rebuilt, with a new
stand. A newly assigned lever does not reuse a kept name.
"""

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

from railmancer import cfg, lines, parser, sectors, tools, track, vmfparse, vmfpy
from railmancer.consolidate_straights import rebuild_track_lines
from railmancer import signalling

SWITCH_MN = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
SWITCH_DV = SWITCH_MN[: -len("_mn.mdl")] + "_dv.mdl"
STRAIGHT = "models/trakpak3_rsg/straights/s4096_0fw_0pg_+4096x00000x0000.mdl"
STAND = "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl"
STAND_LEFT = "models/trakpak3_us/switchstands/bethlehem_51a_left.mdl"
GRAVEL = "models/trakpak3_common/ballast/ballast_pile_switch.mdl"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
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


def _switch(ent_id, origin, lever, model=SWITCH_MN, angles="0 0 0"):
    extra = f'\t"lever" "{lever}"\n' if lever else ""
    return _entity(ent_id, "tp3_switch", model, origin, angles, extra)


def _stand(ent_id, origin, lever, angles="0 12 0", linked=None):
    extra = (
        f'\t"targetname" "{lever}"\n'
        '\t"targetstate" "0"\n'
    )
    if linked:
        extra += f'\t"linked_stand" "{linked}"\n'
    return _entity(ent_id, "tp3_switch_lever_anim", STAND, origin, angles, extra)


def _gravel(ent_id, origin, angles="0 192 0"):
    return _entity(ent_id, "prop_static", GRAVEL, origin, angles)


def _map(*bodies):
    return (
        "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
        "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
        + "".join(bodies)
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


def _blocks(text, classname=None, model_part=None):
    found = []
    for block in vmfparse.parse_blocks(text):
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[vmfparse.line_start(text, block.start) : block.close_brace + 1]
        keys = vmfparse.read_keys(body)
        if classname and keys.get("classname") != classname:
            continue
        if model_part and model_part not in (keys.get("model") or ""):
            continue
        found.append(keys)
    return found


class KeepSwitchStandTests(unittest.TestCase):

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
        _quiet(lines.encode_lines)
        _quiet(sectors.collapse_quantum_switchstands)
        output = _quiet(vmfpy.assemble_vmf)
        return output

    def test_matching_stand_keeps_switch_stand_and_gravel(self):
        source = _map(
            _switch("10", "64 128 192", "yard_switch", SWITCH_DV, "0 90 0"),
            _stand("11", "10.5 -20.25 174.5", "yard_switch", "0 12 0", linked="other"),
            _gravel("12", "8 -4 192", "0 192 0"),
        )
        output = self._import_write(source)

        switches = _blocks(output, "tp3_switch")
        stands = _blocks(output, "tp3_switch_lever_anim")
        gravel = _blocks(output, model_part="ballast_pile_switch")
        self.assertEqual(len(switches), 1)
        self.assertEqual(len(stands), 1)
        self.assertEqual(len(gravel), 1)

        switch = switches[0]
        self.assertEqual(switch["id"], "10")
        self.assertEqual(switch["lever"], "yard_switch")
        self.assertEqual(switch["model"], SWITCH_DV)
        self.assertEqual(switch["origin"], "64 128 192")
        self.assertEqual(switch["angles"], "0 90 0")
        self.assertNotIn("model_div", switch)

        stand = stands[0]
        self.assertEqual(stand["id"], "11")
        self.assertEqual(stand["targetname"], "yard_switch")
        self.assertEqual(stand["origin"], "10.5 -20.25 174.5")
        self.assertEqual(stand["angles"], "0 12 0")
        self.assertEqual(stand["linked_stand"], "other")
        # Hand-placed on the straight side of this left-hand siding.
        self.assertEqual(stand["model"], STAND_LEFT)

        self.assertEqual(gravel[0]["id"], "12")
        self.assertEqual(gravel[0]["origin"], "8 -4 192")
        self.assertEqual(gravel[0]["angles"], "0 192 0")

        memory = [
            ent
            for ent in vmfpy.Entities
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertEqual(len(memory), 1)
        self.assertEqual(memory[0]["lever"], "yard_switch")
        self.assertTrue(memory[0].get("kept"))
        self.assertTrue(str(memory[0]["mdl"]).endswith("_dv.mdl"))

    def test_turnout_without_a_matching_stand_is_recreated(self):
        source = _map(_switch("10", "64 128 192", "old_lever"))
        output = self._import_write(source)
        switches = _blocks(output, "tp3_switch")
        stands = _blocks(output, "tp3_switch_lever_anim")
        gravel = _blocks(output, model_part="ballast_pile_switch")
        self.assertEqual(len(switches), 1)
        self.assertEqual(len(stands), 1)
        self.assertEqual(len(gravel), 1)
        self.assertNotEqual(switches[0]["id"], "10")
        self.assertEqual(switches[0]["lever"], "switch_1")
        self.assertEqual(stands[0]["targetname"], "switch_1")
        self.assertEqual(switches[0]["model"], SWITCH_MN)

    def test_new_lever_does_not_reuse_a_kept_name(self):
        source = _map(
            _switch("10", "0 0 0", "switch_1"),
            _stand("11", "-110 -100 -17.5", "switch_1"),
            _gravel("12", "-110 0 0"),
            _switch("20", "3072 0 0", None),
        )
        output = self._import_write(source)
        switches = {item["lever"]: item for item in _blocks(output, "tp3_switch")}
        stands = _blocks(output, "tp3_switch_lever_anim")
        gravel = _blocks(output, model_part="ballast_pile_switch")
        self.assertEqual(len(switches), 2)
        self.assertEqual(switches["switch_1"]["id"], "10")
        self.assertEqual(switches["switch_1"]["origin"], "0 0 0")
        self.assertEqual(switches["switch_2"]["origin"], "3072.0 0.0 0.0")
        names = sorted(stand["targetname"] for stand in stands)
        self.assertEqual(names, ["switch_1", "switch_2"])
        self.assertEqual(len(gravel), 2)
        self.assertEqual(
            sum(1 for stand in stands if stand.get("id") == "11"),
            1,
        )

    def test_kept_dv_switch_still_signals_with_the_old_lever(self):
        vis = '\t\t"visgroupid" "50"\n'
        def signaled(ent_id, classname, model, origin, extra=""):
            body = _entity(ent_id, classname, model, origin, extra=extra)
            return body.replace(
                '\t\t"visgroupshown" "1"\n',
                vis + '\t\t"visgroupshown" "1"\n',
            )

        source = (
            "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
            "visgroups\n{\n"
            "\tvisgroup\n\t{\n"
            '\t\t"name" "signaled"\n'
            '\t\t"visgroupid" "50"\n'
            '\t\t"color" "80 180 80"\n'
            "\t}\n"
            "}\n"
            "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
            + signaled("1", "prop_static", STRAIGHT, "6144 0 0")
            + signaled("10", "tp3_switch", SWITCH_DV, "2048 0 0", '\t"lever" "yard_switch"\n')
            + _stand("11", "1938 -100 -17.5", "yard_switch")
            + _gravel("12", "1938 0 0")
            + signaled("2", "prop_static", STRAIGHT, "1280 0 0")
            + signaled("3", "prop_static", STRAIGHT, "512 -192 0")
            + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
        )
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "in.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        _quiet(parser.import_track, path)
        rebuild_track_lines()
        _quiet(lines.encode_lines)
        result = _quiet(signalling.apply, "kept_map", output_dir=directory)
        self.assertIsNotNone(result)
        switches = [
            ent
            for ent in vmfpy.Entities
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertEqual(switches[0]["lever"], "yard_switch")
        self.assertTrue(str(switches[0]["mdl"]).endswith("_dv.mdl"))
        pathconfig = os.path.join(
            directory, "lua", "trakpak3", "pathconfig", "kept_map.lua"
        )
        self.assertTrue(os.path.isfile(pathconfig))
        with open(pathconfig, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("yard_switch", text)
        output = _quiet(vmfpy.assemble_vmf)
        kept = _blocks(output, "tp3_switch")
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["id"], "10")
        self.assertEqual(kept[0]["lever"], "yard_switch")
        self.assertEqual(len(_blocks(output, "tp3_switch_lever_anim")), 1)


if __name__ == "__main__":
    unittest.main()
