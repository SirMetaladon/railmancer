import math, os, random
from railmancer import tools, cfg, lines, vmfpy, terrain
from scipy.spatial import KDTree
import numpy as np

# Handles the creation and management of Sector objects, how they connect to each other, things related to stitching them together, and anything that takes sector objects instead of just raw grids.

Sectors = {}
sector_lookup_grid = {}
# Ids created by fill_scenery. drop_unlinked_scenery only removes these.
scenery_sector_ids = set()

# Filled by link(). The wall-clearance report prints these beside the distances.
corkscrew_breaks = 0
corkscrew_errors = 0

# Clearance histogram. The upper edge of each bucket belongs to the next one.
# The last bucket is every distance at or above 1632, including the cap.
WALL_BIN_EDGES = (0, 64, 256, 512, 700, 1024, 1632)
WALL_COLLISION = 64
WALL_WORST = 8

# neighbor slot for a cardinal step (dx, dy): north, east, south, west.
_CARDINAL_SLOT = {(0, 1): 0, (1, 0): 1, (0, -1): 2, (-1, 0): 3}
_SLOT_NUDGE = ((0, 1), (1, 0), (0, -1), (-1, 0))
_SLOT_NAME = ("N", "E", "S", "W")
# Diagonal corner slots: NE, SE, SW, NW. Kept off the four-side neighbor list.
_DIAGONAL_STEPS = ((1, 1), (1, -1), (-1, -1), (-1, 1))
_DIAGONAL_SLOT = {step: index for index, step in enumerate(_DIAGONAL_STEPS)}
# Equal distances keep the wall that still belongs in the clearance stats.
_WALL_PREFERENCE = {"internal": 0, "open": 1, "map-edge": 2}


def neighbor_id(sector_data, index):

    # link() stores four sides. Commenting that stage out leaves the list
    # empty. A missing side is an unlinked side, the same as False.
    neighbors = sector_data.get("neighbors") or []
    if index < 0 or index >= len(neighbors):
        return False
    found = neighbors[index]
    if not found:
        return False
    return found


def _vertical_overlap(first_sector, second_sector):

    # Stored floor and ceiling are map units / 16. The overlap is in those
    # same units; callers that compare to a config height multiply by 16.
    floor_limit = max(first_sector["floor"], second_sector["floor"])
    ceiling_limit = min(first_sector["ceiling"], second_sector["ceiling"])
    return ceiling_limit - floor_limit


def sectors_are_connected(first_sector, second_sector):

    # A neighbor has to share enough vertical room for a sector, and its
    # floor cannot be a cliff away. Ceiling height does not cut the link:
    # a low sky next to a high sky is still one piece of ground.
    if (_vertical_overlap(first_sector, second_sector) * 16) < cfg.get(
        "sector_minimum_height"
    ):
        return False

    floor_gap = abs(first_sector["floor"] - second_sector["floor"]) * 16
    return floor_gap <= cfg.get("sector_connection_maximum_cliff")


def get_sector_relative_to_this_sector(sector_data, nudge):

    # The next column can hold a stack. Share the wall with the sector
    # whose floor is closest to this one. sectors_are_connected still
    # applies, including the cliff limit. An equal floor gap keeps the
    # larger vertical overlap, then the earlier sector in the column.

    sector_list = sector_lookup_grid.get(
        f"{sector_data["x"]+nudge[0]}x{sector_data["y"]+nudge[1]}", False
    )

    if sector_list is False:
        return False

    best_id = False
    best_key = None

    for possible_sector_id in sector_list:

        other = Sectors[possible_sector_id]
        if not sectors_are_connected(sector_data, other):
            continue

        # Overlap is negated so a larger overlap sorts first. A strict <
        # leaves an equal key with the earlier sector.
        key = (
            abs(sector_data["floor"] - other["floor"]),
            -_vertical_overlap(sector_data, other),
        )
        if best_key is None or key < best_key:
            best_key = key
            best_id = possible_sector_id

    return best_id


def convert_real_to_sector_xy(position):

    # magic math box that converts between real and sector-grid space

    # sector x/y are integers relative to the overall grid (-3 to 4)
    # virtual x/y are floats fractions within the sector (0 to 1)
    # noise x/y are integers related to points within the sector (0 to span-1)

    real_x, real_y, _ = position

    sector_x = math.floor(real_x / cfg.get("sector_real_size"))
    sector_y = math.floor(real_y / cfg.get("sector_real_size"))
    return sector_x, sector_y


def get_sector_id_at_position(position):

    # simple conversion of 3d space point to "if within sector, this one, else no"

    sector_x, sector_y = convert_real_to_sector_xy(position)

    sector_list = sector_lookup_grid.get(f"{sector_x}x{sector_y}", False)

    if sector_list is False:
        return False

    real_z = position[2]

    for possible_sector_id in sector_list:

        ceiling = Sectors[possible_sector_id]["ceiling"]
        floor = Sectors[possible_sector_id]["floor"]

        if (ceiling * 16 > real_z) and (floor * 16 < real_z):

            return possible_sector_id

    # if no sectors found or none were within height range
    return False


def new_sector(x, y, floor, ceiling):

    global Sectors
    global sector_lookup_grid

    # creates a new sector object at the x,y sector-grid coordinates using the correct heights.
    bound = cfg.get("max_mapsize") / 2
    minimum = cfg.get("sector_minimum_height") / 16

    floor_real = math.floor(tools.clamped(min(floor, ceiling), -bound, bound - 64) / 16)
    ceiling_real = math.floor(
        tools.clamped(max(floor, ceiling), -bound, bound - 64) / 16
    )

    sector_lookup = f"{x}x{y}"

    sector_id = f"{sector_lookup}x{floor_real}"

    if (ceiling_real - floor_real) < minimum:
        tools.warning(
            "Sector squashed against the top or bottom of the level at " + sector_id
        )
        return False

    if Sectors.get(sector_id, False) != False:
        tools.warning(
            "Duplicate Block/floor combination detected! Ignoring: " + sector_id
        )
        return False

    if sector_lookup_grid.get(sector_lookup, False):
        sector_lookup_grid[sector_lookup] += [sector_id]
    else:
        sector_lookup_grid[sector_lookup] = [sector_id]

    Sectors[sector_id] = {
        "id": sector_id,
        "x": x,
        "y": y,
        "floor": floor_real,
        "ceiling": ceiling_real,
        "grid": {},
        "neighbors": [],
        "diagonal_corners": [],
    }


def link():

    # takes all sectors, finds nearby sectors, and adds them to a list of neighbors, then checks those lists for consistiency

    global corkscrew_breaks, corkscrew_errors
    corkscrew_breaks = 0
    corkscrew_errors = 0

    # initially add neighbors
    linking = tools.progress("Linking", len(Sectors))
    for link_index, Sector_Data in enumerate(Sectors.values(), 1):

        Sector_Data["neighbors"] += [
            get_sector_relative_to_this_sector(Sector_Data, [0, 1]),  # north
            get_sector_relative_to_this_sector(Sector_Data, [1, 0]),  # east
            get_sector_relative_to_this_sector(Sector_Data, [0, -1]),  # south
            get_sector_relative_to_this_sector(Sector_Data, [-1, 0]),  # west
        ]
        linking(link_index)
    linking.finish()

    # checks for consistiency

    for Sector_Data in Sectors.values():

        for Direction_ID in range(4):  # cycling through Sector_Data["neighbors"]

            Nearby_Sector = Sector_Data["neighbors"][Direction_ID]

            if Nearby_Sector is False:
                continue

            # if this sector's ID is not in the other sector's list of neighbors (disagreement on linking)
            if Sector_Data["id"] not in Sectors[Nearby_Sector]["neighbors"]:

                Sector_Data["neighbors"][Direction_ID] = False

    # a 4-step loop onto a stacked sector pinches the shared corner
    break_corkscrews()
    record_diagonal_corners()



def corkscrew_link_clearance(left, right, slot, buckets):

    # nearest sampled track point in either sector, measured to the shared wall.
    # east/west walls sit at x = (west sector x + 1) * sector size. north/south
    # walls are the same idea on y. no points in either sector means infinite.

    size = cfg.get("sector_real_size")

    if slot % 2 == 1:
        wall = (min(left["x"], right["x"]) + 1) * size
        axis = 0
    else:
        wall = (min(left["y"], right["y"]) + 1) * size
        axis = 1

    best = None

    for sector in (left, right):

        for point in buckets.get(sector["id"], ()):

            dist = abs(point[axis] - wall)

            if best is None or dist < best:
                best = dist

    if best is None:
        return float("inf")

    return best


