"""Grade sign in valid_next_tracks follows the placed Z sign.

The filter used to mark every 4-family piece reversed on a 4-family
heading. Placement does not: a 4lt straight climbs on both 4lt and 4rt,
and an a0fw_4lt curve entered from either diagonal comes back down.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import track
from railmancer.trakpak_manifest import install_manifest_library

UPHILL = {"min_radius": 2, "min_grade": 1, "max_grade": 2, "straight_only": True}
CURVE = "models/trakpak3_rsg/arcs/r2048/a0fw_4lt_left_16pg_+1568x-0640x+028up.mdl"
HEADINGS = ("0fw", "4lt", "4rt", "1lt", "8rt")


def _sign(value):

    value = float(value)
    if value > 1e-6:
        return 1
    if value < -1e-6:
        return -1
    return 0


class DiagonalGradeTests(unittest.TestCase):

    def setUp(self):

        self._library = dict(track.track_model_library)
        self._cache = dict(track.valid_tracks_cache)
        install_manifest_library()

    def tearDown(self):

        track.track_model_library.clear()
        track.track_model_library.update(self._library)
        track.valid_tracks_cache.clear()
        track.valid_tracks_cache.update(self._cache)

    def _piece(self, model):

        data = track.track_model_library[model]
        if isinstance(data, list):
            return data[0]
        return data

    def test_uphill_straights_on_both_diagonals(self):

        expected = {
            model
            for model, data in track.track_model_library.items()
            if isinstance(data, dict)
            and "/straights/" in model
            and data["StartDirection"] == "4lt"
            and data["GradeLevel"] in (1, 2)
        }
        self.assertTrue(expected)
        for heading in ("4lt", "4rt"):
            found = set(track.valid_next_tracks(heading, UPHILL))
            self.assertEqual(found, expected)
            for model in found:
                self.assertGreater(self._piece(model)["GradeLevel"], 0)

    def test_forward_uphill_straights_are_unchanged(self):

        found = track.valid_next_tracks("0fw", UPHILL)
        self.assertEqual(len(found), 18)
        for model in found:
            data = self._piece(model)
            self.assertEqual(data["StartDirection"], "0fw")
            self.assertEqual(data["EndDirection"], "0fw")
            self.assertIn(data["GradeLevel"], (1, 2))
            self.assertIn("/straights/", model)

    def test_diagonal_entry_reads_the_curve_negative(self):

        self.assertEqual(self._piece(CURVE)["GradeLevel"], 1)
        up = {"min_radius": 0, "min_grade": 1, "max_grade": 1}
        down = {"min_radius": 0, "min_grade": -1, "max_grade": -1}
        self.assertIn(CURVE, track.valid_next_tracks("0fw", up))
        self.assertNotIn(CURVE, track.valid_next_tracks("0fw", down))
        for heading in ("4lt", "4rt"):
            self.assertIn(CURVE, track.valid_next_tracks(heading, down))
            self.assertNotIn(CURVE, track.valid_next_tracks(heading, up))

    def test_filter_sign_matches_placed_z(self):

        open_band = {"min_radius": 0}
        up = {"min_radius": 0, "min_grade": 1, "max_grade": 3}
        down = {"min_radius": 0, "min_grade": -3, "max_grade": -1}
        flat = {"min_radius": 0, "min_grade": 0, "max_grade": 0}
        for heading in HEADINGS:
            candidates = track.valid_next_tracks(heading, open_band)
            self.assertTrue(candidates)
            uphill = set(track.valid_next_tracks(heading, up))
            downhill = set(track.valid_next_tracks(heading, down))
            level = set(track.valid_next_tracks(heading, flat))
            for model in candidates:
                data = self._piece(model)
                reversed_piece = track.piece_is_reversed(model, heading)
                effective = data["GradeLevel"] * (-1 if reversed_piece else 1)
                node = track.get_new_node_from_node_and_model(
                    model, ([0, 0, 0], heading, 0, False), False, 0, 0
                )
                self.assertEqual(bool(node[3]), reversed_piece, model)
                self.assertEqual(
                    _sign(effective), _sign(node[0][2]), (heading, model)
                )
                if effective > 0:
                    self.assertIn(model, uphill)
                    self.assertNotIn(model, downhill)
                elif effective < 0:
                    self.assertIn(model, downhill)
                    self.assertNotIn(model, uphill)
                else:
                    self.assertIn(model, level)
