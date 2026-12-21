"""Trackhammer output visgroups: signaled, milepost path, and hidden blocks."""

import os
import sys
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, lines, track, trackhammer, vmfparse, vmfpy
from railmancer.trakpak_manifest import load_manifest

STRAIGHT = "models/trakpak3_rsg/straights/s1024_0fw_0pg_+1024x00000x0000.mdl"


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _install_straight():
    manifest = load_manifest()
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    track.track_model_library[STRAIGHT] = manifest["models"][STRAIGHT]["routes"][0]


def _vis_id(text, name):
    ids = vmfparse.visgroup_ids_named(text, name)
    return sorted(ids, key=int)[0]


def _entity_blocks(text):
    found = []
    for block in vmfparse.parse_blocks(text):
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[block.start : block.close_brace + 1]
        keys = vmfparse.read_keys(body)
        if keys.get("model") or keys.get("classname") == "tp3_switch":
            found.append((keys, body))
    return found


def _solid_blocks(text):
    found = []
    for block in vmfparse.parse_blocks(text):
        if block.name != "solid" or block.close_brace < 0:
            continue
        found.append(text[block.start : block.close_brace + 1])
    return found


class TrackhammerVisgroupTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        vmfpy.clear_base_map()
        vmfpy.Brushes.clear()
        vmfpy.Entities.clear()
        vmfpy.Brush_Entites.clear()
        lines.Beziers = []
        _install_straight()
        trackhammer.initialize()
        trackhammer.clear_occupied()

    def tearDown(self):
        vmfpy.clear_base_map()
        vmfpy.Brushes.clear()
        vmfpy.Entities.clear()
        vmfpy.Brush_Entites.clear()
        lines.Beziers = []
        trackhammer.clear_occupied()

    def test_signaled_track_joins_the_signaled_visgroup(self):
        track.write_track(STRAIGHT, (0, 0, 0), 0, signaled=True, mainline=True)
        track.write_track(STRAIGHT, (0, -192, 0), 0, signaled=False, mainline=False)
        text = _quiet(vmfpy.assemble_vmf)
        signaled = _vis_id(text, "signaled")
        new_track = _vis_id(text, "New Track")
        by_y = {}
        for keys, _body in _entity_blocks(text):
            origin = keys["origin"].split()
            by_y[float(origin[1])] = set(keys["visgroupids"])
        self.assertIn(new_track, by_y[0.0])
        self.assertIn(signaled, by_y[0.0])
        self.assertIn(new_track, by_y[-192.0])
        self.assertNotIn(signaled, by_y[-192.0])

    def test_mainline_joins_milepost_path_and_parallels_do_not(self):
        run = [(0, 1), 1024, {"signaling": (0, 0)}]
        steps = [
            {"model": "", "node": [(0.0, 0.0, 0.0), "0fw", 0, False], "current_run": run},
            {
                "model": STRAIGHT,
                "node": [(1024.0, 0.0, 0.0), "0fw", 0, False],
                "current_run": run,
            },
        ]
        _quiet(track.write_track_from_trackhammer_steps, steps)
        text = _quiet(vmfpy.assemble_vmf)
        signaled = _vis_id(text, "signaled")
        milepost = _vis_id(text, "milepost path")
        new_track = _vis_id(text, "New Track")
        mainline = []
        parallel = []
        for keys, _body in _entity_blocks(text):
            origin = [float(part) for part in keys["origin"].split()]
            ids = set(keys["visgroupids"])
            if abs(origin[1]) < 1:
                mainline.append(ids)
            else:
                parallel.append(ids)
        self.assertTrue(mainline)
        self.assertTrue(parallel)
        for ids in mainline:
            self.assertIn(new_track, ids)
            self.assertIn(signaled, ids)
            self.assertIn(milepost, ids)
        for ids in parallel:
            self.assertIn(new_track, ids)
            self.assertNotIn(signaled, ids)
            self.assertNotIn(milepost, ids)

    def test_trackhammer_blocks_open_hidden(self):
        trackhammer.blocks_new([[0, 0, 40]])
        _quiet(trackhammer.display_blocks_in_vmf)
        text = _quiet(vmfpy.assemble_vmf)
        blocks_id = _vis_id(text, "Blocks")
        hidden = []
        for body in _solid_blocks(text):
            if "dev_measurewall01d" not in body and "dev/dev_measurewall01d" not in body:
                continue
            hidden.append(body)
        self.assertTrue(hidden)
        for body in hidden:
            self.assertIn(f'"visgroupid" "{blocks_id}"', body)
            self.assertIn('"visgroupshown" "0"', body)
            self.assertIn('"visgroupautoshown" "0"', body)

    def test_existing_signaled_visgroup_is_reused(self):
        source = """versioninfo
{
	"editorversion" "400"
}
visgroups
{
	visgroup
	{
		"name" "signaled"
		"visgroupid" "9"
		"color" "0 255 0"
	}
}
world
{
	"id" "1"
	"classname" "worldspawn"
}
"""
        vmfpy.set_base_map(source, [])
        track.write_track(STRAIGHT, (0, 0, 0), 0, signaled=True, mainline=True)
        text = _quiet(vmfpy.assemble_vmf)
        self.assertEqual(vmfparse.visgroup_ids_named(text, "signaled"), {"9"})
        keys, _body = _entity_blocks(text)[0]
        self.assertIn("9", keys["visgroupids"])
        self.assertIn(_vis_id(text, "milepost path"), keys["visgroupids"])


if __name__ == "__main__":
    unittest.main()
