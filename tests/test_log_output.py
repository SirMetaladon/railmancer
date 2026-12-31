"""Console log format: one timed line per operation.

A stage or counter prints a single hh:mm:ss.ss line. Nested work keeps
its own indented line. A redirected log does not repeat live updates.
Warnings print immediately. The saved log keeps the final lines only.
"""

import io
import os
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

    def test_stage_and_warning_keep_the_timed_line_format(self):
        with tools.stage("Importing the VMF"):
            tools.warning("No track-processing support for bridge.mdl")
            self.clock.advance(0.5)
        self.assertEqual(
            self.buf.getvalue(),
            "No track-processing support for bridge.mdl (00:00:00.00)\n"
            "Importing the VMF (00:00:00.50)\n",
        )

    def test_nested_stage_and_redirected_progress_print_final_lines(self):
        with tools.stage("Cutting Contours"):
            with tools.stage("Allocating ids"):
                pass
            bar = tools.progress("Contours", 2)
            self.clock.advance(5)
            bar(1)
            bar(2)
            bar.finish()
        self.assertEqual(
            self.buf.getvalue(),
            "  Allocating ids (00:00:00.00)\n"
            "  Contours [2/2] (00:00:05.00)\n"
            "Cutting Contours (00:00:05.00)\n",
        )

    def test_failed_stage_and_closing_line(self):
        with self.assertRaises(RuntimeError):
            with tools.stage("Encoding lines"):
                raise RuntimeError("nope")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "map.vmf")
            tools.start_run(path)
            self.clock.advance(90)
            tools.end_run(wrote=True, path=path)
        self.assertEqual(
            self.buf.getvalue(),
            "Encoding lines FAILED (00:00:00.00)\n"
            f"Railmancer finished wrote {path} (00:01:30.00)\n",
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
            with open(os.path.join(folder, "map.log"), encoding="utf-8") as handle:
                saved = handle.read()
        self.assertEqual(
            saved,
            "  Fitting [2/2] (00:00:00.00)\n"
            "Fitting sectors (00:00:00.00)\n"
            f"Railmancer finished wrote {path} (00:00:00.00)\n",
        )

    def test_display_time_is_hours_minutes_seconds(self):
        self.assertEqual(tools.display_time(90), "00:01:30.00")
        self.assertEqual(tools.display_time(3661.5), "01:01:01.50")
        self.assertEqual(tools.display_time(59.999), "00:01:00.00")
