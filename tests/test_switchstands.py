"""Switch stands measure track, and hammer switches get a stand.

Collapse keeps the option farther from the rails. The tree is the track
samples only, in 3D, so a staged ground hint cannot shove the stand, and a
track high above does not count as a neighbor. A hammer siding uses the
same two-option stand and gravel as an imported switch, on one lever id.
"""

import io
import os
import sys
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

import numpy as np

from railmancer import cfg, lines, parser, sectors, tools, track, vmfpy
from railmancer.switches import link_directly_connected_diverging_stands, place_transition

# Other suites replace vmfpy.add_entity and do not put it back.
_ADD_ENTITY = vmfpy.add_entity


class SwitchStandTests(unittest.TestCase):

    def setUp(self):

        self._entities = vmfpy.Entities
        self._add_entity = vmfpy.add_entity
        vmfpy.add_entity = _ADD_ENTITY
        self._sampled = lines.sampled_points
        self._staged = list(lines.staged_points)
        self._beziers = lines.Beziers
        self._library = track.track_model_library
        self._cache = track.valid_tracks_cache
        self._write_bezier = lines.write_bezier_points
        self._create_straight = track.create_straight
        vmfpy.Entities = []
        lines.sampled_points = []
        lines.staged_points = []
        lines.Beziers = []
        lines.reset_track_index()
        lines.write_bezier_points = lambda *_args, **_kwargs: None
        track.track_model_library = {}
        track.valid_tracks_cache = {}

    def tearDown(self):

        vmfpy.Entities = self._entities
        vmfpy.add_entity = self._add_entity
        lines.sampled_points = self._sampled
        lines.staged_points = self._staged
        lines.Beziers = self._beziers
        lines.reset_track_index()
        lines.write_bezier_points = self._write_bezier
        track.track_model_library = self._library
        track.valid_tracks_cache = self._cache
        track.create_straight = self._create_straight

    def _encode_points(self, points):

        if "line_maximum_poll_point_distance" not in cfg.CFG:
            cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        lines.Beziers = []
        for point in points:
            end = (float(point[0]) + 1.0, float(point[1]), float(point[2]))
            self._write_bezier(point, end, (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0))
        lines.encode_lines()

    def test_collapse_picks_the_side_away_from_track_and_ignores_hints(self):

        near = (0.0, 100.0, 0.0)
        far = (0.0, -100.0, 0.0)
        # Track sits next to the first option. A hint sits on the second.
        # Counting the hint would make the first option the farther one.
        self._encode_points([(0.0, 90.0, 0.0)])
        lines.staged_points = [far]
        vmfpy.add_entity(
            [
                ["collapse", near, far],
                {"name": "near"},
                {"name": "far"},
            ]
        )
        sectors.collapse_quantum_switchstands()
        self.assertEqual(vmfpy.get_entities()[0]["name"], "far")

    def test_collapse_uses_3d_distance_so_a_high_track_does_not_decide(self):

        # First option is the nearer neighbor in XY of a track far overhead.
        # Second option is the nearer neighbor in 3D of a track at stand height.
        # A flat distance would keep the second option.
        first = (0.0, 50.0, 0.0)
        second = (0.0, -50.0, 0.0)
        self._encode_points([(0.0, 40.0, 1000.0), (0.0, -80.0, 0.0)])
        vmfpy.add_entity(
            [
                ["collapse", first, second],
                {"name": "first"},
                {"name": "second"},
            ]
        )
        sectors.collapse_quantum_switchstands()
        self.assertEqual(vmfpy.get_entities()[0]["name"], "first")

    def test_no_track_placeholder_ties_and_keeps_the_second_option(self):

        # Farther from the sentinel than the second option. Querying that
        # placeholder as if it were rail would keep this one.
        first = (-100000.0, -100000.0, 0.0)
        second = (100000.0, 100000.0, 0.0)
        lines.Beziers = []
        self._encode_points([])
        vmfpy.add_entity(
            [
                ["collapse", first, second],
                {"name": "first"},
                {"name": "second"},
            ]
        )
        sectors.collapse_quantum_switchstands()
        self.assertEqual(vmfpy.get_entities()[0]["name"], "second")

        vmfpy.Entities = []
        lines.sampled_points = []
        vmfpy.add_entity(
            [
                ["collapse", first, second],
                {"name": "first"},
                {"name": "second"},
            ]
        )
        sectors.collapse_quantum_switchstands()
        self.assertEqual(vmfpy.get_entities()[0]["name"], "second")

    def test_imported_switch_uses_the_shared_stand(self):

        entity = {
            "pos": (16.0, 32.0, 48.0),
            "mdl": "models/trakpak3_rsg/switches/sidings/example_mn.mdl",
            "skin": "0",
            "ang": (0.0, 90.0, 0.0),
            "visgroup": "25",
        }
        data = [
            {
                "StartDirection": "0fw",
                "EndDirection": "0fw",
                "Move": [-128, 0, 0],
            }
        ]
        parser.add_entity_to_new_map(entity, data)
        switch, stand, gravel = vmfpy.get_entities()
        self.assertEqual(switch["classname"], "tp3_switch")
        self.assertEqual(switch["lever"], stand[1]["lever"])
        self.assertEqual(switch["lever"], stand[2]["lever"])
        self.assertEqual(stand[1]["classname"], "tp3_switch_lever_anim")
        self.assertEqual(stand[1]["visgroup"], vmfpy.VISGROUP_SWITCH_STANDS)
        self.assertEqual(stand[1]["ang"], (0, 90.0, 0))
        self.assertEqual(stand[2]["ang"], (0, 270.0, 0))
        self.assertEqual(gravel[1]["classname"], "prop_static")
        self.assertIn("ballast_pile_switch", gravel[1]["mdl"])
        self.assertEqual(gravel[1]["visgroup"], vmfpy.VISGROUP_SWITCH_STANDS)
        # 110 back and 100 to the side, yaw 90, then down 17.5.
        self.assertTrue(np.allclose(stand[0][1], (116.0, -78.0, 30.5)))
        self.assertTrue(np.allclose(stand[0][1], stand[1]["pos"]))
        self.assertTrue(np.allclose(stand[0][2], stand[2]["pos"]))
        self.assertTrue(np.allclose(gravel[0][1], stand[0][1]))

    def test_hammer_siding_gets_a_lever_stand_and_gravel(self):

        track.create_straight = lambda *_args, **_kwargs: None
        # 4lt right is a gm_cascadia siding under switches/sidings/.
        place_transition((0.0, 0.0, 0.0), "4lt", 0, (0, 0), (0, 1))
        ents = vmfpy.get_entities()
        switches = [
            ent
            for ent in ents
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertEqual(len(switches), 1)
        switch = switches[0]
        self.assertIn("/switches/sidings/", switch["mdl"].replace("\\", "/"))
        self.assertIn("p4lt_right_minr2048", switch["mdl"])
        lever = switch["lever"]
        self.assertTrue(lever.startswith("switch_"))

        collapses = [ent for ent in ents if isinstance(ent, list)]
        self.assertEqual(len(collapses), 2)
        stand = next(ent for ent in collapses if ent[1]["classname"] == "tp3_switch_lever_anim")
        gravel = next(ent for ent in collapses if ent[1]["classname"] == "prop_static")
        self.assertEqual(stand[1]["lever"], lever)
        self.assertEqual(stand[2]["lever"], lever)
        self.assertEqual(stand[1]["visgroup"], vmfpy.VISGROUP_SWITCH_STANDS)
        self.assertEqual(gravel[1]["visgroup"], vmfpy.VISGROUP_SWITCH_STANDS)
        # Right-hand siding: first candidate is the straight side, so left.
        self.assertIn("bethlehem_51a_left", stand[1]["mdl"])
        self.assertIn("bethlehem_51a_right", stand[2]["mdl"])
        self.assertIn("ballast_pile_switch", gravel[1]["mdl"])

        start = track.track_model_library[switch["mdl"]]["StartDirection"]
        self.assertEqual(start, "4lt")
        stand_angle = float(switch["ang"][1]) + track.direction_to_angle(start)
        expected = np.add(
            switch["pos"], tools.rot3(np.array([-110.0, -100.0, -17.5]), stand_angle)
        )
        self.assertTrue(np.allclose(stand[0][1], expected))

        # Track on the first stand, hint on the second. Collapse keeps the second.
        self._encode_points([tuple(float(value) for value in stand[0][1])])
        lines.staged_points = [tuple(float(value) for value in stand[0][2])]
        sectors.collapse_quantum_switchstands()
        collapsed = vmfpy.get_entities()
        self.assertTrue(all(isinstance(ent, dict) for ent in collapsed))
        chosen_stand = next(
            ent for ent in collapsed if ent.get("classname") == "tp3_switch_lever_anim"
        )
        chosen_gravel = next(
            ent for ent in collapsed if "ballast_pile_switch" in ent.get("mdl", "")
        )
        self.assertEqual(chosen_stand["lever"], lever)
        self.assertEqual(chosen_stand["ang"], stand[2]["ang"])
        self.assertEqual(chosen_gravel["ang"], gravel[2]["ang"])
        kept = next(ent for ent in collapsed if ent.get("classname") == "tp3_switch")
        self.assertEqual(kept["lever"], lever)

        vmfpy.ID = 1000
        leftover = [
            ["collapse", (0, 0, 0), (1, 0, 0)],
            {"mdl": "SHOULD_NOT_APPEAR"},
            {"mdl": "ALSO_NO"},
        ]
        with redirect_stdout(io.StringIO()):
            text = vmfpy.synthesize_entities(collapsed + [leftover])
        self.assertIn(lever, text)
        self.assertIn("tp3_switch_lever_anim", text)
        self.assertIn("ballast_pile_switch", text)
        self.assertNotIn("SHOULD_NOT_APPEAR", text)


SIDING_LEFT = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)
SIDING_RIGHT = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_right_minr2048_+0768x00000_+1536x+0192_mn.mdl"
)
XOVER_LEFT = (
    "models/trakpak3_rsg/switches/xovers/"
    "x0fw_left_minr2048_+0768x00000_+1536x-0192_mn.mdl"
)


