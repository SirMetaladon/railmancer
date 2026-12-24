"""Standalone mileposts tool: blank VMF, hidden track, collapsed posts.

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

import mileposts
from railmancer import cfg, parser, settings, tools, track, vmfparse
from railmancer.trakpak_manifest import install_manifest_library

STRAIGHT = "models/trakpak3_rsg/straights/s8192_0fw_0pg_+8192x00000x0000.mdl"
GRADED = "models/trakpak3_rsg/straights/s8192_0fw_156pg_+8192x00000x+128up.mdl"
PATH_ID = "244"
MARKERS_ID = "91"
CHAIN = 16


def _prop(ent_id, model, origin, visgroup, hidden=False, shown=True):
    shown_line = "" if shown else '\t\t"visgroupshown" "0"\n'
    body = (
        "entity\n"
        "{\n"
        f'\t"id" "{ent_id}"\n'
        '\t"classname" "prop_static"\n'
        f'\t"model" "{model}"\n'
        f'\t"origin" "{origin[0]} {origin[1]} {origin[2]}"\n'
        '\t"angles" "0 0 0"\n'
        '\t"skin" "0"\n'
        "\teditor\n"
        "\t{\n"
        f'\t\t"visgroupid" "{visgroup}"\n'
        f"{shown_line}"
        "\t}\n"
        "}\n"
    )
    if hidden:
        return "hidden\n{\n" + body + "}\n"
    return body


def _advance(pos, model):
    route = track.process_file(model, announce=False)[0]
    move = route["Move"]
    return (
        float(pos[0]) + float(move[0]),
        float(pos[1]) + float(move[1]),
        float(pos[2]) + float(move[2]),
    )


def _chain_entities(hidden=False, shown=True, start_id=10):
    # One graded piece makes the origin the unique lowest-Z open end.
    pieces = []
    pos = (0.0, 0.0, 0.0)
    pieces.append(_prop(start_id, GRADED, pos, PATH_ID, hidden=hidden, shown=shown))
    pos = _advance(pos, GRADED)
    for index in range(CHAIN - 1):
        pieces.append(
            _prop(start_id + 1 + index, STRAIGHT, pos, PATH_ID, hidden=hidden, shown=shown)
        )
        pos = _advance(pos, STRAIGHT)
    return "".join(pieces)


def _input_vmf(hidden=False, shown=True, markers_id=None, marked=False, path=True):
    visgroups = (
        "visgroups\n{\n"
        "\tvisgroup\n\t{\n"
        '\t\t"name" "legacy_32"\n'
        '\t\t"visgroupid" "32"\n'
        '\t\t"color" "1 1 1"\n'
        "\t}\n"
    )
    if path:
        visgroups += (
            "\tvisgroup\n\t{\n"
            '\t\t"name" "milepost path"\n'
            f'\t\t"visgroupid" "{PATH_ID}"\n'
            '\t\t"color" "255 180 40"\n'
            "\t}\n"
        )
    if markers_id is not None:
        visgroups += (
            "\tvisgroup\n\t{\n"
            '\t\t"name" "Markers"\n'
            f'\t\t"visgroupid" "{markers_id}"\n'
            '\t\t"color" "255 180 40"\n'
            "\t}\n"
        )
    visgroups += "}\n"
    marked_entity = ""
    if marked:
        marked_entity = (
            "entity\n{\n"
            '\t"id" "90"\n'
            '\t"classname" "prop_static"\n'
            '\t"model" "models/trakpak3_us/signage/milepost/milestone1.mdl"\n'
            '\t"targetname" "post_99_0"\n'
            '\t"origin" "99999 99999 36"\n'
            '\t"angles" "0 0 0"\n'
            "}\n"
            "entity\n{\n"
            '\t"id" "91"\n'
            '\t"classname" "info_null"\n'
            '\t"targetname" "mp_99_0"\n'
            '\t"origin" "99999 99999 64"\n'
            "}\n"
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
        + _chain_entities(hidden=hidden, shown=shown)
        + marked_entity
        + "cameras\n{\n\t\"activecamera\" \"-1\"\n}\n"
    )


def _visgroup_id(text, name):
    found = vmfparse.visgroup_ids_named(text, name)
    if not found:
        return None
    return sorted(found, key=int)[0]


class MilepostsToolTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        install_manifest_library()

    def tearDown(self):
        tools.reset_shared_state()
        cfg.CFG = self._cfg

    def _run(self, source, argv_path=None, extra_argv=None, prompt=None):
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
            return real_get(key)

        log = io.StringIO()
        argv = []
        if prompt is None:
            argv = [argv_path if argv_path is not None else input_path]
            if extra_argv:
                argv.extend(extra_argv)
        patches = [patch.object(settings, "get", get), redirect_stdout(log)]
        if prompt is not None:
            patches.append(patch("builtins.input", side_effect=lambda _prompt: prompt))
        with patches[0], patches[1]:
            if prompt is not None:
                with patches[2]:
                    code = mileposts.main([])
            else:
                code = mileposts.main(argv)
        after = open(input_path, "rb").read()
        output_path = os.path.join(work, "finished_map_mileposts.vmf")
        output = ""
        if os.path.isfile(output_path):
            with open(output_path, encoding="utf-8") as handle:
                output = handle.read()
        return {
            "code": code,
            "before": before,
            "after": after,
            "work": work,
            "input_path": input_path,
            "output": output,
            "output_path": output_path,
            "log": log.getvalue(),
        }

    def test_normal_import_skips_hidden_track(self):
        text = _input_vmf(hidden=True)
        self.assertEqual(parser.track_entities_to_rebuild(text), [])
        found = parser.track_entities_to_rebuild(text, include_hidden=True)
        self.assertEqual(len(found), CHAIN)
        self.assertTrue(all(item["hidden"] for item in found))

    def test_hidden_milepost_path_writes_only_finished_posts(self):
        result = self._run(_input_vmf(hidden=True))
        self.assertEqual(result["code"], 0, result["log"])
        self.assertEqual(result["before"], result["after"])
        output = result["output"]
        self.assertTrue(output, result["log"])
        self.assertNotIn("FINISHED_TERRAIN", output)
        self.assertNotIn("trakpak3_rsg", output)
        self.assertNotIn("tp3_switch", output)
        self.assertNotIn("light_environment", output)
        self.assertNotIn("collapse", output)
        self.assertIn("milestone1.mdl", output)
        self.assertIn('"classname" "tp3_sign_world"', output)
        self.assertIn('"targetname" "post_0_0"', output)
        self.assertIn('"targetname" "mp_0_0"', output)
        self.assertIn('"name" "Markers"', output)
        self.assertNotIn('"name" "Signals"', output)
        self.assertNotIn('"name" "Terrain"', output)
        self.assertIn(f"{CHAIN} of them hidden", result["log"])

        markers_id = _visgroup_id(output, "Markers")
        self.assertIsNotNone(markers_id)
        self.assertNotEqual(markers_id, "32")
        self.assertNotEqual(markers_id, PATH_ID)
        self.assertGreater(int(markers_id), int(PATH_ID))

        posts = []
        for block in vmfparse.parse_blocks(output):
            if block.name != "entity" or block.close_brace < 0:
                continue
            keys = vmfparse.read_keys(output[block.start : block.close_brace + 1])
            classname = keys.get("classname")
            model = keys.get("model") or ""
            target = keys.get("targetname") or ""
            if classname == "prop_static" and "milestone" in model:
                posts.append(keys)
                self.assertTrue(target.startswith("post_"))
                self.assertIn(markers_id, keys.get("visgroupids") or [])
            elif classname == "tp3_sign_world":
                self.assertIn(markers_id, keys.get("visgroupids") or [])
            elif classname == "info_null" and target.startswith("mp_"):
                self.assertIn(markers_id, keys.get("visgroupids") or [])
            else:
                self.fail(f"unexpected entity {classname} {model} {target}")
        self.assertGreaterEqual(len(posts), 2)
        zeros = [post for post in posts if post.get("targetname") == "post_0_0"]
        self.assertEqual(len(zeros), 1)
        origin = [float(part) for part in zeros[0]["origin"].split()]
        self.assertAlmostEqual(origin[0], 0.0, places=0)
        self.assertAlmostEqual(abs(origin[1]), 100.0, places=0)

    def test_visgroupshown_zero_path_is_read(self):
        result = self._run(_input_vmf(hidden=False, shown=False))
        self.assertEqual(result["code"], 0, result["log"])
        self.assertIn('"targetname" "post_0_0"', result["output"])
        self.assertIn(f"{CHAIN} of them hidden", result["log"])

    def test_existing_markers_visgroup_id_is_reused(self):
        result = self._run(_input_vmf(hidden=False, markers_id=MARKERS_ID))
        self.assertEqual(result["code"], 0, result["log"])
        self.assertEqual(_visgroup_id(result["output"], "Markers"), MARKERS_ID)
        self.assertIn(f'"visgroupid" "{MARKERS_ID}"', result["output"])

    def test_already_marked_input_still_writes_blank_mileposts(self):
        result = self._run(_input_vmf(marked=True))
        self.assertEqual(result["code"], 0, result["log"])
        self.assertEqual(result["before"], result["after"])
        self.assertTrue(result["output"], result["log"])
        self.assertIn('"targetname" "post_0_0"', result["output"])
        self.assertIn("milestone1.mdl", result["output"])
        self.assertNotIn("post_99_0", result["output"])
        self.assertNotIn("mp_99_0", result["output"])
        self.assertNotIn("99999 99999", result["output"])
        self.assertNotIn("trakpak3_rsg", result["output"])
        self.assertNotIn("already has mileposts or mile markers", result["log"])

    def test_quoted_windows_path_is_accepted(self):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_input_vmf(hidden=True))
        quoted = f'"{input_path}"'
        real_get = settings.get

        def get(key):
            if key == "vmf_output_dir":
                return work
            if key == "track_library":
                return os.path.join(work, "no-track-library")
            return real_get(key)

        log = io.StringIO()
        with patch.object(settings, "get", get), redirect_stdout(log):
            code = mileposts.main([quoted])
        self.assertEqual(code, 0, log.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(work, "finished_map_mileposts.vmf")))

    def test_prompt_asks_for_the_input_path(self):
        work = tempfile.mkdtemp()
        input_path = os.path.join(work, "finished_map.vmf")
        with open(input_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(_input_vmf(hidden=False))
        real_get = settings.get

        def get(key):
            if key == "vmf_output_dir":
                return work
            if key == "track_library":
                return os.path.join(work, "no-track-library")
            return real_get(key)

        log = io.StringIO()
        with patch.object(settings, "get", get), patch(
            "builtins.input", side_effect=lambda prompt: f'"{input_path}"'
        ), redirect_stdout(log):
            code = mileposts.main([])
        self.assertEqual(code, 0, log.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(work, "finished_map_mileposts.vmf")))
        self.assertIn('"targetname" "post_0_0"', open(
            os.path.join(work, "finished_map_mileposts.vmf"), encoding="utf-8"
        ).read())
