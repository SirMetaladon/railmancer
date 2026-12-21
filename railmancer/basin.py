"""River-basin virgin terrain.

Working grids live on each sector beside the height field. A cell is a
one-element list. sectors.merge_grids aliases those lists across linked
horizontal neighbors (the same edge and diagonal pass as merge_edges), and
later rounds write them with sectors.overwrite_grid. A stacked or unlinked
sector is a different grid and is seeded only from its own track points, so
a river on one layer does not appear on the layer above it.

The node spacing of the height grid is the basin cell. Automaton rounds,
water smoothing, and shore distance are per-sector passes: each pass reads
the shared edge, writes it back in place, and the next sector sees it. Edge
rise still comes from unlinked walls only.

Valley noise is added on wet and dry cells, in height units around the water
level, and is sampled at the sector floor so two layers do not share a bed.
Low-flow cells then drop by basin_floodplain_depth, so creek beds and
meadows sit below the rail while high-flow ridges keep the old water
line. A slow left/right bias then raises one side of the rail and
benches the other, and a rim lift pulls the outer scene walls up even
on the open side. Cut-and-fill runs after this and is not part of apply().

last_debug is a short summary from the latest apply(). The grids themselves
stay on the sectors. It is not part of the map.
"""

import math

import numpy as np
from scipy import ndimage

from railmancer import cfg, heightmap, noisefield, sectors, tools

# Filled by apply(). None until the first basin pass.
last_debug = None

# Distance stored on cells the chamfer has not reached. Large enough that a
# real step always wins, and finite so a blur cannot turn it into NaN.
_FAR = 1.0e12

# grid[x][y], first index east, second index north, matching the height grid.
# Numpy arrays in this module are [y, x] so a row is north and a column is east.
_WET = "basin_wet"
_RAIL = "basin_rail"
_RAIL_X = "basin_rail_x"
_RAIL_Y = "basin_rail_y"
_TAN_X = "basin_tan_x"
_TAN_Y = "basin_tan_y"
_SEED_DIST = "basin_seed_dist"
_FLOW = "basin_flow"
_SLOPE = "basin_slope"
_SOURCE = "basin_source"
_WATER = "basin_water"
_SHORE = "basin_shore"
_WETNESS = "basin_wetness"

# First combine when the edge is aliased. Later passes write the value in place.
_BASIN_GRIDS = (
    (_WET, "highest"),
    (_RAIL, "even"),
    (_RAIL_X, "even"),
    (_RAIL_Y, "even"),
    (_TAN_X, "even"),
    (_TAN_Y, "even"),
    (_SEED_DIST, "lowest"),
    (_FLOW, "even"),
    (_SLOPE, "even"),
    (_SOURCE, "even"),
    (_WATER, "even"),
    (_SHORE, "lowest"),
    (_WETNESS, "even"),
)

