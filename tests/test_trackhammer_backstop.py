"""Rollback stops at a backstop behind the farthest point.

Once the search has gone past the backstop distance, rewind may not walk
more than that far back. The step on that limit is redrawn with the root
refill. New farthest progress past a checkpoint restores those redraws
once. Near the start the backstop stays off and the root still dies the
old way.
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

from railmancer import cfg, track, trackhammer, tools
from railmancer.trakpak_manifest import load_manifest

STRAIGHT_512 = "models/trakpak3_rsg/straights/s0512_0fw_0pg_+0512x00000x0000.mdl"
FLAT = {"min_radius": 0, "min_grade": 0, "max_grade": 0}
START = ((0.0, 0.0, 0.0), "0fw", 0, False)
BACKSTOP_KEY = "trackhammer_rollback_backstop_distance_behind_farthest_miles"
RESET_KEY = "trackhammer_backstop_redraw_reset_every_miles_of_new_farthest_progress"
LIMIT_KEY = "trackhammer_root_and_backstop_redraw_limit"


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


class TrackhammerBackstopTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        trackhammer.reset_session()
        trackhammer.initialize()
        _install((STRAIGHT_512,))
        trackhammer.BlockHorizontal = 512
        trackhammer.Block_Standoff_Distance = 10**9
        self._saved = {
            BACKSTOP_KEY: cfg.CFG.get(BACKSTOP_KEY),
            RESET_KEY: cfg.CFG.get(RESET_KEY),
            LIMIT_KEY: cfg.CFG.get(LIMIT_KEY),
            "trackhammer_attempt_limit": cfg.CFG.get("trackhammer_attempt_limit"),
            "trackhammer_fit_run_length": cfg.CFG.get("trackhammer_fit_run_length"),
            "run_length_tolerance": cfg.CFG.get("run_length_tolerance"),
        }

    def tearDown(self):

        for key, value in self._saved.items():
            if value is None:
                cfg.CFG.pop(key, None)
            else:
                cfg.CFG[key] = value
        trackhammer.clear_occupied()
        trackhammer.set_border_override(None)

    def _short_backstop(self):

        # Small enough that a few 512-unit pieces pass the limit, so the
        # test does not have to lay two real miles of track.
        cfg.CFG[BACKSTOP_KEY] = 0.04
        cfg.CFG[RESET_KEY] = 0.02
        cfg.CFG[LIMIT_KEY] = 3

    def test_config_defaults_match_the_root_redraw_limit(self):

        self.assertEqual(cfg.get(BACKSTOP_KEY), 2.0)
        self.assertEqual(cfg.get(RESET_KEY), 1.0)
        self.assertEqual(cfg.get(LIMIT_KEY), trackhammer.ROOT_REFILL_LIMIT)

    def test_near_the_start_the_backstop_stays_off(self):

        def wall(point):

            return -1600 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        profile = [[(0, 0), 100000, FLAT]]
        steps, log, stats = _search(profile, wall, limit=500)
        # Three 512-steps stay well inside the default 2-mile backstop.
        self.assertLess(stats["farthest"], tools.inches(2.0), log[-800:])
        self.assertEqual(stats["backstop_hits"], 0, log[-800:])
        self.assertEqual(stats["backstop_refills"], 0, log[-800:])
        self.assertGreater(stats["root_returns"], 0, log[-800:])
        self.assertEqual(stats["root_refills"], trackhammer.ROOT_REFILL_LIMIT)
        self.assertEqual(stats["died"], 1, log[-800:])
        self.assertEqual(stats["stuck"], 0, log[-800:])
        self.assertEqual(stats["backstop_exhausted"], 0, log[-800:])
        self.assertIn("TRACKHAMMER DIED", log)
        self.assertIn("Start pool ran out", log)
        self.assertEqual(steps[-1]["length"] if steps else 0, stats["farthest"])

    def test_rollback_stops_at_the_backstop(self):

        self._short_backstop()
        seen = []
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            seen.append(
                (
                    float(-node[0][0]),
                    float(trackhammer.search_stats["farthest"]),
                )
            )
            return original(model, node, mode)

        def wall(point):

            return -5000 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        trackhammer.iterate_backbone = wrapped
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(profile, wall, limit=2000)
        finally:
            trackhammer.iterate_backbone = original

        backstop = tools.inches(0.04)
        self.assertGreater(stats["farthest"], backstop, log[-800:])
        active = [
            (length, farthest)
            for length, farthest in seen
            if farthest > backstop
        ]
        self.assertTrue(active, log[-800:])
        for length, farthest in active:
            self.assertGreaterEqual(
                length + 1e-6,
                farthest - backstop,
                (length, farthest, backstop),
            )
        self.assertEqual(stats["root_returns"], 0, log[-800:])
        self.assertGreater(stats["backstop_refills"], 0, log[-800:])

    def test_a_deep_rewind_stops_at_the_backstop_instead_of_the_root(self):

        self._short_backstop()
        names = [
            (f"models/trakpak3_rsg/straights/p{i:04d}_0fw.mdl", 512)
            for i in range(1100)
        ]
        manifest = load_manifest()
        base = dict(manifest["models"][STRAIGHT_512]["routes"][0])
        track.track_model_library.clear()
        track.valid_tracks_cache.clear()
        for name, length in names:
            data = dict(base)
            data["Length"] = float(length)
            data["Move"] = [-int(length), 0, 0]
            data["GradeLevel"] = 0
            track.track_model_library[name] = data
        # One rewind block is 3000 units. From this wall that jump crosses
        # the backstop, and without the cap it would keep going toward the
        # start.
        trackhammer.BlockHorizontal = 3000
        seen = []
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            seen.append(
                (
                    float(-node[0][0]),
                    float(trackhammer.search_stats["farthest"]),
                )
            )
            return original(model, node, mode)

        def wall(point):

            return -5000 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        trackhammer.iterate_backbone = wrapped
        original_sprinkle = tools.sprinkle_selector
        tools.sprinkle_selector = lambda pool, count: list(pool)[:count]
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(
                profile, wall, limit=1500, candidates=1
            )
        finally:
            trackhammer.iterate_backbone = original
            tools.sprinkle_selector = original_sprinkle

        backstop = tools.inches(0.04)
        self.assertGreater(stats["farthest"], backstop, log[-800:])
        self.assertGreater(stats["backstop_hits"], 0, log[-800:])
        self.assertEqual(stats["root_returns"], 0, log[-800:])
        for length, farthest in seen:
            if farthest > backstop:
                self.assertGreaterEqual(
                    length + 1e-6,
                    farthest - backstop,
                    (length, farthest),
                )

    def test_empty_backstop_is_redrawn_with_the_root_refill(self):

        self._short_backstop()
        redraws = []
        original = trackhammer.generate_selection_of_possible_tracks

        def wrapped(node, count, current_run=None):

            drawn = original(node, count, current_run or {})
            if (
                count == 99999
                and trackhammer.search_stats.get("backstop_refills", 0) >= 0
                and float(-node[0][0]) > 0
            ):
                redraws.append(
                    (
                        float(-node[0][0]),
                        trackhammer.search_stats.get("backstop_refills", 0),
                    )
                )
            return drawn

        def wall(point):

            return -5000 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        trackhammer.generate_selection_of_possible_tracks = wrapped
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(profile, wall, limit=2000)
        finally:
            trackhammer.generate_selection_of_possible_tracks = original

        self.assertGreaterEqual(stats["backstop_refills"], 1, log[-800:])
        self.assertEqual(stats["root_refills"], 0, log[-800:])
        self.assertEqual(stats["root_returns"], 0, log[-800:])
        # A refill draws the whole pool at the backstop joint, not at the start.
        backstop_draws = [item for item in redraws if item[0] > 1000]
        self.assertTrue(backstop_draws, redraws[:8])
        self.assertTrue(all(item[0] > 0 for item in backstop_draws))

    def test_checkpoint_reset_happens_once_per_new_farthest_mile(self):

        self._short_backstop()
        samples = []
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            stats = trackhammer.search_stats
            samples.append(
                (
                    float(stats["farthest"]),
                    int(stats["backstop_refills"]),
                    int(stats["backstop_resets"]),
                    int(stats["backstop_checkpoint"]),
                    float(-node[0][0]),
                )
            )
            return original(model, node, mode)

        def opening_wall(point):

            x = int(point[0])
            y = int(point[1])
            if abs(y) > 5000 or x > 5000:
                return False
            # Stay inside the first wall until a backstop redraw, then
            # open far enough for a new checkpoint past 0.06 miles.
            if trackhammer.search_stats.get("backstop_refills", 0) >= 1:
                return x > -5600
            return x > -4000

        trackhammer.iterate_backbone = wrapped
        try:
            profile = [[(0, 0), 100000, FLAT]]
            _steps, log, stats = _search(profile, opening_wall, limit=4000)
        finally:
            trackhammer.iterate_backbone = original

        reset = tools.inches(0.02)
        self.assertGreaterEqual(stats["backstop_refills"], 0)
        self.assertEqual(
            stats["backstop_resets"],
            stats["backstop_checkpoint"],
            log[-800:],
        )
        self.assertEqual(
            stats["backstop_checkpoint"],
            int(stats["farthest"] // reset),
            log[-800:],
        )
        saw_refill = False
        saw_reset_after_refill = False
        saw_rewind_after_reset = False
        resets_by_checkpoint = {}
        prev_resets = 0
        prev_checkpoint = 0
        prev_farthest = 0.0
        for farthest, refills, resets, checkpoint, length in samples:
            if resets > prev_resets:
                self.assertGreater(checkpoint, prev_checkpoint, samples[:8])
                self.assertGreater(farthest, prev_farthest)
                self.assertEqual(refills, 0)
            if checkpoint in resets_by_checkpoint:
                # The same checkpoint cannot reset the redraws a second time.
                self.assertEqual(resets, resets_by_checkpoint[checkpoint])
            else:
                resets_by_checkpoint[checkpoint] = resets
            if refills > 0:
                saw_refill = True
            if saw_refill and resets > prev_resets and refills == 0:
                saw_reset_after_refill = True
            if saw_reset_after_refill and length + 512 < farthest:
                saw_rewind_after_reset = True
            prev_resets = resets
            prev_checkpoint = checkpoint
            prev_farthest = max(prev_farthest, farthest)

        self.assertTrue(saw_refill, log[-800:])
        self.assertTrue(saw_reset_after_refill, log[-800:])
        self.assertGreater(stats["farthest"], tools.inches(0.06), log[-800:])
        self.assertTrue(saw_rewind_after_reset, log[-800:])

    def test_exhausted_backstop_keeps_the_longest_route(self):

        self._short_backstop()

        def wall(point):

            return -5000 < int(point[0]) < 5000 and abs(int(point[1])) < 5000

        profile = [[(0, 0), 100000, FLAT]]
        steps, log, stats = _search(profile, wall, limit=4000)
        self.assertEqual(stats["backstop_exhausted"], 1, log[-800:])
        self.assertEqual(stats["stuck"], 1, log[-800:])
        self.assertEqual(stats["died"], 0, log[-800:])
        self.assertEqual(stats["halted"], 0, log[-800:])
        self.assertEqual(
            stats["backstop_refills"],
            cfg.get(LIMIT_KEY),
            log[-800:],
        )
        self.assertTrue(steps, log[-800:])
        self.assertEqual(steps[-1]["length"], stats["farthest"], log[-800:])
        self.assertGreater(steps[-1]["length"], tools.inches(0.04), log[-800:])
        self.assertIn("TRACKHAMMER STUCK", log)
        self.assertIn("Backstop redraws ran out", log)
        self.assertIn("Longest usable section loaded", log)
        self.assertNotIn("TRACKHAMMER DIED", log)
        self.assertNotIn("Hit the attempt limit", log)


if __name__ == "__main__":
    unittest.main()
