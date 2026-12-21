"""Sector interiors from shell brushes, and which props stick out of them."""

import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from railmancer import bounds_check, model_bounds, vmfpy
from tests.test_model_bounds import make_mdl


SIZE = 512
FLOOR = 0
CEILING = 400


def _wall(x, y, z0, z1, direction, size):

    if direction == 0:
        box = [x, x + size, y + size - 16, y + size, z0, z1, "ceiling"]
    elif direction == 1:
        box = [x + size - 16, x + size, y, y + size, z0, z1, "ceiling"]
    elif direction == 2:
        box = [x, x + size, y, y + 16, z0, z1, "ceiling"]
    else:
        box = [x, x + 16, y, y + size, z0, z1, "ceiling"]
    return vmfpy.brush(box)


def shell(x, y, z0, z1, size=SIZE, open_dirs=()):

    vmfpy.ID = 1
    parts = [
        vmfpy.brush([x, x + size, y, y + size, z0, z0 - 16, "floor"]),
        vmfpy.brush([x, x + size, y, y + size, z1, z1 + 16, "ceiling"]),
    ]
    for direction in range(4):
        if direction in open_dirs:
            continue
        parts.append(_wall(x, y, z0, z1, direction, size))
    return "".join(parts)


def vmf(brushes, props):

    entities = []
    for index, prop in enumerate(props, start=10):
        scale = ""
        if "scale" in prop:
            scale = f'\n"uniformscale" "{prop["scale"]}"'
        origin = prop["origin"]
        angles = prop.get("angles", (0, 0, 0))
        entities.append(
            f"""entity
{{
"id" "{prop.get("id", index)}"
"classname" "prop_static"
"model" "{prop["model"]}"
"origin" "{origin[0]} {origin[1]} {origin[2]}"
"angles" "{angles[0]} {angles[1]} {angles[2]}"{scale}
}}
"""
        )
    return f"""versioninfo
{{
"editorversion" "400"
"editorbuild" "0"
"mapversion" "1"
"formatversion" "100"
"prefab" "0"
}}
world
{{
"id" "1"
"mapversion" "1"
"classname" "worldspawn"
"skyname" "sky_wasteland02"
{brushes}
}}
{"".join(entities)}
"""


