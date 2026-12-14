import numpy as np
import random, math, time
from railmancer import lines, sectors, tools, terrain, cfg, noisefield

# Grid helpers plus the sector height field.
# Each grid value lives in a one-element list so sectors.merge_edges can make
# two sectors share a vertex by sharing the list. The virgin surface is the
# river basin (basin.py): it keeps its own working grids on this same sector,
# aliases them across linked neighbors, and writes the height grid here.
# A stacked sector is a separate grid. The older slope-limited ramp is still
# here when virgin_terrain is "ramp". Cut-and-fill then cuts channels and
# fills embankments. Query helpers (query_field, query_alpha) still
# interpolate those grids.


def get_four_nearest_noise_values(
    grid, LeftXCoord, RightXCoord, TopYCoord, BottomYCoord
):

    Limit = len(grid)

    if LeftXCoord < 0 or LeftXCoord > Limit:
        return False
    if RightXCoord < 0 or RightXCoord > Limit:
        return False
    if TopYCoord < 0 or TopYCoord > Limit:
        return False
    if BottomYCoord < 0 or BottomYCoord > Limit:
        return False

    BottomLeftCornerAlpha = grid[LeftXCoord][BottomYCoord][0]
    TopLeftCornerAlpha = grid[LeftXCoord][TopYCoord][0]
    BottomRightCornerAlpha = grid[RightXCoord][BottomYCoord][0]
    TopRightCornerAlpha = grid[RightXCoord][TopYCoord][0]

    if BottomLeftCornerAlpha is False:
        return False
    if TopLeftCornerAlpha is False:
        return False
    if BottomRightCornerAlpha is False:
        return False
    if TopRightCornerAlpha is False:
        return False

    return (
        BottomLeftCornerAlpha,
        TopLeftCornerAlpha,
        BottomRightCornerAlpha,
        TopRightCornerAlpha,
    )


def field_interpolator(sector_object, field, noise_x, noise_y):

    if sector_object is None:
        return False

    # Last cell that still has a +1 neighbor. The grid is built
    # noise_grid_per_sector cells on a side, indexed from 0, so that
    # cell is noise_grid_per_sector - 2. The real grid length caps it.
    grid = sector_object["grid"][field]
    span = len(grid)
    if span < 2:
        return False
    last_cell = min(
        max(int(cfg.get("noise_grid_per_sector")) - 2, 0),
        span - 2,
    )
    LeftXCoord = min(math.floor(noise_x), last_cell)
    BottomYCoord = min(math.floor(noise_y), last_cell)

    RightXCoord, TopYCoord = LeftXCoord + 1, BottomYCoord + 1

    Corners = get_four_nearest_noise_values(
        sector_object["grid"][field], LeftXCoord, RightXCoord, TopYCoord, BottomYCoord
    )

    if Corners == False:
        return False

    (
        BottomLeftCornerAlpha,
        TopLeftCornerAlpha,
        BottomRightCornerAlpha,
        TopRightCornerAlpha,
    ) = Corners

    interp_ratio_x = noise_x - LeftXCoord
    interp_ratio_y = noise_y - BottomYCoord

    interpolated_x_start = BottomLeftCornerAlpha + interp_ratio_x * (
        BottomRightCornerAlpha - BottomLeftCornerAlpha
    )
    interpolated_x_end = TopLeftCornerAlpha + interp_ratio_x * (
        TopRightCornerAlpha - TopLeftCornerAlpha
    )

    output = interpolated_x_start + interp_ratio_y * (
        interpolated_x_end - interpolated_x_start
    )

    return output


def convert_noise_to_real_pos(noise_x, noise_y, sector_data):

    sector_x, sector_y = sector_data["x"], sector_data["y"]

    # sector x/y are integers relative to the overall grid (-3 to 4)
    # virtual x/y are floats fractions within the sector (0 to 1)
    # noise x/y are integers related to points within the sector (0 to span-1)

    virtual_x = noise_x / (cfg.get("noise_grid_per_sector") - 1)
    virtual_y = noise_y / (cfg.get("noise_grid_per_sector") - 1)

    real_x = (sector_x + virtual_x) * cfg.get("sector_real_size")
    real_y = (sector_y + virtual_y) * cfg.get("sector_real_size")

    return real_x, real_y


def convert_real_to_noise_pos(position, sector_data):

    sector_x, sector_y = sector_data["x"], sector_data["y"]
    real_x, real_y, _ = position

    # sector x/y are integers relative to the overall grid (-3 to 4)
    # virtual x/y are floats fractions within the sector (0 to 1)
    # noise x/y are integers related to points within the sector (0 to span-1)

    virtual_x = (real_x / cfg.get("sector_real_size")) - sector_x
    virtual_y = (real_y / cfg.get("sector_real_size")) - sector_y

    noise_x = virtual_x * (cfg.get("noise_grid_per_sector") - 1)
    noise_y = virtual_y * (cfg.get("noise_grid_per_sector") - 1)

    return noise_x, noise_y


