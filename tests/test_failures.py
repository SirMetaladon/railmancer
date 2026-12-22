"""Missing inputs and a failed save say what happened."""

import copy
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from railmancer import cfg, parser, track, vmfpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "railmancer", "config.json")


class FailureMessageTests(unittest.TestCase):

    def test_model_path_keeps_the_last_models_segment(self):

        found = track.model_path_from_file(
            "C:/models/backup/addons/trakpak/models/trakpak3_rsg/straights",
            "s0128_0fw_0pg_+0128x00000x0000.mdl",
        )
        self.assertEqual(
            found,
            "models/trakpak3_rsg/straights/s0128_0fw_0pg_+0128x00000x0000.mdl",
        )
        self.assertIsNone(track.model_path_from_file("C:/trakpak3_rsg", "piece.mdl"))

    def test_missing_mdl_folder_uses_the_builtin_library(self):

        saved_library = dict(track.track_model_library)
        saved_valid = dict(track.valid_tracks_cache)
        saved_straights = dict(track.track_straight_cache)
        saved_source = track.library_source
        try:
            sink = io.StringIO()
            with redirect_stdout(sink):
                track.build_track_library(
                    "/no/such/trakpak/models/trakpak3_rsg", ".mdl"
                )
            text = sink.getvalue()
            self.assertIn("TRACK LIBRARY", text)
            self.assertIn("built-in library", text)
            self.assertIn("instead of scanning the folder", text)
            self.assertIn("built-in manifest", track.library_source)
            self.assertGreater(len(track.track_model_library), 100)
        finally:
            track.track_model_library.clear()
            track.track_model_library.update(saved_library)
            track.valid_tracks_cache.clear()
            track.valid_tracks_cache.update(saved_valid)
            track.track_straight_cache.clear()
            track.track_straight_cache.update(saved_straights)
            track.library_source = saved_source

    def test_empty_mdl_folder_uses_the_builtin_library(self):

        saved_library = dict(track.track_model_library)
        saved_valid = dict(track.valid_tracks_cache)
        saved_straights = dict(track.track_straight_cache)
        saved_source = track.library_source
        try:
            with tempfile.TemporaryDirectory() as folder:
                sink = io.StringIO()
                with redirect_stdout(sink):
                    track.build_track_library(folder, ".mdl")
            self.assertIn("contained no track pieces", sink.getvalue())
            self.assertIn("built-in manifest", track.library_source)
        finally:
            track.track_model_library.clear()
            track.track_model_library.update(saved_library)
            track.valid_tracks_cache.clear()
            track.valid_tracks_cache.update(saved_valid)
            track.track_straight_cache.clear()
            track.track_straight_cache.update(saved_straights)
            track.library_source = saved_source

    def test_config_is_found_when_the_working_directory_is_elsewhere(self):

        saved = copy.deepcopy(cfg.CFG)
        cwd = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            sink = io.StringIO()
            with redirect_stdout(sink):
                loaded = cfg.initialize("railmancer/config.json")
            self.assertIn("Biomes", loaded)
            self.assertTrue(os.path.isfile(CONFIG))
        finally:
            os.chdir(cwd)
            cfg.CFG.clear()
            cfg.CFG.update(saved)

    def test_missing_config_exits_without_a_traceback(self):

        sink = io.StringIO()
        with redirect_stdout(sink):
            with self.assertRaises(SystemExit):
                cfg.initialize("/no/such/railmancer/config.json")
        self.assertIn("CONFIG NOT FOUND", sink.getvalue())
        self.assertNotIn("Traceback", sink.getvalue())

    def test_missing_input_vmf_is_reported_and_does_not_raise(self):

        saved = vmfpy.base_map
        try:
            sink = io.StringIO()
            with redirect_stdout(sink):
                result = parser.import_track("/no/such/map.vmf")
            self.assertEqual(result, ([], []))
            self.assertIsNone(vmfpy.base_map)
            self.assertIn("INPUT VMF NOT FOUND: /no/such/map.vmf", sink.getvalue())
        finally:
            vmfpy.base_map = saved

    def test_vmf_write_failure_is_loud_and_does_not_raise(self):

        saved = os.environ.get("RAILMANCER_VMF_OUTPUT_DIR")
        try:
            with tempfile.TemporaryDirectory() as folder:
                blocker = os.path.join(folder, "not-a-directory")
                with open(blocker, "w", encoding="utf-8") as handle:
                    handle.write("x")
                os.environ["RAILMANCER_VMF_OUTPUT_DIR"] = blocker
                sink = io.StringIO()
                err = io.StringIO()
                with redirect_stdout(sink), redirect_stderr(err):
                    ok = vmfpy.write_to_vmf("map.vmf")
            self.assertFalse(ok)
            self.assertIn("VMF WRITE FAILED", sink.getvalue())
            self.assertIn("The map was built. The file was not saved.", sink.getvalue())
            self.assertIn("VMF WRITE FAILED", err.getvalue())
        finally:
            if saved is None:
                os.environ.pop("RAILMANCER_VMF_OUTPUT_DIR", None)
            else:
                os.environ["RAILMANCER_VMF_OUTPUT_DIR"] = saved
