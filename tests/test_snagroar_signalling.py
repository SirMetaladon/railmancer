"""snagroar masters, slaves, switchlists, and the generated ruleset."""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np

from railmancer import cfg, lines, track
from railmancer.signalling import (
    HEAD_STEP,
    HEAD_TOP,
    SIGNAL_MODEL,
    SNAGROAR_DWARF_MODEL,
    SNAGROAR_DWARF_TYPE,
    SPEED_FULL,
    SPEED_MEDIUM,
    SPEED_RESTRICTED,
    _group_heads,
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

        self.assertEqual(signal_system_name(None), "boss")
        self.assertEqual(signal_system_name("abs"), "boss")
        self.assertEqual(signal_system_name("ABS"), "boss")
        self.assertEqual(signal_system_name("cror"), "snagroar")
        self.assertEqual(signal_system_name("SNAGROAR"), "snagroar")
        loaded = cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self.assertEqual(loaded["signal_system"], "boss")
        self.assertEqual(signal_system()["sysname"], "boss")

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
        ):
            self.assertIn(sigtype, system["sigtypes"])
        high = system["sigtypes"]["cl_high"]["278 Clear"]
        self.assertEqual((high["bg1"], high["bg2"], high["bg3"]), ("6", "1", "1"))
        self.assertEqual(system["sigtypes"]["cl_high"]["290a Restricting"]["bg1"], "2")
        self.assertEqual(system["sigtypes"]["cl_high_l1"]["290a Restricting"]["bg1"], "3")
        self.assertEqual(system["sigtypes"]["cl_high_l2"]["290a Restricting"]["bg2"], "3")
        self.assertEqual(system["sigtypes"]["cl_high_l3"]["290a Restricting"]["bg3"], "3")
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

    def _assert_three_centered(self, result, master):

        rail_z = float(master["rail_z"])
        mast = master["mast"]
        self.assertEqual(master["sigtype"], "cl_high_l3")
        self.assertEqual(master["head_offset"], (0.0, 0.0))
        self.assertEqual(master["pos"], (mast[0], mast[1], rail_z + HEAD_TOP))
        self.assertEqual(len(master["slaves"]), 2)
        self.assertEqual(master["slaves"][0]["pos"][2], rail_z + HEAD_TOP - HEAD_STEP)
        self.assertEqual(master["slaves"][1]["pos"][2], rail_z + HEAD_TOP - 2 * HEAD_STEP)
        for slave in master["slaves"]:
            self.assertEqual(slave["pos"][0], mast[0])
            self.assertEqual(slave["pos"][1], mast[1])
        entity = next(
            item
            for item in _masters(result)
            if item["targetname"] == master["name"]
        )
        self.assertEqual(entity["sysname"], "snagroar")
        self.assertEqual(entity["sigtype"], "cl_high_l3")
        self.assertEqual(entity["slave_1"], master["slaves"][0]["name"])
        self.assertEqual(entity["slave_2"], master["slaves"][1]["name"])
        brackets = [
            item
            for item in result["entities"]
            if item.get("classname") == "prop_static"
            and item.get("mdl", "").endswith("bracket_1_single.mdl")
            and item.get("group_key") == entity.get("group_key")
        ]
        self.assertEqual(len(brackets), 3)
        self.assertEqual(
            sorted(item["pos"][2] for item in brackets),
            [
                rail_z + HEAD_TOP - 2 * HEAD_STEP - 8,
                rail_z + HEAD_TOP - HEAD_STEP - 8,
                rail_z + HEAD_TOP - 8,
            ],
        )
        for bracket in brackets:
            self.assertEqual(bracket["pos"][0], mast[0])
            self.assertEqual(bracket["pos"][1], mast[1])

    def test_every_mast_stacks_three_centered_heads(self):

        result = plan(_layout(), LIBRARY)
        self.assertEqual(validate(result), [])
        toe = next(
            head
            for head in result["signals"].values()
            if head.get("entrance") == (1, 0)
        )
        self.assertEqual(len(result["paths"][toe["name"]]), 2)
        self._assert_three_centered(result, toe)
        heels = [
            head
            for head in result["signals"].values()
            if head.get("entrance") in ((1, 1), (1, 2))
        ]
        self.assertEqual(len(heels), 2)
        for heel in heels:
            self._assert_three_centered(result, heel)
        slaves = _slaves(result)
        self.assertEqual(len(slaves), 2 * len(result["signals"]))
        self.assertTrue(all(slave["mdl"] == SIGNAL_MODEL for slave in slaves))
        self.assertTrue(all(slave["bodygroups"] == "1" for slave in slaves))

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
        self.assertEqual(master["pos"][2], HEAD_TOP)
        self.assertEqual(master["slaves"][0]["pos"][2], HEAD_TOP - HEAD_STEP)
        self.assertEqual(master["slaves"][1]["pos"][2], HEAD_TOP - 2 * HEAD_STEP)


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
        self.assertEqual(master["tags"], "slow")
        self.assertEqual(master["slaves"], [])
        self.assertEqual(len(master["paths"]), 2)
        self.assertEqual(master["pos"][1], 0.0)

    def test_fouled_toe_emits_one_dwarf_master(self):

        props = _layout()
        props.append(_straight((2112, 80, 0), visgroup="9"))
        props.append(_straight((2112, 176, 0), visgroup="9"))
        result = plan(props, LIBRARY, signaled_ids=set())
        self.assertEqual(validate(result), [])
        dwarfs = [head for head in result["signals"].values() if head.get("dwarf")]
        self.assertEqual(len(dwarfs), 1)
        dwarf = dwarfs[0]
        self.assertEqual(dwarf["sigtype"], SNAGROAR_DWARF_TYPE)
        self.assertEqual(dwarf["mdl"], SNAGROAR_DWARF_MODEL)
        self.assertEqual(dwarf["tags"], "slow")
        self.assertEqual(dwarf.get("slaves") or [], [])
        entities = [
            item
            for item in _masters(result)
            if item["targetname"] == dwarf["name"]
        ]
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["mdl"], SNAGROAR_DWARF_MODEL)
        self.assertEqual(entities[0]["sigtype"], SNAGROAR_DWARF_TYPE)
        self.assertEqual(entities[0]["tags"], "slow")
        self.assertFalse(
            any(
                item.get("classname") == "tp3_signal_slave"
                and item.get("group_key") == entities[0].get("group_key")
                for item in result["entities"]
            )
        )