def break_corkscrews():

    # slots 0..3 are north, east, south, west. walk d, d+1, d+2, d+3.
    # finishing on a different sector at the same x,y is a corkscrew.
    # a walk that comes back to the same sector is a plain square (or part
    # of a wider loop) and is left alone.

    global corkscrew_breaks, corkscrew_errors

    buckets = None
    limit = cfg.get("sector_corkscrew_track_clearance")
    prefer_height = cfg.get("sector_corkscrew_prefer_height")
    size = cfg.get("sector_real_size")
    slot_names = ("north", "east", "south", "west")
    breaks = []

    for start in Sectors.values():

        for d in range(4):

            current = start
            links = []
            blocked = False

            for step in range(4):

                slot = (d + step) % 4
                neighbor_id = current["neighbors"][slot]

                if neighbor_id is False:
                    blocked = True
                    break

                neighbor = Sectors[neighbor_id]
                links.append((current, neighbor, slot))
                current = neighbor

            if blocked:
                continue

            if current["id"] == start["id"]:
                continue

            if current["x"] != start["x"] or current["y"] != start["y"]:
                continue

            # track points are only needed once a corkscrew actually exists
            if buckets is None:

                buckets = {}

                for point in lines.get_all_track_points():

                    sector_id = get_sector_id_at_position(point)

                    if sector_id is False:
                        continue

                    if buckets.get(sector_id, False):
                        buckets[sector_id].append(point)
                    else:
                        buckets[sector_id] = [point]

            chosen = None

            for left, right, slot in links:

                clearance = corkscrew_link_clearance(left, right, slot, buckets)

                if clearance < limit:
                    continue

                floor_gap = abs(left["floor"] - right["floor"])

                if chosen is None:
                    chosen = (floor_gap, clearance, left, right, slot)
                    continue

                if prefer_height:
                    better = floor_gap > chosen[0]
                else:
                    better = clearance > chosen[1]

                if better:
                    chosen = (floor_gap, clearance, left, right, slot)

            if chosen is None:

                corkscrew_errors += 1
                corner_x = max(item[0]["x"] for item in links) * size
                corner_y = max(item[0]["y"] for item in links) * size
                tools.warning(
                    "!!! CORKSCREW ERROR !!! build continues, this corner stays pinched.",
                    (
                        f"corner {tools.format_vector((corner_x, corner_y))} "
                        f"(map units). "
                        f"stacked {start['id']} floor {start['floor'] * 16} ceiling {start['ceiling'] * 16}; "
                        f"{current['id']} floor {current['floor'] * 16} ceiling {current['ceiling'] * 16}.",
                    ),
                )
                continue

            _, clearance, left, right, slot = chosen
            left["neighbors"][slot] = False
            right["neighbors"][(slot + 2) % 4] = False
            corkscrew_breaks += 1
            if math.isinf(clearance):
                clearance_text = "inf"
            else:
                clearance_text = str(int(round(clearance)))
            breaks.append(
                f"{left['id']} {slot_names[slot]} to {right['id']}, "
                f"clearance {clearance_text}"
            )

    if breaks:
        tools.details(f"Corkscrew breaks ({len(breaks)}):", breaks)


def sectors_share_a_wall(first, second):

    # Cardinal neighbors that each list the other in the matching slot.
    # A one-way link was already dropped by link(), and a diagonal step
    # is not a shared wall.
    slot = _CARDINAL_SLOT.get((second["x"] - first["x"], second["y"] - first["y"]))
    if slot is None:
        return False
    back = (slot + 2) % 4
    return (
        first["neighbors"][slot] == second["id"]
        and second["neighbors"][back] == first["id"]
    )


def _column_outside_grid(nx, ny):

    # Same window as sort_points_to_sector_grid_buckets. sectors_per_map is
    # int(32768/3264) = 10, so column x = -6 is outside and never gets a
    # sector. That drop is left as it is. A wall facing the missing column
    # is the outer edge of the map.
    half = cfg.get("sectors_per_map") / 2
    return abs(nx + 0.5) > half or abs(ny + 0.5) > half


def _wall_class(sector, slot):

    # map-edge: nothing can be built past this side. open: the next column
    # is on the grid but empty. internal: a sector exists there, whether or
    # not this side is linked to it. A height break is internal.
    dx, dy = _SLOT_NUDGE[slot]
    nx = sector["x"] + dx
    ny = sector["y"] + dy
    if _column_outside_grid(nx, ny):
        return "map-edge"
    if sector_lookup_grid.get(f"{nx}x{ny}", False) is False:
        return "open"
    return "internal"


def _unlinked_wall_segments(sector):

    # An unlinked side is a wall. Slot order matches link(): N, E, S, W.
    # Each entry is (slot, (start, end)).
    size = cfg.get("sector_real_size")
    x0 = sector["x"] * size
    y0 = sector["y"] * size
    x1 = x0 + size
    y1 = y0 + size
    sides = (
        ((x0, y1), (x1, y1)),
        ((x1, y0), (x1, y1)),
        ((x0, y0), (x1, y0)),
        ((x0, y0), (x0, y1)),
    )
    return [
        (slot, sides[slot]) for slot in range(4) if neighbor_id(sector, slot) is False
    ]


def _prefer_wall(dist, kind, best_dist, best_kind):

    if best_kind is None:
        return dist < best_dist
    if dist < best_dist:
        return True
    if abs(dist - best_dist) > 1e-6:
        return False
    return _WALL_PREFERENCE[kind] < _WALL_PREFERENCE[best_kind]


def _point_segment_distance(px, py, start, end):

    ax, ay = start
    bx, by = end
    dx = bx - ax
    dy = by - ay
    span = dx * dx + dy * dy
    if span == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / span
    if t < 0:
        t = 0
    elif t > 1:
        t = 1
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def track_sample_curves():

    # One polyline per bezier, and who laid that piece. The joint between
    # two pieces is not a step along the rail, so crossings are counted
    # inside a curve only. A bezier with no tag is handmade.
    step = cfg.get("line_maximum_poll_point_distance")
    curves = []
    sources = []
    for bezier in lines.Beziers:
        curves.append(lines.convert_bezier_to_points(bezier, step))
        sources.append(lines.bezier_source(bezier))
    return curves, sources


def _wall_bin_labels():

    labels = []
    edges = WALL_BIN_EDGES
    for index in range(len(edges) - 1):
        labels.append(f"{edges[index]}-{edges[index + 1]}")
    labels.append(f"{edges[-1]}+")
    return labels


def measure_wall_clearance(curves=None, sources=None):

    # 2D distance from each sampled track point to the nearest wall, capped
    # at sector_real_size. A wall is an unlinked side of the point's own
    # sector or of a sector linked to it. The sample is the track
    # centerline. The rails sit about half a gauge closer to the wall than
    # the distance recorded here.
    # curves is a list of polylines. The default samples lines.Beziers.
    # sources[i] is "handmade" or "trackhammer" for that curve. A curve
    # with no source is handmade.
    #
    # A handmade point is left out of the stats when its nearest wall is
    # the map edge (the next column is outside the sector grid). Being
    # there is expected. Handmade track against an internal wall stays, and
    # so does every trackhammer point. An empty column inside the grid is
    # not the map edge. A point in no sector, including the dropped x = -6
    # column, is counted in missed and is not a clearance of 0.

    if curves is None:
        curves, sources = track_sample_curves()
    elif sources is None:
        sources = [lines.SOURCE_HANDMADE] * len(curves)

    size = float(cfg.get("sector_real_size"))
    distances = []
    located = []
    missed = []
    excluded = 0
    crossings = 0
    pairs = set()
    measured = 0
    measuring = tools.progress("Measuring walls", sum(len(curve) for curve in curves))

    for curve, source in zip(curves, sources):

        previous_id = None
        if source not in (lines.SOURCE_HANDMADE, lines.SOURCE_TRACKHAMMER):
            source = lines.SOURCE_HANDMADE

        for point in curve:
            measured += 1
            measuring(measured)

            sector_id = get_sector_id_at_position(point)
            if not sector_id:
                vmfpy.frog(point)
                missed.append(point)
                previous_id = None
                continue

            sector = Sectors[sector_id]
            candidates = [sector]
            for neighbor_id in sector["neighbors"]:
                if neighbor_id:
                    candidates.append(Sectors[neighbor_id])

            best = size
            best_kind = None
            best_side = None
            best_wall_sector = None
            px = point[0]
            py = point[1]
            for candidate in candidates:
                for slot, (start, end) in _unlinked_wall_segments(candidate):
                    dist = _point_segment_distance(px, py, start, end)
                    kind = _wall_class(candidate, slot)
                    if _prefer_wall(dist, kind, best, best_kind):
                        best = dist
                        best_kind = kind
                        best_side = _SLOT_NAME[slot]
                        best_wall_sector = candidate["id"]

            # Nearest wall is the map edge, and the rail was laid by hand.
            # The number would only say the author went to the border.
            if source == lines.SOURCE_HANDMADE and best_kind == "map-edge":
                excluded += 1
            else:
                if best_kind is None:
                    wall = "cap"
                    best_side = None
                    best_wall_sector = None
                else:
                    wall = best_kind
                distances.append(best)
                located.append(
                    (
                        best,
                        sector_id,
                        px,
                        py,
                        point[2],
                        source,
                        wall,
                        best_side,
                        best_wall_sector,
                    )
                )

            if previous_id and previous_id != sector_id:
                other = Sectors.get(previous_id)
                if other is not None and not sectors_share_a_wall(other, sector):
                    # Only a cardinal step can be a cut wall. A stack change
                    # or a diagonal jump is a different gap.
                    if (
                        _CARDINAL_SLOT.get(
                            (sector["x"] - other["x"], sector["y"] - other["y"])
                        )
                        is not None
                    ):
                        crossings += 1
                        pairs.add(tuple(sorted((previous_id, sector_id))))

            previous_id = sector_id

    measuring.finish()
    labels = _wall_bin_labels()
    if distances:
        values = np.array(distances, dtype=float)
        histogram = np.histogram(values, bins=list(WALL_BIN_EDGES) + [np.inf])[0]
        summary = {
            "min": float(values.min()),
            "p1": float(np.percentile(values, 1)),
            "p5": float(np.percentile(values, 5)),
            "median": float(np.median(values)),
            "mean": float(values.mean()),
            "max": float(values.max()),
            "under": int((values < WALL_COLLISION).sum()),
        }
    else:
        histogram = [0] * len(labels)
        summary = {
            "min": None,
            "p1": None,
            "p5": None,
            "median": None,
            "mean": None,
            "max": None,
            "under": 0,
        }

    located.sort()
    # Two curves often share an endpoint. Keep one row per place so the
    # list is places to visit in Hammer, not repeated samples.
    worst = []
    seen = set()
    for distance, sector_id, px, py, pz, source, wall, side, wall_sector in located:
        key = (sector_id, round(px), round(py), round(pz))
        if key in seen:
            continue
        seen.add(key)
        worst.append(
            {
                "distance": distance,
                "sector": sector_id,
                "x": px,
                "y": py,
                "z": pz,
                "source": source,
                "wall": wall,
                "wall_side": side,
                "wall_sector": wall_sector,
            }
        )
        if len(worst) == WALL_WORST:
            break

    return {
        "count": len(distances),
        "excluded": excluded,
        "missed": missed,
        "histogram": list(zip(labels, (int(count) for count in histogram))),
        "worst": worst,
        "crossings": crossings,
        "pairs": len(pairs),
        "crossing_pairs": sorted(pairs),
        "corkscrew_breaks": corkscrew_breaks,
        "corkscrew_errors": corkscrew_errors,
        **summary,
    }