def index_for(models):

    folder = tempfile.TemporaryDirectory()
    for path, bounds in models.items():
        data = make_mdl(bounds[0], bounds[1], bounds[0], bounds[1])
        dest = os.path.join(folder.name, *path.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as handle:
            handle.write(data)
    return folder, model_bounds.ModelIndex(mounts=[folder.name], cache_path=None)


class SectorRebuildTests(unittest.TestCase):

    def test_sealed_sector_insets_every_wall(self):

        sectors = bounds_check.reconstruct_sectors(vmf(shell(0, 0, FLOOR, CEILING), []))
        self.assertEqual(len(sectors), 1)
        sector = sectors[0]
        self.assertEqual(sector.sealed, [True, True, True, True])
        self.assertEqual((sector.ix0, sector.iy0, sector.ix1, sector.iy1), (16, 16, 496, 496))
        self.assertEqual((sector.z0, sector.z1), (0, 400))
        self.assertEqual(sector.id, "0x0x0")

    def test_open_sides_link_and_a_stack_stays_two_rooms(self):

        brushes = shell(0, 0, 0, 400, open_dirs={1}) + shell(512, 0, 0, 400, open_dirs={3})
        brushes += shell(0, 0, 800, 1200)
        sectors = bounds_check.reconstruct_sectors(vmf(brushes, []))
        self.assertEqual(len(sectors), 3)
        lower = [sector for sector in sectors if sector.z0 == 0 and sector.x0 == 0][0]
        east = [sector for sector in sectors if sector.x0 == 512][0]
        upper = [sector for sector in sectors if sector.z0 == 800][0]
        self.assertFalse(lower.sealed[1])
        self.assertFalse(east.sealed[3])
        self.assertEqual(lower.ix1, 512)
        self.assertEqual(east.ix0, 512)
        self.assertEqual(lower.group, east.group)
        self.assertNotEqual(lower.group, upper.group)

    def test_displacement_brush_is_not_a_sector(self):

        extra = """
solid
{
"id" "9"
dispinfo
{
"power" "3"
}
side
{
"plane" "(0 0 0) (512 0 0) (512 512 0)"
"material" "TOOLS/TOOLSNODRAW"
}
side
{
"plane" "(0 512 -16) (512 512 -16) (512 0 -16)"
"material" "TOOLS/TOOLSNODRAW"
}
}
"""
        sectors = bounds_check.reconstruct_sectors(vmf(shell(0, 0, FLOOR, CEILING) + extra, []))
        self.assertEqual(len(sectors), 1)


class ContainmentTests(unittest.TestCase):

    def check(self, props, brushes=None, models=None):

        if brushes is None:
            brushes = shell(0, 0, FLOOR, CEILING)
        if models is None:
            models = {}
            for prop in props:
                models.setdefault(prop["model"], ((0, 0, 0), (0, 0, 0)))
        folder, index = index_for(models)
        self.addCleanup(folder.cleanup)
        text = vmf(brushes, props)
        return bounds_check.check_text(text, index, path="cutout.vmf")

    def prop(self, report):

        self.assertEqual(len(report.props), 1)
        return report.props[0]

    def test_categories(self):

        self.assertEqual(bounds_check.categorize("models/props_foliage/tree_pine06.mdl"), "tree")
        self.assertEqual(
            bounds_check.categorize("models/props_wasteland/rockcliff_cluster01b.mdl"),
            "rock",
        )
        self.assertEqual(
            bounds_check.categorize("models/trakpak3_rsg/curves/c90.mdl"),
            "track",
        )
        self.assertEqual(bounds_check.categorize("models/props_2fort/cow001_reference.mdl"), "other")

    def test_a_prop_inside_the_room_is_clean(self):

        report = self.check(
            [
                {
                    "id": 42,
                    "model": "models/props_foliage/tree_pine06.mdl",
                    "origin": (256, 256, 100),
                }
            ],
            models={"models/props_foliage/tree_pine06.mdl": ((-10, -10, 0), (10, 10, 40))},
        )
        prop = self.prop(report)
        self.assertEqual(prop.breaches, {})
        self.assertEqual(prop.category, "tree")
        self.assertEqual(prop.sector_id, "0x0x0")
        self.assertEqual(report.missing, [])

    def test_ceiling_and_floor_pokes(self):

        ceiling = self.check(
            [
                {
                    "id": 7,
                    "model": "models/props_foliage/tree_pine_large.mdl",
                    "origin": (256, 256, 100),
                }
            ],
            models={"models/props_foliage/tree_pine_large.mdl": ((0, 0, 0), (0, 0, 350))},
        )
        prop = self.prop(ceiling)
        self.assertAlmostEqual(prop.breaches["ceiling"], 50)
        self.assertNotIn("floor", prop.breaches)
        self.assertNotIn("wall", prop.breaches)

        floor = self.check(
            [
                {
                    "id": 8,
                    "model": "models/trakpak3_rsg/curves/c90.mdl",
                    "origin": (256, 256, 40),
                }
            ],
            models={"models/trakpak3_rsg/curves/c90.mdl": ((0, 0, -80), (0, 0, 0))},
        )
        prop = self.prop(floor)
        self.assertEqual(prop.category, "track")
        self.assertAlmostEqual(prop.breaches["floor"], 40)
        self.assertNotIn("ceiling", prop.breaches)

    def test_unlinked_wall_poke_is_not_an_outside_breach(self):

        report = self.check(
            [
                {
                    "id": 3,
                    "model": "models/props_foliage/tree_pine04.mdl",
                    "origin": (480, 256, 100),
                }
            ],
            models={"models/props_foliage/tree_pine04.mdl": ((-10, -5, 0), (40, 5, 10))},
        )
        prop = self.prop(report)
        self.assertAlmostEqual(prop.breaches["wall"], 24)
        self.assertEqual(prop.wall_sides, ("E",))
        self.assertNotIn("outside", prop.breaches)

    def test_linked_crossing_is_allowed(self):

        brushes = shell(0, 0, 0, 400, open_dirs={1}) + shell(512, 0, 0, 400, open_dirs={3})
        report = self.check(
            [
                {
                    "id": 11,
                    "model": "models/trakpak3_rsg/straights/s.mdl",
                    "origin": (500, 256, 100),
                }
            ],
            brushes=brushes,
            models={"models/trakpak3_rsg/straights/s.mdl": ((-20, -10, 0), (40, 10, 20))},
        )
        self.assertEqual(self.prop(report).breaches, {})

    def test_crossing_into_an_unlinked_sector(self):

        brushes = shell(0, 0, 0, 400) + shell(0, 512, 0, 400)
        report = self.check(
            [
                {
                    "id": 12,
                    "model": "models/props_wasteland/rockcliff_cluster02a.mdl",
                    "origin": (256, 400, 100),
                }
            ],
            brushes=brushes,
            models={
                "models/props_wasteland/rockcliff_cluster02a.mdl": ((0, 0, 0), (0, 200, 0))
            },
        )
        prop = self.prop(report)
        self.assertEqual(prop.category, "rock")
        self.assertAlmostEqual(prop.breaches["wall"], 104)
        self.assertEqual(prop.wall_sides, ("N",))
        self.assertAlmostEqual(prop.breaches["outside"], 72)

    def test_origin_outside_every_sector(self):

        report = self.check(
            [
                {
                    "id": 13,
                    "model": "models/props_foliage/tree_pine05.mdl",
                    "origin": (256, 256, 900),
                }
            ],
            models={"models/props_foliage/tree_pine05.mdl": ((0, 0, 0), (1, 1, 1))},
        )
        prop = self.prop(report)
        self.assertIsNone(prop.sector_id)
        self.assertIn("outside", prop.breaches)
        self.assertGreater(prop.breaches["outside"], 0)

    def test_yaw_and_pitch_move_the_box(self):

        # Yaw 90 turns +X into +Y, so the box leaves the north wall.
        yawed = self.check(
            [
                {
                    "id": 21,
                    "model": "models/props_foliage/tree_pine06.mdl",
                    "origin": (256, 450, 100),
                    "angles": (0, 90, 0),
                }
            ],
            models={"models/props_foliage/tree_pine06.mdl": ((0, 0, 0), (80, 0, 0))},
        )
        self.assertAlmostEqual(self.prop(yawed).breaches["wall"], 34, places=4)
        self.assertEqual(self.prop(yawed).wall_sides, ("N",))

        # Pitch 90 points +X down through the floor.
        pitched = self.check(
            [
                {
                    "id": 22,
                    "model": "models/trakpak3_rsg/curves/c90.mdl",
                    "origin": (256, 256, 50),
                    "angles": (90, 0, 0),
                }
            ],
            models={"models/trakpak3_rsg/curves/c90.mdl": ((0, 0, 0), (80, 0, 0))},
        )
        self.assertAlmostEqual(self.prop(pitched).breaches["floor"], 30, places=4)

    def test_uniform_scale(self):

        report = self.check(
            [
                {
                    "id": 30,
                    "model": "models/props_foliage/tree_pine_large.mdl",
                    "origin": (256, 256, 100),
                    "scale": 4,
                }
            ],
            models={"models/props_foliage/tree_pine_large.mdl": ((0, 0, 0), (0, 0, 100))},
        )
        # 100 * 4 above the origin at z 100 reaches 500. Ceiling is 400.
        self.assertAlmostEqual(self.prop(report).breaches["ceiling"], 100)

    def test_missing_model_is_listed_and_not_invented(self):

        report = self.check(
            [
                {
                    "id": 99,
                    "model": "models/does/not_exist.mdl",
                    "origin": (256, 256, 100),
                }
            ],
            models={},
        )
        prop = self.prop(report)
        self.assertEqual(prop.status, "missing")
        self.assertEqual(prop.breaches, {})
        self.assertEqual(report.missing, ["models/does/not_exist.mdl"])
        text = bounds_check.format_report(report)
        self.assertIn("models/does/not_exist.mdl", text)
        self.assertNotIn("Worst breaches", text)
        self.assertIn("Missing models: 1", text)

    def test_report_names_the_breach(self):

        report = self.check(
            [
                {
                    "id": 7,
                    "model": "models/props_foliage/tree_pine_large.mdl",
                    "origin": (256, 256, 100),
                    "angles": (0, 15, 0),
                }
            ],
            models={"models/props_foliage/tree_pine_large.mdl": ((0, 0, 0), (0, 0, 350))},
        )
        text = bounds_check.format_report(report)
        self.assertIn("id 7", text)
        self.assertIn("tree", text)
        self.assertIn("ceiling 50.00", text)
        self.assertIn("sector 0x0x0", text)
        self.assertIn("models/props_foliage/tree_pine_large.mdl", text)
        self.assertIn("origin 256.00 256.00 100.00", text)
        self.assertIn("angles 0.00 15.00 0.00", text)


class CommandTests(unittest.TestCase):

    def test_cli_exit_status(self):

        with tempfile.TemporaryDirectory() as folder:
            model = "models/props_foliage/tree_pine06.mdl"
            dest = os.path.join(folder, *model.split("/"))
            os.makedirs(os.path.dirname(dest))
            with open(dest, "wb") as handle:
                handle.write(make_mdl((0, 0, 0), (1, 1, 1), (0, 0, 0), (1, 1, 1)))
            clean = os.path.join(folder, "clean.vmf")
            with open(clean, "w", encoding="utf-8") as handle:
                handle.write(
                    vmf(
                        shell(0, 0, FLOOR, CEILING),
                        [{"id": 1, "model": model, "origin": (256, 256, 100)}],
                    )
                )
            before = open(clean, encoding="utf-8").read()
            out = StringIO()
            with redirect_stdout(out):
                code = bounds_check.main([clean, "--mount", folder, "--no-cache"])
            self.assertEqual(code, 0)
            self.assertIn("No out-of-bounds props.", out.getvalue())
            self.assertEqual(open(clean, encoding="utf-8").read(), before)

            leak = os.path.join(folder, "leak.vmf")
            with open(leak, "w", encoding="utf-8") as handle:
                handle.write(
                    vmf(
                        shell(0, 0, FLOOR, CEILING),
                        [{"id": 2, "model": model, "origin": (256, 256, 100)}],
                    )
                )
            # Replace the mounted box with one that clears the ceiling.
            with open(dest, "wb") as handle:
                handle.write(make_mdl((0, 0, 0), (0, 0, 400), (0, 0, 0), (0, 0, 400)))
            out = StringIO()
            with redirect_stdout(out):
                code = bounds_check.main([leak, "--mount", folder, "--no-cache"])
            self.assertEqual(code, 1)
            self.assertIn("ceiling", out.getvalue())
            self.assertEqual(bounds_check.main(["/no/such/map.vmf"]), 2)
