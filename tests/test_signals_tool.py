"""Standalone signals tool: blank VMF, hidden track, lua map name.

The input is a small synthetic track map. Nothing here is an uploaded VMF.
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

import signals
from railmancer import cfg, parser, settings, tools, vmfparse, vmfpy

STRAIGHT = (
    "models/trakpak3_rsg/straights/s4096_0fw_0pg_+4096x00000x0000.mdl"
)
SWITCH = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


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


def _input_vmf(hidden=False, signals_id=None):
    visgroups = (
        "visgroups\n{\n"
        "\tvisgroup\n\t{\n"
        '\t\t"name" "legacy_32"\n'
        '\t\t"visgroupid" "32"\n'
        '\t\t"color" "1 1 1"\n'
        "\t}\n"
        "\tvisgroup\n\t{\n"
        '\t\t"name" "signaled"\n'
        '\t\t"visgroupid" "50"\n'
        '\t\t"color" "80 180 80"\n'
        "\t}\n"
    )
    if signals_id is not None:
        visgroups += (
            "\tvisgroup\n\t{\n"
            '\t\t"name" "Signals"\n'
            f'\t\t"visgroupid" "{signals_id}"\n'
            '\t\t"color" "220 60 60"\n'
            "\t}\n"
        )
    visgroups += "}\n"
    body = (
        _prop(10, STRAIGHT, "6144 0 0", "50", hidden=hidden)
        + _prop(
            11,
            SWITCH,
            "2048 0 0",
            "50",
            classname="tp3_switch",
            lever="yard_switch",
            hidden=hidden,
        )
        + _prop(12, STRAIGHT, "1280 0 0", "50", hidden=hidden)
        + _prop(13, STRAIGHT, "512 -192 0", "50", hidden=hidden)
    )
    return (
        "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
        + visgroups
        + "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n"
        '\t"skyname" "sky_test"\n'
        "\tsolid\n\t{\n"
        '\t\t"id" "2"\n'
        "\t\tside\n\t\t{\n"
        '\t\t\t"id" "3"\n'
        '\t\t\t"plane" "(0 0 -64) (64 0 -64) (64 64 -64)"\n'
        '\t\t\t"material" "FINISHED_TERRAIN"\n'
        "\t\t}\n"
        "\t}\n"
        "}\n"
        + body
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


class SignalsToolTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def _run(self, source, map_name="gm_cascadia"):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        before = open(input_path, "rb").read()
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
        after = open(input_path, "rb").read()
        output_path = os.path.join(work, f"{map_name}_signals.vmf")
        output = ""
        if os.path.isfile(output_path):
            with open(output_path, encoding="utf-8") as handle:
                output = handle.read()
        return {
            "code": code,
            "before": before,
            "after": after,
            "work": work,
            "output": output,
            "log": log.getvalue(),
            "map_name": map_name,
        }

    def test_normal_import_skips_hidden_track(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        text = _input_vmf(hidden=True)
        self.assertEqual(parser.track_entities_to_rebuild(text), [])
        found = parser.track_entities_to_rebuild(text, include_hidden=True)
        self.assertEqual(len(found), 4)
        self.assertTrue(all(item["hidden"] for item in found))

    def test_hidden_signaled_track_writes_only_signals(self):
        result = self._run(_input_vmf(hidden=True), "gm_cascadia")
        self.assertEqual(result["code"], 0, result["log"])
        self.assertEqual(result["before"], result["after"])
        output = result["output"]
        self.assertTrue(output, result["log"])
        self.assertNotIn("FINISHED_TERRAIN", output)
        self.assertNotIn("trakpak3_rsg", output)
        self.assertNotIn("tp3_switch", output)
        self.assertNotIn("milestone", output)
        self.assertNotIn("light_environment", output)
        self.assertIn('"classname" "tp3_signal_block"', output)
        self.assertIn('"classname" "tp3_signal_master"', output)
        self.assertIn("mast_type2_18ft.mdl", output)
        self.assertNotIn("mast_type2_24ft.mdl", output)
        self.assertIn("frog.mdl", output)
        self.assertIn('"name" "Signals"', output)
        self.assertNotIn('"name" "Terrain"', output)
        self.assertIn("4 of them hidden", result["log"])

        signals_id = None
        for block in vmfparse.parse_blocks(output):
            if block.name != "visgroup" or block.close_brace < 0:
                continue
            body = output[block.open_brace + 1 : block.close_brace]
            if '"name" "Signals"' in body:
                for line in body.splitlines():
                    if '"visgroupid"' in line:
                        signals_id = line.split('"')[3]
                        break
        self.assertIsNotNone(signals_id)
        self.assertNotEqual(signals_id, "32")
        self.assertNotEqual(signals_id, "50")
        self.assertGreater(int(signals_id), 50)

        signal_count = 0
        for block in vmfparse.parse_blocks(output):
            if block.name != "entity" or block.close_brace < 0:
                continue
            keys = vmfparse.read_keys(output[block.start : block.close_brace + 1])
            classname = keys.get("classname")
            model = keys.get("model") or ""
            if classname in (
                "tp3_signal_block",
                "tp3_signal_master",
                "tp3_signal_slave",
            ) or "signals/" in model or "frog.mdl" in model:
                signal_count += 1
                if "frog.mdl" not in model:
                    self.assertIn(signals_id, keys.get("visgroupids") or [])
            else:
                self.fail(f"unexpected entity {classname} {model}")
        self.assertGreater(signal_count, 0)

        work = result["work"]
        nodes = os.path.join(work, "lua", "trakpak3", "nodes", "gm_cascadia.lua")
        paths = os.path.join(work, "lua", "trakpak3", "pathconfig", "gm_cascadia.lua")
        system = os.path.join(
            work, "lua", "trakpak3", "signalsystems", "gm_cascadia", "snagroar.lua"
        )
        self.assertTrue(os.path.isfile(nodes), result["log"])
        self.assertTrue(os.path.isfile(paths), result["log"])
        self.assertTrue(os.path.isfile(system), result["log"])
        with open(paths, encoding="utf-8") as handle:
            path_text = handle.read()
        self.assertIn("yard_switch", path_text)
        self.assertNotIn("switch_1", path_text)

    def test_existing_signals_visgroup_id_is_reused(self):
        result = self._run(_input_vmf(hidden=False, signals_id="88"), "Cascadia")
        self.assertEqual(result["code"], 0, result["log"])
        self.assertIn('"visgroupid" "88"', result["output"])
        self.assertTrue(
            os.path.isfile(
                os.path.join(result["work"], "lua", "trakpak3", "nodes", "Cascadia.lua")
            )
        )

    def test_prompt_asks_when_names_are_missing(self):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_input_vmf(hidden=True))
        answers = iter([input_path, "gm_cascadia.bsp"])
        real_get = settings.get

        def get(key):
            if key in ("vmf_output_dir", "abs_data_dir"):
                return work
            if key == "track_library":
                return os.path.join(work, "no-track-library")
            return real_get(key)

        log = io.StringIO()
        with patch.object(settings, "get", get), patch(
            "builtins.input", side_effect=lambda prompt: next(answers)
        ), redirect_stdout(log):
            code = signals.main([])
        self.assertEqual(code, 0, log.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(work, "gm_cascadia_signals.vmf")))
        self.assertTrue(
            os.path.isfile(
                os.path.join(work, "lua", "trakpak3", "nodes", "gm_cascadia.lua")
            )
        )