def _print_clearance_omissions(stats):

    # Always printed. A zero here is a result, not a blank line to skip.
    tools.note(
        f"  excluded: {stats['excluded']} handmade points "
        f"whose nearest wall is the map edge"
    )
    tools.note(f"  outside every sector: {len(stats['missed'])}")
    for point in stats["missed"][:WALL_WORST]:
        tools.note(f"    {tools.format_vector(point)}")
    if len(stats["missed"]) > WALL_WORST:
        tools.note(f"    ... {len(stats['missed']) - WALL_WORST} more")


def _format_worst_wall(item):

    if item["wall"] == "cap":
        return "cap"
    return f"{item['wall']} {item['wall_side']} {item['wall_sector']}"


def report_wall_clearance(curves=None):

    # Printed after sectors are linked. Same numbers as check_wall_clearance.py.
    stats = measure_wall_clearance(curves)
    if stats["count"] == 0:
        tools.note("Wall clearance: no sampled track points")
        _print_clearance_omissions(stats)
        return stats

    tools.note("Wall clearance, track centerline " "(rails sit about half a gauge closer):")
    tools.note(
        f"  {stats['count']} points   "
        f"min {stats['min']:.0f}   p1 {stats['p1']:.0f}   "
        f"p5 {stats['p5']:.0f}   median {stats['median']:.0f}   "
        f"mean {stats['mean']:.1f}   max {stats['max']:.0f}"
    )
    tools.note(f"  under {WALL_COLLISION}: {stats['under']}")
    tools.note(
        f"  unlinked cardinal crossings: {stats['crossings']} "
        f"({stats['pairs']} sector pairs)"
    )
    for left_id, right_id in stats["crossing_pairs"][:WALL_WORST]:
        tools.note(f"    {left_id}  {right_id}")
    if stats["pairs"] > WALL_WORST:
        tools.note(f"    ... {stats['pairs'] - WALL_WORST} more pairs")
    tools.note(
        f"  corkscrew breaks: {stats['corkscrew_breaks']}   "
        f"errors: {stats['corkscrew_errors']}"
    )
    _print_clearance_omissions(stats)
    tools.note(
        "  histogram: "
        + " | ".join(f"{label} {count}" for label, count in stats["histogram"])
    )
    tools.note("  worst:")
    for item in stats["worst"]:
        tools.note(
            f"    {item['distance']:.1f}  {item['sector']}  "
            f"{item['source']}  {_format_worst_wall(item)} "
            f"{tools.format_vector((item['x'], item['y'], item['z']))}"
        )
    return stats


# Sky-wall brushes are 16 units thick, on the inside of the sector edge.
# Same thickness compile.py uses when it writes those brushes.
_WALL_BRUSH_THICKNESS = 16
_LOADING_GAUGE_SWITCH = (
    "stop_compile_when_sector_wall_brush_intersects_track_loading_gauge"
)
_LOADING_GAUGE_HEIGHT = "loading_gauge_height_above_the_rail_for_sector_wall_brushes"


def loading_gauge_envelope():

    # Lateral half-width is the same distance the fitter uses to keep a
    # rail off a sector edge. Depth below the rail is the floor margin.
    # Height above the rail is the loading-gauge headroom.
    return {
        "half_width": float(cfg.get("sector_minimum_track_to_edge_distance")),
        "depth": float(cfg.get("sector_minimum_track_depth")),
        "height": float(cfg.get(_LOADING_GAUGE_HEIGHT)),
    }


def _wall_brush_box(sector, slot, z0, z1):

    # Matches vmfpy.wall: 16 units on the inside of this sector's edge,
    # spanning the sector, from z0 to z1.
    size = cfg.get("sector_real_size")
    x0 = sector["x"] * size
    y0 = sector["y"] * size
    thick = _WALL_BRUSH_THICKNESS
    if slot == 0:
        xmin, xmax, ymin, ymax = x0, x0 + size, y0 + size - thick, y0 + size
    elif slot == 1:
        xmin, xmax, ymin, ymax = x0 + size - thick, x0 + size, y0, y0 + size
    elif slot == 2:
        xmin, xmax, ymin, ymax = x0, x0 + size, y0, y0 + thick
    else:
        xmin, xmax, ymin, ymax = x0, x0 + thick, y0, y0 + size
    return (xmin, xmax, ymin, ymax, min(z0, z1), max(z0, z1))


def sector_wall_brushes():

    # Same full and partial walls compile.create_scenery_block writes.
    # An unlinked side is a full wall from this sector's floor to its
    # ceiling. A linked side gets a lower partial wall when the neighbor
    # floor is higher, and an upper partial wall when the neighbor
    # ceiling is lower. A fully open link writes no wall.
    walls = []
    for sector in Sectors.values():
        real_floor = sector["floor"] * 16
        real_ceiling = sector["ceiling"] * 16
        for slot in range(4):
            other_id = neighbor_id(sector, slot)
            other = Sectors.get(other_id) if other_id else None
            if other is None:
                walls.append(
                    {
                        "sector": sector,
                        "other": None,
                        "slot": slot,
                        "kind": "full",
                        "box": _wall_brush_box(
                            sector, slot, real_floor, real_ceiling
                        ),
                    }
                )
                continue
            nearby_floor = other["floor"] * 16
            nearby_ceiling = other["ceiling"] * 16
            if nearby_floor > real_floor:
                walls.append(
                    {
                        "sector": sector,
                        "other": other,
                        "slot": slot,
                        "kind": "partial",
                        "box": _wall_brush_box(
                            sector, slot, real_floor, nearby_floor
                        ),
                    }
                )
            if nearby_ceiling < real_ceiling:
                walls.append(
                    {
                        "sector": sector,
                        "other": other,
                        "slot": slot,
                        "kind": "partial",
                        "box": _wall_brush_box(
                            sector, slot, nearby_ceiling, real_ceiling
                        ),
                    }
                )
    return walls


def _segment_hits_box(start, end, box):

    # Slab test. A degenerate segment is a point-in-box test.
    xmin, xmax, ymin, ymax, zmin, zmax = box
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dz = end[2] - start[2]
    t0 = 0.0
    t1 = 1.0
    for origin, delta, lo, hi in (
        (start[0], dx, xmin, xmax),
        (start[1], dy, ymin, ymax),
        (start[2], dz, zmin, zmax),
    ):
        if abs(delta) < 1e-12:
            if origin < lo or origin > hi:
                return False, None
            continue
        inv = 1.0 / delta
        enter = (lo - origin) * inv
        leave = (hi - origin) * inv
        if enter > leave:
            enter, leave = leave, enter
        if enter > t0:
            t0 = enter
        if leave < t1:
            t1 = leave
        if t0 > t1:
            return False, None
    hit_t = t0
    point = (
        start[0] + dx * hit_t,
        start[1] + dy * hit_t,
        start[2] + dz * hit_t,
    )
    return True, point


def _expand_wall_for_gauge(box, envelope):

    # Axis-aligned envelope, same X/Y expansion the sector fitter uses.
    # A rail hits the wall when the centerline hits this expanded box:
    # XY grown by the half-width, Z grown down by the headroom and up
    # by the floor depth.
    half = envelope["half_width"]
    depth = envelope["depth"]
    height = envelope["height"]
    xmin, xmax, ymin, ymax, zmin, zmax = box
    return (
        xmin - half,
        xmax + half,
        ymin - half,
        ymax + half,
        zmin - height,
        zmax + depth,
    )


def _sector_span_text(sector):

    if sector is None:
        return "none"
    return (
        f"{sector['id']} floor {sector['floor'] * 16} "
        f"ceiling {sector['ceiling'] * 16}"
    )


