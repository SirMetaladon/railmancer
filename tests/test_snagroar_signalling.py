"""snagroar masters, slaves, switchlists, and the generated ruleset."""

import copy
import json
import math
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np

from railmancer import cfg, lines, track, vmfpy
from railmancer.signalling import (
    BRACKET_TRIPLE,
    HEAD_AHEAD,
    SIGNAL_MODEL,
    SNAGROAR_DWARF_MODEL,
    SNAGROAR_DWARF_TYPE,
    SPEED_FULL,
    SPEED_MEDIUM,
    SPEED_RESTRICTED,
    _append_interlocking_entities,
    _group_heads,
    _head_entity,
    _rotate_xy,
    plan as _plan,
    signal_system,
    signal_system_name,
    validate,
    write_files,
)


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


def plan(props, library, signaled_ids=None, interlocking_ids=None, signal_system="snagroar"):

    _encode_track(props, library)
    return _plan(
        props,
        library,
        signaled_ids=signaled_ids,
        interlocking_ids=interlocking_ids,
        signal_system=signal_system,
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


def _straight(origin, model="straight.mdl", visgroup="23"):
    return {"mdl": model, "pos": origin, "ang": (0, 0, 0), "visgroup": visgroup}


def _switch(origin, lever, visgroup="23"):
    return {
        "classname": "tp3_switch",
        "mdl": "switch.mdl",
        "pos": origin,
        "ang": (0, 0, 0),
        "visgroup": visgroup,
        "lever": lever,
    }


def _layout():
    return [
        _straight((4096, 0, 0)),
        _switch((2048, 0, 0), "switch_1"),
        _straight((1024, 0, 0)),
        _straight((1024, -192, 0)),
    ]


def _masters(result):
    return [
        entity
        for entity in result["entities"]
        if entity.get("classname") == "tp3_signal_master"
    ]


def _slaves(result):
    return [
        entity
        for entity in result["entities"]
        if entity.get("classname") == "tp3_signal_slave"
    ]


class NameTests(unittest.TestCase):

    def test_default_alias_and_config_file(self):

        previous = copy.deepcopy(cfg.CFG)
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "config.json")
        with open(os.path.join(ROOT, "railmancer", "config.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        try:
            cfg.CFG = {}
            self.assertEqual(signal_system_name(None), "boss")
            self.assertEqual(signal_system_name("abs"), "boss")
            self.assertEqual(signal_system_name("ABS"), "boss")
            self.assertEqual(signal_system_name("cror"), "snagroar")
            self.assertEqual(signal_system_name("SNAGROAR"), "snagroar")
            data.pop("signal_system", None)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            loaded = cfg.initialize(path)
            self.assertEqual(loaded["signal_system"], "boss")
            self.assertEqual(signal_system()["sysname"], "boss")
            data["signal_system"] = "cror"
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            loaded = cfg.initialize(path)
            self.assertEqual(loaded["signal_system"], "snagroar")
            self.assertEqual(signal_system()["sysname"], "snagroar")
        finally:
            cfg.CFG = previous

    def test_boss_alias_keeps_one_master_per_route(self):

        result = plan(_layout(), LIBRARY, signal_system="abs")
        self.assertEqual(result["signal_system"], "boss")
        self.assertEqual(len(result["signals"]), 4)
        self.assertTrue(all(head["kind"] == "master" for head in result["signals"].values()))
        self.assertEqual(_slaves(result), [])
        directory = tempfile.mkdtemp()
        written = write_files(directory, "railmancer_boss", result)
        self.assertTrue(written["system"].endswith(os.path.join("boss.lua")))
        with open(written["system"], encoding="utf-8") as handle:
            dumped = json.load(handle)
        self.assertEqual(dumped["sysname"], "boss")


class RulesetTests(unittest.TestCase):

    def test_snagroar_lua_force_hold_and_sigtypes(self):

        system = signal_system("snagroar")
        self.assertEqual(system["sysname"], "snagroar")
        text = system["func_text"]
        self.assertIn("CTC == 2", text)
        self.assertIn('return "290a Restricting"', text)
        self.assertIn("CTC == 0", text)
        self.assertIn('return "292 Stop"', text)
        self.assertNotIn("CTC == 3", text)
        names = [rule["name"] for rule in system["rules"]]
        self.assertEqual(len(names), 16)
        self.assertIn("278 Clear", names)
        self.assertIn("292 Stop", names)
        for sigtype in (
            "cl_high",
            "cl_high_l1",
            "cl_high_l2",
            "cl_high_l3",
            "cl_dwarf",
            "cl_dwarf_l",
            "sl_dwarf_2x",
        ):
            self.assertIn(sigtype, system["sigtypes"])
        high = system["sigtypes"]["cl_high"]["278 Clear"]
        self.assertEqual((high["bg1"], high["bg2"], high["bg3"]), ("6", "1", "1"))
        medium = system["sigtypes"]["cl_high"]["281 Approach Medium"]
        self.assertEqual((medium["bg1"], medium["bg2"], medium["bg3"]), ("4", "6", "1"))
        limited = system["sigtypes"]["cl_high"]["280 Approach Limited"]
        self.assertEqual((limited["bg1"], limited["bg2"], limited["bg3"]), ("4", "7", "1"))
        slow = system["sigtypes"]["cl_high"]["282 Approach Slow"]
        self.assertEqual((slow["bg1"], slow["bg2"], slow["bg3"]), ("4", "4", "1"))
        self.assertEqual(system["sigtypes"]["cl_high"]["290a Restricting"]["bg1"], "2")
        self.assertEqual(system["sigtypes"]["cl_high_l1"]["290a Restricting"]["bg1"], "3")
        self.assertEqual(system["sigtypes"]["cl_high_l2"]["290a Restricting"]["bg2"], "3")
        self.assertEqual(system["sigtypes"]["cl_high_l3"]["290a Restricting"]["bg3"], "3")
        dwarf = system["sigtypes"]["sl_dwarf_2x"]
        self.assertEqual(dwarf["292 Stop"]["bg1"], "1 1")
        self.assertEqual(dwarf["278 Clear"]["bg1"], "1 6")
        self.assertEqual(dwarf["281 Approach Medium"]["bg1"], "6 4")
        self.assertEqual(dwarf["280 Approach Limited"]["bg1"], "7 4")
        self.assertEqual(dwarf["282 Approach Slow"]["bg1"], "4 4")
        self.assertEqual(dwarf["290a Restricting"]["bg1"], "3 1")
        dwarf = system["sigtypes"]["cl_dwarf_l"]
        self.assertEqual(dwarf["292 Stop"]["bg1"], "1 1 1 1")
        self.assertEqual(dwarf["290a Restricting"]["bg1"], "3 3 3 3")
        self.assertEqual(dwarf["288 Slow Clear"]["bg1"], "6 6 6 6")
        self.assertEqual(system["tags"]["abs"], True)
        self.assertEqual(system["tags"]["slow"], True)

        directory = tempfile.mkdtemp()
        result = plan(_layout(), LIBRARY)
        written = write_files(directory, "railmancer_snag", result)
        self.assertTrue(written["system"].endswith(os.path.join("snagroar.lua")))
        with open(written["system"], encoding="utf-8") as handle:
            dumped = json.load(handle)
        self.assertEqual(dumped["sysname"], "snagroar")
        self.assertIn("CTC == 2", dumped["func_text"])


class HeadGroupingTests(unittest.TestCase):

    def _ahead(self, mast, yaw):

        world = _rotate_xy(float(HEAD_AHEAD), 0.0, yaw)
        return (mast[0] + world[0], mast[1] + world[1])

    def _assert_three_forward(self, result, master):

        rail_z = float(master["rail_z"])
        mast = master["mast"]
        yaw = master["yaw"]
        ahead = self._ahead(mast, yaw)
        mast_z = float(mast[2])
        self.assertEqual(master["sigtype"], "cl_high_l3")
        self.assertEqual(master["head_offset"], (float(HEAD_AHEAD), 0.0))
        self.assertEqual(master["pos"], (ahead[0], ahead[1], mast_z + 240))
        self.assertEqual(len(master["slaves"]), 2)
        self.assertEqual(master["slaves"][0]["pos"], (ahead[0], ahead[1], mast_z + 184))
        self.assertEqual(master["slaves"][1]["pos"], (ahead[0], ahead[1], mast_z + 128))
        self.assertEqual(master["bracket"], (mast[0], mast[1], mast_z + 232))
        entity = next(
            item
            for item in _masters(result)
            if item["targetname"] == master["name"]
        )
        self.assertEqual(entity["sysname"], "snagroar")
        self.assertEqual(entity["sigtype"], "cl_high_l3")
        self.assertEqual(entity["slave_1"], master["slaves"][0]["name"])
        self.assertEqual(entity["slave_2"], master["slaves"][1]["name"])
        self.assertEqual(entity["pos"], master["pos"])
        singles = [
            item
            for item in result["entities"]
            if item.get("classname") == "prop_static"
            and item.get("mdl", "").endswith("bracket_1_single.mdl")
            and item.get("group_key") == entity.get("group_key")
        ]
        self.assertEqual(singles, [])
        brackets = [
            item
            for item in result["entities"]
            if item.get("classname") == "prop_static"
            and item.get("mdl") == BRACKET_TRIPLE
            and item.get("group_key") == entity.get("group_key")
        ]
        self.assertEqual(len(brackets), 1)
        self.assertEqual(brackets[0]["pos"], (mast[0], mast[1], mast_z + 232))
        slaves = [
            item
            for item in _slaves(result)
            if item.get("group_key") == entity.get("group_key")
        ]
        self.assertEqual(len(slaves), 2)
        by_name = {item["targetname"]: item for item in slaves}
        self.assertEqual(by_name[master["slaves"][0]["name"]]["pos"], master["slaves"][0]["pos"])
        self.assertEqual(by_name[master["slaves"][1]["name"]]["pos"], master["slaves"][1]["pos"])

    def test_every_mast_stacks_three_forward_heads(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        toe = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0)
        )
        self.assertEqual(len(result["paths"][toe["name"]]), 2)
        self._assert_three_forward(result, toe)
        heels = [
            head
            for head in result["signals"].values()
            if head.get("entrance") in ((1, 1), (1, 2))
        ]
        self.assertEqual(len(heels), 2)
        for heel in heels:
            self._assert_three_forward(result, heel)
        slaves = _slaves(result)
        self.assertEqual(len(slaves), 2 * len(result["signals"]))
        self.assertTrue(all(slave["mdl"] == SIGNAL_MODEL for slave in slaves))
        self.assertTrue(all(slave.get("bodygroups") == "0" for slave in slaves))

    def test_three_head_mast_links_two_slaves(self):

        heads = []
        for slot, zed, name in ((0, 152, "top"), (-1, 96, "mid"), (1, 40, "low")):
            heads.append(
                {
                    "name": name,
                    "mast_key": (1, 0, 0),
                    "pos": (0.0, 0.0, float(zed)),
                    "yaw": 0.0,
                    "bracket": (0.0, 0.0, float(zed) - 8),
                    "ordinal": slot + 2,
                    "diverging": slot != 0,
                    "path": {
                        "speed": SPEED_FULL,
                        "divergence": slot != 0,
                        "switchlist": {},
                    },
                    "route_switches": {"switch_1": slot != 0},
                    "entrance": (1, 0),
                }
            )
        grouped = _group_heads(heads, "snagroar")
        self.assertEqual(len(grouped), 1)
        master = grouped[0]
        self.assertEqual(master["name"], "top")
        self.assertEqual(master["sigtype"], "cl_high_l3")
        self.assertEqual([slave["name"] for slave in master["slaves"]], ["top_s1", "top_s2"])
        self.assertEqual(len(master["paths"]), 3)
        mast_z = float(master["mast"][2])
        self.assertEqual(master["pos"], (HEAD_AHEAD, 0.0, mast_z + 240))
        self.assertEqual(master["slaves"][0]["pos"], (HEAD_AHEAD, 0.0, mast_z + 184))
        self.assertEqual(master["slaves"][1]["pos"], (HEAD_AHEAD, 0.0, mast_z + 128))
        self.assertEqual(master["bracket"], (0.0, 0.0, mast_z + 232))

    def _stack_head(self, yaw, mast, rail_z, name="ref"):

        return {
            "name": name,
            "mast_key": (1, 0, 0),
            "pos": (mast[0], mast[1], mast[2]),
            "yaw": yaw,
            "mast": mast,
            "rail_z": rail_z,
            "bracket": (mast[0], mast[1], mast[2]),
            "ordinal": 1,
            "diverging": False,
            "path": {
                "speed": SPEED_FULL,
                "divergence": False,
                "switchlist": {},
            },
            "route_switches": {},
            "entrance": (1, 0),
            "cs_pos": (0.0, 0.0, 0.0),
        }

    def test_reference_yaw_places_heads_sixteen_forward(self):

        # Hammer reference: yaw -90, mast (0, 0, 12.5), heads at y=-16.
        mast = (0.0, 0.0, 16.0)
        grouped = _group_heads([self._stack_head(-90.0, mast, 0.0)], "snagroar")
        master = grouped[0]
        self.assertEqual(master["mast"], mast)
        self.assertEqual(master["bracket"], (0.0, 0.0, 248.0))
        self.assertEqual(master["pos"], (0.0, -16.0, 256.0))
        self.assertEqual(master["slaves"][0]["pos"], (0.0, -16.0, 200.0))
        self.assertEqual(master["slaves"][1]["pos"], (0.0, -16.0, 144.0))
        entities = []
        _append_interlocking_entities(entities, [], [master], ("mast", (1, 0, 0)), "snagroar")
        models = [item.get("mdl") for item in entities if item.get("classname") == "prop_static"]
        self.assertEqual(models.count(BRACKET_TRIPLE), 1)
        self.assertFalse(any(str(model).endswith("bracket_1_single.mdl") for model in models))
        bracket = next(item for item in entities if item.get("mdl") == BRACKET_TRIPLE)
        self.assertEqual(bracket["pos"], (0.0, 0.0, 248.0))
        self.assertEqual(bracket["ang"], (0, -90.0, 0))
        emitted = {
            item["targetname"]: item
            for item in entities
            if item.get("classname") in ("tp3_signal_master", "tp3_signal_slave")
        }
        self.assertEqual(emitted["ref"]["pos"], (0.0, -16.0, 256.0))
        self.assertEqual(emitted["ref_s1"]["pos"], (0.0, -16.0, 200.0))
        self.assertEqual(emitted["ref_s2"]["pos"], (0.0, -16.0, 144.0))
        mast = next(
            item
            for item in entities
            if item.get("classname") == "prop_static"
            and "mast_type2_" in str(item.get("mdl") or "")
        )
        self.assertEqual(mast["mdl"], "models/trakpak3_us/signals/generic/mast_type2_18ft.mdl")
        self.assertEqual(emitted["ref"].get("bodygroups"), "0")
        self.assertEqual(emitted["ref_s1"].get("bodygroups"), "0")
        self.assertEqual(emitted["ref_s2"].get("bodygroups"), "0")

    def test_rotated_yaw_offsets_heads_along_facing(self):

        yaw = 37.0
        mast = (64.0, -32.0, 12.5)
        grouped = _group_heads([self._stack_head(yaw, mast, 28.5, name="diag")], "snagroar")
        mast = grouped[0]["mast"]
        master = grouped[0]
        ahead = (
            mast[0] + HEAD_AHEAD * math.cos(math.radians(yaw)),
            mast[1] + HEAD_AHEAD * math.sin(math.radians(yaw)),
        )
        self.assertAlmostEqual(master["pos"][0], ahead[0])
        self.assertAlmostEqual(master["pos"][1], ahead[1])
        self.assertEqual(master["pos"][2], mast[2] + 240)
        for slave, lift in zip(master["slaves"], (184, 128)):
            self.assertAlmostEqual(slave["pos"][0], ahead[0])
            self.assertAlmostEqual(slave["pos"][1], ahead[1])
            self.assertEqual(slave["pos"][2], mast[2] + lift)
        self.assertEqual(master["bracket"], (mast[0], mast[1], mast[2] + 232))
        entities = []
        _append_interlocking_entities(entities, [], [master], ("mast", (1, 0, 0)), "snagroar")
        master_ent = next(
            item for item in entities if item.get("classname") == "tp3_signal_master"
        )
        self.assertAlmostEqual(master_ent["pos"][0], ahead[0])
        self.assertAlmostEqual(master_ent["pos"][1], ahead[1])
        self.assertEqual(master_ent["ang"][1], yaw)

    def test_one_and_two_head_masts_use_the_12ft_stack(self):

        for count, slaves in ((1, []), (2, [128.0])):
            head = self._stack_head(0.0, (0.0, 0.0, 16.0), 0.0, name="short")
            head["head_count"] = count
            grouped = _group_heads([head], "snagroar")
            master = grouped[0]
            self.assertEqual(master["head_count"], count)
            self.assertEqual(
                master["mast_model"],
                "models/trakpak3_us/signals/generic/mast_type2_12ft.mdl",
            )
            self.assertEqual(master["pos"], (16.0, 0.0, 184.0))
            self.assertEqual(master["bracket"], (0.0, 0.0, 176.0))
            self.assertEqual([slave["pos"][2] for slave in master["slaves"]], slaves)
            entities = []
            _append_interlocking_entities(
                entities, [], [master], ("mast", (1, 0, 0)), "snagroar"
            )
            models = [
                item.get("mdl")
                for item in entities
                if item.get("classname") == "prop_static"
            ]
            self.assertIn(
                "models/trakpak3_us/signals/generic/mast_type2_12ft.mdl", models
            )
            self.assertNotIn(
                "models/trakpak3_us/signals/generic/mast_type2_18ft.mdl", models
            )
            self.assertNotIn(
                "models/trakpak3_us/signals/generic/mast_type2_24ft.mdl", models
            )


class PathTests(unittest.TestCase):

    def test_switchlist_bools_and_speeds(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        toe = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0)
        )
        paths = result["paths"][toe["name"]]
        main = next(path for path in paths if not path["divergence"])
        diverging = next(path for path in paths if path["divergence"])
        self.assertEqual(main["switchlist"], {"switch_1": False})
        self.assertEqual(diverging["switchlist"], {"switch_1": True})
        self.assertEqual(main["speed"], SPEED_FULL)
        self.assertEqual(diverging["speed"], SPEED_MEDIUM)
        heel = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 1)
        )
        self.assertEqual(heel["path"]["switchlist"], {"switch_1": False})
        self.assertEqual(heel["path"]["speed"], SPEED_FULL)

        props = _layout()
        props[3]["visgroup"] = "9"
        dark = plan(props, LIBRARY, signaled_ids=set())
        yard = next(
            path
            for head in dark["signals"].values()
            if head.get("entrance") == (1, 0)
            for path in dark["paths"][head["name"]]
            if path["divergence"]
        )
        self.assertEqual(yard["speed"], SPEED_RESTRICTED)
        self.assertEqual(yard["switchlist"], {"switch_1": True})

    def test_nextsignal_points_at_the_far_master(self):

        props = [
            _switch((6144, 0, 0), "switch_a"),
            _straight((5120, 0, 0)),
            _straight((5120, -192, 0)),
            _switch((3072, 0, 0), "switch_b"),
            _straight((2048, 0, 0)),
            _straight((2048, -192, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        at_b = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (3, 0) and head.get("face") == (1.0, 0.0)
        )
        self.assertEqual(at_b["sigtype"], "cl_high_l3")
        upstream = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (0, 0) and head.get("face") == (1.0, 0.0)
        )
        mains = [
            path
            for path in result["paths"][upstream["name"]]
            if not path["divergence"]
        ]
        self.assertTrue(mains)
        self.assertEqual(mains[0]["nextsignal"], at_b["name"])
        entity = next(
            item
            for item in _masters(result)
            if item["targetname"] == upstream["name"]
        )
        self.assertEqual(entity["nextsignal"], at_b["name"])


class TagAndDwarfTests(unittest.TestCase):

    def test_plain_joint_is_tagged_abs_and_home_is_not(self):

        props = [
            _straight((4096, 0, 0)),
            _straight((2048, 0, 0), visgroup="9"),
        ]
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        entering = result["signals"]["sig_bd_1_in"]
        leaving = result["signals"]["sig_bd_1_out"]
        self.assertEqual(entering["tags"], "abs")
        self.assertEqual(leaving["tags"], "abs")
        self.assertEqual(entering["sigtype"], "cl_high_l3")
        self.assertEqual(len(entering["slaves"]), 2)
        entity = next(
            item
            for item in _masters(result)
            if item["targetname"] == "sig_bd_1_in"
        )
        self.assertEqual(entity["tags"], "abs")
        self.assertEqual(entity["sigtype"], "cl_high_l3")

        homes = plan(_layout(), LIBRARY)
        for head in homes["signals"].values():
            self.assertNotIn("tags", head)
            entity = next(
                item
                for item in _masters(homes)
                if item["targetname"] == head["name"]
            )
            self.assertNotIn("tags", entity)

    def test_dwarf_fallback_is_one_lunar_master(self):

        heads = [
            {
                "name": "dwarf_top",
                "mast_key": (9, 0, 0),
                "pos": (0.0, 8.0, 0.0),
                "yaw": 0.0,
                "mast": (0.0, 0.0, 0.0),
                "head_offset": (0.0, 8.0),
                "ordinal": 1,
                "dwarf": True,
                "diverging": False,
                "path": {
                    "speed": SPEED_FULL,
                    "divergence": False,
                    "switchlist": {},
                },
                "route_switches": {},
                "entrance": (9, 0),
            },
            {
                "name": "dwarf_low",
                "mast_key": (9, 0, 0),
                "pos": (0.0, -8.0, 0.0),
                "yaw": 0.0,
                "mast": (0.0, 0.0, 0.0),
                "head_offset": (0.0, -8.0),
                "ordinal": 2,
                "dwarf": True,
                "diverging": True,
                "path": {
                    "speed": SPEED_FULL,
                    "divergence": True,
                    "switchlist": {},
                },
                "route_switches": {"switch_1": True},
                "entrance": (9, 0),
            },
        ]
        grouped = _group_heads(heads, "snagroar")
        self.assertEqual(len(grouped), 1)
        master = grouped[0]
        self.assertEqual(master["sigtype"], SNAGROAR_DWARF_TYPE)
        self.assertEqual(master["mdl"], SNAGROAR_DWARF_MODEL)
        self.assertEqual(master["slaves"], [])
        self.assertEqual(len(master["paths"]), 2)
        self.assertEqual(master["pos"][1], 0.0)

    def test_fouled_toe_emits_one_dwarf_master(self):

        props = _layout()
        props.append(_straight((4096, 192, 0), visgroup="9"))
        props.append(_straight((4096, -192, 0), visgroup="9"))
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        dwarfs = [head for head in result["signals"].values() if head.get("dwarf")]
        self.assertEqual(len(dwarfs), 1)
        dwarf = dwarfs[0]
        self.assertEqual(dwarf["sigtype"], SNAGROAR_DWARF_TYPE)
        self.assertEqual(dwarf["mdl"], SNAGROAR_DWARF_MODEL)
        self.assertEqual(dwarf.get("slaves") or [], [])
        entities = [
            item
            for item in _masters(result)
            if item["targetname"] == dwarf["name"]
        ]
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["mdl"], SNAGROAR_DWARF_MODEL)
        self.assertEqual(entities[0]["sigtype"], SNAGROAR_DWARF_TYPE)
        self.assertEqual(entities[0].get("bodygroups"), "0 0")
        self.assertNotIn("tags", entities[0])
        self.assertFalse(
            any(
                item.get("classname") == "tp3_signal_slave"
                and item.get("group_key") == entities[0].get("group_key")
                for item in result["entities"]
            )
        )
        self.assertFalse(
            any(
                item.get("mdl") == BRACKET_TRIPLE
                and item.get("group_key") == entities[0].get("group_key")
                for item in result["entities"]
            )
        )


