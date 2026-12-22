"""A mid-run halt keeps the same partial stub as the attempt cap.

The IDE run is railmancer.py. F8 and the Halt button call the same
handler, and that handler only fires while Trackhammer is searching.
"""

import io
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

from railmancer import cfg, halt_ui, track, trackhammer, vmfpy
from railmancer.trakpak_manifest import load_manifest

STRAIGHT_512 = "models/trakpak3_rsg/straights/s0512_0fw_0pg_+0512x00000x0000.mdl"
FLAT = {"min_radius": 0, "min_grade": 0, "max_grade": 0}
START = ((0.0, 0.0, 0.0), "0fw", 0, False)
OPEN = lambda point: -120000 < point[0] < 5000 and abs(point[1]) < 8000


def _install(names):

    manifest = load_manifest()
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    for name in names:
        track.track_model_library[name] = manifest["models"][name]["routes"][0]


def _wall(point):

    return -1600 < int(point[0]) < 5000 and abs(int(point[1])) < 5000


class TrackhammerHaltTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):

        cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))

    def setUp(self):

        trackhammer.reset_session()
        trackhammer.initialize()
        _install((STRAIGHT_512,))
        trackhammer.BlockHorizontal = 512
        trackhammer.Block_Standoff_Distance = 10**9
        cfg.CFG["trackhammer_fit_run_length"] = 1
        cfg.CFG["run_length_tolerance"] = 1000
        self._entities = list(vmfpy.Entities)
        self._brushes = list(vmfpy.Brushes)
        self._keys = list(vmfpy.Brush_Group_Keys)
        self._add_entity = vmfpy.add_entity

    def tearDown(self):

        trackhammer.clear_halt()
        trackhammer.set_halt_pump(None)
        vmfpy.Entities[:] = self._entities
        vmfpy.Brushes[:] = self._brushes
        vmfpy.Brush_Group_Keys[:] = self._keys
        vmfpy.add_entity = self._add_entity
        trackhammer.clear_occupied()
        trackhammer.set_border_override(None)

    def _search(self, profile, border, limit, halt_after=None, candidates=4):

        random.seed(1)
        track.valid_tracks_cache.clear()
        trackhammer.clear_occupied()
        trackhammer.set_border_override(border)
        cfg.CFG["trackhammer_attempt_limit"] = limit
        if halt_after is not None:
            seen = {"n": 0}
            original = trackhammer.iterate_backbone

            def wrapped(model, node, mode):

                result = original(model, node, mode)
                if result is not None:
                    seen["n"] += 1
                    if seen["n"] >= halt_after:
                        trackhammer.request_halt()
                return result

            trackhammer.iterate_backbone = wrapped
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                steps = trackhammer.generation_process(
                    START, profile, 6000, candidates
                )
        finally:
            if halt_after is not None:
                trackhammer.iterate_backbone = original
        return steps or [], buf.getvalue(), dict(trackhammer.search_stats)

    def test_halt_mid_run_matches_the_attempt_cap_partial_path(self):

        profile = [[(0, 0), 100000, FLAT]]
        halt_steps, halt_log, halt_stats = self._search(
            profile, OPEN, limit=1000000, halt_after=2
        )
        self.assertEqual(halt_stats["halted"], 1, halt_log[-800:])
        self.assertEqual(halt_stats["stuck"], 1, halt_log[-800:])
        self.assertEqual(halt_stats["died"], 0, halt_log[-800:])
        self.assertTrue(halt_steps, halt_log[-800:])
        self.assertLess(halt_steps[-1]["length"], 100000, halt_log[-800:])
        self.assertIn("TRACKHAMMER STUCK", halt_log)
        self.assertIn("Halted while still searching", halt_log)
        self.assertIn("Longest usable section loaded", halt_log)
        self.assertIn("Trackhammer travel", halt_log)

        trackhammer.reset_session()
        trackhammer.initialize()
        _install((STRAIGHT_512,))
        trackhammer.BlockHorizontal = 512
        trackhammer.Block_Standoff_Distance = 10**9
        cap_steps, cap_log, cap_stats = self._search(
            profile, _wall, limit=1
        )
        self.assertEqual(cap_stats["stuck"], 1, cap_log[-800:])
        self.assertEqual(cap_stats["died"], 0, cap_log[-800:])
        self.assertEqual(cap_stats["halted"], 0, cap_log[-800:])
        self.assertIn("TRACKHAMMER STUCK", cap_log)
        self.assertIn("Hit the attempt limit", cap_log)
        self.assertIn("Longest usable section loaded", cap_log)
        self.assertTrue(cap_steps or cap_stats["stuck"])

    def test_halt_still_writes_the_partial_vmf(self):

        random.seed(1)
        track.valid_tracks_cache.clear()
        trackhammer.clear_occupied()
        trackhammer.set_border_override(OPEN)
        cfg.CFG["trackhammer_attempt_limit"] = 1000000
        seen = {"n": 0}
        original = trackhammer.iterate_backbone

        def wrapped(model, node, mode):

            result = original(model, node, mode)
            if result is not None:
                seen["n"] += 1
                if seen["n"] >= 2:
                    trackhammer.request_halt()
            return result

        trackhammer.iterate_backbone = wrapped
        saved_dir = os.environ.get("RAILMANCER_VMF_OUTPUT_DIR")
        try:
            with tempfile.TemporaryDirectory() as folder:
                os.environ["RAILMANCER_VMF_OUTPUT_DIR"] = folder
                buf = io.StringIO()
                with redirect_stdout(buf):
                    trackhammer.generate_mainline(
                        START,
                        [[(0, 0), 8, FLAT]],
                        warps=[],
                        rollbacks=[0],
                        candidates=[4],
                    )
                    wrote = vmfpy.write_to_vmf("halt_partial.vmf")
                log = buf.getvalue()
                path = os.path.join(folder, "halt_partial.vmf")
                self.assertTrue(wrote, log[-800:])
                self.assertTrue(os.path.isfile(path), log[-800:])
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                self.assertIn("world", text)
                self.assertIn("prop_static", text)
                self.assertEqual(trackhammer.search_stats["halted"], 1, log[-800:])
                self.assertIn("Halted while still searching", log)
                self.assertLess(
                    float(trackhammer.search_stats["result_miles"]),
                    8,
                    log[-800:],
                )
        finally:
            trackhammer.iterate_backbone = original
            if saved_dir is None:
                os.environ.pop("RAILMANCER_VMF_OUTPUT_DIR", None)
            else:
                os.environ["RAILMANCER_VMF_OUTPUT_DIR"] = saved_dir

    def test_halt_stops_later_search_variations(self):

        profile = trackhammer.aggregate_track_profile([[(0, 0), 100000, FLAT]])
        trackhammer.set_border_override(OPEN)
        cfg.CFG["trackhammer_attempt_limit"] = 1000000
        calls = []
        original = trackhammer.generation_process

        def wrapped(*args, **kwargs):

            calls.append(args[3])
            trackhammer.request_halt()
            return original(*args, **kwargs)

        trackhammer.generation_process = wrapped
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                trackhammer.create_rail_path(
                    START, profile, rollbacks=[0, 1], candidates=[4, 8]
                )
        finally:
            trackhammer.generation_process = original
        self.assertEqual(len(calls), 1, calls)

    def test_f8_halts_only_while_trackhammer_is_running(self):

        halt_ui._running = False
        halt_ui._announced = False
        self.assertFalse(halt_ui.handle_halt_key("F8"))
        self.assertFalse(trackhammer.halt_requested())

        with halt_ui.watching():
            self.assertTrue(halt_ui.is_running())
            self.assertIn("F8", halt_ui.HINT)
            self.assertIn("Halt (F8)", halt_ui.BUTTON)
            self.assertIn("F8", halt_ui.TOOLTIP)
            self.assertFalse(halt_ui.handle_halt_key("F7"))
            self.assertFalse(trackhammer.halt_requested())
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertTrue(halt_ui.handle_halt_key("F8"))
            self.assertTrue(trackhammer.halt_requested())
            self.assertIn(halt_ui.HALTING, buf.getvalue())

        self.assertFalse(halt_ui.is_running())
        trackhammer.clear_halt()
        self.assertFalse(halt_ui.handle_halt_key("F8"))
        self.assertFalse(trackhammer.halt_requested())


if __name__ == "__main__":
    unittest.main()