def _loading_gauge_cause(wall, point, envelope):

    sector = wall["sector"]
    other = wall["other"]
    rail_z = point[2]
    gauge_top = rail_z + envelope["height"]
    gauge_bottom = rail_z - envelope["depth"]
    if other is None:
        dx, dy = _SLOT_NUDGE[wall["slot"]]
        column = sector_lookup_grid.get(
            f"{sector['x'] + dx}x{sector['y'] + dy}", False
        )
        neighbor = None
        if column:
            containing = []
            for other_id in column:
                candidate = Sectors[other_id]
                if (
                    candidate["floor"] * 16 < rail_z
                    and candidate["ceiling"] * 16 > rail_z
                ):
                    containing.append(candidate)
            pool = containing or [Sectors[other_id] for other_id in column]
            neighbor = min(
                pool,
                key=lambda candidate: abs(candidate["floor"] - sector["floor"]),
            )
        if neighbor is not None:
            floor_gap = abs(sector["floor"] - neighbor["floor"]) * 16
            deep = (
                neighbor
                if neighbor["floor"] < sector["floor"]
                else sector
                if sector["floor"] < neighbor["floor"]
                else None
            )
            if (
                deep is not None
                and floor_gap > cfg.get("sector_connection_maximum_cliff")
            ):
                return (
                    "a ground hint merged sectors so a deep sector's "
                    "ceiling swallowed the track height, and the floor "
                    f"gap {floor_gap:.0f} is past "
                    "sector_connection_maximum_cliff so the sides stayed "
                    "a full wall",
                    "move or hide that ground hint",
                    neighbor,
                )
            return (
                "a full wall on an unlinked side cuts the loading gauge",
                "link the sectors, or move the track so the gauge clears the wall",
                neighbor,
            )
        return (
            "a full wall on an unlinked side cuts the loading gauge",
            "link the sectors, or move the track so the gauge clears the wall",
            None,
        )

    hole_bottom = max(sector["floor"], other["floor"]) * 16
    hole_top = min(sector["ceiling"], other["ceiling"]) * 16
    if gauge_top > hole_top + 1e-6:
        cause = (
            "the partial-wall hole is too low for the loading gauge "
            f"(hole top {hole_top:.0f}, gauge top {gauge_top:.0f})"
        )
    elif gauge_bottom < hole_bottom - 1e-6:
        cause = (
            "the partial-wall hole is too high for the loading gauge "
            f"(hole bottom {hole_bottom:.0f}, gauge bottom {gauge_bottom:.0f})"
        )
    else:
        cause = "the loading gauge clips a partial wall beside the hole"
    floor_gap = abs(sector["floor"] - other["floor"]) * 16
    if floor_gap > cfg.get("sector_connection_maximum_cliff"):
        cause += (
            "; a ground hint may have merged sectors so a deep sector's "
            "ceiling swallowed the track height"
        )
        fix = "move or hide that ground hint"
    else:
        fix = (
            "raise the lower ceiling, drop the higher floor, or move the "
            "track so the gauge fits the hole"
        )
    return cause, fix, other


def loading_gauge_wall_hits(curves=None):

    # Each track piece is a sampled polyline. The envelope is swept along
    # every segment and tested against the actual full and partial wall
    # brushes. A hole that still fits the gauge is not a hit.
    if curves is None:
        curves, _sources = track_sample_curves()
    envelope = loading_gauge_envelope()
    walls = sector_wall_brushes()
    hits = []
    seen = set()
    checking = tools.progress(
        "Checking gauge", sum(max(len(curve) - 1, 1) for curve in curves) or 0
    )
    checked = 0
    for curve in curves:
        if len(curve) == 1:
            segments = [(curve[0], curve[0])]
        else:
            segments = list(zip(curve, curve[1:]))
        for start, end in segments:
            checked += 1
            checking(checked)
            start = (float(start[0]), float(start[1]), float(start[2]))
            end = (float(end[0]), float(end[1]), float(end[2]))
            for wall in walls:
                expanded = _expand_wall_for_gauge(wall["box"], envelope)
                hit, point = _segment_hits_box(start, end, expanded)
                if not hit:
                    continue
                cause, fix, other = _loading_gauge_cause(wall, point, envelope)
                other_id = other["id"] if other is not None else None
                pair = tuple(sorted(id_ for id_ in (wall["sector"]["id"], other_id) if id_))
                key = (
                    int(round(point[0])),
                    int(round(point[1])),
                    int(round(point[2])),
                    pair,
                    wall["kind"],
                )
                if key in seen:
                    continue
                seen.add(key)
                hits.append(
                    {
                        "point": point,
                        "sector": wall["sector"],
                        "other": other if other is not None else wall["other"],
                        "kind": wall["kind"],
                        "cause": cause,
                        "fix": fix,
                    }
                )
    checking.finish()
    hits.sort(key=lambda item: (item["point"][0], item["point"][1], item["point"][2]))
    return hits


def _format_loading_gauge_hit(hit):

    point = tools.format_vector(hit["point"])
    left = _sector_span_text(hit["sector"])
    right = _sector_span_text(hit["other"])
    return (
        f"{point}  {left}  {right}  {hit['kind']} wall  "
        f"{hit['cause']}. Fix: {hit['fix']}."
    )


def stop_if_wall_cuts_loading_gauge(curves=None):

    # Near misses that do not intersect the envelope stay with
    # report_wall_clearance. This stop is only a brush that cuts the gauge.
    if not cfg.get(_LOADING_GAUGE_SWITCH):
        tools.result("off")
        return []
    hits = loading_gauge_wall_hits(curves)
    if not hits:
        tools.result("clear")
        return []
    tools.warning(
        "A sector wall brush cuts the track loading gauge. "
        "Compile stopped before the VMF write.",
        (),
    )
    tools.details(
        f"Loading gauge blocked ({len(hits)}):",
        [_format_loading_gauge_hit(hit) for hit in hits],
    )
    raise SystemExit(1)


def get_expanded_points(startpoints, offset):
    expanded_points = []

    for x, y, z in startpoints:
        for dx in [-offset, offset]:
            for dy in [-offset, offset]:
                expanded_points.append([x + dx, y + dy, z])

    return startpoints + expanded_points


def sort_points_to_sector_grid_buckets(points, sectors_per_map):

    sector_height_buckets = {}

    for point in points:

        sector_x, sector_y = convert_real_to_sector_xy(point)

        if abs(sector_x + 0.5) > (sectors_per_map / 2):
            continue

        if abs(sector_y + 0.5) > (sectors_per_map / 2):
            continue

        sector_lookup = f"{sector_x}x{sector_y}"

        sector_height_buckets.setdefault(sector_lookup, []).append(
            ((sector_x, sector_y), -point[2])
        )

    # One stable sort per column. heuristic_inserter walked the bucket for
    # every point (higher -z first, ties left in arrival order). sort is
    # stable, so equal heights stay in that same order.
    for bucket in sector_height_buckets.values():
        bucket.sort(key=lambda item: item[1], reverse=True)

    return sector_height_buckets


def _column_bounds_from_point(point):

    # Floor sits sector_minimum_track_depth below the opening height, then
    # the ceiling starts one sector_minimum_height above that floor. Both
    # snap down onto sector_snap_grid.
    sector_minimum_height = cfg.get("sector_minimum_height")
    sector_minimum_track_depth = cfg.get("sector_minimum_track_depth")
    sector_snap_grid = cfg.get("sector_snap_grid")
    floor = tools.downtomult(
        point - sector_minimum_track_depth,
        sector_snap_grid,
    )
    ceiling = tools.downtomult(floor + sector_minimum_height, sector_snap_grid)
    return floor, ceiling


def stack_column_from_heights(sector_x, sector_y, point_heights):

    # One column, bottom to top. point_heights are the opening heights
    # (track samples for a fitted column, neighbor floors plus track depth
    # for a scenery column). A later height starts a new sector only when
    # it clears the current ceiling by the track depth and the gap from the
    # previous sample is past sector_minimum_height. The lower sector's
    # ceiling is then capped about two snap steps below the next floor, and
    # never taller than sector_maximum_height above its own minimum ceiling.
    # The top sector extends by sector_maximum_height as usual.
    if not point_heights:
        return

    heights = sorted(point_heights)
    sector_minimum_height = cfg.get("sector_minimum_height")
    sector_maximum_height = cfg.get("sector_maximum_height")
    sector_minimum_track_depth = cfg.get("sector_minimum_track_depth")
    sector_snap_grid = cfg.get("sector_snap_grid")

    current_floor_height, current_ceiling_height = _column_bounds_from_point(heights[0])

    for index in range(1, len(heights)):
        next_point_height = heights[index]

        if next_point_height <= (current_ceiling_height + sector_minimum_track_depth):
            continue
        prev_height = heights[index - 1]

        gap = next_point_height - prev_height

        if gap > sector_minimum_height:

            under_next_sector_floor = math.floor(
                ((next_point_height - sector_minimum_track_depth))
                - sector_snap_grid * 2
            )
            maximum_height_from_current_floor = (
                current_ceiling_height + sector_maximum_height
            )

            cap_height = tools.downtomult(
                min(under_next_sector_floor, maximum_height_from_current_floor),
                sector_snap_grid,
            )

            new_sector(
                sector_x,
                sector_y,
                current_floor_height,
                cap_height,
            )

            current_floor_height, current_ceiling_height = _column_bounds_from_point(
                next_point_height
            )

    new_sector(
        sector_x,
        sector_y,
        current_floor_height,
        tools.downtomult(
            current_ceiling_height + sector_maximum_height, sector_snap_grid
        ),
    )


def _track_piece_scale(entity):

    raw = entity.get("uniformscale")
    if raw is None or raw == "":
        raw = entity.get("modelscale")
    if raw is None or raw == "":
        return 1.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 1.0


def _world_aabb_corners(box):

    corners = []
    for x in (box[0], box[3]):
        for y in (box[1], box[4]):
            for z in (box[2], box[5]):
                corners.append([x, y, z])
    return corners


def _aabb_column_points(box):
    """One point in each sector column the world box overlaps.

    The eight corners land in the corner columns. A box wider than one
    sector also covers columns those corners miss, including the middle
    of a large curve. Each point sits inside both the box and the column,
    at the box floor and the box ceiling.
    """

    size = cfg.get("sector_real_size")
    if size <= 0:
        return []
    # A face that sits on a sector line belongs to the column below it.
    # Nudge the far edge back so a box that only touches the line does
    # not claim the next column.
    x0 = math.floor(box[0] / size)
    y0 = math.floor(box[1] / size)
    x1 = math.floor((box[3] - 1e-6) / size) if box[3] > box[0] else x0
    y1 = math.floor((box[4] - 1e-6) / size) if box[4] > box[1] else y0
    points = []
    for sector_x in range(x0, x1 + 1):
        for sector_y in range(y0, y1 + 1):
            x = min(max(box[0], sector_x * size + size * 0.5), box[3])
            y = min(max(box[1], sector_y * size + size * 0.5), box[4])
            points.append([x, y, box[2]])
            points.append([x, y, box[5]])
    return points


