"""Displacement vertices land where Hammer puts them.

A tiny synthetic dispinfo is enough. The grid is power 2 (5 by 5) on an
80 by 80 face whose base is z = 16. Row 0 starts at the corner nearest
the start position and runs along that edge.
"""

import os
import unittest

import numpy as np

from tools.render_terrain import (
    _polyline,
    _raster_one,
    choose_sweep_spots,
    displacement_vertices,
    parse_displacements,
)


def _face():
    # Same winding the brush writer uses for a top face: clockwise from above.
    return [
        np.array([0.0, 80.0, 16.0]),
        np.array([80.0, 80.0, 16.0]),
        np.array([80.0, 0.0, 16.0]),
        np.array([0.0, 0.0, 16.0]),
    ]


def _box_sides():
    # Six planes of the 80 x 80 x 16 brush, wound the way the VMF writer does.
    return """
        side
        {
            "plane" "(0 80 16) (80 80 16) (80 0 16)"
        }
        side
        {
            "plane" "(0 0 0) (80 0 0) (80 80 0)"
        }
        side
        {
            "plane" "(0 80 16) (0 0 16) (0 0 0)"
        }
        side
        {
            "plane" "(80 80 0) (80 0 0) (80 0 16)"
        }
        side
        {
            "plane" "(80 80 16) (0 80 16) (0 80 0)"
        }
        side
        {
            "plane" "(80 0 0) (0 0 0) (0 0 16)"
        }
    """


def _dispinfo(power, start, elevation, normal_rows, distance_rows, offset_rows):
    def block(name, rows):
        body = "\n".join(f'                "{key}" "{value}"' for key, value in rows)
        return f"""            {name}
            {{
{body}
            }}"""

    return f"""            dispinfo
            {{
                "power" "{power}"
                "startposition" "{start}"
                "elevation" "{elevation}"
{block("normals", normal_rows)}
{block("distances", distance_rows)}
{block("offsets", offset_rows)}
            }}"""


class DisplacementVertexTests(unittest.TestCase):

    def test_row_runs_from_the_start_corner_and_offset_is_added(self):

        ones = "0 0 1 " * 5
        zeros = "0 0 0 " * 5
        # Column 1 of row 0 is pushed by (5, 6, 7). The other offsets stay put.
        offset_row0 = "0 0 0 5 6 7 0 0 0 0 0 0 0 0 0"
        text = f"""
        solid
        {{
            side
            {{
                "plane" "(0 80 16) (80 80 16) (80 0 16)"
                vertices_plus
                {{
                    "v" "0 80 16"
                    "v" "80 80 16"
                    "v" "80 0 16"
                    "v" "0 0 16"
                }}
{_dispinfo(
    2,
    "[0 0 0]",
    0,
    [(f"row{i}", ones) for i in range(5)],
    [("row0", "3 0 0 0 7")] + [(f"row{i}", "0 0 0 0 0") for i in range(1, 5)],
    [("row0", offset_row0)] + [(f"row{i}", zeros) for i in range(1, 5)],
)}
            }}
{_box_sides()}
        }}
        """
        grids = parse_displacements(text)
        self.assertEqual(len(grids), 1)
        grid = grids[0]
        # Start corner (0, 0, 16), distance 3 along +Z.
        self.assertTrue(np.allclose(grid[0, 0], (0, 0, 19)))
        # Far end of that row is (80, 0, 16), distance 7.
        self.assertTrue(np.allclose(grid[0, 4], (80, 0, 23)))
        # One step along the row is 20 units in X, plus the offset.
        self.assertTrue(np.allclose(grid[0, 1], (25, 6, 23)))
        # Opposite edge is the base face. Row 4, column 0 is (0, 80, 16).
        self.assertTrue(np.allclose(grid[4, 0], (0, 80, 16)))

    def test_normal_distance_and_elevation(self):

        normals = np.zeros((5, 5, 3))
        normals[..., 2] = 1
        normals[0, 0] = (0.0, 0.6, 0.8)
        distances = np.zeros((5, 5))
        distances[0, 0] = 5
        offsets = np.zeros((5, 5, 3))
        inside = [np.array([40.0, 40.0, 8.0])]
        grid = displacement_vertices(
            _face(),
            np.array([0.0, 0.0, 0.0]),
            2,
            normals,
            distances,
            offsets,
            0,
            inside,
        )
        # Flat start corner plus the stored normal times its distance.
        self.assertTrue(np.allclose(grid[0, 0], (0.0, 3.0, 20.0)))

        lifted = displacement_vertices(
            _face(),
            np.array([80.0, 80.0, 0.0]),
            2,
            np.zeros((5, 5, 3)) + np.array([0.0, 0.0, 1.0]),
            np.zeros((5, 5)),
            np.zeros((5, 5, 3)),
            4,
            inside,
        )
        # Start is the far corner. Elevation 4 rides the outward normal, +Z.
        self.assertTrue(np.allclose(lifted[0, 0], (80.0, 80.0, 20.0)))

    def test_quad_is_rebuilt_when_the_side_has_no_vertex_list(self):

        ones = "0 0 1 " * 5
        zeros = "0 0 0 " * 5
        text = f"""
        solid
        {{
            side
            {{
                "plane" "(0 80 16) (80 80 16) (80 0 16)"
{_dispinfo(
    2,
    "[0 0 0]",
    0,
    [(f"row{i}", ones) for i in range(5)],
    [("row0", "9 0 0 0 0")] + [(f"row{i}", "0 0 0 0 0") for i in range(1, 5)],
    [(f"row{i}", zeros) for i in range(5)],
)}
            }}
            side
            {{
                "plane" "(0 0 0) (80 0 0) (80 80 0)"
            }}
            side
            {{
                "plane" "(0 80 16) (0 0 16) (0 0 0)"
            }}
            side
            {{
                "plane" "(80 80 0) (80 0 0) (80 0 16)"
            }}
            side
            {{
                "plane" "(80 80 16) (0 80 16) (0 80 0)"
            }}
            side
            {{
                "plane" "(80 0 0) (0 0 0) (0 0 16)"
            }}
        }}
        """
        grids = parse_displacements(text)
        self.assertEqual(len(grids), 1)
        self.assertTrue(np.allclose(grids[0][0, 0], (0, 0, 25)))
        self.assertTrue(np.allclose(grids[0][0, 4], (80, 0, 16)))


