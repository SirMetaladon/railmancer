"""Regenerating a map keeps a turnout that already has a matching stand.

A stand is matched by lever name. The kept switch and stand stay exact,
including a _dv model, linked_stand, and a hand-placed origin. A turnout
with no stand of that name is rebuilt. A new lever does not reuse a kept
name.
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

SWITCH_MN = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
SWITCH_DV = SWITCH_MN[: -len("_mn.mdl")] + "_dv.mdl"
STAND = "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl"
GRAVEL = "models/trakpak3_common/ballast/ballast_pile_switch.mdl"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _entity(ent_id, classname, model, origin, angles="0 0 0", extra=""):
    return (
        "entity\n{\n"
        f'\t"id" "{ent_id}"\n'
        f'\t"classname" "{classname}"\n'
        f"{extra}"
        f'\t"model" "{model}"\n'
        f'\t"origin" "{origin}"\n'
        f'\t"angles" "{angles}"\n'
        '\t"skin" "0"\n'
        "\teditor\n\t{\n"
        '\t\t"visgroupshown" "1"\n'
        '\t\t"visgroupautoshown" "1"\n'
        "\t}\n}\n"
    )


def _map(*bodies):
    return (
        'versioninfo\n{\n\t"editorversion" "400"\n}\n'
        'world\n{\n\t"id" "1"\n\t"classname" "worldspawn"\n}\n'
        + "".join(bodies)
        + 'cameras\n{\n\t"activecamera" "-1"\n}\n'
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
        return _quiet(vmfpy.assemble_vmf)

    def test_matching_stand_keeps_switch_stand_and_gravel_exact(self):
        source = _map(
            _entity(
                "10",
                "tp3_switch",
                SWITCH_DV,
                "64 128 192",
                "0 90 0",
                '\t"lever" "yard_switch"\n',
            ),
            _entity(
                "11",
                "tp3_switch_lever_anim",
                STAND,
                "10.5 -20.25 174.5",
                "0 12 0",
                '\t"targetname" "yard_switch"\n\t"targetstate" "0"\n'
                '\t"linked_stand" "other"\n',
            ),
            _entity("12", "prop_static", GRAVEL, "8 -4 192", "0 192 0"),
        )
        output = self._import_write(source)
        switch = _blocks(output, "tp3_switch")[0]
        stand = _blocks(output, "tp3_switch_lever_anim")[0]
        gravel = _blocks(output, model_part="ballast_pile_switch")[0]
        self.assertEqual(switch["id"], "10")
        self.assertEqual(switch["lever"], "yard_switch")
        self.assertEqual(switch["model"], SWITCH_DV)
        self.assertEqual(switch["origin"], "64 128 192")
        self.assertEqual(switch["angles"], "0 90 0")
        self.assertEqual(stand["id"], "11")
        self.assertEqual(stand["origin"], "10.5 -20.25 174.5")
        self.assertEqual(stand["angles"], "0 12 0")
        self.assertEqual(stand["linked_stand"], "other")
        self.assertEqual(gravel["id"], "12")
        self.assertEqual(gravel["origin"], "8 -4 192")
        self.assertEqual(gravel["angles"], "0 192 0")

    def test_unmatched_turnout_is_rebuilt_without_reusing_a_kept_name(self):
        source = _map(
            _entity(
                "10",
                "tp3_switch",
                SWITCH_MN,
                "0 0 0",
                extra='\t"lever" "switch_1"\n',
            ),
            _entity(
                "11",
                "tp3_switch_lever_anim",
                STAND,
                "-110 -100 -17.5",
                extra='\t"targetname" "switch_1"\n\t"targetstate" "0"\n',
            ),
            _entity("12", "prop_static", GRAVEL, "-110 0 0"),
            _entity("20", "tp3_switch", SWITCH_MN, "3072 0 0"),
        )
        output = self._import_write(source)
        switches = {item["lever"]: item for item in _blocks(output, "tp3_switch")}
        self.assertEqual(switches["switch_1"]["id"], "10")
        self.assertEqual(switches["switch_1"]["origin"], "0 0 0")
        self.assertIn("switch_2", switches)
        self.assertNotEqual(switches["switch_2"]["id"], "20")
        names = sorted(
            stand["targetname"] for stand in _blocks(output, "tp3_switch_lever_anim")
        )
        self.assertEqual(names, ["switch_1", "switch_2"])
