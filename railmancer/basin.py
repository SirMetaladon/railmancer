"""River-basin virgin terrain.

The wet mask is one coarse lattice in world coordinates, not a per-sector
grid. Sector height grids only alias the shared edge vertex, so an
8-neighbor step cannot see the cell across a border, and the basin cell
(128) does not divide a sector (3264). The noise fields were already
world-space and seamless. The basin uses that same idea: one lattice for
the automaton, sampled into the existing height grid afterwards. The
floor/ceiling envelope, the carve, and relax are unchanged.

Edge rise uses sectors._unlinked_wall_segments. A side whose neighbor is
linked is not a wall. The outer boundary of the connected sectors is.

last_debug is the grid from the latest apply(), for a preview image.
It is not part of the map.
"""

import math

import numpy as np
from scipy import ndimage

from railmancer import cfg, heightmap, lines, noisefield, sectors, tools

# Filled by apply(). None until the first basin pass.
last_debug = None

# Upsample factor from the coarse wet cell to the shore grid. 128 / 4 = 32,
# finer than the height nodes (~136), which is enough for a soft shore.
_FINE_FACTOR = 4

# Used when the terrain block does not name a flow or slope field. Same
# shape as the other noise_fields entries.
_FLOW_SPEC = {
    "scale_sectors": 0.5,
    "anisotropy": 0.65,
    "octaves": 3,
    "persistence": 0.55,
    "lacunarity": 2.0,
    "warp": 0.45,
    "rotation_sectors": 3.0,
    "seed_offset": 71,
}
_SLOPE_SPEC = {
    "scale_sectors": 1.5,
    "anisotropy": 0.8,
    "octaves": 2,
    "persistence": 0.5,
    "lacunarity": 2.0,
    "warp": 0.15,
    "rotation_sectors": 2.0,
    "seed_offset": 83,
}

_NEIGHBORS = np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], dtype=np.int16)