class HeightRasterTests(unittest.TestCase):

    def test_bilinear_sample_follows_the_vertex_plane(self):

        # A 5 by 5 displacement whose height is 10 + 2x + 3y. Pixel centers
        # on a 20-unit grid must land on that plane, not on a triangle facet.
        count = 5
        grid = np.zeros((count, count, 3))
        for row, y in enumerate(np.linspace(0, 80, count)):
            for col, x in enumerate(np.linspace(0, 80, count)):
                grid[row, col] = (x, y, 10 + 2 * x + 3 * y)
        height_sum = np.zeros((4, 4))
        height_count = np.zeros((4, 4), dtype=np.int32)
        _raster_one(grid, height_sum, height_count, np.array([0.0, 0.0]), 20.0)
        height = height_sum / np.maximum(height_count, 1)
        # Center of cell (0, 0) is (10, 10): 10 + 20 + 30 = 60.
        self.assertGreater(height_count[0, 0], 0)
        self.assertAlmostEqual(height[0, 0], 60.0, places=4)
        # Center of cell (3, 2) is x=70, y=50: 10 + 140 + 150 = 300.
        self.assertAlmostEqual(height[2, 3], 300.0, places=4)

    def test_sweep_spots_are_stable_and_prefer_the_varied_ground(self):

        cell = 100.0
        height = np.zeros((40, 80))
        height[:, 50:] = np.linspace(0, 800, 30)
        height[:, 65:] = np.nan
        points = [np.array([x, 2000.0, 0.0]) for x in np.linspace(400, 7000, 12)]
        poly = _polyline(points)
        first = choose_sweep_spots(poly, height, np.array([0.0, 0.0]), cell, count=5)
        second = choose_sweep_spots(poly, height, np.array([0.0, 0.0]), cell, count=5)
        self.assertGreaterEqual(len(first), 4)
        self.assertEqual([spot["distance"] for spot in first], [spot["distance"] for spot in second])
        self.assertTrue(all(1500.0 <= spot["eye_height"] <= 4000.0 for spot in first))
        self.assertTrue(all(25.0 <= spot["pitch"] <= 45.0 for spot in first))
        # The ramp and the hole are on the high-X side of the rail.
        self.assertGreater(max(spot["pos"][0] for spot in first), 4000.0)
        gaps = np.diff([spot["distance"] for spot in first])
        self.assertTrue(np.all(gaps > 0))


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    unittest.main()