def track_piece_bounding_box_corners():
    """Fit points from each placed track piece's world bounding box.

    The local studio box comes from ``model_bounds``. The placed, rotated
    piece is wrapped in a world axis-aligned box. The eight corners of
    that box are added, and so is one point in every sector column the
    box overlaps, because a large box's corners miss the columns between
    them. A model that cannot be opened adds nothing, so that piece still
    fits from the centerline alone.
    """

    from railmancer import model_bounds

    overrides = {}
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    try:
        overrides = model_bounds.load_override_file(config_path)
    except (OSError, ValueError):
        overrides = {}
    index = model_bounds.ModelIndex(
        mounts=model_bounds.mounts_from_settings(),
        cache_path=model_bounds.default_cache_path(),
        overrides=overrides,
    )
    corners = []
    opened = 0
    total = 0
    try:
        for entity in vmfpy.Entities:
            if not isinstance(entity, dict):
                continue
            model = entity.get("mdl") or ""
            if "trakpak3_rsg" not in model.replace("\\", "/"):
                continue
            origin = entity.get("pos")
            angles = entity.get("ang")
            if origin is None or angles is None:
                continue
            total += 1
            bounds = index.bounds_for(model)
            if bounds is None:
                continue
            opened += 1
            world = model_bounds.world_aabb(
                bounds.aabb, origin, angles, _track_piece_scale(entity)
            )
            corners.extend(_world_aabb_corners(world))
            corners.extend(_aabb_column_points(world))
    finally:
        index.save()
    print(f"Track piece bounding boxes: {opened} of {total} pieces")
    return corners


def build_fit():

    # Takes all points, makes buckets representing new possible sectors, expands and creates sectors as needed.

    sectors_per_map = cfg.get("sectors_per_map")
    sector_minimum_track_to_edge_distance = cfg.get(
        "sector_minimum_track_to_edge_distance"
    )

    points = get_expanded_points(
        lines.get_all_track_points(), sector_minimum_track_to_edge_distance
    )
    if cfg.get("sector_fit_include_each_track_piece_bounding_box_eight_corners"):
        points = points + track_piece_bounding_box_corners()

    sector_height_buckets = sort_points_to_sector_grid_buckets(points, sectors_per_map)
    fitted = list(sector_height_buckets.values())
    fitting = tools.progress("Fitting", len(fitted))

    for fit_index, this_sector_heights_sorted in enumerate(fitted, 1):

        sector_x = this_sector_heights_sorted[0][0][0]
        sector_y = this_sector_heights_sorted[0][0][1]
        stack_column_from_heights(
            sector_x,
            sector_y,
            [-item[1] for item in this_sector_heights_sorted],
        )
        fitting(fit_index)

    fitting.finish()


def _grid_column_indexes():

    # Same window as sort_points_to_sector_grid_buckets.
    sectors_per_map = cfg.get("sectors_per_map")
    limit = int(sectors_per_map)
    half = sectors_per_map / 2
    return [index for index in range(-limit - 1, limit + 2) if abs(index + 0.5) <= half]


def _occupied_columns():

    occupied = set()
    for key, sector_ids in sector_lookup_grid.items():
        if not sector_ids:
            continue
        x_text, y_text = key.split("x")
        occupied.add((int(x_text), int(y_text)))
    return occupied


def _column_sectors(x, y):

    found = []
    for sector_id in sector_lookup_grid.get(f"{x}x{y}", ()):
        sector = Sectors.get(sector_id)
        if sector:
            found.append(sector)
    return found


def _manhattan_to_occupied(x, y, occupied):

    best = None
    for ox, oy in occupied:
        dist = abs(x - ox) + abs(y - oy)
        if best is None or dist < best:
            best = dist
    return best


def _orthogonal_occupied_count(x, y, occupied):

    count = 0
    for dx, dy in _SLOT_NUDGE:
        if (x + dx, y + dy) in occupied:
            count += 1
    return count


def _height_source_columns(x, y, occupied):

    # Prefer the originally fitted orthogonal neighbors. A Manhattan fill
    # past 1 can land on a column whose four sides are still empty; those
    # take heights from the nearest fitted columns instead.
    neighbors = [
        (x + dx, y + dy) for dx, dy in _SLOT_NUDGE if (x + dx, y + dy) in occupied
    ]
    if neighbors:
        return neighbors

    best = _manhattan_to_occupied(x, y, occupied)
    if best is None:
        return []
    return [(ox, oy) for ox, oy in occupied if abs(x - ox) + abs(y - oy) == best]


def _elevation_bands(source_sectors):

    # Group by floor, not by whether two sectors can share a wall. A tall
    # neighbor can overlap both layers of a stack; those layers are still
    # two elevation bands, and the filled column gets one sector for each.
    ordered = sorted(
        source_sectors, key=lambda sector: (sector["floor"], sector["ceiling"])
    )
    limit = cfg.get("sector_minimum_height")
    bands = []
    for sector in ordered:
        placed = False
        for band in bands:
            if any(
                abs(sector["floor"] - other["floor"]) * 16 <= limit for other in band
            ):
                band.append(sector)
                placed = True
                break
        if not placed:
            bands.append([sector])
    return bands


def _fitted_sectors_by_column(fitted_sectors):

    by_column = {}
    for sector in fitted_sectors:
        by_column.setdefault((sector["x"], sector["y"]), []).append(sector)
    return by_column


def _sector_in_band(sector, band):

    limit = cfg.get("sector_minimum_height")
    return any(
        abs(sector["floor"] - other["floor"]) * 16 <= limit for other in band
    )


def _columns_at_band(band, fitted_sectors):

    occupied = set()
    for sector in fitted_sectors:
        if _sector_in_band(sector, band):
            occupied.add((sector["x"], sector["y"]))
    return occupied


def _tight_elevation_bands(source_sectors):

    # Occupied columns use a tighter grouping than _elevation_bands. A
    # chain of floors can otherwise glue a lower neighbor onto a sector
    # this column already has, and the free space under that sector is
    # skipped. A sector joins the current band only while its floor stays
    # within sector_minimum_height of that band's lowest floor.
    ordered = sorted(
        source_sectors, key=lambda sector: (sector["floor"], sector["ceiling"])
    )
    limit = cfg.get("sector_minimum_height")
    bands = []
    for sector in ordered:
        if (
            bands
            and abs(sector["floor"] - bands[-1][0]["floor"]) * 16 <= limit
        ):
            bands[-1].append(sector)
        else:
            bands.append([sector])
    return bands


def _columns_near_floor(floor, fitted_sectors):

    limit = cfg.get("sector_minimum_height")
    occupied = set()
    for sector in fitted_sectors:
        if abs(sector["floor"] - floor) * 16 <= limit:
            occupied.add((sector["x"], sector["y"]))
    return occupied


def _source_pool_columns(x, y, fitted_columns, manhattan, neighbors_needed):

    # Columns whose fitted sectors can seed a band here. Manhattan looks
    # out to its own radius. The neighbor knob only needs the four sides.
    pool = set()
    for ox, oy in fitted_columns:
        dist = abs(x - ox) + abs(y - oy)
        if dist == 0:
            continue
        if manhattan > 0 and dist <= manhattan:
            pool.add((ox, oy))
        if neighbors_needed > 0 and dist == 1:
            pool.add((ox, oy))
    return pool


def _band_source_sectors(x, y, band, occupied_level, fitted_by_column):

    source = []
    for sx, sy in _height_source_columns(x, y, occupied_level):
        for sector in fitted_by_column.get((sx, sy), ()):
            if _sector_in_band(sector, band):
                source.append(sector)
    return source


def _opening_height_for_band(band):

    track_depth = cfg.get("sector_minimum_track_depth")
    floor_real = min(sector["floor"] for sector in band) * 16
    return floor_real + track_depth


def _qualifying_bands_for_column(
    x, y, fitted_sectors, fitted_by_column, manhattan, neighbors_needed
):

    # One elevation band at a time. Occupancy is the originally fitted
    # sectors at that level, so a column that already holds a higher stack
    # can still fill a free band beside a lower neighbor.
    fitted_columns = set(fitted_by_column)
    pool = _source_pool_columns(
        x, y, fitted_columns, manhattan, neighbors_needed
    )
    source = []
    for column in pool:
        source.extend(fitted_by_column.get(column, ()))
    if not source:
        return []

    occupied_here = (x, y) in fitted_by_column
    bands = (
        _tight_elevation_bands(source) if occupied_here else _elevation_bands(source)
    )
    qualifying = []
    for band in bands:
        band_floor = min(sector["floor"] for sector in band)
        if occupied_here:
            occupied_level = _columns_near_floor(band_floor, fitted_sectors)
        else:
            occupied_level = _columns_at_band(band, fitted_sectors)
        if (x, y) in occupied_level:
            continue
        dist = _manhattan_to_occupied(x, y, occupied_level)
        near = manhattan > 0 and dist is not None and dist <= manhattan
        ringed = (
            neighbors_needed > 0
            and _orthogonal_occupied_count(x, y, occupied_level) >= neighbors_needed
        )
        if not (near or ringed):
            continue
        band_sources = _band_source_sectors(
            x, y, band, occupied_level, fitted_by_column
        )
        if not band_sources:
            continue
        qualifying.append(band_sources)
    qualifying.sort(key=lambda band: min(sector["floor"] for sector in band))
    return qualifying