def _number(block, key, default, low, high):

    try:
        value = float(block.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    return min(max(value, float(low)), float(high))


def resolve_settings(terrain_block):

    # max_distance 0 means "as far as the automaton can walk": rounds * cell.
    # That walk is 8-connected, so a diagonal of `rounds` is longer than
    # rounds * cell. The cap is Euclidean and uses the straight-line figure.
    cell = _number(terrain_block, "basin_cell_size", 128, 32, 4096)
    rounds = int(_number(terrain_block, "basin_rounds", 6, 0, 32))
    max_distance = _number(terrain_block, "basin_max_distance", 0, 0, 1.0e7)
    if max_distance <= 0.0:
        max_distance = rounds * cell
    slope_min = _number(terrain_block, "basin_slope_min_deg", 5, 0, 80)
    slope_max = _number(terrain_block, "basin_slope_max_deg", 45, 0, 80)
    if slope_max < slope_min:
        slope_min, slope_max = slope_max, slope_min
    return {
        "cell_size": cell,
        "seed_radius": _number(terrain_block, "basin_seed_radius", 150, 0, 8192),
        "rounds": rounds,
        "gain": _number(terrain_block, "basin_gain", 1.3, 0, 8),
        # Fraction of the original seed count that may be born each round.
        # Above 0, births are not funded by deaths. 0 keeps deaths * gain.
        "birth_fraction": _number(terrain_block, "basin_birth_fraction", 0.05, 0, 2),
        # "flow" births the lowest shore cells first (the basin walks into
        # low ground). "neighbors" fills the thickest bays first.
        "birth_prefer": _prefer(terrain_block),
        # How far above the nearby seed mean a wet cell has to sit before it
        # dries. The flow field varies over about half a sector, so 0.1 is
        # a hump and not the ordinary wiggle from cell to cell.
        "death_tolerance": _number(terrain_block, "basin_death_tolerance", 0.10, 0, 8),
        "max_distance": max_distance,
        "source_blur": _number(terrain_block, "basin_source_blur", 6, 0, 64),
        "water_offset": _number(terrain_block, "basin_water_offset", -48, -4096, 4096),
        "water_blur": _number(terrain_block, "basin_water_blur", 1.5, 0, 32),
        "shore_blend": _number(terrain_block, "basin_shore_blend", 320, 1, 8192),
        "slope_min_deg": slope_min,
        "slope_max_deg": slope_max,
        "slope_run": _number(terrain_block, "basin_slope_run", 1280, 1, 65536),
        "noise_amplitude": _number(terrain_block, "basin_noise_amplitude", 1.7, 0, 8),
        "edge_amplitude": _number(terrain_block, "basin_edge_amplitude", 1.15, 0, 8),
        "edge_fade": _number(terrain_block, "basin_edge_fade", 4096, 0, 65536),
        "flow_height": _number(terrain_block, "basin_flow_height", 640, 0, 65536),
        "mask_blur": _number(terrain_block, "basin_mask_blur", 0.85, 0, 8),
    }


def _prefer(terrain_block):

    prefer = str(terrain_block.get("basin_birth_prefer", "flow")).strip().lower()
    if prefer not in ("flow", "neighbors"):
        return "flow"
    return prefer


def _spec(terrain_block, name, default):

    fields = terrain_block.get("noise_fields") or {}
    spec = fields.get(name)
    if isinstance(spec, dict) and spec:
        return spec
    return default


def scene_wall_segments():

    # Unlinked sides only. link() already dropped one-way and corkscrew
    # links, so a False neighbor is a real wall of the connected set.
    segments = []
    for sector in sectors.get_all().values():
        for _slot, (start, end) in sectors._unlinked_wall_segments(sector):
            segments.append(
                (float(start[0]), float(start[1]), float(end[0]), float(end[1]))
            )
    return segments


def _segment_distance(x, y, ax, ay, bx, by):

    dx = bx - ax
    dy = by - ay
    span = dx * dx + dy * dy
    if span <= 0.0:
        return np.hypot(x - ax, y - ay)
    t = ((x - ax) * dx + (y - ay) * dy) / span
    t = np.clip(t, 0.0, 1.0)
    return np.hypot(x - (ax + t * dx), y - (ay + t * dy))


def distance_to_scene_walls(x, y, segments=None):

    # Euclidean distance to the nearest real wall. No segments (a closed
    # ring, which the sector build does not make) contributes no rise.
    if segments is None:
        segments = scene_wall_segments()
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    scalar = np.ndim(xa) == 0 and np.ndim(ya) == 0
    dist = np.full(np.broadcast(xa, ya).shape, np.inf, dtype=float)
    for ax, ay, bx, by in segments:
        dist = np.minimum(dist, _segment_distance(xa, ya, ax, ay, bx, by))
    if scalar:
        return float(np.reshape(dist, ()))
    return dist


def neighbor_counts(wet):

    return ndimage.convolve(
        np.asarray(wet, dtype=np.int16), _NEIGHBORS, mode="constant", cval=0
    )


def automaton_step(
    wet,
    flow,
    source,
    seed_dist,
    tolerance,
    gain,
    max_distance,
    birth_budget=None,
    prefer="neighbors",
):

    # One simultaneous round. Births and deaths are both decided from this
    # grid, then applied together. A cell past max_distance from the original
    # seeds cannot be wet. birth_budget is an absolute cap for the round
    # (a fraction of the seed count). Leaving it unset funds births from
    # deaths * gain, which stalls once the humps have already dried.
    wet = np.asarray(wet, dtype=bool)
    flow = np.asarray(flow, dtype=float)
    source = np.asarray(source, dtype=float)
    seed_dist = np.asarray(seed_dist, dtype=float)
    neighbors = neighbor_counts(wet)
    too_far = seed_dist > max_distance
    death = wet & ((neighbors <= 1) | (flow > source + tolerance) | too_far)
    birth_ok = (~wet) & (~too_far) & (neighbors >= 3) & (flow < source)
    deaths = int(np.count_nonzero(death))
    if birth_budget is None:
        cap = int(math.floor(deaths * float(gain) + 1e-9))
    else:
        cap = max(int(birth_budget), 0)
    ys, xs = np.nonzero(birth_ok)
    if cap <= 0 or len(ys) == 0:
        chosen_y = np.empty(0, dtype=int)
        chosen_x = np.empty(0, dtype=int)
    else:
        # "flow" walks into the lowest open ground. "neighbors" fattens bays.
        flow_key = flow[ys, xs]
        neighbor_key = -neighbors[ys, xs].astype(float)
        if prefer == "flow":
            order = np.lexsort((xs, ys, neighbor_key, flow_key))
        else:
            order = np.lexsort((xs, ys, flow_key, neighbor_key))
        take = order[: min(cap, len(order))]
        chosen_y = ys[take]
        chosen_x = xs[take]
    updated = wet.copy()
    updated[death] = False
    updated[chosen_y, chosen_x] = True
    return updated, {
        "wet": int(np.count_nonzero(updated)),
        "births": int(len(chosen_y)),
        "deaths": deaths,
        "cap": cap,
    }


def run_automaton(
    wet,
    flow,
    source,
    seed_dist,
    rounds,
    tolerance,
    gain,
    max_distance,
    birth_budget=None,
    prefer="neighbors",
):

    current = np.asarray(wet, dtype=bool).copy()
    history = []
    for index in range(int(rounds)):
        current, stats = automaton_step(
            current,
            flow,
            source,
            seed_dist,
            tolerance,
            gain,
            max_distance,
            birth_budget=birth_budget,
            prefer=prefer,
        )
        stats = dict(stats)
        stats["round"] = index + 1
        history.append(stats)
    return current, history


def _sector_bounds(pad):

    found = list(sectors.get_all().values())
    if not found:
        return None
    size = float(cfg.get("sector_real_size"))
    min_x = min(sector["x"] for sector in found) * size - pad
    max_x = max(sector["x"] + 1 for sector in found) * size + pad
    min_y = min(sector["y"] for sector in found) * size - pad
    max_y = max(sector["y"] + 1 for sector in found) * size + pad
    return min_x, min_y, max_x, max_y


def _track_points():

    # The placeholder encode_lines uses when the map has no rail is not a rail.
    points = []
    for point in lines.get_all_track_points() or ():
        x = float(point[0])
        y = float(point[1])
        z = float(point[2])
        if x >= 90000.0 and y >= 90000.0:
            continue
        points.append((x, y, z))
    return points


def _stamp_seeds(origin_x, origin_y, cell, ny, nx, points, radius):

    seeds = np.zeros((ny, nx), dtype=bool)
    rail_z = np.full((ny, nx), np.nan)
    best = np.full((ny, nx), np.inf)
    if radius < 0.0 or not points:
        return seeds, rail_z
    reach = int(math.ceil(radius / cell))
    limit = radius * radius
    for x, y, z in points:
        ix = int(math.floor((x - origin_x) / cell))
        iy = int(math.floor((y - origin_y) / cell))
        for dy in range(-reach, reach + 1):
            cy_i = iy + dy
            if cy_i < 0 or cy_i >= ny:
                continue
            for dx in range(-reach, reach + 1):
                cx_i = ix + dx
                if cx_i < 0 or cx_i >= nx:
                    continue
                cx = origin_x + (cx_i + 0.5) * cell
                cy = origin_y + (cy_i + 0.5) * cell
                dist = (cx - x) * (cx - x) + (cy - y) * (cy - y)
                if dist <= limit and dist < best[cy_i, cx_i]:
                    best[cy_i, cx_i] = dist
                    rail_z[cy_i, cx_i] = z
                    seeds[cy_i, cx_i] = True
    return seeds, rail_z


def _local_source(flow, seeds, blur):

    # Normalized blur of the seed cells' own flow. A cell with no seed
    # mass nearby keeps its own flow, so "below the local source" is false
    # and the basin does not wander off into empty map.
    if blur <= 0.0 or not np.any(seeds):
        return np.array(flow, dtype=float, copy=True)
    weight = seeds.astype(float)
    total = ndimage.gaussian_filter(flow * weight, sigma=blur, mode="nearest")
    cover = ndimage.gaussian_filter(weight, sigma=blur, mode="nearest")
    source = np.array(flow, dtype=float, copy=True)
    mask = cover > 1.0e-6
    source[mask] = total[mask] / cover[mask]
    return source


def _seed_distance(seeds, cell):

    # Distance of every cell to the nearest original seed, in map units.
    # Seeds themselves are 0. An empty mask is "infinitely far".
    if not np.any(seeds):
        return np.full(seeds.shape, np.inf)
    pixels = ndimage.distance_transform_edt(~seeds)
    return pixels * float(cell)


def _flow_and_slope(terrain_block, settings, xx, yy, edge_dist):

    seed = terrain_block.get("seed", 0)
    flow_noise = noisefield.sample_spec(
        _spec(terrain_block, "flow", _FLOW_SPEC), seed, xx, yy, 0.0
    )
    flow_noise = np.clip(np.asarray(flow_noise, dtype=float), -1.0, 1.0)
    land = (flow_noise * 0.5 + 0.5) * settings["noise_amplitude"]
    fade = settings["edge_fade"]
    if fade <= 0.0:
        edge = 0.0
    else:
        edge = np.clip(1.0 - edge_dist / fade, 0.0, 1.0) * settings["edge_amplitude"]
    slope_noise = noisefield.sample_spec(
        _spec(terrain_block, "slope", _SLOPE_SPEC), seed, xx, yy, 0.0
    )
    slope_unit = np.clip(np.asarray(slope_noise, dtype=float) * 0.5 + 0.5, 0.0, 1.0)
    return land + edge, slope_unit


def _smooth_water(rail_z, seeds, blur):

    # Nearest seed's rail height, then a light blur, so the water surface
    # follows the grade instead of stepping per cell.
    if not np.any(seeds):
        return np.zeros(seeds.shape, dtype=float)
    _dist, indices = ndimage.distance_transform_edt(~seeds, return_indices=True)
    filled = np.asarray(rail_z, dtype=float)[indices[0], indices[1]]
    if blur > 0.0:
        filled = ndimage.gaussian_filter(filled, sigma=blur, mode="nearest")
    return filled


def _upsample_mask(wet, blur_cells):

    # Nearest upsample, then a small gaussian, so the shore is a band
    # instead of a staircase. Distance is 0 inside the 0.5 contour.
    factor = _FINE_FACTOR
    fine = np.repeat(np.repeat(wet.astype(np.float64), factor, axis=0), factor, axis=1)
    sigma = float(blur_cells) * factor
    if sigma > 0.0:
        fine = ndimage.gaussian_filter(fine, sigma=sigma, mode="nearest")
    fine = np.clip(fine, 0.0, 1.0)
    shore = fine >= 0.5
    if not np.any(shore):
        distance = np.full(fine.shape, 1.0e6)
    else:
        distance = ndimage.distance_transform_edt(~shore)
    return fine, distance


def _sample(grid, origin_x, origin_y, cell, x, y):

    # grid[y, x] sits on the cell center. Clamped at the border so a node
    # on the sector edge still gets a value; the lattice is padded past
    # the sectors, so height nodes land inside it.
    fx = (float(x) - origin_x) / cell - 0.5
    fy = (float(y) - origin_y) / cell - 0.5
    ny, nx = grid.shape
    if fx < 0.0:
        fx = 0.0
    elif fx > nx - 1:
        fx = float(nx - 1)
    if fy < 0.0:
        fy = 0.0
    elif fy > ny - 1:
        fy = float(ny - 1)
    x0 = int(math.floor(fx))
    y0 = int(math.floor(fy))
    x1 = x0 + 1 if x0 + 1 < nx else x0
    y1 = y0 + 1 if y0 + 1 < ny else y0
    tx = fx - x0
    ty = fy - y0
    v00 = float(grid[y0, x0])
    v10 = float(grid[y0, x1])
    v01 = float(grid[y1, x0])
    v11 = float(grid[y1, x1])
    top = v00 * (1.0 - tx) + v10 * tx
    bot = v01 * (1.0 - tx) + v11 * tx
    return top * (1.0 - ty) + bot * ty


def rise_from_shore(distance, slope_unit, settings):

    # Integral of a slope that starts at slope_min_deg on the shore and
    # steepens toward a noise-chosen angle in [min, max]. The noise is the
    # slope-rate field, sampled at this point (the same way terrace warp is).
    if distance <= 0.0:
        return 0.0
    unit = min(max(float(slope_unit), 0.0), 1.0)
    near_deg = settings["slope_min_deg"]
    far_deg = near_deg + unit * (settings["slope_max_deg"] - near_deg)
    near = math.tan(math.radians(near_deg))
    far = math.tan(math.radians(far_deg))
    run = max(float(settings["slope_run"]), 1.0)
    return far * distance - (far - near) * run * (1.0 - math.exp(-distance / run))


def height_from_samples(water, distance, wetness, flow, slope_unit, settings):

    # Wet floor is the water table. Across the blurred shore the hillside
    # fades in, so the mask does not become a step. Flow (land noise plus
    # edge rise) is added on the dry side: hills where the water refused
    # to go, and a rise toward the real walls.
    rise = rise_from_shore(distance, slope_unit, settings)
    blend = settings["shore_blend"]
    if distance <= 0.0 or blend <= 0.0:
        fade = 0.0 if distance <= 0.0 else 1.0
    else:
        fade = 1.0 - math.exp(-distance / blend)
    extra = rise + fade * float(flow) * settings["flow_height"]
    dry = 1.0 - min(max(float(wetness), 0.0), 1.0)
    return float(water) + dry * extra


def _write_heights(terrain_block, settings, fields):

    origin_x, origin_y = fields["origin"]
    cell = settings["cell_size"]
    fine_cell = cell / _FINE_FACTOR
    for sector_data in sectors.get_all().values():
        height = sector_data["grid"].get("height")
        if not height:
            continue
        span = len(height)
        for noise_x in range(span):
            for noise_y in range(span):
                real_x, real_y = heightmap.convert_noise_to_real_pos(
                    noise_x, noise_y, sector_data
                )
                water = _sample(fields["water"], origin_x, origin_y, cell, real_x, real_y)
                flow = _sample(fields["flow"], origin_x, origin_y, cell, real_x, real_y)
                slope = _sample(fields["slope"], origin_x, origin_y, cell, real_x, real_y)
                distance = _sample(
                    fields["distance"], origin_x, origin_y, fine_cell, real_x, real_y
                )
                wetness = _sample(
                    fields["wetness"], origin_x, origin_y, fine_cell, real_x, real_y
                )
                value = height_from_samples(
                    water, distance, wetness, flow, slope, settings
                )
                lo, hi = heightmap._node_limits(
                    sector_data, noise_x, noise_y, terrain_block
                )
                height[noise_x][noise_y][0] = tools.clamped(value, lo, hi)


def apply(terrain_block=None):

    # Steps 1-7 of the basin, up through the envelope clamp. Cut-and-fill
    # and relax are the caller's next stages. They are not run here.
    global last_debug
    if terrain_block is None:
        terrain_block = {}
    settings = resolve_settings(terrain_block)
    pad = settings["max_distance"] + settings["seed_radius"] + settings["cell_size"]
    bounds = _sector_bounds(pad)
    if bounds is None:
        last_debug = None
        return None

    min_x, min_y, max_x, max_y = bounds
    cell = settings["cell_size"]
    origin_x = math.floor(min_x / cell) * cell
    origin_y = math.floor(min_y / cell) * cell
    nx = max(int(math.ceil((max_x - origin_x) / cell)), 1)
    ny = max(int(math.ceil((max_y - origin_y) / cell)), 1)

    xs = origin_x + (np.arange(nx) + 0.5) * cell
    ys = origin_y + (np.arange(ny) + 0.5) * cell
    xx, yy = np.meshgrid(xs, ys)

    segments = scene_wall_segments()
    edge_dist = distance_to_scene_walls(xx, yy, segments)
    flow, slope_unit = _flow_and_slope(terrain_block, settings, xx, yy, edge_dist)

    points = _track_points()
    seeds, rail_z = _stamp_seeds(
        origin_x, origin_y, cell, ny, nx, points, settings["seed_radius"]
    )
    source = _local_source(flow, seeds, settings["source_blur"])
    seed_dist = _seed_distance(seeds, cell)
    seed_count = int(np.count_nonzero(seeds))
    fraction = settings["birth_fraction"]
    if fraction > 0.0:
        birth_budget = int(math.floor(fraction * seed_count + 1e-9))
    else:
        birth_budget = None
    wet, history = run_automaton(
        seeds,
        flow,
        source,
        seed_dist,
        settings["rounds"],
        settings["death_tolerance"],
        settings["gain"],
        settings["max_distance"],
        birth_budget=birth_budget,
        prefer=settings["birth_prefer"],
    )

    wetness, distance_px = _upsample_mask(wet, settings["mask_blur"])
    fine_cell = cell / _FINE_FACTOR
    distance = distance_px * fine_cell
    water = _smooth_water(rail_z, seeds, settings["water_blur"]) + settings["water_offset"]

    fields = {
        "origin": (origin_x, origin_y),
        "water": water,
        "flow": flow,
        "slope": slope_unit,
        "distance": distance,
        "wetness": wetness,
    }
    _write_heights(terrain_block, settings, fields)

    print(f"Basin seeds: {seed_count} wet cells, cell {cell:.0f}.")
    for stats in history:
        print(
            f"Basin round {stats['round']}: wet {stats['wet']} "
            f"births {stats['births']} deaths {stats['deaths']} cap {stats['cap']}"
        )

    last_debug = {
        "origin": (origin_x, origin_y),
        "cell": cell,
        "seeds": seeds,
        "wet": wet,
        "flow": flow,
        "slope": slope_unit,
        "rounds": history,
        "seed_count": seed_count,
        "track_xy": [(point[0], point[1]) for point in points],
        "settings": settings,
        "water": water,
        "distance": distance,
        "wetness": wetness,
    }
    return last_debug
