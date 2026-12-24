"""One timed line per operation.

A stage prints a single hh:mm:ss.ss line. A redirected log does not
repeat progress updates. Detail blocks and warnings follow that line.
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
        tools._progress_live = 0
        tools._live_width = 0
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
        tools._progress_live = 0
        tools._live_width = 0

    def test_stage_prints_one_timed_line(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Fitting sectors"):
            self.clock.advance(1.25)
            tools.stopwatch_click("submodule", "Sectors fitted")
        self.assertEqual(
            self.buf.getvalue(),
            "Fitting sectors (00:00:01.25)\n",
        )

    def test_detail_block_follows_the_timed_line(self):

        with tools.stage("Importing the VMF"):
            print("Imported map.vmf, 3 entities.")
            print("No track-processing support for bridge.mdl")
            self.clock.advance(0.5)
        self.assertEqual(
            self.buf.getvalue(),
            "Importing the VMF (00:00:00.50)\n"
            "Imported map.vmf, 3 entities.\n"
            "No track-processing support for bridge.mdl\n",
        )

    def test_stage_time_is_the_stage_clock(self):

        tools.stopwatch_click("submodule")
        self.clock.advance(5)
        with tools.stage("Generating the mainline"):
            self.clock.advance(1)
            tools.stopwatch_click("submodule", "Track path complete")
        self.assertEqual(
            self.buf.getvalue(),
            "Generating the mainline (00:00:01.00)\n",
        )

    def test_silent_stage_is_one_timed_line(self):

        with tools.stage("Placing switch stands"):
            self.clock.advance(0.95)
        self.assertEqual(
            self.buf.getvalue(),
            "Placing switch stands (00:00:00.95)\n",
        )

    def test_stopwatch_outside_a_stage_still_prints(self):

        tools.stopwatch_click("total")
        self.clock.advance(90)
        sec = tools.stopwatch_click("total", "Railmancer Finished")
        self.assertEqual(sec, 90)
        self.assertEqual(
            self.buf.getvalue(), "Railmancer Finished (00:01:30.00)\n"
        )

    def test_nested_stages_each_print_one_timed_line(self):

        with tools.stage("Writing the VMF"):
            with tools.stage("Allocating ids"):
                pass
            self.clock.advance(0.6)
        self.assertEqual(
            self.buf.getvalue(),
            "Allocating ids (00:00:00.00)\n"
            "Writing the VMF (00:00:00.60)\n",
        )

    def test_redirected_progress_prints_only_the_final_line(self):

        with tools.stage("Contours"):
            bar = tools.progress("Contours", 2)
            self.clock.advance(5)
            bar(1)
            bar(2)
            bar.finish()
        text = self.buf.getvalue()
        self.assertEqual(
            text,
            "Cutting Contours [2/2] (00:00:05.00)\n",
        )
        self.assertNotIn("Doing", text)
        self.assertEqual(text.count("\n"), 1)

    def test_quick_progress_outside_a_stage_prints_one_final_line(self):

        bar = tools.progress("Compile", 2)
        bar(1)
        bar(2)
        bar.finish()
        self.assertEqual(
            self.buf.getvalue(),
            "Compile [2/2] (00:00:00.00)\n",
        )

    def test_a_failed_stage_still_prints_its_timed_line(self):

        with self.assertRaises(RuntimeError):
            with tools.stage("Encoding lines"):
                raise RuntimeError("nope")
        self.assertIs(sys.stdout, self.buf)
        self.assertEqual(
            self.buf.getvalue(),
            "Encoding lines (00:00:00.00)\n",
        )

    def test_display_time_is_hours_minutes_seconds(self):

        self.assertEqual(tools.display_time(0.041), "00:00:00.04")
        self.assertEqual(tools.display_time(90), "00:01:30.00")
        self.assertEqual(tools.display_time(3661.5), "01:01:01.50")
        self.assertEqual(tools.display_time(187.072), "00:03:07.07")

    def test_format_vector_uses_spaces_and_whole_units(self):

        self.assertEqual(
            tools.format_vector((-11280.4, -13184.5, -15500.0)),
            "(-11280 -13184 -15500)",
        )
        self.assertEqual(tools.format_vector((-3472.0, 15072.4)), "(-3472 15072)")

    def test_redirected_heartbeat_does_not_add_a_line(self):

        with tools.stage("Signalling ABS"):
            frame = tools._stages[-1]
            self.clock.advance(5.1)
            tools._heartbeat_tick(frame)
            self.assertEqual(self.buf.getvalue(), "")
        self.assertEqual(
            self.buf.getvalue(),
            "Signalling ABS (00:00:05.10)\n",
        )