def _stack_gap():

    return cfg.get("sector_snap_grid") * 2


def _snap_up(value, grid):

    return int(math.ceil(value / grid) * grid)


def _column_blocked_ranges(x, y):

    blocked = []
    for sector in _column_sectors(x, y):
        z0 = sector["floor"] * 16
        z1 = sector["ceiling"] * 16
        if z1 < z0:
            z0, z1 = z1, z0
        blocked.append((z0, z1))
    blocked.sort()
    return blocked


def _fit_bounds_into_column(x, y, floor, ceiling):

    # Keep the proposed floor when it already sits in free space, so the
    # new sector can share the neighbor's floor and link. If that floor is
    # blocked, rise to the free band and drop the ceiling under whatever
    # sector sits above. Stay on the snap grid and keep the stack gap.
    snap = cfg.get("sector_snap_grid")
    gap = _stack_gap()
    minimum = cfg.get("sector_minimum_height")
    changed = True
    while changed:
        changed = False
        for z0, z1 in _column_blocked_ranges(x, y):
            if not (floor < z1 + gap and ceiling > z0 - gap):
                continue
            if floor < z1 + gap and floor >= z0 - gap:
                raised = _snap_up(z1 + gap, snap)
                if raised != floor:
                    floor = raised
                    changed = True
            if ceiling > z0 - gap and floor < z0:
                lowered = tools.downtomult(z0 - gap, snap)
                if lowered < ceiling:
                    ceiling = lowered
                    changed = True
        if ceiling - floor < minimum:
            return None
    return floor, ceiling


def _bounds_for_band(band, next_floor):

    # Same floor, split, and cap as stack_column_from_heights, for one band.
    opening = _opening_height_for_band(band)
    floor, min_ceiling = _column_bounds_from_point(opening)
    sector_maximum_height = cfg.get("sector_maximum_height")
    snap = cfg.get("sector_snap_grid")
    if next_floor is None:
        ceiling = tools.downtomult(min_ceiling + sector_maximum_height, snap)
        return floor, ceiling

    under_next = math.floor(next_floor - snap * 2)
    maximum_from_floor = min_ceiling + sector_maximum_height
    ceiling = tools.downtomult(min(under_next, maximum_from_floor), snap)
    return floor, ceiling


def _candidate_links_to_sources(candidate, sources):

    adjacent = [
        source
        for source in sources
        if abs(source["x"] - candidate["x"]) + abs(source["y"] - candidate["y"]) == 1
    ]
    targets = adjacent or sources
    return any(sectors_are_connected(candidate, source) for source in targets)


def _would_steal_fitted_link(candidate, fitted_ids):

    # link() gives each side to the connectable neighbor whose floor is
    # closest. A scenery sector must not take a side that already belongs
    # to a fitted sector in this column.
    for dx, dy in _SLOT_NUDGE:
        nx = candidate["x"] + dx
        ny = candidate["y"] + dy
        for other in _column_sectors(nx, ny):
            if other["id"] not in fitted_ids:
                continue
            if not sectors_are_connected(other, candidate):
                continue
            best_key = None
            for existing in _column_sectors(candidate["x"], candidate["y"]):
                if existing["id"] == candidate["id"]:
                    continue
                if existing["id"] not in fitted_ids:
                    continue
                if not sectors_are_connected(other, existing):
                    continue
                key = (
                    abs(other["floor"] - existing["floor"]),
                    -_vertical_overlap(other, existing),
                )
                if best_key is None or key < best_key:
                    best_key = key
            if best_key is None:
                continue
            new_key = (
                abs(other["floor"] - candidate["floor"]),
                -_vertical_overlap(other, candidate),
            )
            if new_key < best_key:
                return True
    return False


def _overlaps_other_in_column(sector):

    gap = _stack_gap()
    floor = sector["floor"] * 16
    ceiling = sector["ceiling"] * 16
    for other in _column_sectors(sector["x"], sector["y"]):
        if other["id"] == sector["id"]:
            continue
        other_floor = other["floor"] * 16
        other_ceiling = other["ceiling"] * 16
        if floor < other_ceiling + gap and other_floor < ceiling + gap:
            return True
    return False


def _try_add_scenery_sector(x, y, floor, ceiling, sources, fitted_ids):

    fitted = _fit_bounds_into_column(x, y, floor, ceiling)
    if fitted is None:
        return None
    floor, ceiling = fitted
    before = set(Sectors)
    new_sector(x, y, floor, ceiling)
    created = set(Sectors) - before
    if not created:
        return None
    sector_id = created.pop()
    sector = Sectors[sector_id]
    if _overlaps_other_in_column(sector):
        _remove_sector(sector_id)
        return None
    if not _candidate_links_to_sources(sector, sources):
        _remove_sector(sector_id)
        return None
    if _would_steal_fitted_link(sector, fitted_ids):
        _remove_sector(sector_id)
        return None
    return sector_id


def _spawn_box_for_fill(spawn_box):

    if spawn_box is not None:
        return spawn_box
    from railmancer import build_sheds, vmfpy

    text = ""
    if vmfpy.base_map is not None and vmfpy.base_map.text:
        text = vmfpy.base_map.text
    if not text:
        return None
    return build_sheds.spawn_box_from_text(text, cfg.get("sector_real_size"))


def _column_hits_spawn(x, y, spawn_box):

    if spawn_box is None:
        return False
    size = cfg.get("sector_real_size")
    x0 = x * size
    y0 = y * size
    return (
        x0 < spawn_box[1]
        and spawn_box[0] < x0 + size
        and y0 < spawn_box[3]
        and spawn_box[2] < y0 + size
    )


def _sector_hits_spawn_height(sector, spawn_box):

    floor = sector["floor"] * 16
    ceiling = sector["ceiling"] * 16
    if ceiling < floor:
        floor, ceiling = ceiling, floor
    return floor < spawn_box[5] and spawn_box[4] < ceiling


def _remove_sector(sector_id):

    sector = Sectors.pop(sector_id, None)
    scenery_sector_ids.discard(sector_id)
    if not sector:
        return
    key = f"{sector['x']}x{sector['y']}"
    remaining = [item for item in sector_lookup_grid.get(key, ()) if item != sector_id]
    if remaining:
        sector_lookup_grid[key] = remaining
    elif key in sector_lookup_grid:
        del sector_lookup_grid[key]


def fill_scenery(spawn_box=None):

    # After fit, before link. Free vertical space beside fitted sectors
    # fills when either knob qualifies that level. Occupancy is the
    # originally fitted sectors only, in one pass. Both knobs at 0 leave
    # the sector map unchanged. Existing sectors are never moved.
    manhattan = int(cfg.get("sector_scenery_manhattan"))
    neighbors_needed = int(cfg.get("sector_scenery_neighbors"))
    if manhattan <= 0 and neighbors_needed <= 0:
        tools.result("skipped")
        return 0

    occupied = _occupied_columns()
    if not occupied:
        tools.result("skipped")
        return 0

    fitted_ids = set(Sectors)
    fitted_sectors = list(Sectors.values())
    fitted_by_column = _fitted_sectors_by_column(fitted_sectors)

    spawn_box = _spawn_box_for_fill(spawn_box)
    columns = _grid_column_indexes()
    to_fill = []
    for x in columns:
        for y in columns:
            bands = _qualifying_bands_for_column(
                x,
                y,
                fitted_sectors,
                fitted_by_column,
                manhattan,
                neighbors_needed,
            )
            if bands:
                to_fill.append((x, y, bands))

    added = 0
    filling = tools.progress("Filling scenery", len(to_fill))
    for fill_index, (x, y, bands) in enumerate(to_fill, 1):
        filling(fill_index)
        hits_spawn = _column_hits_spawn(x, y, spawn_box)
        created = []
        if not sector_lookup_grid.get(f"{x}x{y}"):
            heights = [_opening_height_for_band(band) for band in bands]
            before = set(Sectors)
            stack_column_from_heights(x, y, heights)
            created = list(set(Sectors) - before)
        else:
            for index, band in enumerate(bands):
                next_floor = None
                if index + 1 < len(bands):
                    next_floor = min(
                        sector["floor"] for sector in bands[index + 1]
                    ) * 16
                floor, ceiling = _bounds_for_band(band, next_floor)
                sector_id = _try_add_scenery_sector(
                    x, y, floor, ceiling, band, fitted_ids
                )
                if sector_id:
                    created.append(sector_id)
        for sector_id in created:
            sector = Sectors.get(sector_id)
            if not sector:
                continue
            if hits_spawn and _sector_hits_spawn_height(sector, spawn_box):
                _remove_sector(sector_id)
                continue
            sector["scenery"] = True
            scenery_sector_ids.add(sector_id)
            added += 1
    filling.finish()

    tools.result(f"added {added}")
    return added


def drop_unlinked_scenery():

    # A scenery sector with no linked neighbor has no track heights and
    # becomes a flat plateau. Drop those after link(), then link again so
    # remaining neighbor lists stay consistent.
    if not scenery_sector_ids:
        return 0

    dropped = 0
    changed = True
    while changed:
        changed = False
        for sector_id in list(scenery_sector_ids):
            sector = Sectors.get(sector_id)
            if not sector:
                scenery_sector_ids.discard(sector_id)
                continue
            if any(neighbor_id(sector, slot) for slot in range(4)):
                continue
            _remove_sector(sector_id)
            dropped += 1
            changed = True
        if changed:
            for sector in Sectors.values():
                sector["neighbors"] = []
            link()

    if dropped:
        tools.result(f"dropped {dropped} unlinked scenery")
    return dropped


