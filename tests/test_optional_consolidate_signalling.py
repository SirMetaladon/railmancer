"""Signalling uses the shared centerline when consolidating straights is skipped.

Import and trackhammer used to draw curves with no owner. encode_lines only
records a polyline in lines_by_owner when the curve names its prop, and
signalling looks that map up. Consolidation rebuilt the curves with owners,
so skipping that optional stage left the map empty.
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

from railmancer import cfg, lines, parser, signalling, tools, track, vmfpy
from railmancer.consolidate_straights import consolidate_inplace
from railmancer.switches import place_transition, register_switch_library

# Other suites replace this and leave the replacement in place.
_WRITE_BEZIER = lines.write_bezier_points

STRAIGHT = "models/trakpak3_rsg/straights/s4096_0fw_0pg_+4096x00000x0000.mdl"
SWITCH = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _prop(ent_id, model, origin, visgroup="50", classname="prop_static", lever=None):
    lever_line = f'\t"lever" "{lever}"\n' if lever else ""
    return (
        "entity\n"
        "{\n"
        f'\t"id" "{ent_id}"\n'
        f'\t"classname" "{classname}"\n'
        f'\t"model" "{model}"\n'
        f'\t"origin" "{origin}"\n'
        '\t"angles" "0 0 0"\n'
        '\t"skin" "0"\n'
        f"{lever_line}"
        "\teditor\n"
        "\t{\n"
        f'\t\t"visgroupid" "{visgroup}"\n'
        "\t}\n"
        "}\n"
    )


def _import_vmf():
    # Approach straight ends at the switch. Main and diverging straights
    # leave the two legs. All four sit in the signaled visgroup.
    body = (
        _prop(10, STRAIGHT, "6144 0 0")
        + _prop(11, SWITCH, "2048 0 0", classname="tp3_switch", lever="yard_switch")
        + _prop(12, STRAIGHT, "1280 0 0")
        + _prop(13, STRAIGHT, "512 -192 0")
    )
    return (
        "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
        "visgroups\n{\n"
        "\tvisgroup\n\t{\n"
        '\t\t"name" "signaled"\n'
        '\t\t"visgroupid" "50"\n'
        '\t\t"color" "80 180 80"\n'
        "\t}\n"
        "}\n"
        "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
        + body
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


def _track_props():
    found = []
    for ent in vmfpy.Entities:
        if not isinstance(ent, dict):
            continue
        model = str(ent.get("mdl") or "").replace("\\", "/")
        if "trakpak3_rsg" in model and "/bumpers/" not in model:
            found.append(ent)
    return found


class OptionalConsolidateSignallingTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        lines.write_bezier_points = _WRITE_BEZIER
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        tools.reset_shared_state()
        _quiet(track.build_track_library, "", ".mdl")

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg
        lines.write_bezier_points = _WRITE_BEZIER

    def _owners_cover_track(self):
        props = _track_props()
        self.assertTrue(props)
        for prop in props:
            self.assertIn(id(prop), lines.lines_by_owner)
            self.assertTrue(lines.lines_by_owner[id(prop)])

    def _signal(self):
        work = tempfile.mkdtemp()
        result = _quiet(signalling.apply, "optional_consolidate", output_dir=work)
        self.assertIsNotNone(result)
        self.assertGreater(result["counts"]["blocks"], 0)
        self.assertEqual(signalling.validate(result), [])
        return result

    def _import_layout(self):
        work = tempfile.mkdtemp()
        path = os.path.join(work, "track.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_import_vmf())
        _quiet(parser.import_track, path)

    def test_import_signals_when_consolidation_is_skipped(self):
        self._import_layout()
        self.assertTrue(lines.Beziers)
        self.assertTrue(all(bezier.owner is not None for bezier in lines.Beziers))
        _quiet(lines.encode_lines)
        self._owners_cover_track()
        result = self._signal()
        self.assertGreater(result["counts"]["signals"], 0)

    def test_import_signals_when_consolidation_runs(self):
        self._import_layout()
        _quiet(consolidate_inplace, smooth_grade=False)
        _quiet(lines.encode_lines)
        self._owners_cover_track()
        result = self._signal()
        self.assertGreater(result["counts"]["signals"], 0)

    def test_generated_track_signals_when_consolidation_is_skipped(self):
        _quiet(track.write_track, STRAIGHT, (0, 0, 0), 0, True, True)
        _quiet(track.write_track, STRAIGHT, (-4096, 0, 0), 0, True, True)
        self.assertTrue(all(bezier.owner is not None for bezier in lines.Beziers))
        _quiet(lines.encode_lines)
        self._owners_cover_track()
        self._signal()

    def test_generated_track_signals_when_consolidation_runs(self):
        _quiet(track.write_track, STRAIGHT, (0, 0, 0), 0, True, True)
        _quiet(track.write_track, STRAIGHT, (-4096, 0, 0), 0, True, True)
        _quiet(consolidate_inplace, smooth_grade=False)
        _quiet(lines.encode_lines)
        self._owners_cover_track()
        self._signal()

    def test_ladder_switch_curves_name_the_switch_prop(self):
        register_switch_library()
        _quiet(place_transition, (0.0, 0.0, 0.0), "0fw", 0, (0, 0), (1, 0))
        switches = [
            ent
            for ent in vmfpy.Entities
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertTrue(switches)
        owned = {bezier.owner for bezier in lines.Beziers}
        for switch in switches:
            self.assertIn(id(switch), owned)
