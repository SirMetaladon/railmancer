"""The VMF writer produces a document Hammer can open.

A fresh write and a write that keeps an input map both parse as nested
blocks, close every brace, and give every "id" a unique number. The
input header, a hidden solid, and cameras stay in the kept file.
"""

import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from railmancer import cfg, parser, sectors, tools, vmfparse, vmfpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INPUT = """versioninfo
{
	"editorversion" "400"
	"editorbuild" "4242"
}
world
{
	"id" "1"
	"classname" "worldspawn"
	"skyname" "sky_test_keep"
	solid
	{
		"id" "100"
		side
		{
			"id" "101"
			"plane" "(0 0 0) (64 0 0) (64 64 0)"
			"material" "KEEP_SOLID"
		}
		editor
		{
			"visgroupshown" "1"
			"visgroupautoshown" "1"
		}
	}
	hidden
	{
		solid
		{
			"id" "110"
			side
			{
				"id" "111"
				"plane" "(0 0 16) (64 0 16) (64 64 16)"
				"material" "HIDDEN_SOLID"
			}
			editor
			{
				"visgroupshown" "1"
				"visgroupautoshown" "1"
			}
		}
	}
}
cameras
{
	"activecamera" "7"
}
"""


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _assert_vmf(test, text):
    blocks = vmfparse.parse_blocks(text)
    test.assertTrue(blocks)
    for block in blocks:
        test.assertGreaterEqual(block.close_brace, 0, block.name)
    ids = re.findall(r'"id"\s+"(\d+)"', text)
    test.assertEqual(len(ids), len(set(ids)))
    names = {block.name for block in blocks if block.parent is None}
    for required in ("versioninfo", "world", "cameras"):
        test.assertIn(required, names)


class VmfWriteTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def tearDown(self):
        tools.reset_shared_state()

    def _add_railmancer_objects(self):
        if "0x0x0" not in sectors.Sectors:
            sectors.new_sector(0, 0, 0, 1600)
        vmfpy.add_brush([0, 64, 0, 64, 0, 16, "floor"])
        vmfpy.add_entity(
            {
                "pos": (1, 2, 3),
                "mdl": "models/railmancer_new_track.mdl",
                "ang": (0, 0, 0),
            }
        )

    def test_fresh_write_is_structurally_valid(self):
        parser.import_track("")
        self._add_railmancer_objects()
        output = _quiet(vmfpy.assemble_vmf)
        _assert_vmf(self, output)
        self.assertIn("sky_stormfront_01", output)
        self.assertIn("railmancer_new_track.mdl", output)
        self.assertIn('"name" "Railmancer"', output)

    def test_kept_input_stays_parseable_and_keeps_hidden_geometry(self):
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "in.vmf")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(INPUT)
        _quiet(parser.import_track, path)
        self._add_railmancer_objects()
        output = _quiet(vmfpy.assemble_vmf)
        _assert_vmf(self, output)
        self.assertIn('"editorbuild" "4242"', output)
        self.assertIn('"skyname" "sky_test_keep"', output)
        self.assertIn("KEEP_SOLID", output)
        self.assertIn("HIDDEN_SOLID", output)
        self.assertIn('"activecamera" "7"', output)
        self.assertIn("railmancer_new_track.mdl", output)
        self.assertIn('"name" "Original"', output)
        self.assertIn('"name" "Railmancer"', output)
        hidden = [
            block
            for block in vmfparse.parse_blocks(output)
            if block.name == "solid"
            and "HIDDEN_SOLID"
            in output[vmfparse.line_start(output, block.start) : block.close_brace + 1]
        ]
        self.assertEqual(len(hidden), 1)
