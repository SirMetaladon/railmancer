"""Displacement vertices land where Hammer puts them.

A tiny synthetic dispinfo is enough. The grid is power 2 (5 by 5) on an
80 by 80 face whose base is z = 16. Row 0 starts at the corner nearest
the start position and runs along that edge.
"""

import os
import unittest

import numpy as np

from tools.render_terrain import displacement_vertices, parse_displacements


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


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    unittest.main()
