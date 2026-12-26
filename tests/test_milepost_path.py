"""Imported milepost path: prune stubs, start at lowest Z, inherit branch miles."""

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

from railmancer import cfg, lines, markers, milepost_path, sectors, tools, track, vmfpy
from railmancer.trakpak_manifest import install_manifest_library

STRAIGHT = "models/trakpak3_rsg/straights/s8192_0fw_0pg_+8192x00000x0000.mdl"
SHORT = "models/trakpak3_rsg/straights/s1024_0fw_0pg_+1024x00000x0000.mdl"
GRADED = "models/trakpak3_rsg/straights/s8192_0fw_156pg_+8192x00000x+128up.mdl"
SWITCH = (
    "models/trakpak3_rsg/switches/sidings/"
    "p0fw_left_minr2048_+0768x00000_+1536x-0192_dv.mdl"
)
TRACK_END = "models/trakpak3_rsg/spl/trackends/end_ang0fw.mdl"
TURNOUT = (
    "models/trakpak3_rsg/switches/turnouts/r2048/"
    "t0fw_1lt_left_+0768x00000_+0704x-0096_dv.mdl"
)
PATH_ID = "244"
STEP = 8192.0
MILE = 63360.0


def _quiet(fn, *args, **kwargs):
    with redirect_stdout(StringIO()):
        return fn(*args, **kwargs)


def _base_map(extra_entities=""):
    return (
        "versioninfo\n{\n\t\"editorversion\" \"400\"\n}\n"
        "visgroups\n{\n"
        "\tvisgroup\n\t{\n"
        '\t\t"name" "milepost path"\n'
        f'\t\t"visgroupid" "{PATH_ID}"\n'
        '\t\t"color" "255 180 40"\n'
        "\t}\n"
        "}\n"
        "world\n{\n\t\"id\" \"1\"\n\t\"classname\" \"worldspawn\"\n}\n"
        f"{extra_entities}"
    )


def _prop(model, pos, yaw=0.0, vis=PATH_ID):
    return {
        "mdl": model,
        "pos": tuple(pos),
        "ang": (0, yaw, 0),
        "visgroups": [vis],
        "visgroup": vis,
    }


def _advance(pos, model, yaw=0.0):
    route = track.process_file(model, announce=False)[0]
    move = tools.rot_orth(route["Move"], yaw)
    return (
        float(pos[0]) + float(move[0]),
        float(pos[1]) + float(move[1]),
        float(pos[2]) + float(move[2]),
    )


def _chain(count, origin=(0.0, 0.0, 0.0), model=STRAIGHT, yaw=0.0):
    props = []
    pos = origin
    for _ in range(count):
        props.append(_prop(model, pos, yaw))
        pos = _advance(pos, model, yaw)
    return props, pos


def _rising_start(count):
    # One graded piece makes the origin the unique lowest-Z open end.
    first, mid = _chain(1, model=GRADED)
    rest, end = _chain(count - 1, origin=mid)
    return first + rest, end


def _collapse_pairs():
    return [ent for ent in vmfpy.Entities if isinstance(ent, list)]


def _zero_pairs():
    return [
        pair
        for pair in _collapse_pairs()
        if pair[1][0].get("targetname") == "post_0_0"
    ]


def _pair_near(pair, x=None, y=None):
    pos = pair[1][0]["pos"]
    if x is not None and abs(float(pos[0]) - float(x)) > 150:
        return False
    if y is not None and abs(abs(float(pos[1]) - float(y)) - 100.0) > 2:
        # Side options sit 100 units off the rail. Accept either side.
        if abs(float(pos[1]) - float(y)) > 150:
            return False
    return True


def _posts():
    found = []
    for ent in vmfpy.Entities:
        if isinstance(ent, list) and ent[1] and isinstance(ent[1], list):
            prop = ent[1][0]
            if prop.get("classname") == "prop_static":
                found.append(prop)
        elif isinstance(ent, dict) and ent.get("targetname", "").startswith("post_"):
            found.append(ent)
    return found


