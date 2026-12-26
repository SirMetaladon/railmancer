"""Pathconfig lever states for switches placed as _dv.

TrakPak starts every lever at false and leaves the model as placed. A
switch whose model ends in _dv.mdl therefore starts on the diverging leg,
and the pathconfig booleans for that lever have to swap. Speeds and
divergence flags stay with the route.
"""

import io
import json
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

import signals
from railmancer import cfg, lines, parser, settings, signalling, tools, track, vmfpy
from railmancer.signalling import SPEED_FULL, SPEED_MEDIUM, SPEED_RESTRICTED, validate

STRAIGHT_MN = "models/trakpak3_rsg/straights/s4096_0fw_0pg_+4096x00000x0000.mdl"
SWITCH_MN = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
SWITCH_DV = SWITCH_MN[: -len("_mn.mdl")] + "_dv.mdl"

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
    "switch_mn.mdl": SWITCH,
    "switch_dv.mdl": SWITCH,
}


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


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


def _straight(origin, visgroup="23"):
    return {"mdl": "straight.mdl", "pos": origin, "ang": (0, 0, 0), "visgroup": visgroup}


def _switch(origin, lever, model):
    return {
        "classname": "tp3_switch",
        "mdl": model,
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": "23",
        "lever": lever,
    }


def _layout(model, lever="switch_1"):
    return [
        _straight((4096, 0, 0)),
        _switch((2048, 0, 0), lever, model),
        _straight((1024, 0, 0)),
        _straight((1024, -192, 0)),
    ]


def _plan(props, library, signaled_ids=None):
    _encode_track(props, library)
    return signalling.plan(
        props,
        library,
        signaled_ids=signaled_ids,
        signal_system="snagroar",
    )


def _points_paths(result):
    points = next(
        head
        for head in result["signals"].values()
        if head.get("entrance") == (1, 0)
    )
    paths = result["paths"][points["name"]]
    main = next(path for path in paths if not path["divergence"])
    diverging = next(path for path in paths if path["divergence"])
    return main, diverging, points


def _prop(ent_id, model, origin, visgroup, classname="prop_static", lever=None, hidden=False):
    lever_line = f'\t"lever" "{lever}"\n' if lever else ""
    body = (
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
    if hidden:
        return "hidden\n{\n" + body + "}\n"
    return body


def _input_vmf(switch_model, hidden=False):
    body = (
        _prop(10, STRAIGHT_MN, "6144 0 0", "50", hidden=hidden)
        + _prop(
            11,
            switch_model,
            "2048 0 0",
            "50",
            classname="tp3_switch",
            lever="yard_switch",
            hidden=hidden,
        )
        + _prop(12, STRAIGHT_MN, "1280 0 0", "50", hidden=hidden)
        + _prop(13, STRAIGHT_MN, "512 -192 0", "50", hidden=hidden)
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
        "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n"
        '\t"skyname" "sky_test"\n'
        "\t}\n"
        + body
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


def _switchlists(path_doc, lever):
    found = []
    for paths in path_doc.values():
        for path in paths:
            switchlist = path.get("switchlist") or {}
            if lever in switchlist:
                found.append(
                    (
                        bool(path.get("divergence")),
                        int(path.get("speed")),
                        bool(switchlist[lever]),
                    )
                )
    return found


class PlanTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def test_mn_switch_keeps_false_on_main(self):
        result = _plan(_layout("switch_mn.mdl"), LIBRARY)
        self.assertEqual(validate(result), [])
        main, diverging, points = _points_paths(result)
        self.assertEqual(main["switchlist"], {"switch_1": False})
        self.assertEqual(diverging["switchlist"], {"switch_1": True})
        self.assertEqual(main["speed"], SPEED_FULL)
        self.assertEqual(diverging["speed"], SPEED_MEDIUM)
        self.assertFalse(main["divergence"])
        self.assertTrue(diverging["divergence"])
        leg_head = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 1)
        )
        self.assertEqual(leg_head["path"]["switchlist"], {"switch_1": False})
        self.assertEqual(leg_head["path"]["speed"], SPEED_FULL)

    def test_dv_switch_swaps_lever_states_and_keeps_speeds(self):
        result = _plan(_layout("switch_dv.mdl"), LIBRARY)
        self.assertEqual(validate(result), [])
        main, diverging, points = _points_paths(result)
        self.assertEqual(main["switchlist"], {"switch_1": True})
        self.assertEqual(diverging["switchlist"], {"switch_1": False})
        self.assertEqual(main["speed"], SPEED_FULL)
        self.assertEqual(diverging["speed"], SPEED_MEDIUM)
        self.assertFalse(main["divergence"])
        self.assertTrue(diverging["divergence"])
        self.assertEqual(points["path"]["switchlist"], main["switchlist"])
        leg_head = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 1)
        )
        self.assertEqual(leg_head["path"]["switchlist"], {"switch_1": True})
        self.assertEqual(leg_head["path"]["speed"], SPEED_FULL)

        props = _layout("switch_dv.mdl")
        props[3]["visgroup"] = "9"
        dark = _plan(props, LIBRARY, signaled_ids=set())
        yard = next(
            path
            for head in dark["signals"].values()
            if head.get("entrance") == (1, 0)
            for path in dark["paths"][head["name"]]
            if path["divergence"]
        )
        self.assertEqual(yard["speed"], SPEED_RESTRICTED)
        self.assertEqual(yard["switchlist"], {"switch_1": False})
        self.assertTrue(yard["divergence"])


class ApplyTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(track.build_track_library, "", ".mdl")

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def _run_signals(self, source, map_name="dv_map"):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        real_get = settings.get

        def get(key):
            if key == "vmf_output_dir":
                return work
            if key == "track_library":
                return os.path.join(work, "no-track-library")
            if key == "abs_data_dir":
                return work
            return real_get(key)

        log = io.StringIO()
        with patch.object(settings, "get", get), redirect_stdout(log):
            code = signals.main([input_path, map_name])
        paths = os.path.join(work, "lua", "trakpak3", "pathconfig", map_name + ".lua")
        document = {}
        if os.path.isfile(paths):
            with open(paths, encoding="utf-8") as handle:
                document = json.load(handle)
        return code, document, log.getvalue(), work

    def _import_and_signal(self, switch_model):
        work = tempfile.mkdtemp()
        path = os.path.join(work, "track.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_input_vmf(switch_model, hidden=False))
        _quiet(parser.import_track, path)
        switches = [
            ent
            for ent in vmfpy.Entities
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertEqual(len(switches), 1)
        self.assertEqual(str(switches[0].get("mdl") or ""), switch_model)
        from railmancer.consolidate_straights import rebuild_track_lines

        rebuild_track_lines()
        _quiet(lines.encode_lines)
        result = _quiet(signalling.apply, "imported_map", output_dir=work)
        paths = os.path.join(work, "lua", "trakpak3", "pathconfig", "imported_map.lua")
        with open(paths, encoding="utf-8") as handle:
            document = json.load(handle)
        return result, document, switches[0]

    def test_signals_tool_mn_keeps_false_on_main(self):
        code, document, log, _work = self._run_signals(_input_vmf(SWITCH_MN))
        self.assertEqual(code, 0, log)
        found = _switchlists(document, "yard_switch")
        self.assertTrue(found, log)
        self.assertIn((False, SPEED_FULL, False), found)
        self.assertIn((True, SPEED_MEDIUM, True), found)

    def test_signals_tool_dv_swaps_yard_switch(self):
        code, document, log, _work = self._run_signals(_input_vmf(SWITCH_DV))
        self.assertEqual(code, 0, log)
        found = _switchlists(document, "yard_switch")
        self.assertTrue(found, log)
        self.assertIn((False, SPEED_FULL, True), found)
        self.assertIn((True, SPEED_MEDIUM, False), found)
        self.assertNotIn((False, SPEED_FULL, False), found)
        self.assertNotIn((True, SPEED_MEDIUM, True), found)

    def test_signals_tool_hidden_dv_still_swaps(self):
        code, document, log, _work = self._run_signals(
            _input_vmf(SWITCH_DV, hidden=True)
        )
        self.assertEqual(code, 0, log)
        self.assertIn("hidden", log)
        found = _switchlists(document, "yard_switch")
        self.assertTrue(found, log)
        self.assertIn((False, SPEED_FULL, True), found)
        self.assertIn((True, SPEED_MEDIUM, False), found)

    def test_import_then_apply_keeps_dv_model_and_swaps(self):
        result, document, switch = self._import_and_signal(SWITCH_DV)
        self.assertIsNotNone(result)
        self.assertTrue(str(switch.get("mdl") or "").endswith("_dv.mdl"))
        self.assertNotIn("model_div", switch)
        lever = switch.get("lever")
        found = _switchlists(document, lever)
        self.assertTrue(found)
        self.assertIn((False, SPEED_FULL, True), found)
        self.assertIn((True, SPEED_MEDIUM, False), found)

    def test_import_then_apply_mn_stays(self):
        result, document, switch = self._import_and_signal(SWITCH_MN)
        self.assertIsNotNone(result)
        self.assertTrue(str(switch.get("mdl") or "").endswith("_mn.mdl"))
        lever = switch.get("lever")
        found = _switchlists(document, lever)
        self.assertTrue(found)
        self.assertIn((False, SPEED_FULL, False), found)
        self.assertIn((True, SPEED_MEDIUM, True), found)
