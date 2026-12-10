"""Stage and stopwatch share one timestamp.

A step that used to print a start line, a stopwatch line, and a done
line now prints the interval once.
"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from railmancer import tools


class _Clock:

    def __init__(self):

        self.now = 1000.0

    def __call__(self):

        return self.now

    def advance(self, seconds):

        self.now += seconds


class LogOutputTests(unittest.TestCase):

    def setUp(self):

        self._clicks = dict(tools.last_click)
        tools.last_click.clear()
        tools._stages.clear()
        self.clock = _Clock()
        self._time = patch("railmancer.tools.time.time", self.clock)
        self._perf = patch("railmancer.tools.time.perf_counter", self.clock)
        self._time.start()
        self._perf.start()
        self.buf = io.StringIO()
        self._out = redirect_stdout(self.buf)
        self._out.__enter__()

    def tearDown(self):

        self._out.__exit__(None, None, None)
        self._perf.stop()
        self._time.stop()
        tools.last_click.clear()
        tools.last_click.update(self._clicks)
        tools._stages.clear()

    def test_stage_and_stopwatch_share_one_line(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Fitting sectors"):
            self.clock.advance(1.25)
            tools.stopwatch_click("submodule", "Sectors Built & Fit")
        self.assertEqual(
            self.buf.getvalue(),
            "Fitting sectors... Sectors Built & Fit (1.250s)\n",
        )
        self.assertNotIn("...done", self.buf.getvalue())

    def test_body_text_keeps_the_blurb_and_drops_the_done_line(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Importing the VMF"):
            print("Imported map.vmf, 3 entities.")
            self.clock.advance(0.5)
            tools.stopwatch_click("submodule", "Import complete")
        self.assertEqual(
            self.buf.getvalue(),
            "Importing the VMF...\n"
            "Imported map.vmf, 3 entities.\n"
            "Import complete (0.500s)\n",
        )

    def test_matching_timestamps_print_once(self):

        tools.stopwatch_click("submodule")
        tools.stopwatch_click("trackhammer")
        with tools.stage("Generating the mainline"):
            self.clock.advance(45)
            tools.stopwatch_click("trackhammer", "12, 3.2")
            tools.stopwatch_click("submodule", "Track path complete")
            self.clock.advance(1)
            tools.stopwatch_click("submodule", "Pathfinder data written")
        self.assertEqual(
            self.buf.getvalue(),
            "Generating the mainline... "
            "12, 3.2 and Track path complete (45.000s); "
            "Pathfinder data written (1.000s)\n",
        )

    def test_a_wider_stopwatch_keeps_the_stage_time(self):

        # The click started before the stage, so its interval is not the
        # stage's. Both numbers stay.
        tools.stopwatch_click("submodule")
        self.clock.advance(5)
        with tools.stage("Generating the mainline"):
            self.clock.advance(1)
            tools.stopwatch_click("submodule", "Track path complete")
        self.assertEqual(
            self.buf.getvalue(),
            "Generating the mainline... "
            "Track path complete (6.000s); stage 1.000s\n",
        )

    def test_fast_silent_stage_is_one_line(self):

        with tools.stage("Placing switch stands"):
            self.clock.advance(0.25)
        self.assertEqual(self.buf.getvalue(), "Placing switch stands...\n")

    def test_stopwatch_outside_a_stage_still_prints(self):

        tools.stopwatch_click("total")
        self.clock.advance(90)
        sec = tools.stopwatch_click("total", "Railmancer Finished")
        self.assertEqual(sec, 90)
        self.assertEqual(self.buf.getvalue(), "Railmancer Finished (1:30.000)\n")

    def test_nested_stages_do_not_repeat_a_fast_done_line(self):

        with tools.stage("Writing the VMF"):
            with tools.stage("Allocating ids"):
                pass
            self.clock.advance(0.6)
        self.assertEqual(
            self.buf.getvalue(),
            "Writing the VMF...\nAllocating ids...\n0.600s\n",
        )

    def test_progress_count_stays_and_the_time_is_not_repeated(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Compiling sectors"):
            bar = tools.progress("Compile", 2)
            bar(1)
            bar(2)
            bar.finish()
            self.clock.advance(2)
            tools.stopwatch_click("submodule", "Brushes done, no heightmap")
        text = self.buf.getvalue()
        self.assertIn("Compiling sectors...", text)
        self.assertIn("Compile 2/2", text)
        self.assertIn("Brushes done, no heightmap (2.000s)", text)
        self.assertNotIn("...done", text)
        self.assertEqual(text.count("2.000s"), 1)

    def test_progress_is_a_full_line_when_output_is_not_a_terminal(self):

        bar = tools.progress("Compile", 2)
        bar(1)
        bar(2)
        bar.finish()
        text = self.buf.getvalue()
        self.assertIn("Compile 1/2\n", text)
        self.assertIn("Compile 2/2\n", text)
        self.assertNotIn("\r", text)

    def test_a_failed_stage_ends_the_line_and_restores_stdout(self):

        with self.assertRaises(RuntimeError):
            with tools.stage("Encoding lines"):
                raise RuntimeError("nope")
        self.assertIs(sys.stdout, self.buf)
        self.assertEqual(self.buf.getvalue(), "Encoding lines...\n")

    def test_display_time_stays_compact_past_a_minute(self):

        self.assertEqual(tools.display_time(0.041), "0.041s")
        self.assertEqual(tools.display_time(90), "1:30.000")
        self.assertEqual(tools.display_time(3661.5), "1:01:01.500")