class LinkedStandTests(unittest.TestCase):

    def setUp(self):

        self._entities = vmfpy.Entities
        self._add_entity = vmfpy.add_entity
        vmfpy.add_entity = _ADD_ENTITY
        self._library = track.track_model_library
        self._lever = parser.lever_id_incrementor
        self._cfg = dict(cfg.CFG)
        vmfpy.Entities = []
        track.track_model_library = {}
        parser.lever_id_incrementor = 0
        if "link_switch_stands_of_directly_connected_diverging_legs" not in cfg.CFG:
            cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        cfg.CFG["link_switch_stands_of_directly_connected_diverging_legs"] = True

    def tearDown(self):

        vmfpy.Entities = self._entities
        vmfpy.add_entity = self._add_entity
        track.track_model_library = self._library
        parser.lever_id_incrementor = self._lever
        cfg.CFG.clear()
        cfg.CFG.update(self._cfg)

    def _place(self, model, pos, yaw):

        data = track.process_file(model, announce=False)
        parser.add_entity_to_new_map(
            {
                "pos": pos,
                "mdl": model,
                "skin": "0",
                "ang": (0.0, float(yaw), 0.0),
            },
            data,
        )

    def _stands(self):

        found = []
        for ent in vmfpy.get_entities():
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch_lever_anim":
                found.append(ent)
            elif isinstance(ent, list):
                found.extend(
                    item
                    for item in ent[1:]
                    if isinstance(item, dict)
                    and item.get("classname") == "tp3_switch_lever_anim"
                )
        return found

    def _linked(self):

        return {
            stand["lever"]: stand.get("linked_stand")
            for stand in self._stands()
            if stand.get("linked_stand")
        }

    def test_diverging_ends_that_meet_link_one_stand(self):

        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(SIDING_RIGHT, (-3072.0, 0.0, 0.0), 180)
        with redirect_stdout(io.StringIO()):
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["kind"], "diverging-ends")
        marks = self._linked()
        self.assertEqual(len(marks), 1)
        writer, partner = next(iter(marks.items()))
        self.assertEqual({writer, partner}, {"switch_1", "switch_2"})
        levers = [
            ent["lever"]
            for ent in vmfpy.get_entities()
            if isinstance(ent, dict) and ent.get("classname") == "tp3_switch"
        ]
        self.assertEqual(levers, ["switch_1", "switch_2"])

    def test_mutual_xover_points_link_one_stand(self):

        # Each xover's diverging end sits on the other xover's points.
        self._place(XOVER_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(XOVER_LEFT, (-1536.0, -192.0, 0.0), 180)
        with redirect_stdout(io.StringIO()) as captured:
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["kind"], "mutual-points")
        self.assertTrue(linked[0]["xover"])
        marks = self._linked()
        self.assertEqual(len(marks), 1)
        self.assertIn("Xover stands linked", captured.getvalue())

    def test_ladder_diverging_end_on_points_is_not_linked(self):

        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(SIDING_LEFT, (-1536.0, -192.0, 0.0), 0)
        with redirect_stdout(io.StringIO()):
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(linked, [])
        self.assertEqual(self._linked(), {})

    def test_plain_track_between_diverging_ends_is_not_followed(self):

        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        # Same facing pair as the meeting case, pulled one 768 straight apart.
        self._place(SIDING_RIGHT, (-3840.0, 0.0, 0.0), 180)
        with redirect_stdout(io.StringIO()):
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(linked, [])
        self.assertEqual(self._linked(), {})

    def test_flag_off_writes_no_linked_stand(self):

        cfg.CFG["link_switch_stands_of_directly_connected_diverging_legs"] = False
        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(SIDING_RIGHT, (-3072.0, 0.0, 0.0), 180)
        linked = link_directly_connected_diverging_stands()
        self.assertEqual(linked, [])
        self.assertEqual(self._linked(), {})

    def test_written_stand_names_the_partner_targetname(self):

        self._place(XOVER_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(XOVER_LEFT, (-1536.0, -192.0, 0.0), 180)
        with redirect_stdout(io.StringIO()):
            link_directly_connected_diverging_stands()
        stands = [
            stand
            for stand in self._stands()
            if stand.get("classname") == "tp3_switch_lever_anim"
        ]
        # Collapse lists still hold both side options. Flatten to one name each.
        by_lever = {}
        for stand in stands:
            by_lever.setdefault(stand["lever"], stand)
        text = vmfpy.synthesize_entities(list(by_lever.values()))
        self.assertEqual(text.count('"linked_stand"'), 1)
        self.assertIn('"linked_stand" "switch_2"', text)
        self.assertIn('"targetname" "switch_1"', text)
        self.assertIn('"targetname" "switch_2"', text)

    def test_one_way_diverging_end_on_a_main_end_is_not_linked(self):

        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        # The first diverging end lands on the second switch's main end.
        # The second diverging end does not touch the first switch.
        self._place(SIDING_LEFT, (-768.0, -192.0, 0.0), 0)
        with redirect_stdout(io.StringIO()):
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(linked, [])
        self.assertEqual(self._linked(), {})

    def test_a_switch_with_two_partners_is_left_unlinked(self):

        self._place(SIDING_LEFT, (0.0, 0.0, 0.0), 0)
        self._place(SIDING_RIGHT, (-3072.0, 0.0, 0.0), 180)
        # A third diverging end on the same joint.
        self._place(SIDING_LEFT, (-1728.0, 1344.0, 0.0), 90)
        with redirect_stdout(io.StringIO()) as captured:
            linked = link_directly_connected_diverging_stands()
        self.assertEqual(linked, [])
        self.assertEqual(self._linked(), {})
        self.assertIn("more than one switch", captured.getvalue())