def sector_vertical_limits(sector_data, terrain_block):

    # Floor and ceiling are brushes. The displacement has to stay inside them
    # or the corner of the sector shows the void. These are limits, not targets.
    lo = sector_data["floor"] * 16 + terrain_block["height_terrain_minimum_to_floor"]
    hi = sector_data["ceiling"] * 16 - terrain_block["height_terrain_minimum_to_ceiling"]
    if hi < lo:
        hi = lo
    return lo, hi


# Cut-and-fill writes the height grid. Until that runs, the grid from
# generate_sector_heightmaps is the floor/ceiling envelope plus a blank
# height field, and displacements would sample zeros.
_surface_ready = False
# Basin mode carves the surface generate_virgin_terrain wrote. If that
# stage was commented out, the grid is still the blank field, and carving
# it would fill from zero. The ramp is the surface used instead.
_virgin_written = False


def height_surface_ready():

    return _surface_ready


def reset_session():

    global _surface_ready, _virgin_written
    _surface_ready = False
    _virgin_written = False


def _height_grids_present():

    # An empty sector map is fine: the loops below just do not run.
    # A sector with no height grid means generate_sector_heightmaps was
    # commented out, and the later passes have nothing to write.
    for sector_data in sectors.get_all().values():
        grid = sector_data.get("grid") or {}
        if "height" not in grid:
            return False
    return True


def generate_sector_heightmaps():

    # minmap / maxmap start as the local floor and ceiling limits. They are
    # not a ramp. The ramp is built later, inside those limits. Spreading
    # (sectors.blur_min_max_grids) then pulls a high floor or a low ceiling
    # across the border at the configured slope.

    global _surface_ready, _virgin_written
    _surface_ready = False
    _virgin_written = False

    terrain_block = terrain.get()
    span = cfg.get("noise_grid_per_sector")

    for sector_data in sectors.get_all().values():

        sector_data["grid"]["minmap"] = tools.blank_list_grid(2, span, 0)
        sector_data["grid"]["maxmap"] = tools.blank_list_grid(2, span, 0)
        sector_data["grid"]["height"] = tools.blank_list_grid(2, span, 0)

        lo, hi = sector_vertical_limits(sector_data, terrain_block)

        for noise_x in range(span):
            for noise_y in range(span):
                sector_data["grid"]["minmap"][noise_x][noise_y][0] = lo
                sector_data["grid"]["maxmap"][noise_x][noise_y][0] = hi

    tools.stopwatch_click("submodule", "Sector Generation done")


def _track_samples(sector_data, x, y, radius, scan_cap):

    # Samples inside a radius, nearest first. A fixed k of 6-8 only reaches
    # a couple of hundred units along the near rail, so the other rail pops
    # into the set already closer than the near one and the blended z jumps.
    # The radius is chosen by the caller from the nearest hit. The cap is
    # only a safety stop.
    #
    # A capped scan asks the tree for those k nearest inside the radius,
    # instead of pulling the whole ball into Python to measure and sort.
    # scipy's distance_upper_bound is exclusive, and the ball kept a sample
    # sitting exactly on the radius, so the bound is the next float above
    # it. Slots past the last in-range neighbor come back infinite, with
    # index len(points). Nothing inside the radius still falls back to the
    # single nearest sample. scan_cap <= 0 means no cap: that is the ball.
    tree = sector_data.get("kdtree")
    points = sector_data.get("points")
    if points is None:
        points = sector_data.get("kdtree_data")
    if tree is None or points is None or len(points) == 0:
        return []

    if len(points) == 1:
        point = points[0]
        dist = math.hypot(float(point[0]) - x, float(point[1]) - y)
        return [(dist, float(point[0]), float(point[1]), float(point[2]))]

    cap = int(scan_cap)
    if cap <= 0:
        return _track_samples_ball(tree, points, x, y, radius)

    # More neighbors than the tree holds would only pad the tail with
    # infinite distances. Asking for that many also allocates the tail.
    k = cap if cap < len(points) else len(points)
    bound = math.nextafter(float(radius), math.inf)
    dists, idxs = tree.query((x, y), k=k, distance_upper_bound=bound)

    samples = []
    n_points = len(points)
    for dist, idx in zip(np.atleast_1d(dists), np.atleast_1d(idxs)):
        dist = float(dist)
        idx = int(idx)
        # Missing neighbors: infinite distance, idx == len(points).
        if not math.isfinite(dist) or idx < 0 or idx >= n_points:
            continue
        point = points[idx]
        samples.append((dist, float(point[0]), float(point[1]), float(point[2])))
    if samples:
        return samples

    dist, idx = tree.query((x, y))
    idx = int(idx)
    dist = float(dist)
    if idx < 0 or idx >= n_points or not math.isfinite(dist):
        return []
    point = points[idx]
    return [(dist, float(point[0]), float(point[1]), float(point[2]))]