def _long_split_layout():
    props = [_switch((0, 0, 0), "switch_a")]
    x = 1024
    for _index in range(6):
        props.append(_straight((x, 0, 0), model="long.mdl"))
        x += 8192
    props.append(_switch((x, 0, 0), "switch_b"))
    props.append(_straight((x + 1024, 0, 0)))
    props.append(_straight((x + 1024, -192, 0)))
    props.append(_straight((-2048, 0, 0)))
    props.append(_straight((-2048, -192, 0)))
    return props


class BodygroupAndHeadCountTests(unittest.TestCase):

    def setUp(self):
        self._cfg = dict(cfg.CFG) if isinstance(cfg.CFG, dict) else {}
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def tearDown(self):
        cfg.CFG = self._cfg

    def test_searchlight_bodygroups_are_numeric_lamp_defaults(self):

        result = plan(_layout(), LIBRARY)
        signals = [
            entity
            for entity in result["entities"]
            if entity.get("classname") in ("tp3_signal_master", "tp3_signal_slave")
        ]
        self.assertTrue(signals)
        for entity in signals:
            value = entity.get("bodygroups")
            self.assertTrue(value)
            self.assertNotEqual(value, "")
            self.assertNotEqual(value, "0 1")
            self.assertNotEqual(value, "1")
            for part in str(value).split():
                self.assertTrue(part.isdigit())
            if "dwarf_searchlight_2x" in str(entity.get("mdl") or ""):
                self.assertEqual(value, "0 0")
            else:
                self.assertIn("searchlight", str(entity.get("mdl") or ""))
                self.assertEqual(value, "0")
        vmfpy.Entities = list(result["entities"])
        vmfpy.ID = 1000
        text = vmfpy.synthesize_entities(vmfpy.Entities)
        self.assertNotIn('"bodygroups" ""', text)
        self.assertIn('"bodygroups" "0"', text)

        colorlight = {
            "name": "rx",
            "yaw": 0.0,
            "pos": (0.0, 0.0, 0.0),
            "cs_pos": (0.0, 0.0, 0.0),
            "path": {},
            "mdl": "models/trakpak3_us/signals/colorlight/rx.mdl",
        }
        self.assertEqual(_head_entity(colorlight)["bodygroups"], "0 1")

    def test_approach_head_counts_are_three_two_then_one(self):

        cfg.CFG["cror_longest_single_block_before_splitting_miles"] = 0.15
        result = plan(_long_split_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        homes = [
            head
            for head in result["signals"].values()
            if not head.get("intermediate")
        ]
        self.assertTrue(homes)
        self.assertTrue(all(head.get("head_count") == 3 for head in homes))

        def approach(face_x, reverse):
            heads = [
                head
                for head in result["signals"].values()
                if head.get("intermediate")
                and abs(float((head.get("face") or (0.0, 0.0))[0]) - face_x) < 0.1
            ]
            heads.sort(
                key=lambda head: float((head.get("mast") or head["pos"])[0]),
                reverse=reverse,
            )
            return [int(head.get("head_count") or 0) for head in heads]

        # Face +X is read by a westbound train approaching switch A.
        # Sorted by increasing X, the first mast is the one next to A.
        westbound = approach(1.0, reverse=False)
        self.assertGreaterEqual(len(westbound), 3)
        self.assertEqual(westbound[0], 2)
        self.assertTrue(all(count == 1 for count in westbound[1:]))

        # Face -X is read by an eastbound train approaching switch B.
        # Sorted by decreasing X, the first mast is the one next to B.
        eastbound = approach(-1.0, reverse=True)
        self.assertGreaterEqual(len(eastbound), 3)
        self.assertEqual(eastbound[0], 2)
        self.assertTrue(all(count == 1 for count in eastbound[1:]))

    def test_split_signals_occupy_the_block_ahead_and_read_the_next_signal(self):

        cfg.CFG["cror_longest_single_block_before_splitting_miles"] = 0.15
        result = plan(_long_split_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        blocks = {block["name"]: block for block in result["blocks"]}
        intermediates = [
            head
            for head in result["signals"].values()
            if head.get("intermediate")
        ]
        self.assertTrue(intermediates)
        for head in intermediates:
            path = result["paths"][head["name"]][0]
            face_x = float((head.get("face") or (0.0, 0.0))[0])
            travel = -face_x
            mast_x = float(head["mast"][0])
            block = blocks[path["block"]]
            xs = [float(node[0]) for node in block.get("nodes") or []]
            self.assertTrue(xs, path["block"])
            self.assertTrue(
                any((x - mast_x) * travel > 16.0 for x in xs),
                "%s occupies %s behind the train" % (head["name"], path["block"]),
            )
            nxt = path.get("nextsignal")
            if not nxt:
                continue
            next_head = result["signals"][nxt]
            next_x = float(next_head["mast"][0])
            self.assertGreater(
                (next_x - mast_x) * travel,
                0.0,
                "%s nextsignal %s is behind the train" % (head["name"], nxt),
            )
            self.assertEqual(
                head.get("mast_model"),
                "models/trakpak3_us/signals/generic/mast_type2_12ft.mdl"
                if int(head.get("head_count") or 0) < 3
                else "models/trakpak3_us/signals/generic/mast_type2_18ft.mdl",
            )

    def test_interlocking_nodes_invade_until_the_far_entrance(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        toe = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0) and not head.get("diverging")
        )
        heels = [
            head
            for head in result["signals"].values()
            if head.get("dest") == (1, 0)
        ]
        toe_block = next(
            block
            for block in result["blocks"]
            if not block.get("feeler")
            and any(node[0] >= 2304 and node[1] == 0 for node in block["nodes"])
            and any(node[0] <= 2048 for node in block["nodes"])
        )
        # Switch portals are x=2048 at the toe and x=1024 at the heels.
        # A straight invasion may be one chord, so the far heel node is the
        # proof that the chain crossed the switch.
        self.assertTrue(any(node[0] <= 512 and node[1] == 0 for node in toe_block["nodes"]))
        self.assertTrue(any(node[1] < -16 for node in toe_block["nodes"]))
        self.assertIn(True, result["chains"][toe_block["name"]]["Skips"])
        main_heel = next(
            block
            for block in result["blocks"]
            if any(node[0] <= 512 and node[1] == 0 for node in block["nodes"])
            and any(node[0] < 0 and node[1] == 0 for node in block["nodes"])
        )
        diverging_heel = next(
            block
            for block in result["blocks"]
            if any(node[1] < -16 for node in block["nodes"])
            and any(node[0] < 0 and node[1] < -16 for node in block["nodes"])
        )
        self.assertTrue(any(node[0] >= 2288 and abs(node[1]) <= 16 for node in main_heel["nodes"]))
        self.assertTrue(any(node[0] >= 2288 and abs(node[1]) <= 16 for node in diverging_heel["nodes"]))
        self.assertFalse(any(node[1] < -16 for node in main_heel["nodes"]))
        self.assertFalse(any(node[1] == 0 and node[0] < 512 for node in diverging_heel["nodes"]))
