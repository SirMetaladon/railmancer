"""Frogs at signal-placement attempts, and signal height on a grade."""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np

from railmancer import cfg, lines, track, vmfpy
from railmancer import signalling
from railmancer.signalling import (
    DWARF_VERTICAL_OFFSET,
    _attempt_origin,
    _ground_z,
    _place_interlocking_group,
    apply,
    mast_vertical_offset,
    plan as _plan,
)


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
    "long.mdl": dict(STRAIGHT, Move=[-8192, 0, 0], Length=8192),
}
GRADE = dict(STRAIGHT, Move=[-4096, 0, 256], Length=4096, GradeLevel=234)
GRADE_LIBRARY = {
    "grade.mdl": GRADE,
    "switch.mdl": SWITCH,
    "straight.mdl": STRAIGHT,
}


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


def plan(props, library, signaled_ids=None, interlocking_ids=None):

    _encode_track(props, library)
    return _plan(
        props,
        library,
        signaled_ids=signaled_ids,
        interlocking_ids=interlocking_ids,
        signal_system="snagroar",
    )


def _straight(origin, model="straight.mdl", visgroup="23"):
    return {"mdl": model, "pos": origin, "ang": (0, 0, 0), "visgroup": visgroup}


def _layout():
    return [
        _straight((4096, 0, 0)),
        {
            "classname": "tp3_switch",
            "mdl": "switch.mdl",
            "pos": (2048, 0, 0),
            "ang": (0, 0, 0),
            "visgroup": "23",
            "lever": "switch_1",
        },
        _straight((1024, 0, 0)),
        _straight((1024, -192, 0)),
    ]


def _head(guide, rail_z=0.0):
    return {
        "mast_key": ("plant", 1),
        "entrance": ("plant", 1),
        "face": (1.0, 0.0),
        "guide": guide,
        "rail_z": rail_z,
        "rung": 0.0,
        "head_offset": (16.0, 0.0),
        "slot": 0,
        "ordinal": 0,
        "mast": (0.0, 0.0, rail_z),
        "pos": (0.0, 0.0, rail_z),
        "bracket": (0.0, 0.0, rail_z),
        "yaw": 0.0,
        "path": {},
    }


def _frogs():
    return [
        entity
        for entity in vmfpy.Entities
        if "frog.mdl" in str(entity.get("mdl") or "")
        and entity.get("visgroup") == vmfpy.VISGROUP_SIGNAL_ATTEMPTS
    ]


class SignalAttemptFrogTests(unittest.TestCase):

    def setUp(self):

        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        self._entities = list(vmfpy.Entities)
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        cfg.CFG["place_frog_markers_at_every_signal_placement_attempt"] = True
        cfg.CFG["abs_signalling_enabled"] = True
        cfg.CFG["signal_system"] = "snagroar"
        cfg.CFG["abs_data_dir"] = tempfile.mkdtemp()
        vmfpy.Entities = []
        vmfpy.clear_base_map()

    def tearDown(self):

        cfg.CFG = self._cfg
        vmfpy.Entities = self._entities
        vmfpy.clear_base_map()

    def _apply(self, props, library):

        _encode_track(props, library)
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = apply(
                "frogmap",
                output_dir=cfg.CFG["abs_data_dir"],
                props=props,
                library=library,
            )
        return result, buf.getvalue()

    def test_open_layout_marks_each_accepted_spot(self):

        result, log = self._apply(_layout(), LIBRARY)
        frogs = _frogs()
        self.assertGreater(len(frogs), 0)
        self.assertIn("Signal Attempts:", log)
        self.assertIn(" frogs (", log)
        origins = {
            (round(frog["pos"][0], 3), round(frog["pos"][1], 3), round(frog["pos"][2], 3))
            for frog in frogs
        }
        for head in result["signals"].values():
            mast = head["mast"]
            self.assertIn(
                (round(mast[0], 3), round(mast[1], 3), round(mast[2], 3)),
                origins,
            )
        for frog in frogs:
            self.assertEqual(frog["visgroup"], vmfpy.VISGROUP_SIGNAL_ATTEMPTS)

    def test_fouled_search_marks_failed_spots_and_the_fallback(self):

        props = _layout()
        props.append(_straight((4096, 192, 0), visgroup="9"))
        props.append(_straight((4096, -192, 0), visgroup="9"))
        result, _log = self._apply(props, LIBRARY)
        frogs = _frogs()
        dwarfs = [head for head in result["signals"].values() if head.get("dwarf")]
        self.assertTrue(dwarfs)
        self.assertGreater(len(frogs), len(result["signals"]))
        origins = {
            (round(frog["pos"][0], 3), round(frog["pos"][1], 3), round(frog["pos"][2], 3))
            for frog in frogs
        }
        for dwarf in dwarfs:
            mast = dwarf["mast"]
            self.assertIn(
                (round(mast[0], 3), round(mast[1], 3), round(mast[2], 3)),
                origins,
            )
        kinds = {attempt["kind"] for attempt in signalling._SIGNAL_ATTEMPTS}
        self.assertIn("mast", kinds)
        self.assertIn("dwarf", kinds)
        self.assertGreater(len(signalling._SIGNAL_ATTEMPTS), len(result["signals"]))

    def test_flag_off_places_no_frogs(self):

        cfg.CFG["place_frog_markers_at_every_signal_placement_attempt"] = False
        _result, log = self._apply(_layout(), LIBRARY)
        self.assertEqual(_frogs(), [])
        self.assertNotIn("Signal Attempts:", log)

    def test_frog_z_matches_the_signal_origin_formula(self):

        result, _log = self._apply(_layout(), LIBRARY)
        by_xy = {}
        for head in result["signals"].values():
            by_xy[(head["mast"][0], head["mast"][1])] = head
        matched = 0
        for frog in _frogs():
            head = by_xy.get((frog["pos"][0], frog["pos"][1]))
            if head is None:
                continue
            self.assertEqual(frog["pos"][2], head["mast"][2])
            matched += 1
        self.assertGreater(matched, 0)

    def test_split_block_signals_also_leave_frogs(self):

        cfg.CFG["cror_longest_single_block_before_splitting_miles"] = 0.02
        props = [_straight((0, 0, 0), model="long.mdl")]
        result, _log = self._apply(props, LIBRARY)
        intermediates = [
            head
            for head in result["signals"].values()
            if head.get("intermediate")
        ]
        self.assertTrue(intermediates)
        origins = {
            (round(frog["pos"][0], 3), round(frog["pos"][1], 3), round(frog["pos"][2], 3))
            for frog in _frogs()
        }
        for head in intermediates:
            mast = head["mast"]
            self.assertIn(
                (round(mast[0], 3), round(mast[1], 3), round(mast[2], 3)),
                origins,
            )

    def test_written_visgroup_is_signal_attempts(self):

        self._apply(_layout(), LIBRARY)
        vmfpy.ID = 1000
        text = vmfpy.synthesize_entities(vmfpy.Entities)
        self.assertIn("frog.mdl", text)
        self.assertIn('"visgroupid" "%s"' % vmfpy.VISGROUP_SIGNAL_ATTEMPTS, text)


