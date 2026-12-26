"""Displacement AABBs stay out of neighboring visleaves.

Source drops the displacement base brush. CDispLeafBuilder then assigns the
displacement to every visleaf the vertex AABB touches after growing it by
1 unit on all six sides, the same inflate as CDispCollTree::AABBTree_CalcBounds.
A vertex position is base_pos + offset + (0, 0, dist) with a +Z normal.
"""

import io
import os
import re
import unittest
from contextlib import redirect_stdout

from railmancer import cfg, heightmap, sectors, terrain, tools, vmfpy
from railmancer.compile import compile_sectors_to_brushes, displacement_height_band

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Matches the inflate in CDispCollTree::AABBTree_CalcBounds.
AABB_INFLATE = 1.0
_ROW = re.compile(r'"row(\d+)"\s+"([^"]*)"')


def _section_body(text, name):

    match = re.search(rf"\b{name}\s*\{{(.*?)\}}", text, re.S)
    if not match:
        raise ValueError(f"displacement has no {name} block")
    return match.group(1)


def _rows(body, width):

    found = {}
    for index, blob in _ROW.findall(body):
        found[int(index)] = [float(part) for part in blob.split()]
    count = max(found) + 1 if found else 0
    rows = []
    for index in range(count):
        nums = found.get(index, [])
        if width == 1:
            rows.append(nums)
            continue
        rows.append(
            [tuple(nums[start : start + 3]) for start in range(0, len(nums), 3)]
        )
    return rows


def displacement_vertices(brush):

    """World positions of one compiled displacement, Hammer row then column.

    Row 0 is the south edge (minimum Y) and column 0 is the west edge
    (minimum X), which is the start corner data_to_dispinfo writes.
    Distances are relative to raw Z_End, the top face of the brush.
    """

    x0, x1, y0, y1, _z0, z1 = (float(value) for value in brush[:6])
    info = brush[8]
    distances = _rows(_section_body(info, "distances"), 1)
    offsets = _rows(_section_body(info, "offsets"), 3)
    span = max(len(distances) - 1, 1)
    points = []
    for row in range(span + 1):
        line = []
        dist_row = distances[row] if row < len(distances) else []
        off_row = offsets[row] if row < len(offsets) else []
        for col in range(span + 1):
            dist = dist_row[col] if col < len(dist_row) else 0.0
            if col < len(off_row) and len(off_row[col]) >= 3:
                ox, oy, oz = off_row[col][:3]
            else:
                ox, oy, oz = 0.0, 0.0, 0.0
            x = x0 + col * (x1 - x0) / span
            y = y0 + row * (y1 - y0) / span
            line.append((x + ox, y + oy, z1 + oz + dist))
        points.append(line)
    return points


def inflated_aabb(points, inflate=AABB_INFLATE):

    flat = [point for row in points for point in row]
    xs = [point[0] for point in flat]
    ys = [point[1] for point in flat]
    zs = [point[2] for point in flat]
    return (
        min(xs) - inflate,
        max(xs) + inflate,
        min(ys) - inflate,
        max(ys) + inflate,
        min(zs) - inflate,
        max(zs) + inflate,
    )


def _unlinked(sector, slot):

    neighbors = sector.get("neighbors") or []
    return slot >= len(neighbors) or not neighbors[slot]


def displacement_leaks(aabb, sector, size, eps=1e-4):

    """Planes the grown box must not cross: unlinked outer walls, the floor, the ceiling.

    aabb is (minx, maxx, miny, maxy, minz, maxz) and is already inflated.
    Empty means the displacement does not reach another visleaf through
    those planes.
    """

    x0 = float(sector["x"]) * size
    y0 = float(sector["y"]) * size
    leaks = []
    if _unlinked(sector, 3) and aabb[0] < x0 - eps:
        leaks.append("west")
    if _unlinked(sector, 1) and aabb[1] > x0 + size + eps:
        leaks.append("east")
    if _unlinked(sector, 2) and aabb[2] < y0 - eps:
        leaks.append("south")
    if _unlinked(sector, 0) and aabb[3] > y0 + size + eps:
        leaks.append("north")
    real_floor = float(sector["floor"]) * 16.0
    real_ceiling = float(sector["ceiling"]) * 16.0
    if aabb[4] < real_floor - eps:
        leaks.append("floor")
    if aabb[5] > real_ceiling + eps:
        leaks.append("ceiling")
    return leaks


def compiled_displacements(size):

    """Each compiled displacement as (sector, vertices, inflated aabb, leaks)."""

    found = []
    for brush, key in zip(vmfpy.Brushes, vmfpy.Brush_Group_Keys):
        if len(brush) < 9 or brush[6] != "displacement":
            continue
        points = displacement_vertices(brush)
        aabb = inflated_aabb(points)
        sector = sectors.get(key)
        found.append((sector, points, aabb, displacement_leaks(aabb, sector, size)))
    return found


