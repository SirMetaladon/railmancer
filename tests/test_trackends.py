"""Open track ends get a matching angled end piece and car stop."""

import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, joincheck, lines, parser, tools, track, trackends, vmfpy

STRAIGHT_0FW = "models/trakpak3_rsg/straights/s0384_0fw_0pg_+0384x00000x0000.mdl"
STRAIGHT_1LT = "models/trakpak3_rsg/straights/s0256_1lt_0pg_+0256x-0064x0000.mdl"
STRAIGHT_4LT = "models/trakpak3_rsg/straights/s0256_4lt_0pg_+0256x-0256x0000.mdl"
STRAIGHT_4RT = "models/trakpak3_rsg/straights/s0256_4rt_0pg_+0256x+0256x0000.mdl"
CURVE_8LT = "models/trakpak3_rsg/arcs/r6144/a0fw_8lt_left_0pg_+6144x-6144x0000.mdl"
CURVE_8RT = "models/trakpak3_rsg/arcs/r6144/a0fw_8rt_right_0pg_+6144x+6144x0000.mdl"
END_0FW = "models/trakpak3_rsg/spl/trackends/end_ang0fw.mdl"
END_4LT = "models/trakpak3_rsg/spl/trackends/end_ang4lt.mdl"
CARSTOP_0FW = "models/trakpak3_rsg/spl/bumpers/carstop_ang0fw.mdl"
CARSTOP_ONLY = "models/trakpak3_rsg/spl/bumpers/carstop_ang0fw.mdl"


def _quiet(fn, *args, **kwargs):
    sink = io.StringIO()
    with redirect_stdout(sink):
        result = fn(*args, **kwargs)
    return result, sink.getvalue()


def _prop(model, pos, yaw=0, visgroup=None):
    ent = {"mdl": model, "pos": tuple(pos), "ang": (0, yaw, 0), "skin": 0}
    if visgroup is not None:
        ent["visgroup"] = visgroup
    return ent


def _models(entities, needle):
    return [
        ent
        for ent in entities
        if isinstance(ent, dict) and needle in str(ent.get("mdl") or "")
    ]


class TrackEndCapTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):
        self._entities = list(vmfpy.Entities)
        self._beziers = list(lines.Beziers)
        self._base = vmfpy.base_map
        self._flag = cfg.CFG.get("cap_open_track_ends_enabled", True)
        vmfpy.Entities.clear()
        lines.Beziers.clear()
        vmfpy.clear_base_map()
        cfg.CFG["cap_open_track_ends_enabled"] = True

    def tearDown(self):
        vmfpy.Entities[:] = self._entities
        lines.Beziers[:] = self._beziers
        vmfpy.base_map = self._base
        cfg.CFG["cap_open_track_ends_enabled"] = self._flag

    def test_straight_gets_0fw_ends_and_bumpers_on_the_16_grid(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 16)))
        placed, log = _quiet(trackends.cap_open_ends)
        self.assertEqual(len(placed), 2)
        ends = _models(vmfpy.Entities, "/trackends/")
        stops = _models(vmfpy.Entities, "/bumpers/")
        self.assertEqual(len(ends), 2)
        self.assertEqual(len(stops), 2)
        by_pos = {tuple(ent["pos"]): ent for ent in ends}
        # Far end of a 384-unit 0fw straight at yaw 0 is (-384, 0, 16).
        self.assertIn((-384, 0, 16), by_pos)
        self.assertEqual(by_pos[(-384, 0, 16)]["ang"][1], 0)
        self.assertEqual(by_pos[(-384, 0, 16)]["mdl"], END_0FW)
        # Origin is the start, so the cap faces back along +X: yaw 180.
        self.assertIn((0, 0, 16), by_pos)
        self.assertEqual(by_pos[(0, 0, 16)]["ang"][1], 180)
        stop_pos = {tuple(ent["pos"]) for ent in stops}
        self.assertIn((-448, 0, 16), stop_pos)
        self.assertIn((64, 0, 16), stop_pos)
        for ent in ends + stops:
            for component in ent["pos"]:
                self.assertEqual(int(component) % 16, 0)
        self.assertIn("end_ang0fw.mdl / carstop_ang0fw.mdl, yaw 0", log)
        self.assertIn("(-384 0 16) bumper (-448 0 16)", log)
        self.assertIn("Capped 2 open track ends", log)

    def test_angle_matches_the_last_piece(self):
        vmfpy.add_entity(_prop(STRAIGHT_1LT, (0, 0, 32)))
        placed, _log = _quiet(trackends.cap_open_ends)
        directions = {item["direction"] for item in placed}
        self.assertEqual(directions, {"1lt"})
        far = next(item for item in placed if item["yaw"] == 0)
        start = next(item for item in placed if item["yaw"] == 180)
        self.assertEqual(far["end_pos"], [-256, -64, 32])
        self.assertEqual(far["bumper_pos"], [-320, -80, 32])
        self.assertEqual(start["end_pos"], [0, 0, 32])
        # Yaw 180 flips the 1lt bumper offset (-64, -16) to (64, 16).
        self.assertEqual(start["bumper_pos"], [64, 16, 32])

    def test_4lt_and_4rt_bumper_offsets(self):
        self.assertEqual(trackends.bumper_offset("4lt"), (-48, -48))
        self.assertEqual(trackends.end_piece_for("4rt", 0), ("4lt", 270.0))
        vmfpy.add_entity(_prop(STRAIGHT_4LT, (0, 0, 0)))
        placed, _log = _quiet(trackends.cap_open_ends)
        far = next(item for item in placed if item["end_pos"] == [-256, -256, 0])
        self.assertEqual(far["direction"], "4lt")
        self.assertEqual(far["model_direction"], "4lt")
        self.assertEqual(far["yaw"], 0)
        self.assertEqual(far["bumper_pos"], [-304, -304, 0])

        vmfpy.Entities.clear()
        lines.Beziers.clear()
        vmfpy.add_entity(_prop(STRAIGHT_4RT, (0, 0, 0)))
        placed, _log = _quiet(trackends.cap_open_ends)
        far = next(item for item in placed if item["end_pos"] == [-256, 256, 0])
        self.assertEqual(far["direction"], "4rt")
        self.assertEqual(far["model_direction"], "4lt")
        self.assertEqual(far["yaw"], 270)
        self.assertEqual(far["end_model"], "end_ang4lt.mdl")
        self.assertEqual(far["bumper_model"], "carstop_ang4lt.mdl")
        # 4lt offset (-48, -48) at yaw 270 lands on the old 4rt offset.
        self.assertEqual(far["bumper_pos"], [-304, 304, 0])
        self.assertTrue(
            all(ent["mdl"] == END_4LT for ent in _models(vmfpy.Entities, "/trackends/"))
        )

    def test_8lt_and_8rt_open_ends_use_rotated_0fw(self):
        self.assertEqual(trackends.end_piece_for("8lt", 0), ("0fw", 90.0))
        self.assertEqual(trackends.end_piece_for("8rt", 0), ("0fw", 270.0))

        vmfpy.add_entity(_prop(CURVE_8LT, (0, 0, 0)))
        placed, log = _quiet(trackends.cap_open_ends)
        self.assertEqual(len(placed), 2)
        far = next(item for item in placed if item["direction"] == "8lt")
        self.assertEqual(far["end_pos"], [-6144, -6144, 0])
        self.assertEqual(far["model_direction"], "0fw")
        self.assertEqual(far["yaw"], 90)
        self.assertEqual(far["end_model"], "end_ang0fw.mdl")
        self.assertEqual(far["bumper_model"], "carstop_ang0fw.mdl")
        self.assertEqual(far["bumper_pos"], [-6144, -6208, 0])
        self.assertIn("end_ang0fw.mdl / carstop_ang0fw.mdl, yaw 90", log)
        self.assertIn("(-6144 -6144 0)", log)
        self.assertNotIn("has no matching end_ang piece", log)
        ends = _models(vmfpy.Entities, "/trackends/")
        self.assertTrue(all(ent["mdl"] == END_0FW for ent in ends))

        vmfpy.Entities.clear()
        lines.Beziers.clear()
        vmfpy.add_entity(_prop(CURVE_8RT, (0, 0, 16)))
        placed, log = _quiet(trackends.cap_open_ends)
        far = next(item for item in placed if item["direction"] == "8rt")
        self.assertEqual(far["end_pos"], [-6144, 6144, 16])
        self.assertEqual(far["model_direction"], "0fw")
        self.assertEqual(far["yaw"], 270)
        self.assertEqual(far["bumper_pos"], [-6144, 6208, 16])
        self.assertIn("yaw 270", log)
        self.assertNotIn("has no matching end_ang piece", log)

    def test_6_and_7_are_rotated_2lt_and_1lt(self):
        self.assertEqual(trackends.end_piece_for("6lt", 0), ("2lt", 90.0))
        self.assertEqual(trackends.end_piece_for("6rt", 0), ("2lt", 270.0))
        self.assertEqual(trackends.end_piece_for("7lt", 0), ("1lt", 90.0))
        self.assertEqual(trackends.end_piece_for("7rt", 0), ("1lt", 270.0))

    def test_joined_straights_cap_only_the_outer_ends(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0)))
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (-384, 0, 0)))
        placed, _log = _quiet(trackends.cap_open_ends)
        self.assertEqual(len(placed), 2)
        positions = {tuple(item["end_pos"]) for item in placed}
        self.assertEqual(positions, {(0, 0, 0), (-768, 0, 0)})

    def test_existing_track_end_is_left_alone(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0)))
        vmfpy.add_entity(_prop(END_0FW, (-384, 0, 0)))
        vmfpy.add_entity(_prop(CARSTOP_0FW, (-448, 0, 0)))
        placed, log = _quiet(trackends.cap_open_ends)
        # Only the free start of the straight is still open.
        self.assertEqual(len(placed), 1)
        self.assertEqual(placed[0]["end_pos"], [0, 0, 0])
        self.assertEqual(len(_models(vmfpy.Entities, "end_ang0fw")), 2)
        self.assertIn("already had a track end piece", log)

    def test_existing_bumper_does_not_skip_the_cap(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0)))
        vmfpy.add_entity(_prop(CARSTOP_ONLY, (-448, 0, 0)))
        placed, _log = _quiet(trackends.cap_open_ends)
        self.assertEqual(len(placed), 2)
        self.assertEqual(len(_models(vmfpy.Entities, "/trackends/")), 2)
        self.assertEqual(len(_models(vmfpy.Entities, "/bumpers/")), 3)

    def test_flag_off_places_nothing(self):
        cfg.CFG["cap_open_track_ends_enabled"] = False
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0)))
        placed, log = _quiet(trackends.cap_open_ends)
        self.assertEqual(placed, [])
        self.assertEqual(len(vmfpy.Entities), 1)
        self.assertIn("capping is off", log)

    def test_generated_visgroup_is_copied(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0), visgroup="23"))
        _quiet(trackends.cap_open_ends)
        ends = _models(vmfpy.Entities, "/trackends/")
        self.assertTrue(ends)
        self.assertTrue(all(ent.get("visgroup") == "23" for ent in ends))

    def test_start_cap_yaw_stays_on_a_quarter_turn(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0), yaw=270))
        placed, _log = _quiet(trackends.cap_open_ends)
        yaws = sorted(item["yaw"] for item in placed)
        self.assertEqual(yaws, [90.0, 270.0])
        for item in placed:
            self.assertGreaterEqual(item["yaw"], 0)
            self.assertLess(item["yaw"], 360)

    def test_imported_handmade_straight_is_capped(self):
        text = (
            "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
            "visgroups\n{\n}\n"
            "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
            "entity\n{\n"
            '\t"id" "2"\n'
            '\t"classname" "prop_static"\n'
            f'\t"model" "{STRAIGHT_0FW}"\n'
            '\t"origin" "0 0 16"\n'
            '\t"angles" "0 0 0"\n'
            '\t"skin" "0"\n'
            "}\n"
            "entity\n{\n"
            '\t"id" "3"\n'
            '\t"classname" "prop_static"\n'
            f'\t"model" "{CARSTOP_ONLY}"\n'
            '\t"origin" "-448 0 16"\n'
            '\t"angles" "0 0 0"\n'
            '\t"skin" "3"\n'
            "}\n"
        )
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "open.vmf")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        tools.reset_shared_state()
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        _quiet(parser.import_track, path)
        placed, log = _quiet(trackends.cap_open_ends)
        self.assertEqual(len(placed), 2)
        self.assertIn("Capped 2 open track ends", log)
        # The imported bumper stayed in the base map; new caps were added.
        self.assertEqual(len(_models(vmfpy.Entities, "/trackends/")), 2)

    def test_cap_joins_the_open_end(self):
        vmfpy.add_entity(_prop(STRAIGHT_0FW, (0, 0, 0)))
        _quiet(trackends.cap_open_ends)
        props = [
            {"mdl": ent["mdl"], "pos": ent["pos"], "ang": ent["ang"]}
            for ent in vmfpy.Entities
            if "/bumpers/" not in str(ent.get("mdl") or "")
        ]
        library, unknown = joincheck.library_from_prop_names(props)
        self.assertEqual(unknown, [])
        counts, _where = joincheck.tally_endpoints(props, library)
        opens = [key for key, count in counts.items() if count == 1]
        # Each new track end still has a free far end; the old rail ends meet.
        self.assertEqual(len(opens), 2)
        for key in opens:
            self.assertTrue(
                any(
                    "/trackends/" in prop["mdl"]
                    and joincheck.position_key(
                        [
                            prop["pos"][0]
                            + tools.rot_orth(
                                track.process_file(prop["mdl"])[0]["Move"],
                                prop["ang"][1],
                            )[0],
                            prop["pos"][1]
                            + tools.rot_orth(
                                track.process_file(prop["mdl"])[0]["Move"],
                                prop["ang"][1],
                            )[1],
                            prop["pos"][2],
                        ]
                    )
                    == key[0]
                    for prop in props
                )
            )


if __name__ == "__main__":
    unittest.main()
