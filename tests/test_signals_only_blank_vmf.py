"""Blank VMF of generated signals, for copying back into a finished map.

The input is a small synthetic track map. Nothing here is an uploaded VMF.
"""

import importlib.util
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

from railmancer import cfg, parser, settings, tools, vmfparse, vmfpy

STRAIGHT = (
    "models/trakpak3_rsg/straights/s4096_0fw_0pg_+4096x00000x0000.mdl"
)
SWITCH = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
CONFIG_KEY = "write_a_blank_vmf_containing_only_the_generated_signals"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _load_pipeline():
    path = os.path.join(ROOT, "railmancer.py")
    spec = importlib.util.spec_from_file_location("railmancer_pipeline", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prop(ent_id, model, origin, visgroup, classname="prop_static", lever=None):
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


def _input_vmf(signals_id=None):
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
    # Switch at the toe. Main leg ends 768 back; the thrown leg ends at
    # y=-192, 1536 back. Each 4096 straight meets one of those ends.
    body = (
        _prop(10, STRAIGHT, "6144 0 0", "50")
        + _prop(11, SWITCH, "2048 0 0", "50", classname="tp3_switch", lever="yard_switch")
        + _prop(12, STRAIGHT, "1280 0 0", "50")
        + _prop(13, STRAIGHT, "512 -192 0", "50")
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


class SignalsOnlyBlankVmfTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def test_missing_key_stays_off(self):
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "config.json")
        with open(os.path.join(ROOT, "railmancer", "config.json"), encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace(
            '\n  "write_a_blank_vmf_containing_only_the_generated_signals": false,',
            "",
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        _quiet(cfg.initialize, path)
        self.assertFalse(cfg.signals_only_blank_vmf())
        self.assertFalse(cfg.get(CONFIG_KEY))

    def test_switch_off_still_splices_the_input(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self.assertFalse(cfg.signals_only_blank_vmf())
        source = _input_vmf()
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "finished_map.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        _quiet(parser.import_track, path)
        output = _quiet(vmfpy.assemble_vmf)
        self.assertIn("FINISHED_TERRAIN", output)
        self.assertIn('"visgroupid" "32"', output)
        self.assertIsNotNone(vmfpy.base_map)

    def test_pipeline_writes_a_blank_signals_vmf(self):
        source = _input_vmf()
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        before = open(input_path, "rb").read()

        real_initialize = cfg.initialize
        real_get = settings.get

        def initialize(path):
            loaded = real_initialize(path)
            cfg.CFG[CONFIG_KEY] = True
            cfg.CFG["abs_data_dir"] = work
            cfg.CFG["place_frog_markers_at_every_signal_placement_attempt"] = True
            return loaded

        def get(key):
            if key == "vmf_input":
                return input_path
            if key == "vmf_output_dir":
                return work
            if key == "track_library":
                return os.path.join(work, "no-track-library")
            if key == "abs_data_dir":
                return work
            return real_get(key)

        pipeline = _load_pipeline()
        log_path = os.path.join(work, "pipeline.log")
        with open(log_path, "w", encoding="utf-8") as log:
            with patch.object(cfg, "initialize", initialize), patch.object(
                settings, "get", get
            ), patch.object(pipeline.random, "randint", return_value=512), redirect_stdout(
                log
            ):
                pipeline.main()

        after = open(input_path, "rb").read()
        self.assertEqual(before, after)

        output_path = os.path.join(work, "railmancer_512.vmf")
        self.assertTrue(os.path.isfile(output_path), log_path)
        with open(output_path, encoding="utf-8") as handle:
            output = handle.read()

        self.assertNotIn("FINISHED_TERRAIN", output)
        self.assertNotIn("trakpak3_rsg", output)
        self.assertNotIn("milestone", output)
        self.assertNotIn("light_environment", output)
        self.assertNotIn("tp3_switch", output)
        self.assertIn('"classname" "tp3_signal_block"', output)
        self.assertIn('"classname" "tp3_signal_master"', output)
        self.assertIn("mast_type2_24ft.mdl", output)
        self.assertIn("frog.mdl", output)
        self.assertIn('"name" "Signals"', output)
        self.assertIn('"name" "Signal Attempts"', output)
        self.assertNotIn('"name" "Terrain"', output)
        self.assertNotIn('"name" "New Track"', output)

        records = []
        for block in vmfparse.parse_blocks(output):
            if block.name != "visgroup" or block.close_brace < 0:
                continue
            body = output[block.open_brace + 1 : block.close_brace]
            name = None
            vis_id = None
            for line in body.splitlines():
                if '"name"' in line and name is None:
                    name = line.split('"')[3]
                if '"visgroupid"' in line and vis_id is None:
                    vis_id = line.split('"')[3]
            records.append((name, vis_id))
        signals_ids = [vis_id for name, vis_id in records if name == "Signals"]
        self.assertEqual(len(signals_ids), 1)
        # 32 is already legacy_32 on the input, and 50 is signaled. The
        # blank file must not reuse either of those.
        self.assertNotEqual(signals_ids[0], "32")
        self.assertNotEqual(signals_ids[0], "50")
        self.assertGreater(int(signals_ids[0]), 50)

        signal_blocks = 0
        for block in vmfparse.parse_blocks(output):
            if block.name != "entity" or block.close_brace < 0:
                continue
            body = output[block.start : block.close_brace + 1]
            keys = vmfparse.read_keys(body)
            classname = keys.get("classname")
            model = keys.get("model") or ""
            if classname in (
                "tp3_signal_block",
                "tp3_signal_master",
                "tp3_signal_slave",
            ) or "signals/" in model:
                signal_blocks += 1
                self.assertIn(signals_ids[0], keys.get("visgroupids") or [])
                self.assertIn("origin", keys)
                self.assertIn("angles", keys)
            if classname == "tp3_signal_master":
                self.assertTrue(keys.get("targetname"))
                self.assertTrue(keys.get("block") is not None)
                self.assertEqual(keys.get("automatic"), "1")
        self.assertGreater(signal_blocks, 0)

        nodes = os.path.join(work, "lua", "trakpak3", "nodes", "finished_map.lua")
        paths = os.path.join(work, "lua", "trakpak3", "pathconfig", "finished_map.lua")
        system = os.path.join(
            work, "lua", "trakpak3", "signalsystems", "finished_map", "snagroar.lua"
        )
        self.assertTrue(os.path.isfile(nodes), nodes)
        self.assertTrue(os.path.isfile(paths), paths)
        self.assertTrue(os.path.isfile(system), system)
        self.assertFalse(
            os.path.isfile(
                os.path.join(work, "lua", "trakpak3", "nodes", "railmancer_512.lua")
            )
        )
        with open(paths, encoding="utf-8") as handle:
            path_text = handle.read()
        self.assertIn("yard_switch", path_text)
        self.assertNotIn("switch_1", path_text)

    def test_existing_signals_visgroup_id_is_reused(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        source = _input_vmf(signals_id="88")
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "finished_map.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(source)
        _quiet(parser.import_track, path)
        vmfpy.add_entity(
            {
                "classname": "tp3_signal_block",
                "targetname": "block_sq_1",
                "pos": (0, 0, 0),
                "ang": (0, 0, 0),
                "visgroup": vmfpy.VISGROUP_SIGNALS,
                "blockmode": "0",
                "scaninterval": "100",
                "hull_lw": "96",
                "hull_h": "192",
                "hull_offset": "0",
            }
        )
        vmfpy.prepare_signals_only_blank_vmf()
        output = _quiet(vmfpy.assemble_vmf)
        self.assertIn('"name" "Signals"', output)
        self.assertIn('"visgroupid" "88"', output)
        self.assertIn('"classname" "tp3_signal_block"', output)
        self.assertNotIn("trakpak3_rsg", output)
        self.assertIsNone(vmfpy.base_map)
