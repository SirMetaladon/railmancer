"""Distinct-rail chaining for the cut-and-fill carve.

The numpy matrix has to pick the same samples as the plain scan, including
a neighbor that only touches a sample which did not start a rail, and
including distances that land on the cluster limits.
"""

import math
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

sys.modules.setdefault("turtle", types.ModuleType("turtle"))

from railmancer import heightmap


def _reference(samples, cluster_xy, cluster_z, limit, blend):

    # The scan this replaced. Kept here so the numpy version has an oracle
    # that does not depend on heightmap._distinct_tracks.
    tracks = []
    members = []

    for dist, x, y, z in samples:
        same_track = False
        for _md, mx, my, mz in members:
            if abs(z - mz) <= cluster_z and math.hypot(x - mx, y - my) <= cluster_xy:
                same_track = True
                break
        members.append((dist, x, y, z))
        if same_track:
            continue
        tracks.append((dist, x, y, z))
        if len(tracks) >= limit and dist > tracks[0][0] + blend:
            break
        if len(tracks) >= max(limit, 1) * 3:
            break
    return tracks


# (name, samples, args, expected tracks)
# args are cluster_xy, cluster_z, limit, blend.
_CASES = [
    ("empty", [], (200.0, 64.0, 3, 240.0), []),
    (
        "one sample",
        [(4.0, 1.0, 2.0, 3.0)],
        (200.0, 64.0, 3, 240.0),
        [(4.0, 1.0, 2.0, 3.0)],
    ),
    (
        # 100 units apart, cluster 150. The third sample is 200 from the
        # start, so it only stays on the rail through the sample in between.
        "chain past cluster_xy",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 100.0, 0.0, 0.0),
            (2.0, 200.0, 0.0, 0.0),
            (3.0, 300.0, 0.0, 0.0),
        ],
        (150.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "gap starts a new rail",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 100.0, 0.0, 0.0),
            (2.0, 400.0, 0.0, 0.0),
        ],
        (150.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0), (2.0, 400.0, 0.0, 0.0)],
    ),
    (
        "height split",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0, 100.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 100.0)],
    ),
    (
        "exact 3-4-5 cluster_xy tie joins",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 3.0, 4.0, 0.0),
        ],
        (5.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "exact axis cluster_xy tie joins",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 200.0, 0.0, 0.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "just outside cluster_xy splits",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 3.0, 5.0, 0.0),
        ],
        (5.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0), (1.0, 3.0, 5.0, 0.0)],
    ),
    (
        "exact cluster_z tie joins",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0, 64.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "exact cluster_z tie below joins",
        [
            (0.0, 0.0, 0.0, 10.0),
            (1.0, 0.0, 0.0, 10.0 - 64.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 10.0)],
    ),
    (
        "just over cluster_z splits",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0, math.nextafter(64.0, math.inf)),
        ],
        (200.0, 64.0, 3, 240.0),
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0, math.nextafter(64.0, math.inf)),
        ],
    ),
    (
        "both limits exact joins",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 3.0, 4.0, 64.0),
        ],
        (5.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        # math.hypot is just over 200; numpy.hypot rounds to 200 and would
        # join this sample if the tie used numpy's distance.
        "ulp above cluster_xy stays a new rail",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, -197.3542112062512, -32.423992955192944, 0.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, -197.3542112062512, -32.423992955192944, 0.0),
        ],
    ),
    (
        # math.hypot lands on 200; numpy.hypot is one ulp over and would
        # split this sample.
        "ulp on cluster_xy still joins",
        [
            (0.0, 0.0, 0.0, 0.0),
            (1.0, 198.15528147271277, -27.10137311041601, 0.0),
        ],
        (200.0, 64.0, 3, 240.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "blend stop keeps the sample that crosses it",
        [
            (0.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
            (20.0, 2000.0, 0.0, 0.0),
            (30.0, 3000.0, 0.0, 0.0),
        ],
        (10.0, 1.0, 2, 15.0),
        [
            (0.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
            (20.0, 2000.0, 0.0, 0.0),
        ],
    ),
    (
        "blend stop before a later rail",
        [
            (0.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
            (20.0, 2000.0, 0.0, 0.0),
        ],
        (10.0, 1.0, 2, 9.0),
        [
            (0.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
        ],
    ),
    (
        "cap is three times the limit",
        [
            (float(i), float(i) * 1000.0, 0.0, 0.0)
            for i in range(8)
        ],
        (10.0, 1.0, 2, 1.0e9),
        [(float(i), float(i) * 1000.0, 0.0, 0.0) for i in range(6)],
    ),
    (
        "limit below one still caps at three",
        [
            (float(i), float(i) * 1000.0, 0.0, 0.0)
            for i in range(5)
        ],
        (10.0, 1.0, 0, 1.0e9),
        [(float(i), float(i) * 1000.0, 0.0, 0.0) for i in range(3)],
    ),
    (
        "negative blend stops on the first rail",
        [
            (0.0, 0.0, 0.0, 0.0),
            (5.0, 500.0, 0.0, 0.0),
        ],
        (10.0, 1.0, 1, -1.0),
        [(0.0, 0.0, 0.0, 0.0)],
    ),
    (
        "distances do not have to be sorted",
        [
            (50.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
        ],
        (10.0, 1.0, 3, 0.0),
        [
            (50.0, 0.0, 0.0, 0.0),
            (10.0, 1000.0, 0.0, 0.0),
        ],
    ),
]


class DistinctTrackTests(unittest.TestCase):

    def test_matches_plain_python_reference(self):

        self.assertGreaterEqual(len(_CASES), 8)
        for name, samples, args, expected in _CASES:
            ref = _reference(samples, *args)
            got = heightmap._distinct_tracks(samples, *args)
            self.assertEqual(ref, expected, name)
            self.assertEqual(got, ref, name)
            self.assertEqual(got, expected, name)


if __name__ == "__main__":
    unittest.main()