def _track_samples_ball(tree, points, x, y, radius):

    # Uncapped neighborhood. The ball, Python distances, nearest first.
    # An empty ball falls back to the single nearest sample, even outside.
    idxs = tree.query_ball_point((x, y), radius)
    if not idxs:
        dist, idx = tree.query((x, y))
        idxs = [int(idx)]
        dists = [float(dist)]
    else:
        dists = None

    samples = []
    n_points = len(points)
    for n, idx in enumerate(idxs):
        idx = int(idx)
        if idx < 0 or idx >= n_points:
            continue
        point = points[idx]
        px, py, pz = float(point[0]), float(point[1]), float(point[2])
        if dists is None:
            dist = math.hypot(px - x, py - y)
        else:
            dist = dists[n]
        if not math.isfinite(dist):
            continue
        samples.append((dist, px, py, pz))

    samples.sort(key=lambda sample: sample[0])
    return samples


def _smooth_min_pair(a, b, blend):

    # Polynomial smooth-min. Outside `blend` it is exactly min(a, b), so a
    # far rail does not pull the distance down. Inside the blend the crease
    # is rounded; when a == b the result is min - blend/4, a shallow saddle
    # rather than a V. Log-sum-exp is not used: with a pile of samples it
    # subtracts log(n)/sharpness and the distance collapses to 0.
    if blend <= 0.0:
        return a if a < b else b
    diff = abs(a - b)
    if diff >= blend:
        return a if a < b else b
    h = (blend - diff) / blend
    smaller = a if a < b else b
    return smaller - h * h * blend * 0.25


def _smooth_min_tracks(distances, blend):

    if not distances:
        return 0.0
    ordered = sorted(distances)
    acc = ordered[0]
    for dist in ordered[1:]:
        acc = _smooth_min_pair(acc, dist, blend)
    return acc


def _blended_track_z(tracks, power):

    # One weight per rail, not per sample. On the midline the two distances
    # match and z is the average. A rail under the query owns the answer.
    power = max(float(power), 0.01)
    touching = [track[3] for track in tracks if track[0] <= 1.0]
    if touching:
        return sum(touching) / len(touching)

    total = 0.0
    weight_sum = 0.0
    for dist, _x, _y, z in tracks:
        weight = 1.0 / (max(dist, 1.0) ** power)
        total += weight * z
        weight_sum += weight
    return total / weight_sum


def _within_horizontal(dx, dy, cluster_xy):

    # numpy.hypot and math.hypot differ by one ulp, and that flips a sample
    # sitting on cluster_xy. Recheck that band with math.hypot. Pairs away
    # from the limit already compare the same.
    dist = np.hypot(dx, dy)
    within = dist <= cluster_xy
    if not math.isfinite(cluster_xy):
        return within
    band = float(np.spacing(np.float64(cluster_xy))) * 4.0
    near = np.abs(dist - cluster_xy) <= band
    if not near.any():
        return within
    xs = dx[near]
    ys = dy[near]
    checked = np.empty(xs.size, dtype=bool)
    for index in range(xs.size):
        checked[index] = (
            math.hypot(float(xs[index]), float(ys[index])) <= cluster_xy
        )
    within[near] = checked
    return within


def _distinct_tracks(samples, cluster_xy, cluster_z, limit, blend):

    # Chain samples into rails. A sample joins an earlier rail when it is
    # within cluster_z and cluster_xy of any earlier sample, not only the
    # sample that started the rail. Checking only that start splits one
    # tangent once the chain runs longer than cluster_xy. Stop once we
    # already have enough rails and this sample is past the saddle blend —
    # anything further cannot move the smooth distance.
    #
    # The joins are one pairwise matrix. Walking them in order keeps the
    # same acceptance and the same early stop as the per-sample scan.
    n = len(samples)
    if n == 0:
        return []
    if n == 1:
        dist, x, y, z = samples[0]
        return [(dist, x, y, z)]

    pts = np.asarray(samples, dtype=np.float64)
    dx = pts[:, 1, None] - pts[None, :, 1]
    dy = pts[:, 2, None] - pts[None, :, 2]
    close = np.abs(pts[:, 3, None] - pts[None, :, 3]) <= cluster_z
    close &= _within_horizontal(dx, dy, cluster_xy)
    # Earlier rows only. The diagonal would be a sample against itself.
    joined = np.tril(close, k=-1).any(axis=1)

    tracks = []
    for index in range(n):
        if joined[index]:
            continue
        dist, x, y, z = samples[index]
        tracks.append((dist, x, y, z))
        if len(tracks) >= limit and dist > tracks[0][0] + blend:
            break
        if len(tracks) >= max(limit, 1) * 3:
            break
    return tracks