def get_all():
    return Sectors


def build_kdtree_for_sector(sector_data):
    """
    Builds and caches a KDTree (on x, y only) for the 'points' in a sector.
    Attaches it to sector['kdtree'] and sector['kdtree_data'] for lookup.
    """
    if "points" not in sector_data or not sector_data["points"]:
        sector_data["kdtree"] = None
        sector_data["kdtree_data"] = None
        return

    # Build 2D KDTree using x, y only
    points = sector_data["points"]
    xy_coords = [(p[0], p[1]) for p in points]
    tree = KDTree(xy_coords)

    sector_data["kdtree"] = tree
    sector_data["kdtree_data"] = points  # Keep original points to reference index


def assign_points_to_sectors():

    # gives each sector an internal lookup of points in itself + neighbors in a plus-sign shape (connected ones only)
    from collections import defaultdict

    # Step 1: Map points to their specific sector via floor/ceiling lookup
    sector_point_map = defaultdict(list)

    points = lines.get_all_track_points()

    for point in points:
        sector_id = get_sector_id_at_position(point)
        if not sector_id:
            continue  # Shouldn't happen, but safety first
        sector_point_map[sector_id].append(point)

    # Step 2: For each sector, gather its own and neighbor points
    assigning = tools.progress("Assigning points", len(Sectors))
    for assign_index, (sector_id, sector_data) in enumerate(Sectors.items(), 1):
        all_points = list(sector_point_map.get(sector_id, []))

        for neighbor_id in sector_data.get("neighbors", []):
            if neighbor_id and isinstance(neighbor_id, str):
                all_points.extend(sector_point_map.get(neighbor_id, []))

        if not all_points:
            all_points = np.empty((0, 3))

        sector_data["points"] = lines.get_terrain_points_from_sample(all_points)

        build_kdtree_for_sector(sector_data)
        assigning(assign_index)

    assigning.finish()


def get(sector_id, default=None):
    return Sectors.get(sector_id, default)


def _diagonal_neighbor_id(sector_data, dx, dy):

    # The diagonal sector is "go sideways, then forward" or the other order.
    # A corkscrew can make those two walks disagree; either linked walk is a
    # real sector touching this corner. A sector in that column with no
    # linked path is not a connection.
    h_slot = 1 if dx > 0 else 3
    v_slot = 0 if dy > 0 else 2
    want_x = sector_data["x"] + dx
    want_y = sector_data["y"] + dy

    for first, second in ((h_slot, v_slot), (v_slot, h_slot)):

        side_id = neighbor_id(sector_data, first)
        if not isinstance(side_id, str):
            continue

        side = Sectors.get(side_id)
        if not side:
            continue

        diag = neighbor_id(side, second)
        if not (diag and isinstance(diag, str) and diag in Sectors):
            continue
        found = Sectors[diag]
        if found["x"] == want_x and found["y"] == want_y:
            return diag

    return None


def record_diagonal_corners():

    # Four orthogonal slots stay the wall and shared-edge record. This
    # second list is only the corner: the linked diagonal sector, or False
    # when that corner is open. Either L-walk is enough.
    for sector_data in Sectors.values():
        sector_data["diagonal_corners"] = [
            _diagonal_neighbor_id(sector_data, dx, dy) or False
            for dx, dy in _DIAGONAL_STEPS
        ]


def diagonal_corner_id(sector_data, dx, dy):

    # Prefer the record written by link(). Tests that set neighbors by
    # hand skip that write, so the same walk fills in on demand.
    slot = _DIAGONAL_SLOT.get((dx, dy))
    if slot is None:
        return False
    stored = sector_data.get("diagonal_corners") or []
    if slot < len(stored):
        found = stored[slot]
        return found if found else False
    found = _diagonal_neighbor_id(sector_data, dx, dy)
    return found if found else False


def diagonal_corner_connected(sector_data, dx, dy):

    return bool(diagonal_corner_id(sector_data, dx, dy))


def _remember_corner(slots, sector_data, dx, dy, grid_name):

    grid = sector_data["grid"].get(grid_name)
    if not grid:
        return
    size = len(grid)
    x = size - 1 if dx > 0 else 0
    y = size - 1 if dy > 0 else 0
    slots.append((grid, x, y))


def _alias_slots(slots, mode):

    # Point every slot at one list, after writing the merged value into it.
    # Replacing the list (not just the value) is what makes a diagonal corner
    # the same vertex as the three edge-neighbors. Later blurs write [0] and
    # the alias keeps holding.
    if len(slots) < 2:
        return

    values = [grid[x][y][0] for grid, x, y in slots]
    if mode == "highest":
        merged = max(values)
    elif mode == "lowest":
        merged = min(values)
    else:
        merged = sum(values) / len(values)

    grid0, x0, y0 = slots[0]
    grid0[x0][y0][0] = merged
    canonical = grid0[x0][y0]
    for grid, x, y in slots[1:]:
        grid[x][y] = canonical


def share_diagonal_corners(specs=None):

    # N/E/S/W edge merges already alias the corners of sectors that share an
    # edge. The sector that only touches at the corner still has its own list,
    # and that unmatched vertex is the exposed displacement corner. Gather
    # every sector that meets at the point and alias them.

    if specs is None:
        specs = (
            ("minmap", "highest"),
            ("maxmap", "lowest"),
            ("height", "highest"),
        )
    seen = set()

    for sector_data in Sectors.values():

        for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):

            diag_id = diagonal_corner_id(sector_data, dx, dy)
            if not diag_id:
                continue

            pair = (sector_data["id"], diag_id)
            if pair[0] > pair[1]:
                pair = (pair[1], pair[0])
            if pair in seen:
                continue
            seen.add(pair)

            diag = Sectors[diag_id]

            for grid_name, mode in specs:

                slots = []
                _remember_corner(slots, sector_data, dx, dy, grid_name)
                _remember_corner(slots, diag, -dx, -dy, grid_name)

                h_slot = 1 if dx > 0 else 3
                v_slot = 0 if dy > 0 else 2
                side_h = neighbor_id(sector_data, h_slot)
                side_v = neighbor_id(sector_data, v_slot)
                if isinstance(side_h, str) and side_h in Sectors:
                    _remember_corner(slots, Sectors[side_h], -dx, dy, grid_name)
                if isinstance(side_v, str) and side_v in Sectors:
                    _remember_corner(slots, Sectors[side_v], dx, -dy, grid_name)

                _alias_slots(slots, mode)


# Floor, ceiling, and the height field. merge_edges aliases these. The basin
# passes its own working grids through merge_grids so a river can cross a
# linked wall without a second copy of this loop.
_HEIGHT_GRIDS = (
    ("minmap", "highest"),
    ("maxmap", "lowest"),
    ("height", "highest"),
)


def merge_grids(specs):

    # Bind each named grid along linked edges, then the diagonal corner.
    # "highest" / "lowest" / "even" is only the first combine. Afterwards
    # both sectors hold the same one-element list, and overwrite_grid writes
    # the value in place so the alias keeps holding.

    merging = tools.progress("Merging edges", len(Sectors))
    for merge_index, sector_data in enumerate(Sectors.values(), 1):
        merging(merge_index)

        for grid_name, mode in specs:
            grid = sector_data["grid"].get(grid_name)

            if grid is None:
                continue

            size = len(grid)

            for dir_key, idx in {"N": 0, "E": 1, "S": 2, "W": 3}.items():
                other_id = neighbor_id(sector_data, idx)
                if not isinstance(other_id, str):
                    continue

                neighbor = Sectors.get(other_id)
                if not neighbor:
                    continue

                neighbor_grid = neighbor["grid"].get(grid_name)

                if neighbor_grid is None:
                    continue

                l = [0]
                hook = ()
                if dir_key == "N":
                    hook = (l, [0], l, [-1])

                elif dir_key == "E":
                    hook = ([0], l, [-1], l)

                elif dir_key == "S":
                    hook = (l, [-1], l, [0])

                else:  # dir_key == "W":
                    hook = ([-1], l, [0], l)

                # Second index 0 is south, -1 is north. First index 0 is west.

                for x in range(size):

                    l[0] = x

                    A = neighbor_grid[hook[0][0]][hook[1][0]][0]
                    B = grid[hook[2][0]][hook[3][0]][0]

                    if mode == "highest":
                        C = max(A, B)

                    elif mode == "lowest":
                        C = min(A, B)

                    elif mode == "even":
                        C = (A + B) / 2

                    grid[hook[2][0]][hook[3][0]][0] = C
                    neighbor_grid[hook[0][0]][hook[1][0]] = grid[hook[2][0]][hook[3][0]]

    merging.finish()
    share_diagonal_corners(specs)


def merge_edges():

    # Alias floor, ceiling, and height across linked walls.
    merge_grids(_HEIGHT_GRIDS)


def apply_algorithm_to_grid(oldgrid, algorithm, adjust):
    # applies an algorithm input to each square in a grid

    gridsize = len(oldgrid)
    new_grid = tools.blank_list_grid(2, gridsize, 0)

    for y in range(gridsize):
        for x in range(gridsize):
            results = get_nearby_gridsquare_data(x, y, oldgrid, gridsize)
            new_grid[y][x][0] = algorithm(oldgrid[y][x][0], results, adjust)

    return new_grid


def overwrite_grid(oldgrid, newgrid):
    # Takes data from newgrid and carefully replaces data in oldgrid without disturbing the pass-by-reference

    gridsize = len(oldgrid)

    for y in range(gridsize):
        for x in range(gridsize):
            oldgrid[y][x][0] = newgrid[y][x][0]


