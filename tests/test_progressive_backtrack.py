"""Progressive rewind: one more block of backup costs one more draw.

The old search spent 12 times the work to retreat another fixed distance.
A streak now asks for 0, then one block, then two. The streak is measured
from the landing: progress past the standoff clears it, and a wiggle inside
the standoff does not. An empty landing draws again. An empty root is
redrawn a few times, and then the search dies.
"""

import io
import os
import random
import sys
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, track, trackhammer
from railmancer.trakpak_manifest import load_manifest

STRAIGHT_512 = "models/trakpak3_rsg/straights/s0512_0fw_0pg_+0512x00000x0000.mdl"
STRAIGHT_1024 = "models/trakpak3_rsg/straights/s1024_0fw_0pg_+1024x00000x0000.mdl"
FLAT = {"min_radius": 0, "min_grade": 0, "max_grade": 0}
START = ((0.0, 0.0, 0.0), "0fw", 0, False)


def _install(names):

    manifest = load_manifest()
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    for name in names:
        track.track_model_library[name] = manifest["models"][name]["routes"][0]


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

    def test_backup_grows_one_block_per_failure(self):

        profile = [[(0, 0), 100000, FLAT]]
        _steps, log, stats = _search(profile, self._wall, limit=500)
        requests = stats["rewind_requests"]
        # The first failures still grow by one block. Refilling the root
        # continues that same streak, because the standoff never clears.
        self.assertEqual(requests[:4], [0, 512, 1024, 1536], log[-800:])
        self.assertEqual(requests, [512 * i for i in range(len(requests))])
        self.assertGreaterEqual(stats["max_streak"], 4)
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

        profile = [[(0, 0), 100000, FLAT]]
        _steps, log, stats = _search(profile, self._wall, limit=2)
        self.assertEqual(stats["stuck"], 1)
        self.assertEqual(stats["died"], 0)
        self.assertIn("TRACKHAMMER STUCK", log)
        self.assertNotIn("TRACKHAMMER DIED", log)

    def test_beating_the_record_by_the_standoff_clears_the_streak(self):

        _install((STRAIGHT_1024,))
        trackhammer.BlockHorizontal = 2500
        # Gap to a committed block stays larger than the 2x2 reach, and the
        # record has to grow by this much before the streak is forgotten.
        trackhammer.Block_Standoff_Distance = 5000

        def wall_then_open(point):

            x = int(point[0])
            y = int(point[1])
            if abs(y) > 8000 or x < -30000 or x > 5000:
                return False
            if trackhammer.search_stats.get("max_streak", 0) < 1 and x < -2500:
                return False
            return True

        profile = [[(0, 0), 12000, FLAT]]
        steps, log, stats = _search(profile, wall_then_open, limit=5000)
        self.assertEqual(stats["died"], 0, log[-800:])
        self.assertEqual(stats["stuck"], 0, log[-800:])
        self.assertGreaterEqual(stats["max_streak"], 1)
        self.assertGreaterEqual(stats["resets"], 1)
        self.assertGreaterEqual(steps[-1]["length"], 11000)

    def test_draw_pops_the_steep_end_first(self):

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
        self.assertEqual(grades, sorted(grades, key=abs))
        self.assertEqual(grades[0], 0)
        self.assertEqual(grades[-1], 3)
        # Same consumption as the search. The early try is the steep end.
        consumed = []
        while options:
            consumed.append(options.pop())
        consumed_grades = [
            track.track_model_library[model]["GradeLevel"] for model in consumed
        ]
        self.assertEqual(consumed_grades[0], 3)
        self.assertEqual(consumed_grades[-1], 0)
        self.assertEqual(consumed_grades, list(reversed(grades)))


class ProfileAndClearanceTests(unittest.TestCase):

    def test_squamish_runs_are_min_1_max_2(self):

        path = os.path.join(ROOT, "railmancer.py")
        text = open(path, encoding="utf-8").read()
        self.assertNotIn('"min_grade": 1, "min_grade": 2', text)
        self.assertNotIn("'min_grade': 1, 'min_grade': 2", text)
        self.assertGreaterEqual(text.count('"min_grade": 1, "max_grade": 2'), 8)

    def test_height_clearance_is_1200(self):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self.assertEqual(cfg.get("trackhammer_height_clearance"), 1200)


if __name__ == "__main__":
    unittest.main()
