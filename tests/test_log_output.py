"""Stage and stopwatch share one timestamp.

A step that used to print a start line, a stopwatch line, and a done
line now prints the interval once. Vectors, timers, and progress lines
follow the compile-log format.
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

    def test_stage_and_stopwatch_share_one_line(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Fitting sectors"):
            self.clock.advance(1.25)
            tools.stopwatch_click("submodule", "Sectors fitted")
        self.assertEqual(
            self.buf.getvalue(),
            "Fitting sectors...\nSectors fitted (00:00:01.25)\n",
        )
        self.assertNotIn("...done", self.buf.getvalue())
        self.assertNotIn("Fitting sectors:", self.buf.getvalue())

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
            "Import complete (00:00:00.50)\n",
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
            "Generating the mainline...\n"
            "12, 3.2 and Track path complete and Pathfinder data written "
            "(00:00:46.00)\n",
        )

    def test_a_wider_stopwatch_keeps_the_stage_time(self):

        # The click started before the stage, so its interval is not the
        # stage's. The closing time is the stage clock, named by the blurb.
        tools.stopwatch_click("submodule")
        self.clock.advance(5)
        with tools.stage("Generating the mainline"):
            self.clock.advance(1)
            tools.stopwatch_click("submodule", "Track path complete")
        self.assertEqual(
            self.buf.getvalue(),
            "Generating the mainline...\n"
            "Track path complete (00:00:01.00)\n",
        )

    def test_fast_silent_stage_still_closes(self):

        with tools.stage("Placing switch stands"):
            self.clock.advance(0.25)
        self.assertEqual(
            self.buf.getvalue(),
            "Placing switch stands...\nSwitch stands placed (00:00:00.25)\n",
        )

    def test_silent_stage_closes_with_what_finished(self):

        with tools.stage("Placing switch stands"):
            self.clock.advance(0.95)
        self.assertEqual(
            self.buf.getvalue(),
            "Placing switch stands...\nSwitch stands placed (00:00:00.95)\n",
        )
        self.assertNotIn("Done (", self.buf.getvalue())

    def test_stopwatch_outside_a_stage_still_prints(self):

        tools.stopwatch_click("total")
        self.clock.advance(90)
        sec = tools.stopwatch_click("total", "Railmancer Finished")
        self.assertEqual(sec, 90)
        self.assertEqual(
            self.buf.getvalue(), "Railmancer Finished (00:01:30.00)\n"
        )

    def test_nested_stages_do_not_repeat_a_fast_done_line(self):

        with tools.stage("Writing the VMF"):
            with tools.stage("Allocating ids"):
                pass
            self.clock.advance(0.6)
        self.assertEqual(
            self.buf.getvalue(),
            "Writing the VMF...\n"
            "Allocating ids...\n"
            "Ids allocated (00:00:00.00)\n"
            "VMF written (00:00:00.60)\n",
        )

    def test_progress_count_stays_and_the_time_is_not_repeated(self):

        tools.stopwatch_click("submodule")
        with tools.stage("Compiling sectors"):
            bar = tools.progress("Compile", 2)
            self.clock.advance(5)
            bar(1)
            bar(2)
            bar.finish()
            self.clock.advance(2)
            tools.stopwatch_click("submodule", "Brushes ready, no heightmap")
        text = self.buf.getvalue()
        self.assertIn("Compiling sectors...", text)
        self.assertIn("Doing Compiling sectors [2/2]", text)
        self.assertNotIn("compile [", text)
        self.assertIn("seconds so far", text)
        self.assertIn("Brushes ready, no heightmap (00:00:07.00)", text)
        self.assertNotIn("...done", text)
        self.assertEqual(text.count("00:00:07.00"), 1)

    def test_quick_progress_adds_no_lines(self):

        bar = tools.progress("Compile", 2)
        bar(1)
        bar(2)
        bar.finish()
        self.assertEqual(self.buf.getvalue(), "")

    def test_progress_is_a_full_line_when_output_is_not_a_terminal(self):

        bar = tools.progress("Compile", 2)
        self.clock.advance(5)
        bar(1)
        bar(2)
        bar.finish()
        text = self.buf.getvalue()
        self.assertIn("Doing Compile [1/2], 5.00 seconds so far\n", text)
        self.assertIn("Doing Compile [2/2], 5.00 seconds so far\n", text)
        self.assertNotIn("\r", text)

    def test_a_substep_progress_label_names_the_stage(self):

        with tools.stage("Virgin terrain"):
            bar = tools.progress("Merging edges", 2)
            self.clock.advance(5)
            bar(2)
            bar.finish()
        self.assertIn(
            "Doing Virgin terrain, merging edges [2/2], 5.00 seconds so far",
            self.buf.getvalue(),
        )

    def test_a_failed_stage_ends_the_line_and_restores_stdout(self):

        with self.assertRaises(RuntimeError):
            with tools.stage("Encoding lines"):
                raise RuntimeError("nope")
        self.assertIs(sys.stdout, self.buf)
        self.assertEqual(
            self.buf.getvalue(),
            "Encoding lines...\nLines encoded (00:00:00.00)\n",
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

    def test_heartbeat_waits_for_the_threshold(self):

        with tools.stage("ABS signalling"):
            frame = tools._stages[-1]
            self.clock.advance(4.9)
            tools._heartbeat_tick(frame)
            self.assertNotIn("seconds so far", self.buf.getvalue())
            self.clock.advance(0.2)
            tools._heartbeat_tick(frame)
        self.assertIn(
            "Doing ABS signalling, 5.10 seconds so far",
            self.buf.getvalue(),
        )

    def test_heartbeat_stops_once_stage_details_print(self):

        with tools.stage("Virgin terrain"):
            frame = tools._stages[-1]
            print("Basin seeds: 3 wet cells, cell 136.")
            self.clock.advance(15)
            tools._heartbeat_tick(frame)
        self.assertNotIn("seconds so far", self.buf.getvalue())