_STEPS = (
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (1, 1, math.sqrt(2.0)),
    (1, -1, math.sqrt(2.0)),
    (-1, 1, math.sqrt(2.0)),
    (-1, -1, math.sqrt(2.0)),
)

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
# Used when the terrain block has no sidehill field. Long wavelength so the
# uphill heading turns slowly along the route.
_SIDEHILL_SPEC = {
    "scale_sectors": 3.5,
    "anisotropy": 1.0,
    "octaves": 2,
    "persistence": 0.45,
    "lacunarity": 2.0,
    "warp": 0.2,
    "rotation_sectors": 0.0,
    "seed_offset": 97,
}
# Used when the terrain block has no detail field. Same shape as detail in
# the shipped biome, so the bed still varies.
_VALLEY_SPEC = {
    "scale_sectors": 0.15,
    "anisotropy": 1.0,
    "octaves": 3,
    "persistence": 0.45,
    "lacunarity": 2.2,
    "warp": 0.15,
    "rotation_sectors": 0.0,
    "seed_offset": 47,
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
        "water_offset": _number(terrain_block, "basin_water_offset", -16, -4096, 4096),
        # Height units added to the water baseline on wet and dry cells.
        "valley_noise_amplitude": _number(
            terrain_block, "basin_valley_noise_amplitude", 72, 0, 65536
        ),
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
        # Two-threshold flat-pool mask. Both 0 leaves the hillside as it is.
        "low_flow_flat": _number(terrain_block, "basin_low_flow_flat", 0.0, 0, 8),
        "low_flow_hill": _number(terrain_block, "basin_low_flow_hill", 0.0, 0, 8),
        "plain_height": _number(terrain_block, "basin_plain_height", 32.0, 0, 65536),
        # Soft knee on extra height. 0, or any value outside (0, 1), is off.
        "ceiling_knee": _number(terrain_block, "basin_ceiling_knee", 0.0, 0, 1),
        # Cross-valley sidehill. 0 height leaves the hillside symmetric.
        "sidehill_height": _number(
            terrain_block, "basin_sidehill_height", 0.0, 0, 65536
        ),
        "sidehill_gain": _number(terrain_block, "basin_sidehill_gain", 1.0, 0, 8),
        "sidehill_run": _number(terrain_block, "basin_sidehill_run", 900, 1, 65536),
        # How far extra may fall below the water line on the downhill side.
        "sidehill_drop": _number(terrain_block, "basin_sidehill_drop", 0.0, 0, 4096),
        # How far low-flow floodplains drop below the rail-following water
        # line. 0 leaves the old near-track water. High-flow ridges and
        # unlinked walls keep that water and still climb above the rail.
        "floodplain_depth": _number(
            terrain_block, "basin_floodplain_depth", 0.0, 0, 4096
        ),
        # Perimeter lift. 0 height or 0 fade leaves the rim off.
        "rim_height": _number(terrain_block, "basin_rim_height", 0.0, 0, 65536),
        "rim_fade": _number(terrain_block, "basin_rim_fade", 0.0, 0, 65536),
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


def _flow_and_slope(terrain_block, settings, xx, yy, edge_dist, z=0.0):

    # z is the layer height. Stacked sectors must not sample one horizontal
    # slice and grow the same river on every floor.
    seed = terrain_block.get("seed", 0)
    flow_noise = noisefield.sample_spec(
        _spec(terrain_block, "flow", _FLOW_SPEC), seed, xx, yy, z
    )
    flow_noise = np.clip(np.asarray(flow_noise, dtype=float), -1.0, 1.0)
    land = (flow_noise * 0.5 + 0.5) * settings["noise_amplitude"]
    fade = settings["edge_fade"]
    if fade <= 0.0:
        edge = 0.0
    else:
        edge = np.clip(1.0 - edge_dist / fade, 0.0, 1.0) * settings["edge_amplitude"]
    slope_noise = noisefield.sample_spec(
        _spec(terrain_block, "slope", _SLOPE_SPEC), seed, xx, yy, z
    )
    slope_unit = np.clip(np.asarray(slope_noise, dtype=float) * 0.5 + 0.5, 0.0, 1.0)
    return land + edge, slope_unit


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


def low_country_weight(flow, settings):

    # 1 at or below low_flow_flat, 0 at or above low_flow_hill, and a
    # straight blend between those two flow numbers. The mask is off
    # unless the hill threshold is above the flat threshold and above 0.
    low_flow_flat = float(settings.get("low_flow_flat", 0.0))
    low_flow_hill = float(settings.get("low_flow_hill", 0.0))
    if not (low_flow_hill > low_flow_flat and low_flow_hill > 0.0):
        return 0.0
    return min(
        max(
            (low_flow_hill - float(flow)) / (low_flow_hill - low_flow_flat),
            0.0,
        ),
        1.0,
    )


def apply_low_country_mask(extra, flow, settings):

    # Pull dry extra down toward plain_height where flow is low. Hills at
    # or above low_flow_hill stay put. Banks already at or below
    # plain_height are not lifted.
    extra = float(extra)
    low = low_country_weight(flow, settings)
    plain_height = float(settings.get("plain_height", 32.0))
    if low > 0.0 and extra > plain_height:
        extra = low * plain_height + (1.0 - low) * extra
    return extra


def apply_floodplain_depth(water, flow, settings):

    # Low-flow creek beds, meadows, and river flats drop below the
    # rail-following water line. High-flow ridges keep that line, so the
    # hillside still starts near the rail and climbs. The same two flow
    # thresholds as the flat-pool mask decide how far a cell drops.
    water = float(water)
    depth = float(settings.get("floodplain_depth", 0.0))
    if depth <= 0.0:
        return water
    return water - depth * low_country_weight(flow, settings)


def shape_sidehill_bias(raw, gain):

    # Gain pushes ordinary noise toward ±1 so one side is clearly high.
    # Values that stay near 0 after the gain remain a saddle.
    gain = max(float(gain), 0.0)
    scaled = np.clip(np.asarray(raw, dtype=float) * gain, -1.0, 1.0)
    mag = np.abs(scaled)
    shaped = mag * mag * (3.0 - 2.0 * mag)
    out = np.copysign(shaped, scaled)
    if np.ndim(raw) == 0:
        return float(out)
    return out


def sidehill_bias(terrain_block, x, y, z=0.0, gain=None):

    # Which side of the rail is high, sampled at the nearest rail so one
    # cross-section keeps a single high side. About -1 to 1. Near 0 the
    # cut is more even, which is the occasional saddle.
    raw = noisefield.sample_spec(
        _spec(terrain_block, "sidehill", _SIDEHILL_SPEC),
        terrain_block.get("seed", 0),
        x,
        y,
        z,
    )
    if gain is None:
        gain = _number(terrain_block, "basin_sidehill_gain", 1.0, 0, 8)
    return shape_sidehill_bias(raw, gain)


def signed_side(cell_x, cell_y, rail_x, rail_y, tan_x, tan_y):

    # +1 on the right of travel, -1 on the left, 0 on the rail.
    dx = float(cell_x) - float(rail_x)
    dy = float(cell_y) - float(rail_y)
    dist = math.hypot(dx, dy)
    if dist <= 1.0e-6:
        return 0.0
    tx = float(tan_x)
    ty = float(tan_y)
    length = math.hypot(tx, ty)
    if length <= 1.0e-6:
        return 0.0
    tx /= length
    ty /= length
    # Right of travel is (ty, -tx), matching the preview sections.
    return max(min((dx * ty - dy * tx) / dist, 1.0), -1.0)


def apply_sidehill(extra, distance, signed, bias, settings):

    # Raise the high side and lower the open side. Fade is 0 on the rail
    # so the cut-and-fill channel still owns the bed. Height 0 is off.
    extra = float(extra)
    height = float(settings.get("sidehill_height", 0.0))
    run = float(settings.get("sidehill_run", 900.0))
    if height <= 0.0 or run <= 0.0:
        return extra
    distance = max(float(distance), 0.0)
    fade = 1.0 - math.exp(-distance / run)
    sided = float(signed) * float(bias)
    strength = fade * min(abs(sided), 1.0)
    if strength <= 0.0:
        return extra
    drop = float(settings.get("sidehill_drop", 0.0))
    if sided > 0.0:
        extra = extra + height * strength
    else:
        # The open side becomes a bench even when the old hillside was tall.
        # A moderate fade already pulls most of the way, so the bench shows
        # beside the rail instead of staying a slightly lower hill.
        pull = min(1.0, strength / 0.5)
        bench = float(settings.get("plain_height", 32.0))
        if extra > bench:
            extra = extra * (1.0 - pull) + bench * pull
        extra = extra - drop * pull
    if extra < -drop:
        extra = -drop
    return extra


def apply_ceiling_knee(extra, headroom, settings):

    # Leave extra alone up to knee * headroom. Above that, ease the rest
    # toward headroom so a short sector does not flatten into a mesa.
    # Tall headroom never inflates or squashes extra that already fits.
    extra = float(extra)
    knee = float(settings.get("ceiling_knee", 0.0))
    headroom = float(headroom)
    if not (0.0 < knee < 1.0 and headroom > 0.0):
        return extra
    knee_h = knee * headroom
    if extra <= knee_h:
        return extra
    rem = (1.0 - knee) * headroom
    return knee_h + rem * (1.0 - math.exp(-(extra - knee_h) / rem))


def shore_fade(distance, settings):

    # 0 on the shore. Climbs toward 1 over basin_shore_blend. A blend of 0
    # turns the fade off past the shore, matching the old hill term.
    blend = float(settings["shore_blend"])
    if distance <= 0.0 or blend <= 0.0:
        return 0.0 if distance <= 0.0 else 1.0
    return 1.0 - math.exp(-float(distance) / blend)


def rim_lift(edge_dist, settings):

    # Full basin_rim_height on an unlinked wall, linear to 0 at rim_fade.
    # Missing keys, a closed ring, or a cell past the fade contribute nothing.
    height = float(settings.get("rim_height", 0.0))
    fade = float(settings.get("rim_fade", 0.0))
    if height <= 0.0 or fade <= 0.0:
        return 0.0
    try:
        dist = float(edge_dist)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(dist):
        return 0.0
    t = min(max(1.0 - dist / fade, 0.0), 1.0)
    return height * t


def _dry_extra(distance, flow, slope_unit, settings, edge_dist=None):

    # The shore fade now delays both the climb and the flow hill, so the
    # bank beside the water can stay a plain, a dip, or a hill. The
    # low-country mask still runs on that extra. The rim is added after
    # the mask so a low-flow wall is not flattened, then the ceiling knee
    # in _write_heights eases the sum.
    fade = shore_fade(distance, settings)
    rise = rise_from_shore(distance, slope_unit, settings) * fade
    extra = rise + fade * float(flow) * settings["flow_height"]
    extra = apply_low_country_mask(extra, flow, settings)
    if edge_dist is not None:
        extra += rim_lift(edge_dist, settings)
    return extra


def height_from_samples(
    water, distance, wetness, flow, slope_unit, settings, edge_dist=None
):

    # Wet floor is the water table. Across the blurred shore the hillside
    # fades in, so the mask does not become a step. Flow (land noise plus
    # edge rise) is added on the dry side: hills where the water refused
    # to go, and a rise toward the real walls.
    extra = _dry_extra(distance, flow, slope_unit, settings, edge_dist)
    dry = 1.0 - min(max(float(wetness), 0.0), 1.0)
    return float(water) + dry * extra


def _ready_sectors():

    found = []
    for sector in sectors.get_all().values():
        grid = sector.get("grid") or {}
        height = grid.get("height")
        if height:
            found.append(sector)
    return found


def _spacing(sector):

    grid = sector.get("grid") or {}
    height = grid.get("height") or grid.get(_WET) or ()
    return float(cfg.get("sector_real_size")) / max(len(height) - 1, 1)


def _read_array(grid):

    size = len(grid)
    arr = np.empty((size, size), dtype=float)
    for y in range(size):
        for x in range(size):
            arr[y, x] = grid[x][y][0]
    return arr


def _write_array(grid, arr):

    # overwrite_grid copies [i][j] onto the existing lists, so a linked edge
    # keeps the alias. arr is [y, x]; the height grid is [x][y].
    size = len(grid)
    new_grid = tools.blank_list_grid(2, size, 0.0)
    for y in range(size):
        for x in range(size):
            new_grid[x][y][0] = float(arr[y, x])
    sectors.overwrite_grid(grid, new_grid)


def _fill(name, value):

    for sector in _ready_sectors():
        grid = sector["grid"].get(name)
        if not grid:
            continue
        _write_array(grid, np.full((len(grid), len(grid)), float(value)))


def _copy_grid(src_name, dst_name):

    for sector in _ready_sectors():
        src = sector["grid"].get(src_name)
        dst = sector["grid"].get(dst_name)
        if not src or not dst:
            continue
        _write_array(dst, _read_array(src))


def _count_cells(name, pred):

    # A shared edge list is one vertex. Count it once.
    seen = set()
    total = 0
    for sector in _ready_sectors():
        grid = sector["grid"].get(name)
        if not grid:
            continue
        for column in grid:
            for cell in column:
                marker = id(cell)
                if marker in seen:
                    continue
                seen.add(marker)
                if pred(cell[0]):
                    total += 1
    return total


def _neighbor(arr, dy, dx, fill):

    # out[y, x] is arr[y+dy, x+dx] when that cell exists, otherwise fill.
    out = np.full(arr.shape, fill, dtype=float)
    ny, nx = arr.shape
    y0 = max(0, -dy)
    y1 = ny - max(0, dy)
    x0 = max(0, -dx)
    x1 = nx - max(0, dx)
    if y0 >= y1 or x0 >= x1:
        return out
    out[y0:y1, x0:x1] = arr[y0 + dy : y1 + dy, x0 + dx : x1 + dx]
    return out


def _node_xy(sector, span):

    xs = np.empty(span, dtype=float)
    ys = np.empty(span, dtype=float)
    for index in range(span):
        real_x, _real_y = heightmap.convert_noise_to_real_pos(index, 0, sector)
        _real_x, real_y = heightmap.convert_noise_to_real_pos(0, index, sector)
        xs[index] = real_x
        ys[index] = real_y
    xx, yy = np.meshgrid(xs, ys)
    return xx, yy


def _layer_z(sector):

    return float(sector.get("floor", 0)) * 16.0


def _allocate(ready):

    for sector in ready:
        span = len(sector["grid"]["height"])
        for name, _mode in _BASIN_GRIDS:
            sector["grid"][name] = tools.blank_list_grid(2, span, 0.0)


def _write_flow(sector, terrain_block, settings, segments):

    span = len(sector["grid"][_FLOW])
    xx, yy = _node_xy(sector, span)
    edge_dist = distance_to_scene_walls(xx, yy, segments)
    flow, slope = _flow_and_slope(
        terrain_block, settings, xx, yy, edge_dist, _layer_z(sector)
    )
    _write_array(sector["grid"][_FLOW], np.asarray(flow, dtype=float))
    _write_array(sector["grid"][_SLOPE], np.asarray(slope, dtype=float))


def _sector_points(sector):

    # points and the kdtree are this sector plus its linked neighbors.
    # A stacked sector is a different object and is not in either.
    points = sector.get("points")
    if points is None or len(points) == 0:
        points = sector.get("kdtree_data") or ()
    return points


def _point_tangent(sector, points, px, py):

    # Local rail direction from a neighbor 40 to 480 units away. The
    # sector tree is preferred; a missing tree walks the point list.
    tree = sector.get("kdtree")
    data = sector.get("kdtree_data")
    if tree is not None and data is not None and len(data) > 1:
        count = min(8, len(data))
        _dist, indexes = tree.query((px, py), k=count)
        if count == 1:
            indexes = [indexes]
        for index in np.atleast_1d(indexes):
            other = data[int(index)]
            dx = float(other[0]) - px
            dy = float(other[1]) - py
            span = math.hypot(dx, dy)
            if 40.0 <= span <= 480.0:
                return dx / span, dy / span
    best = None
    best_d = 1.0e18
    for other in points:
        if len(other) < 2:
            continue
        dx = float(other[0]) - px
        dy = float(other[1]) - py
        span = math.hypot(dx, dy)
        if span < 40.0 or span > 480.0:
            continue
        if span < best_d:
            best_d = span
            best = (dx / span, dy / span)
    if best is None:
        return 1.0, 0.0
    return best


def _stamp_sector(sector, settings):

    # Closer track wins, including on a shared edge. Writing [0] updates
    # every sector that aliases that vertex, and a farther point does not
    # overwrite it.
    points = _sector_points(sector)
    if len(points) == 0:
        return
    radius = float(settings["seed_radius"])
    if radius < 0.0:
        return
    limit = radius * radius
    spacing = _spacing(sector)
    reach = int(math.ceil(radius / max(spacing, 1.0))) + 1
    wet = sector["grid"][_WET]
    rail = sector["grid"][_RAIL]
    rail_x = sector["grid"][_RAIL_X]
    rail_y = sector["grid"][_RAIL_Y]
    tan_x = sector["grid"][_TAN_X]
    tan_y = sector["grid"][_TAN_Y]
    dist_grid = sector["grid"][_SEED_DIST]
    span = len(wet)
    for point in points:
        if len(point) < 3:
            continue
        px = float(point[0])
        py = float(point[1])
        pz = float(point[2])
        if px >= 90000.0 and py >= 90000.0:
            continue
        if not math.isfinite(px) or not math.isfinite(py) or not math.isfinite(pz):
            continue
        noise_x, noise_y = heightmap.convert_real_to_noise_pos((px, py, pz), sector)
        cx = int(round(float(noise_x)))
        cy = int(round(float(noise_y)))
        for dy in range(-reach, reach + 1):
            gy = cy + dy
            if gy < 0 or gy >= span:
                continue
            for dx in range(-reach, reach + 1):
                gx = cx + dx
                if gx < 0 or gx >= span:
                    continue
                real_x, real_y = heightmap.convert_noise_to_real_pos(gx, gy, sector)
                dist2 = (real_x - px) * (real_x - px) + (real_y - py) * (real_y - py)
                if dist2 > limit:
                    continue
                dist = math.sqrt(dist2)
                if dist >= dist_grid[gx][gy][0]:
                    continue
                dist_grid[gx][gy][0] = dist
                rail[gx][gy][0] = pz
                rail_x[gx][gy][0] = px
                rail_y[gx][gy][0] = py
                tx, ty = _point_tangent(sector, points, px, py)
                tan_x[gx][gy][0] = tx
                tan_y[gx][gy][0] = ty
                wet[gx][gy][0] = 1.0


def _zero_seed_distances():

    # Chamfer measures distance to the seed cell. The stamp stored distance
    # to the track point only so a closer rail could win.
    for sector in _ready_sectors():
        wet = sector["grid"][_WET]
        dist = sector["grid"][_SEED_DIST]
        size = len(wet)
        new_grid = tools.blank_list_grid(2, size, 0.0)
        for x in range(size):
            for y in range(size):
                value = dist[x][y][0]
                if wet[x][y][0] >= 0.5:
                    value = 0.0
                new_grid[x][y][0] = value
        sectors.overwrite_grid(dist, new_grid)


def _chamfer_pass(dist, companions, spacing):

    new_dist = np.array(dist, dtype=float, copy=True)
    carried = [np.array(item, dtype=float, copy=True) for item in companions]
    for dy, dx, scale in _STEPS:
        cand = _neighbor(dist, dy, dx, _FAR) + spacing * scale
        better = cand < new_dist
        if not np.any(better):
            continue
        new_dist = np.where(better, cand, new_dist)
        for index, item in enumerate(companions):
            brought = _neighbor(item, dy, dx, 0.0)
            carried[index] = np.where(better, brought, carried[index])
    return new_dist, carried


def _commit_spread(dist_grid, new_dist, companion_grids, new_companions):

    # Keep the lower distance. A later sector in this pass must not put a
    # large placeholder back onto an edge the neighbor just lowered.
    size = len(dist_grid)
    out_dist = tools.blank_list_grid(2, size, 0.0)
    out_companions = [
        tools.blank_list_grid(2, size, 0.0) for _grid in companion_grids
    ]
    changed = False
    for y in range(size):
        for x in range(size):
            old_d = float(dist_grid[x][y][0])
            cand = float(new_dist[y, x])
            if cand < old_d - 1.0e-6:
                changed = True
                out_dist[x][y][0] = cand
                for index, grid in enumerate(companion_grids):
                    out_companions[index][x][y][0] = float(new_companions[index][y, x])
            else:
                out_dist[x][y][0] = old_d
                for index, grid in enumerate(companion_grids):
                    out_companions[index][x][y][0] = float(grid[x][y][0])
    sectors.overwrite_grid(dist_grid, out_dist)
    for grid, written in zip(companion_grids, out_companions):
        sectors.overwrite_grid(grid, written)
    return changed


def _spread(dist_name, companion_names):

    # Fill a sector from the seeds and edges it can already see, then let
    # the next pass read the shared edge from the neighbor. One inner pass
    # moves one node; `span` of them crosses the sector.
    if companion_names is None:
        companion_names = ()
    elif isinstance(companion_names, str):
        companion_names = (companion_names,)
    count = max(len(_ready_sectors()), 1)
    for _outer in range(count + 2):
        changed = False
        for sector in _ready_sectors():
            dist_grid = sector["grid"].get(dist_name)
            if not dist_grid:
                continue
            companion_grids = []
            missing = False
            for name in companion_names:
                grid = sector["grid"].get(name)
                if not grid:
                    missing = True
                    break
                companion_grids.append(grid)
            if missing:
                continue
            spacing = _spacing(sector)
            for _step in range(len(dist_grid)):
                dist = _read_array(dist_grid)
                companions = [_read_array(grid) for grid in companion_grids]
                new_dist, new_companions = _chamfer_pass(dist, companions, spacing)
                if _commit_spread(
                    dist_grid, new_dist, companion_grids, new_companions
                ):
                    changed = True
                else:
                    break
        if not changed:
            break


def _write_source(settings):

    blur = float(settings["source_blur"])
    for sector in _ready_sectors():
        flow = _read_array(sector["grid"][_FLOW])
        seeds = _read_array(sector["grid"][_SEED_DIST]) <= 1.0e-6
        source = _local_source(flow, seeds, blur)
        _write_array(sector["grid"][_SOURCE], np.asarray(source, dtype=float))


def _birth_budget(settings, seed_count, wet_count):

    fraction = float(settings["birth_fraction"])
    if fraction <= 0.0:
        return None
    # Wet cells can arrive on the shared edge of a sector that has no rails
    # of its own. Fund that the same way as local seeds. One birth when the
    # fraction would round away, so a narrow river can still cross the wall.
    support = seed_count if seed_count > 0 else wet_count
    budget = int(math.floor(fraction * support + 1.0e-9))
    if budget == 0 and support > 0:
        budget = 1
    return budget


def _commit_wet(proposals):

    # An edge vertex has neighbors in both sectors, and this grid can see
    # only one side. Keep it wet when either side's round says so. An
    # interior cell belongs to one sector, so its own birth or death stands.
    chosen = {}
    for sector, proposed in proposals:
        grid = sector["grid"][_WET]
        size = len(grid)
        for y in range(size):
            for x in range(size):
                value = 1.0 if proposed[y, x] else 0.0
                marker = id(grid[x][y])
                previous = chosen.get(marker)
                if previous is None or value > previous:
                    chosen[marker] = value
    for sector, _proposed in proposals:
        grid = sector["grid"][_WET]
        size = len(grid)
        new_grid = tools.blank_list_grid(2, size, 0.0)
        for y in range(size):
            for x in range(size):
                new_grid[x][y][0] = chosen[id(grid[x][y])]
        sectors.overwrite_grid(grid, new_grid)


def _automaton_rounds(settings):

    history = []
    rounds = int(settings["rounds"])
    for index in range(rounds):
        proposals = []
        totals = {"round": index + 1, "births": 0, "deaths": 0, "cap": 0}
        for sector in _ready_sectors():
            wet = _read_array(sector["grid"][_WET]) >= 0.5
            flow = _read_array(sector["grid"][_FLOW])
            source = _read_array(sector["grid"][_SOURCE])
            seed_dist = _read_array(sector["grid"][_SEED_DIST])
            seed_count = int(np.count_nonzero(seed_dist <= 1.0e-6))
            wet_count = int(np.count_nonzero(wet))
            updated, stats = automaton_step(
                wet,
                flow,
                source,
                seed_dist,
                settings["death_tolerance"],
                settings["gain"],
                settings["max_distance"],
                birth_budget=_birth_budget(settings, seed_count, wet_count),
                prefer=settings["birth_prefer"],
            )
            proposals.append((sector, updated))
            totals["births"] += stats["births"]
            totals["deaths"] += stats["deaths"]
            totals["cap"] += stats["cap"]
        _commit_wet(proposals)
        totals["wet"] = _count_cells(_WET, lambda value: value >= 0.5)
        history.append(totals)
    return history


def _init_shore():

    for sector in _ready_sectors():
        wet = _read_array(sector["grid"][_WET])
        shore = np.where(wet >= 0.5, 0.0, _FAR)
        _write_array(sector["grid"][_SHORE], shore)


def _average_array(arr):

    # Light blur. Self counts double so one pass does not wash the cell out,
    # and a missing neighbor past the sector edge is left out of the weight.
    total = arr * 2.0
    weight = np.full(arr.shape, 2.0, dtype=float)
    for dy, dx, _scale in _STEPS:
        total = total + _neighbor(arr, dy, dx, 0.0)
        weight = weight + _neighbor(np.ones(arr.shape, dtype=float), dy, dx, 0.0)
    return total / weight


def _blur(name, amount):

    if amount <= 0.0:
        return
    passes = max(1, int(math.ceil(float(amount))))
    for _pass in range(passes):
        for sector in _ready_sectors():
            grid = sector["grid"].get(name)
            if not grid:
                continue
            _write_array(grid, _average_array(_read_array(grid)))


def _clamp_grid(name, lo, hi):

    for sector in _ready_sectors():
        grid = sector["grid"].get(name)
        if not grid:
            continue
        _write_array(grid, np.clip(_read_array(grid), lo, hi))


def _write_heights(terrain_block, settings):

    # Valley noise sits on the water baseline for every cell. Wet beds pick
    # it up directly; dry cells pick it up on top of the hillside. The sample
    # uses the sector floor so a stacked layer is not a copy of the one below.
    amplitude = float(settings["valley_noise_amplitude"])
    spec = _spec(terrain_block, "detail", _VALLEY_SPEC)
    seed = terrain_block.get("seed", 0)
    offset = float(settings["water_offset"])
    segments = scene_wall_segments()
    sidehill_on = float(settings["sidehill_height"]) > 0.0
    for sector in _ready_sectors():
        height = sector["grid"].get("height")
        if not height:
            continue
        span = len(height)
        xx, yy = _node_xy(sector, span)
        edge = distance_to_scene_walls(xx, yy, segments)
        units = None
        layer_z = _layer_z(sector)
        if amplitude != 0.0:
            sampled = noisefield.sample_spec(spec, seed, xx, yy, layer_z)
            units = np.clip(np.asarray(sampled, dtype=float), -1.0, 1.0)
        bias = None
        rail_x = rail_y = tan_x = tan_y = seed_dist = None
        if sidehill_on:
            rail_x = _read_array(sector["grid"][_RAIL_X])
            rail_y = _read_array(sector["grid"][_RAIL_Y])
            tan_x = _read_array(sector["grid"][_TAN_X])
            tan_y = _read_array(sector["grid"][_TAN_Y])
            seed_dist = _read_array(sector["grid"][_SEED_DIST])
            # Plan-view bias. Sampling at the sector floor would slide the
            # field with depth and can park a station on a near-zero saddle.
            bias = sidehill_bias(
                terrain_block,
                rail_x,
                rail_y,
                0.0,
                gain=settings["sidehill_gain"],
            )
        for x in range(span):
            for y in range(span):
                flow = sector["grid"][_FLOW][x][y][0]
                water = sector["grid"][_WATER][x][y][0] + offset
                water = apply_floodplain_depth(water, flow, settings)
                shore = sector["grid"][_SHORE][x][y][0]
                # Rim is added after the sidehill so the open-side bench
                # cannot flatten a wall that the mask would have left low.
                extra = _dry_extra(
                    shore,
                    flow,
                    sector["grid"][_SLOPE][x][y][0],
                    settings,
                )
                if sidehill_on and seed_dist[y, x] < _FAR * 0.5:
                    signed = signed_side(
                        xx[y, x],
                        yy[y, x],
                        rail_x[y, x],
                        rail_y[y, x],
                        tan_x[y, x],
                        tan_y[y, x],
                    )
                    extra = apply_sidehill(
                        extra, shore, signed, float(bias[y, x]), settings
                    )
                extra += rim_lift(float(edge[y, x]), settings)
                lo, hi = heightmap._node_limits(sector, x, y, terrain_block)
                extra = apply_ceiling_knee(extra, hi - water, settings)
                wetness = sector["grid"][_WETNESS][x][y][0]
                dry = 1.0 - min(max(float(wetness), 0.0), 1.0)
                value = float(water) + dry * extra
                if units is not None:
                    value += amplitude * float(units[y, x])
                height[x][y][0] = tools.clamped(value, lo, hi)


def apply(terrain_block=None):

    # Working grids, then the height field, clamped to the envelope.
    # Cut-and-fill and relax are the caller's next stages.
    global last_debug
    if terrain_block is None:
        terrain_block = {}
    settings = resolve_settings(terrain_block)
    ready = _ready_sectors()
    if not ready:
        last_debug = None
        return None

    spacing = _spacing(ready[0])
    raw_cap = terrain_block.get("basin_max_distance", 0)
    try:
        raw_cap = float(raw_cap)
    except (TypeError, ValueError):
        raw_cap = 0.0
    if raw_cap <= 0.0:
        settings["max_distance"] = settings["rounds"] * spacing
    settings["cell_size"] = spacing

    _allocate(ready)
    sectors.merge_grids(_BASIN_GRIDS)
    _fill(_SEED_DIST, _FAR)

    segments = scene_wall_segments()
    for sector in ready:
        _write_flow(sector, terrain_block, settings, segments)
    for sector in ready:
        _stamp_sector(sector, settings)
    _zero_seed_distances()
    _spread(_SEED_DIST, (_RAIL, _RAIL_X, _RAIL_Y, _TAN_X, _TAN_Y))
    _write_source(settings)
    history = _automaton_rounds(settings)
    _init_shore()
    _spread(_SHORE, None)
    _copy_grid(_RAIL, _WATER)
    _blur(_WATER, settings["water_blur"])
    _copy_grid(_WET, _WETNESS)
    _blur(_WETNESS, settings["mask_blur"])
    _clamp_grid(_WETNESS, 0.0, 1.0)
    _write_heights(terrain_block, settings)

    seed_count = _count_cells(_SEED_DIST, lambda value: value <= 1.0e-6)
    print(f"Basin seeds: {seed_count} wet cells, cell {spacing:.0f}.")
    for stats in history:
        print(
            f"Basin round {stats['round']}: wet {stats['wet']} "
            f"births {stats['births']} deaths {stats['deaths']} cap {stats['cap']}"
        )

    last_debug = {
        "cell": spacing,
        "rounds": history,
        "seed_count": seed_count,
        "settings": settings,
    }
    return last_debug