class GradeHeightTests(unittest.TestCase):

    def setUp(self):

        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        lines.reset_track_index()
        lines.Beziers = []
        lines.sampled_points = []

    def tearDown(self):

        cfg.CFG = self._cfg

    def test_mast_height_follows_the_station_on_the_grade(self):

        # Guide climbs 400 over 800. The first station is 64 along, so the
        # rail there is 32 above the entrance. The old code kept rail_z 0.
        guide = [
            (800.0 * index / 12.0, 0.0, 400.0 * index / 12.0) for index in range(13)
        ]
        group = [_head(guide, rail_z=0.0)]
        _place_interlocking_group(group, [guide])
        head = group[0]
        self.assertFalse(head.get("dwarf"))
        # Search distance is along the 3D rail, not the XY run.
        station_z = 400.0 * (64.0 / (800.0 ** 2 + 400.0 ** 2) ** 0.5)
        self.assertAlmostEqual(head["rail_z"], station_z, places=5)
        expect = _ground_z(station_z) + mast_vertical_offset()
        self.assertAlmostEqual(head["mast"][2], expect, places=5)
        self.assertNotAlmostEqual(head["mast"][2], _ground_z(0.0) + mast_vertical_offset())

    def test_dwarf_height_follows_the_station_on_the_grade(self):

        guide = [
            (800.0 * index / 12.0, 0.0, 400.0 * index / 12.0) for index in range(13)
        ]
        # Close parallels foul every mast and every dwarf. Fallback dwarf
        # still stands at the start station, whose rail is above the entrance.
        segments = [
            guide,
            [
                (800.0 * index / 12.0, 50.0, 400.0 * index / 12.0)
                for index in range(13)
            ],
            [
                (800.0 * index / 12.0, -50.0, 400.0 * index / 12.0)
                for index in range(13)
            ],
        ]
        group = [_head(guide, rail_z=0.0)]
        warnings = []
        _place_interlocking_group(group, segments, warnings=warnings)
        head = group[0]
        self.assertTrue(head.get("dwarf"))
        station_z = 400.0 * (64.0 / (800.0 ** 2 + 400.0 ** 2) ** 0.5)
        self.assertAlmostEqual(head["rail_z"], station_z, places=5)
        expect = _ground_z(station_z) + DWARF_VERTICAL_OFFSET
        self.assertAlmostEqual(head["mast"][2], expect, places=5)

    def test_graded_layout_signals_follow_the_rail(self):

        props = [
            _straight((4096, 0, 256), model="grade.mdl"),
            {
                "classname": "tp3_switch",
                "mdl": "switch.mdl",
                "pos": (2048, 0, 128),
                "ang": (0, 0, 0),
                "visgroup": "23",
                "lever": "switch_1",
            },
            _straight((1024, 0, 64)),
            _straight((1024, -192, 64)),
        ]
        result = plan(props, GRADE_LIBRARY)
        self.assertTrue(result["signals"])
        for head in result["signals"].values():
            rail_z = float(head["rail_z"])
            if head.get("dwarf"):
                expect = _ground_z(rail_z) + DWARF_VERTICAL_OFFSET
            else:
                expect = _ground_z(rail_z) + mast_vertical_offset()
            self.assertAlmostEqual(head["mast"][2], expect, places=5)
            self.assertGreater(rail_z, 0.0)

    def test_attempt_origin_uses_station_z_on_a_grade(self):

        station = (64.0, 0.0, 32.0)
        mast = _attempt_origin({"kind": "mast", "xy": (64.0, 192.0), "station": station})
        dwarf = _attempt_origin(
            {"kind": "dwarf", "xy": (64.0, 96.0), "station": station}
        )
        self.assertAlmostEqual(mast[2], _ground_z(32.0) + mast_vertical_offset())
        self.assertAlmostEqual(dwarf[2], _ground_z(32.0) + DWARF_VERTICAL_OFFSET)