def _flat(points):

    return [point for row in points for point in row]


def _z_at(points, y, x):

    row = [point for point in _flat(points) if abs(point[1] - y) <= 0.1]
    row.sort(key=lambda point: point[0])
    for left, right in zip(row, row[1:]):
        lo, hi = (left[0], right[0]) if left[0] <= right[0] else (right[0], left[0])
        if lo - 1e-6 <= x <= hi + 1e-6:
            span = right[0] - left[0]
            if span == 0:
                return left[2]
            t = (x - left[0]) / span
            return left[2] + t * (right[2] - left[2])
    raise AssertionError(f"no displacement edge crosses x={x} at y={y}")


class DisplacementBoundsTests(unittest.TestCase):

    SIZE = 2048

    def setUp(self):

        if "Biomes" not in cfg.CFG:
            sink = io.StringIO()
            with redirect_stdout(sink):
                cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
        self._cfg = {
            key: cfg.CFG[key]
            for key in (
                "sector_real_size",
                "noise_grid_per_sector",
                "displacement_target_size",
                "sector_minimum_height",
                "noise_floor_ceiling_spillover_slope",
            )
        }
        self._ready = heightmap._surface_ready
        self._virgin = heightmap._virgin_written
        self.terrain = terrain.get()
        self._saved_terrain = dict(self.terrain)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Brushes.clear()
        vmfpy.Brush_Group_Keys.clear()
        cfg.CFG["sector_real_size"] = self.SIZE
        cfg.CFG["noise_grid_per_sector"] = 9
        cfg.CFG["displacement_target_size"] = 100000
        cfg.CFG["sector_minimum_height"] = 16
        cfg.CFG["noise_floor_ceiling_spillover_slope"] = 2
        self.terrain.update(
            {
                "height_terrain_minimum_to_floor": 0,
                "height_terrain_minimum_to_ceiling": 0,
                "virgin_terrain": "ramp",
                "flat_horizon_fraction": 0,
                "mountain_horizon_fraction": 0,
                "detail_amplitude": 0,
                "terrace_distance": 0,
                "height_blur_passes": 0,
            }
        )

    def tearDown(self):

        cfg.CFG.update(self._cfg)
        heightmap._surface_ready = self._ready
        heightmap._virgin_written = self._virgin
        self.terrain.clear()
        self.terrain.update(self._saved_terrain)
        sectors.Sectors.clear()
        sectors.sector_lookup_grid.clear()
        vmfpy.Brushes.clear()
        vmfpy.Brush_Group_Keys.clear()

    def _plant(self, x, y, floor, ceiling):

        before = set(sectors.Sectors)
        sectors.new_sector(x, y, floor, ceiling)
        created = set(sectors.Sectors) - before
        self.assertEqual(len(created), 1)
        data = sectors.Sectors[created.pop()]
        data["neighbors"] = [False, False, False, False]
        data["points"] = []
        data["kdtree"] = None
        return data

    def _compile(self):

        vmfpy.Brushes.clear()
        vmfpy.Brush_Group_Keys.clear()
        sink = io.StringIO()
        with redirect_stdout(sink):
            compile_sectors_to_brushes()
        return compiled_displacements(float(self.SIZE))

    def _assert_clean(self, compiled):

        self.assertGreater(len(compiled), 0)
        for sector, _points, _aabb, leaks in compiled:
            self.assertEqual(leaks, [], sector["id"])

    def test_short_sector_band_stays_inside_the_brushes(self):

        # 16 units tall cannot spare 16 on both sides. The band is one
        # height, and the +1 box still sits inside the floor and ceiling.
        sector = self._plant(0, 0, 0, 16)
        lo, hi = displacement_height_band(sector)
        self.assertEqual(lo, hi)
        self.assertGreater(lo - AABB_INFLATE, 0)
        self.assertLess(hi + AABB_INFLATE, 16)

    def test_unlinked_aabb_does_not_cross_outer_walls_floor_or_ceiling(self):

        # dev_null margins are 0, so the height grid sits on the brushes.
        # The grown box still has to miss the outer wall planes and both caps.
        west = self._plant(0, 0, 0, 8000)
        east = self._plant(1, 0, 0, 8000)
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
        span = len(west["grid"]["height"])
        for sector in (west, east):
            grid = sector["grid"]["height"]
            for x in range(span):
                for y in range(span):
                    grid[x][y][0] = 0.0 if y < span // 2 else 8000.0
        heightmap._surface_ready = True

        compiled = self._compile()
        self.assertEqual(len(compiled), 2)
        self._assert_clean(compiled)

        boxes = []
        for sector, points, aabb, _leaks in compiled:
            boxes.append(aabb)
            flat = _flat(points)
            x0 = sector["x"] * self.SIZE
            y0 = sector["y"] * self.SIZE
            # Every outer side is unlinked, so the corner tucks in on both axes.
            corner = min(flat, key=lambda point: point[0] + point[1])
            self.assertAlmostEqual(corner[0], x0 + 15.0, delta=0.02)
            self.assertAlmostEqual(corner[1], y0 + 15.0, delta=0.02)
            self.assertGreaterEqual(min(point[2] for point in flat), 16.0 - 1e-3)
            self.assertLessEqual(max(point[2] for point in flat), 8000.0 - 16.0 + 1e-3)

        # The two sectors share a plane and are not linked. Neither grown
        # box may reach into the other.
        west_box, east_box = boxes
        self.assertLessEqual(west_box[1], east_box[0])

    def test_linked_edge_stays_stitched_and_open_sides_move_in(self):

        west = self._plant(0, 0, 0, 8000)
        east = self._plant(1, 0, 0, 8000)
        west["neighbors"] = [False, east["id"], False, False]
        east["neighbors"] = [False, False, False, west["id"]]
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
        for sector in (west, east):
            grid = sector["grid"]["height"]
            span = len(grid)
            for x in range(span):
                for y in range(span):
                    grid[x][y][0] = 1000.0
        heightmap._surface_ready = True

        compiled = self._compile()
        self._assert_clean(compiled)
        by_id = {sector["id"]: (points, aabb) for sector, points, aabb, _leaks in compiled}
        west_points = _flat(by_id[west["id"]][0])
        east_points = _flat(by_id[east["id"]][0])
        shared_x = float(self.SIZE)

        def on_plane(points, x):
            return [point for point in points if abs(point[0] - x) <= 0.02]

        west_edge = on_plane(west_points, shared_x)
        east_edge = on_plane(east_points, shared_x)
        self.assertGreaterEqual(len(west_edge), 9)
        self.assertGreaterEqual(len(east_edge), 9)
        west_edge.sort(key=lambda point: point[1])
        east_edge.sort(key=lambda point: point[1])
        for left, right in zip(west_edge, east_edge):
            self.assertAlmostEqual(left[0], right[0], delta=0.02)
            self.assertAlmostEqual(left[1], right[1], delta=0.02)
            self.assertAlmostEqual(left[2], right[2], delta=0.02)

        # North is open on both, so those corners leave X on the stitch
        # and move south by 15. West's outer west side moves east by 15.
        north = max(west_edge, key=lambda point: point[1])
        self.assertAlmostEqual(north[0], shared_x, delta=0.02)
        self.assertAlmostEqual(north[1], self.SIZE - 15.0, delta=0.02)
        west_side = min(west_points, key=lambda point: point[0])
        self.assertAlmostEqual(west_side[0], 15.0, delta=0.02)

    def test_concave_corner_sews_the_three_displacements(self):

        # L of three sectors. The missing SE cell leaves an open diagonal.
        # The inner corner used to stay put while the two outer sides inset.
        inner = self._plant(0, 1, 0, 8000)
        east = self._plant(1, 1, 0, 8000)
        south = self._plant(0, 0, 0, 8000)
        inner["neighbors"] = [False, east["id"], south["id"], False]
        east["neighbors"] = [False, False, False, inner["id"]]
        south["neighbors"] = [inner["id"], False, False, False]
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
        for sector in (inner, east, south):
            grid = sector["grid"]["height"]
            span = len(grid)
            for x in range(span):
                for y in range(span):
                    grid[x][y][0] = 1000.0
        heightmap._surface_ready = True

        compiled = self._compile()
        self._assert_clean(compiled)
        by_id = {
            sector["id"]: _flat(points)
            for sector, points, _aabb, _leaks in compiled
        }
        corner_x = float(self.SIZE)
        corner_y = float(self.SIZE)
        sewn = (corner_x - 15.0, corner_y + 15.0)

        def nearest(points, x, y):
            return min(points, key=lambda point: (point[0] - x) ** 2 + (point[1] - y) ** 2)

        inner_corner = nearest(by_id[inner["id"]], corner_x, corner_y)
        east_corner = nearest(by_id[east["id"]], corner_x, corner_y)
        south_corner = nearest(by_id[south["id"]], corner_x, corner_y)
        for point in (inner_corner, east_corner, south_corner):
            self.assertAlmostEqual(point[0], sewn[0], delta=0.02)
            self.assertAlmostEqual(point[1], sewn[1], delta=0.02)

        # A filled square keeps the shared corner. The diagonal is linked.
        diag = self._plant(1, 0, 0, 8000)
        inner["neighbors"] = [False, east["id"], south["id"], False]
        east["neighbors"] = [False, False, diag["id"], inner["id"]]
        south["neighbors"] = [inner["id"], diag["id"], False, False]
        diag["neighbors"] = [east["id"], False, False, south["id"]]
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
        for sector in (inner, east, south, diag):
            grid = sector["grid"]["height"]
            span = len(grid)
            for x in range(span):
                for y in range(span):
                    grid[x][y][0] = 1000.0
        heightmap._surface_ready = True
        compiled = self._compile()
        inner_points = next(
            _flat(points)
            for sector, points, _aabb, _leaks in compiled
            if sector["id"] == inner["id"]
        )
        kept = nearest(inner_points, corner_x, corner_y)
        self.assertAlmostEqual(kept[0], corner_x, delta=0.02)
        self.assertAlmostEqual(kept[1], corner_y, delta=0.02)

    def test_step_wall_chord_stays_off_the_step(self):

        # Low sector east of nothing, high floor and low ceiling next door.
        # The step wall is 16 units thick on the low sector's side.
        low = self._plant(0, 0, 0, 8000)
        high = self._plant(1, 0, 1600, 4000)
        low["neighbors"] = [False, high["id"], False, False]
        high["neighbors"] = [False, False, False, low["id"]]
        sink = io.StringIO()
        with redirect_stdout(sink):
            heightmap.generate_sector_heightmaps()
            sectors.merge_edges()
            sectors.blur_min_max_grids()
            heightmap.cut_and_fill_sector_heightmaps()

        span = len(low["grid"]["height"])
        edge = span - 1
        mid = span // 2
        self.assertIs(low["grid"]["minmap"][edge][mid], high["grid"]["minmap"][0][mid])
        self.assertIs(low["grid"]["maxmap"][edge][mid], high["grid"]["maxmap"][0][mid])
        step_floor = high["floor"] * 16
        step_ceiling = high["ceiling"] * 16
        self.assertAlmostEqual(low["grid"]["minmap"][edge - 1][mid][0], step_floor, delta=1e-4)
        self.assertAlmostEqual(
            low["grid"]["maxmap"][edge - 1][mid][0], step_ceiling, delta=1e-4
        )

        compiled = self._compile()
        self._assert_clean(compiled)
        low_points = next(
            points
            for sector, points, _aabb, _leaks in compiled
            if sector["id"] == low["id"]
        )
        y = self.SIZE / 2.0
        floor_z = _z_at(low_points, y, self.SIZE - 16.0)
        # The grown box is 1 unit under the vertex. That still has to clear
        # the top of the floor step.
        self.assertGreaterEqual(floor_z - AABB_INFLATE, step_floor)

        for x in range(span):
            for y_index in range(span):
                low["grid"]["height"][x][y_index][0] = low["grid"]["maxmap"][x][y_index][0]
                high["grid"]["height"][x][y_index][0] = high["grid"]["maxmap"][x][y_index][0]
        with redirect_stdout(sink):
            heightmap.clamp_heightmaps(self.terrain)
        compiled = self._compile()
        self._assert_clean(compiled)
        low_points = next(
            points
            for sector, points, _aabb, _leaks in compiled
            if sector["id"] == low["id"]
        )
        ceiling_z = _z_at(low_points, y, self.SIZE - 16.0)
        self.assertLessEqual(ceiling_z + AABB_INFLATE, step_ceiling)

    def test_shared_border_stays_inside_both_envelopes(self):

        def edge_values(high_first):
            sectors.Sectors.clear()
            sectors.sector_lookup_grid.clear()
            if high_first:
                high = self._plant(1, 0, 2000, 8000)
                low = self._plant(0, 0, 0, 8000)
            else:
                low = self._plant(0, 0, 0, 8000)
                high = self._plant(1, 0, 2000, 8000)
            low["neighbors"] = [False, high["id"], False, False]
            high["neighbors"] = [False, False, False, low["id"]]
            sink = io.StringIO()
            with redirect_stdout(sink):
                heightmap.generate_sector_heightmaps()
                sectors.merge_edges()
                sectors.blur_min_max_grids()
            span = len(low["grid"]["height"])
            for y in range(span):
                low["grid"]["height"][span - 1][y][0] = 0.0
            with redirect_stdout(sink):
                heightmap.clamp_heightmaps(self.terrain)
            return [low["grid"]["height"][span - 1][y][0] for y in range(span)], high

        low_first, high = edge_values(False)
        high_first, _high = edge_values(True)
        self.assertEqual(low_first, high_first)
        floor_cap = high["floor"] * 16 + 16
        ceiling_cap = high["ceiling"] * 16 - 16
        for value in low_first:
            self.assertGreaterEqual(value, floor_cap - 1e-6)
            self.assertLessEqual(value, ceiling_cap + 1e-6)