def track_field(sector_data, x, y, terrain_block):

    # Smooth distance and a blended rail height, plus the distinct nearby
    # rails the carve has to clear. No samples → "this node is not near track".
    tree = sector_data.get("kdtree")
    points = sector_data.get("points")
    if points is None:
        points = sector_data.get("kdtree_data")
    if tree is None or points is None or len(points) == 0:
        return {"distance": 1e10, "z": None, "tracks": [], "nearest": 1e10}

    nearest_dist, _idx = tree.query((x, y))
    nearest_dist = float(nearest_dist)
    if not math.isfinite(nearest_dist):
        return {"distance": 1e10, "z": None, "tracks": [], "nearest": 1e10}

    blend = max(float(terrain_block.get("track_smooth_length", 240)), 1.0)
    ratio = max(float(terrain_block.get("track_blend_ratio", 4.0)), 1.0)
    # Far enough that a second rail still in the saddle blend is in the ball,
    # including when we are sitting on the near rail (nearest ≈ 0).
    radius = max(nearest_dist * ratio, nearest_dist + blend, blend)
    samples = _track_samples(
        sector_data,
        x,
        y,
        radius,
        terrain_block.get("track_field_scan_cap", 96),
    )
    if not samples:
        return {"distance": 1e10, "z": None, "tracks": [], "nearest": nearest_dist}

    tracks = _distinct_tracks(
        samples,
        float(terrain_block.get("track_cluster_distance", 200)),
        float(terrain_block.get("track_cluster_height", 64)),
        int(terrain_block.get("track_carve_count", 3)),
        blend,
    )
    if not tracks:
        return {"distance": 1e10, "z": None, "tracks": [], "nearest": nearest_dist}

    distance = _smooth_min_tracks([track[0] for track in tracks], blend)
    return {
        "distance": max(0.0, distance),
        "z": _blended_track_z(tracks, terrain_block.get("track_z_power", 2)),
        "tracks": tracks,
        "nearest": nearest_dist,
    }


def ramp_rise(run, target_rise, near_slope, flank_slope, near_run):

    # Height above the rail bed after `run` units of horizontal travel.
    #
    # The slope envelope starts at near_slope (the cut shoulder, 2:1 in the
    # shipped config — the same rise/run as noise_floor_ceiling_spillover_slope)
    # and eases down toward flank_slope (about 1:1, gentler than the cut).
    # That envelope is integrated into u(run). The actual rise is
    # target * (1 - exp(-u / target)): derivative at the rail is near_slope,
    # it never exceeds the envelope, and it eases off to 0 as it approaches
    # the target instead of riding a straight line into the ceiling.
    #
    # A short sector has a small target, so the exp term dies quickly and the
    # horizon is up within a sector. A tall sector has a large target, so the
    # same shoulder slope only covers a fraction of the headroom and the rest
    # of the hillside stays near flank_slope. No cliff, no squashed short sector.
    if run <= 0.0 or target_rise <= 0.0:
        return 0.0

    near_slope = max(float(near_slope), 0.0)
    flank_slope = min(max(float(flank_slope), 0.0), near_slope)
    near_run = max(float(near_run), 1.0)

    extra = near_slope - flank_slope
    decay = math.exp(-run / near_run)
    integrated = flank_slope * run + extra * near_run * (1.0 - decay)
    return target_rise * (1.0 - math.exp(-integrated / target_rise))


def _slope_cap(terrain_block):

    # Reuse the existing cut steepness when a terrain block does not say.
    # noise_floor_ceiling_spillover_slope is 2 in the shipped config: 2 up, 1 across.
    if "ramp_near_slope" in terrain_block:
        return float(terrain_block["ramp_near_slope"])
    return float(cfg.get("noise_floor_ceiling_spillover_slope"))


def carve_deviation(distance, terrain_block, slope_cap):

    # How far above or below the rail bed the ground is allowed to be.
    # The power curve is the old cut: flat across cut_basewidth, then
    # steepening. A pointwise min() against `slope * run` does not actually
    # cap the slope — the curve sits under the line and then catches up in
    # one steep step. Instead, follow the power curve only while its
    # derivative is under the cap, and continue in a straight line at
    # slope_cap after that. The trench wall eases up to the cut slope
    # (2:1 in the shipped config) and never goes past it.
    run = max(0.0, distance - terrain_block["cut_basewidth"])
    scale = float(terrain_block["cut_scale"])
    if scale <= 0.0 or run <= 0.0:
        return 0.0

    power = float(terrain_block["cut_power"])
    slump = float(terrain_block["cut_slump"])
    raw = math.pow(run / scale, power) * scale * slump
    if slope_cap <= 0.0:
        return raw

    if power <= 1.0:
        return min(raw, run * slope_cap)

    # raw'(run) = power * slump * (run/scale)^(power-1)
    deriv = power * slump * math.pow(run / scale, power - 1.0)
    if deriv <= slope_cap:
        return raw

    ratio = slope_cap / (power * slump)
    run_hit = scale * math.pow(ratio, 1.0 / (power - 1.0))
    raw_hit = math.pow(run_hit / scale, power) * scale * slump
    return raw_hit + slope_cap * (run - run_hit)


def _carve_bounds(tracks, terrain_block):

    # Highest floor and lowest ceiling of the per-rail windows. Same fold
    # as the carve: when the windows miss each other, lower is pulled up
    # to upper and the upper edge wins.
    if not tracks:
        return None

    slope_cap = _slope_cap(terrain_block)
    offset = terrain_block["height_track_to_terrain"]
    lower = None
    upper = None

    for dist, _x, _y, z in tracks:
        bed = z + offset
        deviation = carve_deviation(dist, terrain_block, slope_cap)
        low = bed - deviation
        high = bed + deviation
        lower = low if lower is None else max(lower, low)
        upper = high if upper is None else min(upper, high)

    if lower > upper:
        lower = upper
    return lower, upper