class MilepostPathTests(unittest.TestCase):

    def setUp(self):
        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        install_manifest_library()
        vmfpy.clear_base_map()
        vmfpy.Entities = []
        vmfpy.Brushes = []
        lines.Beziers = []
        lines.sampled_points = []
        lines.reset_track_index()
        vmfpy.set_base_map(_base_map(), [])

    def tearDown(self):
        vmfpy.clear_base_map()
        vmfpy.Entities = []
        lines.Beziers = []
        lines.sampled_points = []
        lines.reset_track_index()

    def _load(self, props):
        vmfpy.Entities = list(props)
        for prop in props:
            data = track.process_file(prop["mdl"], announce=False)
            yaw = prop["ang"][1]
            for route in data:
                track.add_lines_from_track(
                    prop["pos"], route, yaw, lines.SOURCE_HANDMADE
                )
        lines.encode_lines()

    def test_capped_terminus_inside_stub_cutoff_stays_the_start(self):
        # Track-end yaw 180 sits on the origin and points +X, opposite the
        # graded chain. The walk from that tip to the switch is under 0.2
        # miles, so a length-only prune would drop the real start.
        props = [_prop(TRACK_END, (0.0, 0.0, 0.0), yaw=180.0)]
        graded, switch_at = _chain(1, model=GRADED)
        props.extend(graded)
        props.append(_prop(SWITCH, switch_at))
        main_end = (
            switch_at[0] - 768.0,
            switch_at[1],
            switch_at[2],
        )
        div_end = (
            switch_at[0] - 1536.0,
            switch_at[1] - 192.0,
            switch_at[2],
        )
        more, far = _chain(16, origin=main_end)
        props.extend(more)
        props.append(_prop(SHORT, div_end))
        self._load(props)
        buf = StringIO()
        with redirect_stdout(buf):
            result = milepost_path.place()
        text = buf.getvalue()
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["pruned"], 1)
        self.assertIn("milepost 0 at", text)
        self.assertNotIn("milepost 0 at (-8192", text)
        zeros = _zero_pairs()
        self.assertEqual(len(zeros), 1)
        start_x = float(zeros[0][1][0]["pos"][0])
        self.assertLess(abs(start_x), 200)
        self.assertGreater(abs(start_x - switch_at[0]), 1000)
        stub_posts = [
            post
            for pair in _collapse_pairs()
            for post in (pair[1][0], pair[2][0])
            if abs(abs(float(post["pos"][1]) + 192.0) - 100.0) < 1
        ]
        self.assertEqual(stub_posts, [])
        far_zeros = [
            pair for pair in zeros if abs(pair[1][0]["pos"][0] - far[0]) < 200
        ]
        self.assertEqual(far_zeros, [])

    def test_short_switch_stub_is_pruned(self):
        props, end = _rising_start(16)
        switch_at = end
        props.append(_prop(SWITCH, switch_at))
        main_end = (
            switch_at[0] - 768.0,
            switch_at[1],
            switch_at[2],
        )
        div_end = (
            switch_at[0] - 1536.0,
            switch_at[1] - 192.0,
            switch_at[2],
        )
        more, _ = _chain(8, origin=main_end)
        props.extend(more)
        props.append(_prop(SHORT, div_end))
        self._load(props)
        result = _quiet(milepost_path.place)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["pruned"], 1)
        posts = _posts()
        self.assertTrue(posts)
        # The stub sits at y=-192. A milepost there would mean the stub survived.
        stub_posts = [
            post
            for pair in _collapse_pairs()
            for post in (pair[1][0], pair[2][0])
            if abs(abs(float(post["pos"][1]) + 192.0) - 100.0) < 1
        ]
        self.assertEqual(stub_posts, [])

    def test_milepost_zero_is_the_lowest_z_open_end(self):
        props, high = _chain(16, model=GRADED)
        self.assertGreater(high[2], 0.0)
        self._load(props)
        _quiet(milepost_path.place)
        zero = [
            pair
            for pair in _collapse_pairs()
            if pair[1][0].get("targetname") == "post_0_0"
        ]
        self.assertEqual(len(zero), 1)
        # Both side options sit beside the low end at the origin, not the high end.
        ys = {round(zero[0][1][0]["pos"][1]), round(zero[0][2][0]["pos"][1])}
        xs = {round(zero[0][1][0]["pos"][0]), round(zero[0][2][0]["pos"][0])}
        self.assertEqual(xs, {0})
        self.assertEqual(ys, {-100, 100})
        high_posts = [
            pair
            for pair in _collapse_pairs()
            if abs(pair[1][0]["pos"][0] - high[0]) < 1
            and pair[1][0].get("targetname") == "post_0_0"
        ]
        self.assertEqual(high_posts, [])

    def test_surviving_branch_inherits_mileage(self):
        props, end = _rising_start(16)
        switch_at = end
        props.append(_prop(SWITCH, switch_at))
        main_end = (switch_at[0] - 768.0, switch_at[1], switch_at[2])
        div_end = (switch_at[0] - 1536.0, switch_at[1] - 192.0, switch_at[2])
        more, _ = _chain(16, origin=main_end)
        props.extend(more)
        branch, _ = _chain(16, origin=div_end)
        props.extend(branch)
        self._load(props)
        result = _quiet(milepost_path.place)
        self.assertEqual(result["pruned"], 0)
        self.assertGreaterEqual(result["walks"], 2)
        names = {
            pair[1][0]["targetname"]
            for pair in _collapse_pairs()
            if pair[1][0].get("classname") == "prop_static"
        }
        self.assertIn("post_0_0", names)
        self.assertIn("post_3_0", names)
        branch_threes = [
            pair
            for pair in _collapse_pairs()
            if pair[1][0].get("targetname") == "post_3_0"
            and (
                abs(abs(pair[1][0]["pos"][1] + 192.0) - 100.0) < 1
                or abs(abs(pair[2][0]["pos"][1] + 192.0) - 100.0) < 1
            )
        ]
        self.assertTrue(branch_threes)
        # The branch does not restart at mile 0.
        branch_zeros = [
            pair
            for pair in _collapse_pairs()
            if pair[1][0].get("targetname") == "post_0_0"
            and abs(abs(pair[1][0]["pos"][1] + 192.0) - 100.0) < 1
        ]
        self.assertEqual(branch_zeros, [])

    def test_reuses_existing_placement_and_side_collapse(self):
        props, _ = _rising_start(16)
        self._load(props)
        called = []
        original = markers.place_pieces

        def wrapped(*args, **kwargs):
            called.append((args, kwargs))
            return original(*args, **kwargs)

        markers.place_pieces = wrapped
        try:
            _quiet(milepost_path.place)
        finally:
            markers.place_pieces = original
        self.assertTrue(called)
        self.assertTrue(_collapse_pairs())
        pair = next(
            ent
            for ent in _collapse_pairs()
            if ent[1][0].get("targetname") == "post_0_0"
        )
        self.assertEqual(pair[0][0], "collapse")
        self.assertEqual(len(pair[1]), 5)
        self.assertEqual(pair[2][0]["mdl"], cfg.get("milepost_model"))
        # Parallel rail on +Y makes that the crowded side.
        points = []
        for x in range(-140000, 1000, 400):
            points.append((float(x), 0.0, 5.0))
            points.append((float(x), 192.0, 5.0))
        lines.Beziers = []
        for point in points:
            end = (float(point[0]) + 1.0, float(point[1]), float(point[2]))
            lines.write_bezier_points(point, end, (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0))
        lines.encode_lines()
        sectors.collapse_quantum_switchstands()
        kept = next(
            ent
            for ent in vmfpy.Entities
            if isinstance(ent, dict) and ent.get("targetname") == "post_0_0"
        )
        self.assertEqual(kept["pos"][1], -100)

    def test_existing_input_mileposts_are_left_alone(self):
        props, _ = _rising_start(16)
        self._load(props)
        marked = _base_map(
            "entity\n{\n"
            '\t"classname" "prop_static"\n'
            '\t"model" "models/trakpak3_us/signage/milepost/milestone1.mdl"\n'
            '\t"origin" "0 -100 36"\n'
            "}\n"
        )
        vmfpy.set_base_map(marked, [])
        result = _quiet(milepost_path.place)
        self.assertIsNone(result)
        self.assertFalse(_collapse_pairs())

    def test_generated_place_still_starts_at_station_zero(self):
        track.track_model_library[STRAIGHT] = track.process_file(
            STRAIGHT, announce=False
        )[0]
        steps = [
            {"node": ((0.0, 0.0, 0.0), "0fw", 0, False), "model": ""},
            {"node": ((-STEP, 0.0, 0.0), "0fw", 0, False), "model": STRAIGHT},
            {"node": ((-2 * STEP, 0.0, 0.0), "0fw", 0, False), "model": STRAIGHT},
        ]
        markers.place(steps, warps=None, marker_interval=100, milepost_interval=100)
        names = {
            ent[1][0]["targetname"]
            for ent in vmfpy.Entities
            if isinstance(ent, list)
        }
        self.assertEqual(names, {"post_0_0"})

    def test_diverging_turnout_keeps_continuous_mileposts(self):
        props, end = _rising_start(16)
        props.append(_prop(TURNOUT, end))
        routes = track.process_file(TURNOUT, announce=False)
        div_move = tools.rot_orth(routes[1]["Move"], 0.0)
        div_end = (
            end[0] + float(div_move[0]),
            end[1] + float(div_move[1]),
            end[2] + float(div_move[2]),
        )
        branch, far = _chain(16, origin=div_end)
        props.extend(branch)
        self._load(props)
        result = _quiet(milepost_path.place)
        self.assertEqual(result["paths"], 1)
        self.assertEqual(result["pruned"], 1)
        zeros = _zero_pairs()
        self.assertEqual(len(zeros), 1)
        self.assertTrue(_pair_near(zeros[0], x=0.0, y=0.0))
        far_zeros = [
            pair for pair in zeros if abs(pair[1][0]["pos"][0] - far[0]) < 200
        ]
        self.assertEqual(far_zeros, [])
        later = [
            pair
            for pair in _collapse_pairs()
            if pair[1][0].get("targetname") in {"post_3_0", "post_4_0"}
            and abs(float(pair[1][0]["pos"][1]) - div_end[1]) < 150
        ]
        self.assertTrue(later)

    def test_lowest_z_tie_picks_lowest_x_then_lowest_y(self):
        props, far = _chain(16)
        self._load(props)
        _quiet(milepost_path.place)
        zeros = _zero_pairs()
        self.assertEqual(len(zeros), 1)
        # Both open ends sit at Z 0. Lowest X is the far end, not the origin.
        self.assertLess(far[0], 0.0)
        self.assertTrue(_pair_near(zeros[0], x=far[0], y=far[1]))
        origin_zeros = [
            pair for pair in zeros if abs(pair[1][0]["pos"][0]) < 50
        ]
        self.assertEqual(origin_zeros, [])

        vmfpy.Entities = []
        along_y, y_far = _chain(16, yaw=90.0)
        self._load(along_y)
        _quiet(milepost_path.place)
        zeros = _zero_pairs()
        self.assertEqual(len(zeros), 1)
        self.assertEqual(round(y_far[0]), 0)
        self.assertLess(y_far[1], 0.0)
        kept_x = {round(zeros[0][1][0]["pos"][0]), round(zeros[0][2][0]["pos"][0])}
        kept_y = sorted(
            {round(zeros[0][1][0]["pos"][1]), round(zeros[0][2][0]["pos"][1])}
        )
        self.assertEqual(kept_x, {-100, 100})
        self.assertTrue(all(abs(y - y_far[1]) < 150 for y in kept_y))

    def test_disconnected_components_each_get_milepost_zero(self):
        first, _ = _rising_start(16)
        second, _ = _chain(16, origin=(0.0, 40000.0, 0.0))
        self._load(first + second)
        result = _quiet(milepost_path.place)
        self.assertEqual(result["paths"], 2)
        zeros = _zero_pairs()
        self.assertEqual(len(zeros), 2)
        near_first = [
            pair
            for pair in zeros
            if abs(float(pair[1][0]["pos"][1])) < 200
        ]
        near_second = [
            pair
            for pair in zeros
            if abs(float(pair[1][0]["pos"][1]) - 40000.0) < 200
        ]
        self.assertEqual(len(near_first), 1)
        self.assertEqual(len(near_second), 1)

    def test_log_reports_connected_path_count(self):
        props, _ = _rising_start(16)
        self._load(props)
        buf = StringIO()
        with redirect_stdout(buf):
            result = milepost_path.place()
        text = buf.getvalue()
        self.assertEqual(result["paths"], 1)
        self.assertIn("Imported mileposts: 1 connected path", text)
        self.assertIn("path 1:", text)
        self.assertIn("pieces", text)
        self.assertIn("milepost 0 at", text)

        vmfpy.Entities = []
        first, _ = _rising_start(16)
        second, _ = _chain(16, origin=(0.0, 40000.0, 0.0))
        self._load(first + second)
        buf = StringIO()
        with redirect_stdout(buf):
            result = milepost_path.place()
        text = buf.getvalue()
        self.assertEqual(result["paths"], 2)
        self.assertIn("Imported mileposts: 2 connected paths", text)
        self.assertIn("path 1:", text)
        self.assertIn("path 2:", text)


if __name__ == "__main__":
    unittest.main()