def get_nearby_gridsquare_data(x, y, grid, gridsize):

    # Gets a 3x3 grid of samples from nearby entries in the grid, excluding empty boxes.
    output = []

    for dy in [-1, 0, 1]:
        for dx in [-1, 0, 1]:
            ny = y + dy
            nx = x + dx
            if 0 <= ny < gridsize and 0 <= nx < gridsize:
                output += [grid[ny][nx][0]]

    return output


def blur_grid(grid_name, iterations, algorithm):

    # has to be in this order so changes propagate between sectors (they share edges)
    for _ in range(iterations):

        for sector_data in Sectors.values():

            grid = sector_data["grid"].get(grid_name)

            if grid is None:
                continue  # Skip if maps are missing

            # spits out a new (identical but processed) grid - does not edit original
            new_grid = apply_algorithm_to_grid(
                grid, algorithm, cfg.get("noise_grid_max_deviation_adjustment")
            )

            # this preserves the merged edges using Python pass-by-reference lists
            overwrite_grid(grid, new_grid)


def _spread_envelope(grid, step, mode):

    # One Jacobi pass. A high floor (mode "up") raises a neighbor to
    # value - step * cell_distance, and never lowers anything. A low ceiling
    # (mode "down") does the mirror. cell_distance is 1 orthogonally and
    # sqrt(2) on the diagonal, and `step` is slope * node spacing, so both
    # directions move at the same rise/run. Values only move one way, so the
    # iteration cannot oscillate; it stops when a pass changes nothing.
    size = len(grid)
    new_grid = tools.blank_list_grid(2, size, 0)
    changed = False

    for x in range(size):
        for y in range(size):

            current = grid[x][y][0]
            updated = current

            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx = x + dx
                    ny = y + dy
                    if nx < 0 or ny < 0 or nx >= size or ny >= size:
                        continue
                    dist = math.sqrt(2.0) if dx != 0 and dy != 0 else 1.0
                    if mode == "up":
                        candidate = grid[nx][ny][0] - step * dist
                        if candidate > updated:
                            updated = candidate
                    else:
                        candidate = grid[nx][ny][0] + step * dist
                        if candidate < updated:
                            updated = candidate

            if updated != current:
                changed = True
            new_grid[x][y][0] = updated

    return new_grid, changed


# vmfpy.wall builds this thick a step on the inside of a linked side when
# the neighbor's floor is higher or its ceiling is lower. The displacement
# is linear from the shared edge to the first interior node, so that node
# has to stay at the step or the surface cuts through the wall.
_STEP_WALL_THICKNESS = 16.0


def _step_shelf_rings(span):

    if span < 3:
        return 0
    size = float(cfg.get("sector_real_size"))
    spacing = size / (span - 1)
    rings = 1
    if 0.0 < spacing < _STEP_WALL_THICKNESS:
        rings = int(math.ceil(_STEP_WALL_THICKNESS / spacing))
    return min(rings, span - 2)


def _shelf_coords(span, slot, ring, index):

    # ring 1 is the first node inside the edge. slot order is N, E, S, W.
    if slot == 0:
        return (index, span - 1), (index, span - 1 - ring)
    if slot == 1:
        return (span - 1, index), (span - 1 - ring, index)
    if slot == 2:
        return (index, 0), (index, ring)
    return (0, index), (ring, index)


def _hold_step_shelves():

    # One grid step is wider than the wall on the shipped lattice, so the
    # first ring is enough. A finer grid holds every ring that still sits
    # inside the wall. The shared edge itself is not written.
    for sector_data in Sectors.values():
        neighbors = sector_data.get("neighbors") or []
        minmap = sector_data["grid"].get("minmap")
        maxmap = sector_data["grid"].get("maxmap")
        if not minmap:
            continue
        span = len(minmap)
        rings = _step_shelf_rings(span)
        if rings <= 0:
            continue
        for slot in range(4):
            other_id = neighbors[slot] if slot < len(neighbors) else False
            if not other_id:
                continue
            other = Sectors.get(other_id)
            if not other:
                continue
            floor_step = other["floor"] > sector_data["floor"]
            ceiling_step = other["ceiling"] < sector_data["ceiling"]
            if not floor_step and not ceiling_step:
                continue
            for ring in range(1, rings + 1):
                for index in range(span):
                    (ex, ey), (ix, iy) = _shelf_coords(span, slot, ring, index)
                    if floor_step:
                        edge = minmap[ex][ey][0]
                        if edge > minmap[ix][iy][0]:
                            minmap[ix][iy][0] = edge
                    if ceiling_step and maxmap:
                        edge = maxmap[ex][ey][0]
                        if edge < maxmap[ix][iy][0]:
                            maxmap[ix][iy][0] = edge


def _envelope_snapshot():

    snap = {}
    for sector_id, sector_data in Sectors.items():
        saved = {}
        for name in ("minmap", "maxmap"):
            grid = sector_data["grid"].get(name)
            if not grid:
                continue
            saved[name] = tuple(tuple(cell[0] for cell in column) for column in grid)
        snap[sector_id] = saved
    return snap


def blur_min_max_grids(iterations=None):

    # Spread floor and ceiling limits until the slope between neighbors has
    # settled. `iterations` is an optional safety cap. Leaving it out runs
    # long enough to cross the map; the old fixed 5 passes stopped early and
    # left the rest of a tall transition as a cliff.
    #
    # A linked floor or ceiling step keeps its first interior ring at the
    # edge height, and the same slope continues inward from that ring. The
    # shared edge is left alone so the two displacements still meet.
    spacing = cfg.get("sector_real_size") / max(cfg.get("noise_grid_per_sector") - 1, 1)
    step = cfg.get("noise_floor_ceiling_spillover_slope") * spacing

    if iterations is None:
        limit = (
            int(
                cfg.get("noise_grid_per_sector")
                * max(cfg.get("sectors_per_map"), 1)
                * 2
            )
            + 8
        )
    else:
        limit = max(int(iterations), 0)

    passes = 0

    settled = False
    spreading = tools.progress(
        "Spreading floor and ceiling", limit * len(Sectors.values())
    )

    for _ in range(limit):

        passes += 1
        passes2 = 0

        before = _envelope_snapshot()

        for sector_data in Sectors.values():

            passes2 += 1
            spreading(passes * len(Sectors.values()) + passes2)

            for name, mode in (("minmap", "up"), ("maxmap", "down")):

                grid = sector_data["grid"].get(name)
                if not grid:
                    continue

                new_grid, _did = _spread_envelope(grid, step, mode)
                overwrite_grid(grid, new_grid)

        _hold_step_shelves()

        if _envelope_snapshot() == before:
            settled = True
            break
    spreading.finish()

    if not settled and limit:
        tools.warning(
            f"Floor/ceiling spread hit the {limit}-pass cap before the slope settled."
        )

    tools.result(f"{passes} passes")


def blur_heightmap_grid(announce=True):

    # Wrapper function for using blur_grid on the heightmap. The average is
    # not clamped here; heightmap.relax_heightmaps clamps after every pass.

    def cut_down_outliers(base, list, adjust):

        weight = 3  # must be an integer greater than 0
        total = base * weight

        # means no division by 0 AND value is weighted towards the base
        for entry in list:
            total += entry

        count = weight + len(list)

        return total / count

    blur_grid("height", 1, cut_down_outliers)

    if announce:
        tools.note("Smoothed heightmap")


def distance_to_line(pos, sector_data=None):

    # Takes a position and an optional sector (if you know what sector it is already) and spits out the distance to the nearest track-point.

    if sector_data is None:
        sector_id = get_sector_id_at_position(pos)
        if sector_id in Sectors:
            sector_data = Sectors[sector_id]
        else:
            # print(pos, sector_id, "failed!")
            return 9999999999, [100000, 10000, 100000]

    KDTree = sector_data["kdtree"]
    Points = sector_data["points"]

    if KDTree == None:
        # rint("Bad KDTree!")
        return 9999999999, [100000, 10000, 100000]

    Shortest, idx = KDTree.query([pos[0], pos[1]])
    Pos = Points[idx]

    return Shortest, Pos


def _nearest_track_distance():

    # The shared XY index in lines. Ground hints are still staged, so they
    # are not in that tree. Distance stays 3D, so a track high above does
    # not count as a neighbor. The no-track placeholder ties at 0.

    return lines.distance_to_track


def _collapse_kept(side):

    # A switch stand is one entity. A milepost is the prop plus its signs.
    if isinstance(side, dict):
        return [side]
    if isinstance(side, list) and side and all(isinstance(item, dict) for item in side):
        return list(side)
    return [side]


def collapse_quantum_switchstands():

    # Roughly: takes the encoded 2-option switch stand entities and overwrites itself with whichever one is farthest from the rails.
    # Good way of finding unobstructed stand locations.
    # The kept side can be several entities. They replace the pair together.

    Entities = vmfpy.get_entities()
    distance_to_track = _nearest_track_distance()

    index = 0
    while index < len(Entities):

        Ent = Entities[index]

        try:
            if Ent[0][0] == "collapse":
                Collapse = 1
            else:
                Collapse = 0
        except:
            Collapse = 0

        if Collapse:

            FirstDistance = distance_to_track(Ent[0][1])
            SecondDistance = distance_to_track(Ent[0][2])

            if FirstDistance > SecondDistance:
                kept = _collapse_kept(Ent[1])
            else:
                kept = _collapse_kept(Ent[2])
            Entities[index : index + 1] = kept
            index += len(kept)
        else:
            index += 1

    # After each stand is one entity, name the partner stand on pairs
    # whose diverging legs connect. switchstands.py uses this same pass.
    from railmancer.switches import link_directly_connected_diverging_stands

    link_directly_connected_diverging_stands()