def carve_to_tracks(height, tracks, terrain_block):

    # Every distinct nearby rail contributes a window around its own bed.
    # The ground has to sit in ALL of those windows. The upper edge is what
    # stops a second, lower rail from being buried. If the windows do not
    # overlap (two rails at very different heights in the same cut), the
    # upper edge wins: leave the higher rail in the air rather than fill
    # over the lower one.
    bounds = _carve_bounds(tracks, terrain_block)
    if bounds is None:
        return height
    lower, upper = bounds
    return min(max(height, lower), upper)


def _clamp_window(lo, hi, tracks, terrain_block):

    # clamp(lo, hi) -> carve -> clamp(lo, hi), as one closed window.
    #
    # tools.clamped sorts its limits, and _node_limits already returns
    # lo <= hi, so the envelope is [lo, hi]. Carve is itself a clamp, to
    # [lower, upper]. min and max return one of their inputs, so folding
    # the three clamps together is exact:
    #
    #   wlo = max(lo, lower)
    #   whi = min(hi, upper)
    #
    # when the two intervals meet. When the carve misses the envelope the
    # intersection is empty and the last clamp pins every height to the
    # near side: lo if the carve sits below, hi if it sits above. No rails
    # means the carve is the identity and the window is the envelope.
    if lo > hi:
        lo, hi = hi, lo
    bounds = _carve_bounds(tracks, terrain_block)
    if bounds is None:
        return lo, hi
    lower, upper = bounds
    wlo = max(lo, lower)
    whi = min(hi, upper)
    if wlo > whi:
        if upper < lo:
            return lo, lo
        return hi, hi
    return wlo, whi


def _node_limits(sector_data, noise_x, noise_y, terrain_block):

    local_lo, local_hi = sector_vertical_limits(sector_data, terrain_block)
    lo = sector_data["grid"]["minmap"][noise_x][noise_y][0]
    hi = sector_data["grid"]["maxmap"][noise_x][noise_y][0]
    lo = max(lo, local_lo)
    hi = min(hi, local_hi)
    if lo > hi:
        # A high floor spreading in from one neighbor and a low ceiling from
        # another can cross. Fall back to this sector's own box; the clamp
        # pass then projects shared nodes into every sector that owns them.
        return local_lo, local_hi
    return lo, hi


def _mountain_mask(terrain_block, x, y, z):

    raw = noisefield.sample_named(terrain_block, "mountain", x, y, z)
    raw = tools.clamped(raw, -1.0, 1.0)
    coverage = float(terrain_block.get("mountain_coverage", 0.45))
    gain = float(terrain_block.get("mountain_gain", 1.35))
    # Bias the signed field so `coverage` is roughly how much of the map is
    # mountainous, then smoothstep it into a 0..1 mask. This is a bias, not
    # an exact area fraction — the warp and the octaves move it around.
    shifted = raw * gain + (coverage - 0.5) * 2.0
    unit = tools.clamped(shifted * 0.5 + 0.5, 0.0, 1.0)
    return unit * unit * (3.0 - 2.0 * unit)


def _terrace_run(run, terrain_block, x, y, z):

    # Move the distance the ramp is evaluated at. Where the noise rises along
    # the slope the ramp is sampled further ahead (a steeper pitch); where it
    # falls, the ramp is sampled behind (a bench / a hold). The amplitude is
    # in map units and is meant to stay under about a sixth of the terrace
    # wavelength, so the warp is mostly monotone as you walk away from the rail.
    amplitude = float(terrain_block.get("terrace_distance", 0.0))
    if amplitude == 0.0 or run <= 0.0:
        return run
    noise = tools.clamped(
        noisefield.sample_named(terrain_block, "terrace", x, y, z), -1.0, 1.0
    )
    # Full warp is reached over one amplitude of travel. A node just outside
    # the flat pad is not thrown hundreds of units up the ramp.
    fade = min(1.0, run / amplitude)
    return max(0.0, run + amplitude * noise * fade)


