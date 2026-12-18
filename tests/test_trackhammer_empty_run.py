"""Empty-map mainline with the real block size and standoff.

tests/test_progressive_backtrack.py sets the standoff to 10**9, which
never commits a block. This run leaves both values on the config: block
2500, standoff 3500, border ±15384. A fixed seed has to finish a long
route. The search on main dies inside a few miles.
"""

import io
import os
import random
import sys
import time
import types
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import cfg, track, trackhammer, tools
from railmancer.trakpak_manifest import install_manifest_library

START = ((0.0, 0.0, -14040.0), "0fw", 0, False)
PARAMS = {"min_radius": 2, "min_grade": 1, "max_grade": 2}
MILES = 15


class EmptyMapLongRunTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        install_manifest_library()

    def test_fixed_seed_reaches_fifteen_miles(self):

        # The shipped exclusion geometry. Overriding the standoff hides the
        # rewind bug this test is here to catch.
        trackhammer.initialize()
        self.assertEqual(cfg.get("trackhammer_border"), 15384)
        self.assertEqual(trackhammer.BlockHorizontal, 2500)
        self.assertEqual(trackhammer.Block_Standoff_Distance, 3500)
        self.assertIsNone(trackhammer._border_override)

        random.seed(1)
        track.valid_tracks_cache.clear()
        cfg.CFG["trackhammer_attempt_limit"] = 1000000
        cfg.CFG["trackhammer_fit_run_length"] = 1
        cfg.CFG["run_length_tolerance"] = 1000
        profile = trackhammer.aggregate_track_profile([[(0, 0), MILES, PARAMS]])

        started = time.perf_counter()
        buf = io.StringIO()
        with redirect_stdout(buf):
            steps = trackhammer.generation_process(START, profile, 0, 12)
        elapsed = time.perf_counter() - started
        log = buf.getvalue()
        stats = trackhammer.search_stats

        # Grade 1 is tried first, so this open rectangle spends longer
        # against the height table. The search still has to finish. The
        # cap fails a hang.
        self.assertLess(elapsed, 90.0, log[-500:])
        self.assertEqual(stats["died"], 0, log[-800:])
        self.assertEqual(stats["stuck"], 0, log[-800:])
        self.assertTrue(steps)
        final = float(steps[-1]["length"])
        self.assertLessEqual(abs(final - tools.inches(MILES)), 1000, log[-800:])
        reasons = stats["reject_reasons"]
        self.assertEqual(
            reasons.get("border", 0) + reasons.get("height", 0) + reasons.get("other", 0),
            stats["rejected"],
        )
        self.assertIn("Trackhammer travel", log)
        self.assertIn("rejections by reason", log)
        self.assertIn("height table", log)
        self.assertIn("root refills", log)
        self.assertIn("farthest", log)
        self.assertEqual(trackhammer.BlockHorizontal, 2500)
        self.assertEqual(trackhammer.Block_Standoff_Distance, 3500)


if __name__ == "__main__":
    unittest.main()
