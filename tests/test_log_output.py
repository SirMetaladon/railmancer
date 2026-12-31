"""One timed line per operation.

A stage or counter prints a single hh:mm:ss.ss line. Nested work keeps
its own indented line. A redirected log does not repeat live updates.
Warnings print immediately, as their own line.
"""

import io
import os
import sys
import tempfile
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

        tools.reset_log_state()
        self.clock = _Clock()
        self._perf = patch("railmancer.tools.time.perf_counter", self.clock)
        self._perf.start()
        self.buf = io.StringIO()
        self._out = redirect_stdout(self.buf)
        self._out.__enter__()

    def tearDown(self):

        self._out.__exit__(None, None, None)
        self._perf.stop()
        tools.reset_log_state()

    def test_stage_prints_one_timed_line(self):

        with tools.stage("Fitting sectors"):
            self.clock.advance(1.25)
        self.assertEqual(
            self.buf.getvalue(),
            "Fitting sectors (00:00:01.25)\n",
        )

    def test_warning_prints_immediately_during_a_stage(self):

        with tools.stage("Importing the VMF"):
            tools.warning("No track-processing support for bridge.mdl")
            self.clock.advance(0.5)
        self.assertEqual(
            self.buf.getvalue(),
            "No track-processing support for bridge.mdl (00:00:00.00)\n"
            "Importing the VMF (00:00:00.50)\n",
        )

    def test_silent_stage_is_one_timed_line(self):

        with tools.stage("Placing switch stands"):
            self.clock.advance(0.95)
        self.assertEqual(
            self.buf.getvalue(),
            "Placing switch stands (00:00:00.95)\n",
        )

    def test_nested_stages_each_print_one_timed_line(self):

        with tools.stage("Writing the VMF"):
            with tools.stage("Allocating ids"):
                pass
            self.clock.advance(0.6)
        self.assertEqual(
            self.buf.getvalue(),
            "  Allocating ids (00:00:00.00)\n"
            "Writing the VMF (00:00:00.60)\n",
        )

    def test_redirected_progress_prints_only_the_final_line(self):

        with tools.stage("Cutting Contours"):
            bar = tools.progress("Contours", 2)
            self.clock.advance(5)
            bar(1)
            bar(2)
            bar.finish()
        text = self.buf.getvalue()
        self.assertEqual(
            text,
            "  Contours [2/2] (00:00:05.00)\n"
            "Cutting Contours (00:00:05.00)\n",
        )
        self.assertNotIn("Doing", text)
        self.assertEqual(text.count("\n"), 2)

    def test_two_counters_in_one_stage_keep_separate_lines(self):

        with tools.stage("ABS signalling"):
            first = tools.progress("Collecting signal track", 2)
            first(1)
            first(2)
            first.finish()
            second = tools.progress("Placing signals", 3)
            second(1)
            second(3)
            second.finish()
        self.assertEqual(
            self.buf.getvalue(),
            "  Collecting signal track [2/2] (00:00:00.00)\n"
            "  Placing signals [3/3] (00:00:00.00)\n"
            "ABS signalling (00:00:00.00)\n",
        )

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
            "Encoding lines FAILED (00:00:00.00)\n",
        )

    def test_end_run_prints_one_closing_line(self):

        tools.start_run("map.vmf")
        self.clock.advance(90)
        tools.end_run(wrote=True, path="map.vmf")
        self.assertEqual(
            self.buf.getvalue(),
            "Railmancer finished wrote map.vmf (00:01:30.00)\n",
        )

    def test_saved_log_keeps_final_lines_only(self):

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "map.vmf")
            tools.start_run(path)
            tools.configure_log()
            with tools.stage("Fitting sectors"):
                bar = tools.progress("Fitting", 2)
                bar(1)
                bar(2)
                bar.finish()
            tools.end_run(wrote=True, path=path)
            log_path = os.path.join(folder, "map.log")
            with open(log_path, encoding="utf-8") as handle:
                saved = handle.read()
        self.assertEqual(
            saved,
            "  Fitting [2/2] (00:00:00.00)\n"
            "Fitting sectors (00:00:00.00)\n"
            f"Railmancer finished wrote {path} (00:00:00.00)\n",
        )

    def test_display_time_is_hours_minutes_seconds(self):

        self.assertEqual(tools.display_time(0.041), "00:00:00.04")
        self.assertEqual(tools.display_time(90), "00:01:30.00")
        self.assertEqual(tools.display_time(3661.5), "01:01:01.50")
        self.assertEqual(tools.display_time(187.072), "00:03:07.07")
        self.assertEqual(tools.display_time(59.999), "00:01:00.00")

    def test_format_vector_uses_spaces_and_whole_units(self):

        self.assertEqual(
            tools.format_vector((-11280.4, -13184.5, -15500.0)),
            "(-11280 -13184 -15500)",
        )
        self.assertEqual(tools.format_vector((-3472.0, 15072.4)), "(-3472 15072)")

    def test_redirected_heartbeat_does_not_add_a_line(self):

        with tools.stage("ABS signalling"):
            frame = tools._stages[-1]
            self.clock.advance(5.1)
            tools._heartbeat_tick(frame)
            self.assertEqual(self.buf.getvalue(), "")
        self.assertEqual(
            self.buf.getvalue(),
            "ABS signalling (00:00:05.10)\n",
        )