def height_at_node(sector_data, noise_x, noise_y, terrain_block):

    real_x, real_y = convert_noise_to_real_pos(noise_x, noise_y, sector_data)
    # Stacked sectors must not sample the same horizontal slice of noise.
    noise_z = sector_data["floor"] * 16
    info = track_field(sector_data, real_x, real_y, terrain_block)
    lo, hi = _node_limits(sector_data, noise_x, noise_y, terrain_block)

    if info["z"] is None:
        bed = lo
    else:
        bed = info["z"] + terrain_block["height_track_to_terrain"]
    bed = tools.clamped(bed, lo, hi)

    headroom = hi - bed
    mask = _mountain_mask(terrain_block, real_x, real_y, noise_z)
    fraction = tools.linterp(
        float(terrain_block.get("flat_horizon_fraction", 0.3)),
        float(terrain_block.get("mountain_horizon_fraction", 0.95)),
        mask,
    )
    target = headroom * fraction

    flat = float(terrain_block.get("height_terrain_flat_in_radius_around_track", 0.0))
    run = max(0.0, info["distance"] - flat)
    run = _terrace_run(run, terrain_block, real_x, real_y, noise_z)
    rise = ramp_rise(
        run,
        target,
        _slope_cap(terrain_block),
        float(terrain_block.get("ramp_flank_slope", 1.0)),
        float(terrain_block.get("ramp_near_run", 512)),
    )

    detail = float(terrain_block.get("detail_amplitude", 0.0))
    if detail != 0.0:
        grit = noisefield.sample_named(terrain_block, "detail", real_x, real_y, noise_z)
        rise += detail * grit

    height = tools.clamped(bed + rise, lo, hi)
    height = carve_to_tracks(height, info["tracks"], terrain_block)
    height = tools.clamped(height, lo, hi)
    # Same lo/hi and the same rails the three lines above just used.
    _store_clamp_window(
        sector_data, noise_x, noise_y, lo, hi, info["tracks"], terrain_block
    )
    return height


def _store_clamp_window(sector_data, noise_x, noise_y, lo, hi, tracks, terrain_block):

    # One window per node, owned by this sector. minmap, maxmap, and height
    # share edge vertices across sectors; these grids do not. A corner that
    # two sectors both own is still clamped by each of them, with that
    # sector's rails and that sector's floor and ceiling.
    grid = sector_data["grid"]
    span = len(grid["height"])
    lo_grid = grid.get("clamp_lo")
    hi_grid = grid.get("clamp_hi")
    if (
        lo_grid is None
        or hi_grid is None
        or len(lo_grid) != span
        or len(hi_grid) != span
    ):
        lo_grid = tools.blank_list_grid(2, span, None)
        hi_grid = tools.blank_list_grid(2, span, None)
        grid["clamp_lo"] = lo_grid
        grid["clamp_hi"] = hi_grid

    wlo, whi = _clamp_window(lo, hi, tracks, terrain_block)
    lo_grid[noise_x][noise_y][0] = wlo
    hi_grid[noise_x][noise_y][0] = whi


def _stored_clamp_window(sector_data, noise_x, noise_y):

    grid = sector_data.get("grid")
    if not grid:
        return None
    lo_grid = grid.get("clamp_lo")
    hi_grid = grid.get("clamp_hi")
    if not lo_grid or not hi_grid:
        return None
    if (
        noise_x < 0
        or noise_y < 0
        or noise_x >= len(lo_grid)
        or noise_y >= len(lo_grid)
    ):
        return None
    lo = lo_grid[noise_x][noise_y][0]
    hi = hi_grid[noise_x][noise_y][0]
    if lo is None or hi is None:
        return None
    return lo, hi


def clamp_existing_height(sector_data, noise_x, noise_y, terrain_block, height):

    # Used after a blur pass. The blurred value is kept; it is only pulled
    # back into the floor/ceiling envelope and into every nearby rail's carve.
    # Doing this every pass is what makes the neighbors slope into the cut
    # instead of the average lifting the ground back over the rails.
    #
    # Rails and the envelope do not move during relax, so the contours pass
    # stores the window and this is a min/max. A node with no stored window
    # (a clamp before contours) recomputes the old sequence.
    window = _stored_clamp_window(sector_data, noise_x, noise_y)
    if window is not None:
        wlo, whi = window
        return min(max(height, wlo), whi)

    real_x, real_y = convert_noise_to_real_pos(noise_x, noise_y, sector_data)
    info = track_field(sector_data, real_x, real_y, terrain_block)
    lo, hi = _node_limits(sector_data, noise_x, noise_y, terrain_block)
    height = tools.clamped(height, lo, hi)
    height = carve_to_tracks(height, info["tracks"], terrain_block)
    return tools.clamped(height, lo, hi)


def virgin_terrain_mode(terrain_block=None):

    # "basin" is the river basin. "ramp" keeps the slope-limited ramp in
    # height_at_node as the surface this pass writes. Anything else is the basin.
    if terrain_block is None:
        terrain_block = terrain.get()
    mode = str(terrain_block.get("virgin_terrain", "basin")).strip().lower()
    if mode in ("ramp", "legacy"):
        return "ramp"
    return "basin"


def generate_virgin_terrain():

    # Writes the height grid inside the floor/ceiling envelope. Basin mode
    # builds that surface on per-sector working grids so a stacked layer does
    # not inherit the river below it. The carve runs after this and is what
    # cuts channels and fills embankments. Ramp mode leaves the grid alone;
    # cut-and-fill still builds that surface.
    global _virgin_written
    _virgin_written = False
    if not _height_grids_present():
        print("Virgin terrain skipped: no height grids.")
        return
    if virgin_terrain_mode() != "basin":
        tools.stopwatch_click("submodule", "Virgin terrain left to the ramp")
        return
    from railmancer import basin

    basin.apply(terrain.get())
    _virgin_written = True
    tools.stopwatch_click("submodule", "Virgin terrain done")


