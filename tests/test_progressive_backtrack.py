"""Mild pieces first, and a rewind that grows with rejections against a wall.

Grade 1 is popped before grade 2. A piece popped at a point and heading is
not offered there again. The stuck streak clears only when the path passes
the length where the wall opened. Rewind stays at one step until 1000
rejections have piled up on that wall, then adds one block per further
thousand. An empty root is still redrawn a few times, and then the search dies.
"""

import copy
import io
import json
import os
import random
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, track, trackhammer, tools
from railmancer.trakpak_manifest import load_manifest

STRAIGHT_512 = "models/trakpak3_rsg/straights/s0512_0fw_0pg_+0512x00000x0000.mdl"
FLAT = {"min_radius": 0, "min_grade": 0, "max_grade": 0}
START = ((0.0, 0.0, 0.0), "0fw", 0, False)


def _install(names):

    manifest = load_manifest()
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    for name in names:
        track.track_model_library[name] = manifest["models"][name]["routes"][0]


def _install_clones(specs):

    manifest = load_manifest()
    base = dict(manifest["models"][STRAIGHT_512]["routes"][0])
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    for name, length, grade in specs:
        data = dict(base)
        data["Length"] = float(length)
        data["Move"] = [-int(length), 0, 0]
        data["GradeLevel"] = grade
        track.track_model_library[name] = data


def _prefix(pool, count):

    return list(pool)[:count]


def _search(profile, border, limit, candidates=4, seed=1):

    random.seed(seed)
    track.valid_tracks_cache.clear()
    trackhammer.clear_occupied()
    trackhammer.set_border_override(border)
    cfg.CFG["trackhammer_attempt_limit"] = limit
    cfg.CFG["trackhammer_fit_run_length"] = 1
    cfg.CFG["run_length_tolerance"] = 1000
    buf = io.StringIO()
    with redirect_stdout(buf):
        steps = trackhammer.generation_process(START, profile, 6000, candidates)
    return steps or [], buf.getvalue(), dict(trackhammer.search_stats)


class ProgressiveBacktrackTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        trackhammer.initialize()
        _install((STRAIGHT_512,))
        # One piece is one quantum, so the requested distances are obvious.
        trackhammer.BlockHorizontal = 512
        # Larger than the whole probe, so a wiggle cannot clear the streak
        # and committed blocks never reach back into the head.
        trackhammer.Block_Standoff_Distance = 10**9

    def _wall(self, point):

        # Three 512-steps fit (ends at -512, -1024, -1536). The fourth does not.
        return -1600 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

    def test_short_stall_drops_one_step_until_a_thousand_rejections(self):

        profile = [[(0, 0), 100000, FLAT]]
        _steps, log, stats = _search(profile, self._wall, limit=500)
        requests = stats["rewind_requests"]
        # Under 1000 rejections against one wall the scheduled distance is
        # 0, and the loop still drops the failed step. Returning to the
        # root clears that wall, so the refills do not keep a streak going.
        self.assertTrue(requests, log[-800:])
        self.assertEqual(set(requests), {0}, log[-800:])
        self.assertLess(stats["rejected"], trackhammer.REJECTIONS_PER_REWIND_BLOCK)
        self.assertGreaterEqual(stats["max_streak"], 1)
        self.assertEqual(stats["resets"], 0)
        self.assertEqual(stats["died"], 1)
        self.assertEqual(stats["stuck"], 0)
        self.assertEqual(stats["root_refills"], trackhammer.ROOT_REFILL_LIMIT)
        self.assertIn("TRACKHAMMER DIED", log)
        self.assertIn("Start pool ran out", log)

    def test_empty_landing_draws_again_instead_of_dying(self):

        profile = [[(0, 0), 100000, FLAT]]
        _steps, _log, stats = _search(profile, self._wall, limit=500)
        # The parent of a failed step has already spent the candidate that
        # created it. Dying there would stop on the first rewind.
        self.assertGreaterEqual(stats["fresh_draws"], 1)
        self.assertGreater(len(stats["rewind_requests"]), 1)
        self.assertEqual(stats["died"], 1)

    def test_root_with_nothing_left_is_the_only_death(self):

        def nowhere(_point):

            return False

        profile = [[(0, 0), 100000, FLAT]]
        steps, log, stats = _search(profile, nowhere, limit=50)
        self.assertEqual(steps, [])
        self.assertEqual(stats["died"], 1)
        self.assertEqual(stats["stuck"], 0)
        self.assertEqual(stats["fresh_draws"], 0)
        self.assertEqual(stats["rewind_requests"], [])
        self.assertEqual(stats["root_returns"], 0)
        self.assertEqual(stats["root_refills"], trackhammer.ROOT_REFILL_LIMIT)
        self.assertEqual(stats["reject_reasons"]["border"], stats["rejected"])
        self.assertIn("TRACKHAMMER DIED", log)
        self.assertIn("Start pool ran out", log)
        self.assertNotIn("every departure from the start was tried", log)
        self.assertIn("Trackhammer travel", log)
        self.assertIn("trouble: none", log)

    def test_attempt_cap_is_stuck_not_died(self):

        # One rejection hits the cap while the root pool is still unused.
        # Dying would mean the refills ran out first.
        profile = [[(0, 0), 100000, FLAT]]
        _steps, log, stats = _search(profile, self._wall, limit=1)
        self.assertEqual(stats["stuck"], 1)
        self.assertEqual(stats["died"], 0)
        self.assertIn("TRACKHAMMER STUCK", log)
        self.assertNotIn("TRACKHAMMER DIED", log)

    def test_climbing_toward_the_wall_does_not_clear_the_streak(self):

        # Standoff is 10**9 from setUp, far larger than these pieces. The
        # old landing rebase would not call this progress. Passing the
        # wall length does. The short piece in between does not.
        long_name = "models/trakpak3_rsg/straights/a0512_0fw_0pg.mdl"
        short_name = "models/trakpak3_rsg/straights/b0256_0fw_0pg.mdl"
        _install_clones(((long_name, 512, 0), (short_name, 256, 0)))
        seen = []
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            seen.append(
                (
                    model,
                    int(round(float(node[0][0]))),
                    trackhammer.search_stats["resets"],
                )
            )
            return original(model, node, mode)

        def closed_then_open(point):

            x = int(point[0])
            y = int(point[1])
            if abs(y) > 5000 or x > 5000 or x < -30000:
                return False
            if x < -1000 and trackhammer.search_stats.get("backtracks", 0) < 1:
                return False
            return True

        trackhammer.iterate_backbone = wrapped
        original_sprinkle = tools.sprinkle_selector
        tools.sprinkle_selector = _prefix
        try:
            profile = [[(0, 0), 5000, FLAT]]
            steps, log, stats = _search(
                profile, closed_then_open, limit=5000, candidates=1
            )
        finally:
            trackhammer.iterate_backbone = original
            tools.sprinkle_selector = original_sprinkle

        # 256, then 512, lands at 768 and the next 512 is rejected. That
        # opens the wall at 768. Back at the 256 joint the short piece
        # climbs to 512, which is still short of the wall.
        self.assertGreaterEqual(len(seen), 5, log[-800:])
        self.assertEqual(seen[3], (short_name, -256, 0), seen[:6])
        # The placement that passes 768 is attempted while the streak is
        # still open. note_progress clears it only after that piece lands.
        self.assertEqual(seen[4], (long_name, -512, 0), seen[:6])
        self.assertEqual(seen[5][2], 1, seen[:6])
        self.assertEqual(stats["resets"], 1, log[-800:])
        self.assertEqual(stats["rewind_requests"], [0.0], log[-800:])
        self.assertEqual(stats["died"], 0, log[-800:])
        self.assertEqual(stats["stuck"], 0, log[-800:])
        self.assertGreaterEqual(steps[-1]["length"], 4000)

    def test_rewind_grows_one_block_per_thousand_rejections(self):

        self.assertEqual(trackhammer.REJECTIONS_PER_REWIND_BLOCK, 1000)
        names = [
            (f"models/trakpak3_rsg/straights/p{i:04d}_0fw.mdl", 512, 0)
            for i in range(1001)
        ]
        _install_clones(names)

        def two_steps(point):

            x = int(point[0])
            return -1400 < x < 5000 and abs(int(point[1])) < 5000

        original_sprinkle = tools.sprinkle_selector
        tools.sprinkle_selector = _prefix
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(profile, two_steps, limit=1001, candidates=1)
        finally:
            tools.sprinkle_selector = original_sprinkle

        # The first rejection opens the wall, so it does not count toward
        # the distance. The next 1000 rejections, all at the same joint,
        # buy one block. blocks = 1000 // 1000.
        requests = stats["rewind_requests"]
        self.assertEqual(requests, [0.0, float(trackhammer.BlockHorizontal)], log[-800:])
        self.assertEqual(stats["rejected"], 1001, log[-800:])
        self.assertEqual(stats["resets"], 0)
        self.assertEqual(stats["root_returns"], 0)
        self.assertEqual(stats["stuck"], 1)

    def test_position_memory_does_not_repeat_a_piece_at_the_same_joint(self):

        names = [
            (f"models/trakpak3_rsg/straights/m{i}_0fw.mdl", 512, 0)
            for i in range(3)
        ]
        _install_clones(names)
        seen = []
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            seen.append((model, trackhammer._pos_key(node)))
            return original(model, node, mode)

        def one_step(point):

            return -700 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        trackhammer.iterate_backbone = wrapped
        original_sprinkle = tools.sprinkle_selector
        tools.sprinkle_selector = _prefix
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(profile, one_step, limit=50, candidates=1)
        finally:
            trackhammer.iterate_backbone = original
            tools.sprinkle_selector = original_sprinkle

        child = ((-512, 0, 0), "0fw")
        root = ((0, 0, 0), "0fw")
        at_child = [model for model, key in seen if key == child]
        at_root = [model for model, key in seen if key == root]
        # Rebuilt steps at this joint skip what was already popped, including
        # the piece the first sprinkle never drew. The root refill may repeat.
        self.assertEqual(sorted(at_child), sorted(name for name, _l, _g in names))
        self.assertEqual(len(at_child), len(set(at_child)), at_child)
        self.assertGreater(len(at_root), len(set(at_root)), at_root)
        self.assertEqual(stats["root_refills"], trackhammer.ROOT_REFILL_LIMIT, log[-800:])
        self.assertEqual(stats["died"], 1, log[-800:])

    def test_draw_pops_the_mild_end_first(self):

        manifest = load_manifest()
        chosen = {}
        for name, entry in manifest["models"].items():
            routes = entry.get("routes") or []
            if len(routes) != 1:
                continue
            data = routes[0]
            if (
                data.get("StartDirection") == "0fw"
                and data.get("EndDirection") == "0fw"
                and data.get("Radius") == 0
                and data.get("GradeLevel") in (0, 1, 2, 3)
                and data.get("GradeLevel") not in chosen
            ):
                chosen[data["GradeLevel"]] = name
        self.assertEqual(set(chosen), {0, 1, 2, 3})
        _install(list(chosen.values()))
        run = [(0, 0), 100000, {"min_radius": 0, "min_grade": 0, "max_grade": 3}]
        node = ((0.0, 0.0, 0.0), "0fw", 0, False)
        options = trackhammer.generate_selection_of_possible_tracks(node, 10, run)
        grades = []
        for model in options:
            grades.append(track.track_model_library[model]["GradeLevel"])
        self.assertEqual(grades, sorted(grades, key=abs, reverse=True))
        self.assertEqual(grades[0], 3)
        self.assertEqual(grades[-1], 0)
        # Same consumption as the search. The early try is the mild end.
        consumed = []
        while options:
            consumed.append(options.pop())
        consumed_grades = [
            track.track_model_library[model]["GradeLevel"] for model in consumed
        ]
        self.assertEqual(consumed_grades[0], 0)
        self.assertEqual(consumed_grades[-1], 3)
        self.assertEqual(consumed_grades, list(reversed(grades)))

    def test_grade_1_is_popped_before_grade_2(self):

        manifest = load_manifest()
        chosen = {}
        for name, entry in manifest["models"].items():
            routes = entry.get("routes") or []
            if len(routes) != 1:
                continue
            data = routes[0]
            if (
                data.get("StartDirection") == "0fw"
                and data.get("EndDirection") == "0fw"
                and data.get("Radius") == 0
                and data.get("GradeLevel") in (1, 2)
                and data.get("GradeLevel") not in chosen
            ):
                chosen[data["GradeLevel"]] = name
        self.assertEqual(set(chosen), {1, 2})
        _install(list(chosen.values()))
        run = [(0, 0), 100000, {"min_radius": 0, "min_grade": 1, "max_grade": 2}]
        node = ((0.0, 0.0, 0.0), "0fw", 0, False)
        options = trackhammer.generate_selection_of_possible_tracks(node, 10, run)
        consumed = []
        while options:
            consumed.append(options.pop())
        consumed_grades = [
            track.track_model_library[model]["GradeLevel"] for model in consumed
        ]
        self.assertEqual(consumed_grades[0], 1)
        self.assertEqual(consumed_grades[-1], 2)
        steep = consumed_grades.index(2)
        self.assertTrue(all(grade == 1 for grade in consumed_grades[:steep]))


class ProfileAndClearanceTests(unittest.TestCase):

    def test_squamish_runs_are_min_1_max_2(self):

        path = os.path.join(ROOT, "railmancer.py")
        text = open(path, encoding="utf-8").read()
        self.assertNotIn('"min_grade": 1, "min_grade": 2', text)
        self.assertNotIn("'min_grade': 1, 'min_grade': 2", text)
        self.assertGreaterEqual(text.count('"min_grade": 1, "max_grade": 2'), 8)

    def test_height_clearance_is_1200(self):

        previous = copy.deepcopy(cfg.CFG)
        directory = tempfile.mkdtemp()
        path = os.path.join(directory, "config.json")
        with open(os.path.join(ROOT, "railmancer", "config.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        data["sector_minimum_height"] = 1200
        data.pop("trackhammer_height_clearance", None)
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            loaded = cfg.initialize(path)
            self.assertEqual(loaded["trackhammer_height_clearance"], 1200)
            data["trackhammer_height_clearance"] = 1200
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            loaded = cfg.initialize(path)
            self.assertEqual(loaded["trackhammer_height_clearance"], 1200)
        finally:
            cfg.CFG = previous


if __name__ == "__main__":
    unittest.main()