def _height_border_owners():

    # id(shared list) -> [(sector, x, y, cell), ...]. merge_edges aliases
    # the border lists, including the diagonal corner. Interior cells are
    # not in here. A cell owned by one sector is not a shared border.
    found = {}
    for sector in sectors.get_all().values():
        grid = (sector.get("grid") or {}).get("height")
        if not grid:
            continue
        span = len(grid)
        if span == 0:
            continue
        last = span - 1
        seen = set()
        for i in range(span):
            for x, y in ((i, 0), (i, last), (0, i), (last, i)):
                cell = grid[x][y]
                marker = id(cell)
                if marker in seen:
                    continue
                seen.add(marker)
                found.setdefault(marker, []).append((sector, x, y, cell))
    return found


def _intersect_bands(bands):

    lo = max(band[0] for band in bands)
    hi = min(band[1] for band in bands)
    if lo <= hi:
        return lo, hi
    return None


def _shared_border_band(group, terrain_block):

    # Intersection of every linked owner's [lo, hi], also held 16 units
    # off that owner's floor and ceiling. The same number is written no
    # matter which sector runs last.
    from railmancer.compile import displacement_height_band

    envelopes = []
    capped = []
    for sector, noise_x, noise_y, _cell in group:
        lo, hi = _node_limits(sector, noise_x, noise_y, terrain_block)
        envelopes.append((lo, hi))
        cap_lo, cap_hi = displacement_height_band(sector)
        lo = max(lo, cap_lo)
        hi = min(hi, cap_hi)
        if lo > hi:
            lo, hi = cap_lo, cap_hi
        capped.append((lo, hi))
    hit = _intersect_bands(capped)
    if hit:
        return hit
    hit = _intersect_bands(envelopes)
    if hit:
        return hit
    lo = max(band[0] for band in envelopes)
    return lo, lo


def _write_heights(terrain_block, compute, on_sector=None):

    # compute(sector, x, y, incoming) -> height this sector wants.
    # Shared border lists are one cell. Writing each sector in dict order
    # used to leave the last sector's value in that cell, even when it sat
    # outside a neighbor's floor or ceiling. Every owner proposes from the
    # pre-pass height, and the cell keeps the highest proposal that still
    # sits in the intersection.
    owners = _height_border_owners()
    originals = {}
    cells = {}
    for marker, group in owners.items():
        if len(group) < 2:
            continue
        cell = group[0][3]
        originals[marker] = cell[0]
        cells[marker] = cell

    proposals = {marker: [] for marker in originals}

    for sector_data in sectors.get_all().values():
        height = sector_data["grid"]["height"]
        span = len(height)
        for noise_x in range(span):
            for noise_y in range(span):
                cell = height[noise_x][noise_y]
                marker = id(cell)
                incoming = originals.get(marker, cell[0])
                value = compute(sector_data, noise_x, noise_y, incoming)
                if marker in proposals:
                    proposals[marker].append(value)
                else:
                    cell[0] = value
        if on_sector is not None:
            on_sector()

    for marker, values in proposals.items():
        lo, hi = _shared_border_band(owners[marker], terrain_block)
        if not values:
            continue
        if lo > hi:
            cells[marker][0] = lo
            continue
        cells[marker][0] = max(min(max(value, lo), hi) for value in values)


def _ramp_and_carve(terrain_block):

    # The older virgin surface: slope-limited ramp, then the rail carve.
    # Each node keeps the clamp window just applied, so the relax passes
    # do not rebuild the track field to put it back.
    global _surface_ready
    contours = tools.progress("Contours", len(sectors.get_all()))
    done = 0

    def compute(sector_data, noise_x, noise_y, _incoming):
        return height_at_node(sector_data, noise_x, noise_y, terrain_block)

    def _counted():
        nonlocal done
        done += 1
        contours(done)

    _write_heights(terrain_block, compute, _counted)

    contours.finish()
    _surface_ready = True
    tools.stopwatch_click("submodule", "Contours Pass completed")


def _carve_existing_surface(terrain_block):

    # The virgin surface is already in the height grid. Pull every node
    # into the track windows: ground above the window is cut into a channel,
    # ground below it is filled into an embankment. A deep dip stays fill.
    # The window is stored the same way the ramp pass stored it, so relax
    # can clamp without asking the track field again.
    global _surface_ready
    contours = tools.progress("Contours", len(sectors.get_all()))
    done = 0

    def compute(sector_data, noise_x, noise_y, incoming):
        real_x, real_y = convert_noise_to_real_pos(noise_x, noise_y, sector_data)
        info = track_field(sector_data, real_x, real_y, terrain_block)
        lo, hi = _node_limits(sector_data, noise_x, noise_y, terrain_block)
        value = tools.clamped(incoming, lo, hi)
        value = carve_to_tracks(value, info["tracks"], terrain_block)
        value = tools.clamped(value, lo, hi)
        _store_clamp_window(
            sector_data,
            noise_x,
            noise_y,
            lo,
            hi,
            info["tracks"],
            terrain_block,
        )
        return value

    def _counted():
        nonlocal done
        done += 1
        contours(done)

    _write_heights(terrain_block, compute, _counted)

    contours.finish()
    _surface_ready = True
    tools.stopwatch_click("submodule", "Contours Pass completed")


def cut_and_fill_sector_heightmaps():

    if not _height_grids_present():
        print("Contours skipped: no height grids. Generate heightmaps first.")
        return
    terrain_block = terrain.get()
    # Basin carves the virgin surface. Without that stage the grid is still
    # blank, so the older ramp is built instead of filling up from zero.
    if virgin_terrain_mode(terrain_block) == "basin" and _virgin_written:
        _carve_existing_surface(terrain_block)
        return
    _ramp_and_carve(terrain_block)


def clamp_heightmaps(terrain_block=None, on_sector=None):

    if terrain_block is None:
        terrain_block = terrain.get()

    def compute(sector_data, noise_x, noise_y, incoming):
        return clamp_existing_height(
            sector_data, noise_x, noise_y, terrain_block, incoming
        )

    _write_heights(terrain_block, compute, on_sector)


def relax_heightmaps():

    # Blur, then re-clamp, and repeat. The clamp writes back into the shared
    # edge cells, so the next blur sees the cut and the floor/ceiling and
    # pulls the neighbors toward them. The window was stored per sector
    # during contours; rails and the envelope do not move here.
    if not _height_grids_present():
        print("Relax skipped: no height grids.")
        return
    terrain_block = terrain.get()
    passes = max(int(terrain_block.get("height_blur_passes", 3)), 0)
    total = (passes + 1) * len(sectors.get_all())
    relaxing = tools.progress("Relax", total)
    done = 0

    def _counted():
        nonlocal done
        done += 1
        relaxing(done)

    for _ in range(passes):
        sectors.blur_heightmap_grid(announce=False)
        clamp_heightmaps(terrain_block, _counted)

    clamp_heightmaps(terrain_block, _counted)
    relaxing.finish()
    tools.stopwatch_click("submodule", "Heightmap relaxed")


def query_field(field, position, sector_data=None) -> float:

    if sector_data is None:

        sector_data = sectors.get(sectors.get_sector_id_at_position(position))

    if sector_data is None:
        return 8.8888  # special "this value does not exist" float

    else:

        noise_x, noise_y = convert_real_to_noise_pos(position, sector_data)

        height = field_interpolator(sector_data, field, noise_x, noise_y)

        return height


def curb_noise(v):
    """if v < -curb_start:
        residual = (v + curb_start) * (curb_width)
        return -curb_start + residual

    elif v > curb_start:
        residual = (v - curb_start) * (curb_width)
        return curb_start + residual
    else:
        return v"""
    if v > 0.5 or v < -0.5:
        return -v
    else:
        return v


def sample_realspace_noise(position):

    # Surface grit. The big mountain shape is the "mountain" field; this is
    # the small roughness added on top of the ramp. Kept as a function because
    # older call sites asked for "the" realspace noise.
    x, y, z = position
    return noisefield.sample_named(terrain.get(), "detail", x, y, z)


def height_sample(real_x, real_y, samples, radius, sector_data) -> list[float]:

    guess_z = query_field("height", (real_x, real_y, 0), sector_data)

    # start with one in the center for good measure
    Heights = [guess_z]

    SectorSize = 360 / samples
    Arm = [radius, 0]

    for Slice in range(samples):

        offset = tools.rot2(Arm, Slice * SectorSize)

        Example = query_field(
            "height", (real_x + offset[0], real_y + offset[1], guess_z)
        )

        if Example != 8.8888:
            Heights += [Example]

    return Heights


def query_alpha(position, Terrain, sector_data):

    Radius = 20
    MaxAlpha = 255

    Distance_To_Line, _ = sectors.distance_to_line(position, sector_data)

    HeightSamples = height_sample(position[0], position[1], 6, Radius, sector_data)

    # remake this to calculate the slope between the 2 steepest entries
    LocalSlope = (max(HeightSamples) - min(HeightSamples)) / (Radius * 2)
    SlopeTarget = Terrain.get("alpha_steepness_cutoff", 0.75)
    TransitionLength = Terrain.get("alpha_steepness_transition", 0.75)

    if TransitionLength == 0:
        SlopeMetric = 1 if LocalSlope < SlopeTarget else 0
    else:
        SlopeMetric = 0.5 - (LocalSlope - SlopeTarget) / TransitionLength

    DistanceMetric = (
        max(Distance_To_Line - Terrain.get("ballast_alpha_distance", 96), 0)
        / Terrain.get("ballast_alpha_slope", 200)
    ) * MaxAlpha
    SteepnessMetric = SlopeMetric * MaxAlpha
    NoiseMetric = random.uniform(-0.5, 0.5) * Terrain.get(
        "alpha_from_noise_multiplier", 50
    )
    TerrainMult = Terrain.get("alpha_multiplier", 1)

    BaseAlpha = min(DistanceMetric, SteepnessMetric)
    AdjustedAlpha = tools.scale(BaseAlpha, TerrainMult, MaxAlpha)

    return tools.clamped(AdjustedAlpha + NoiseMetric, 0, MaxAlpha)
