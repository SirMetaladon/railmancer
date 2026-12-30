import random, math, time, threading
from railmancer import tools, track, lines, vmfpy
from railmancer import cfg as TEST
from scipy.spatial import distance
import numpy as np

# This is an algoritm for pathing a mainline through the playable area without bumping into itself. Last part pending.

debug_overall_count: int = 0
logLength: float = 0

# Height mode: one absolute rail height per horizontal cell. No lists.
HeightTable: dict = {}
_border_override = None


def _fresh_stats():

    # rewound is inches actually popped. rewind_requests is the scheduled
    # distance for each backtrack: one block per REJECTIONS_PER_REWIND_BLOCK
    # rejections against the same wall, and 0 until the first block is earned.
    return {
        "attempts": 0,
        "placements": 0,
        "rejected": 0,
        "died": 0,
        "stuck": 0,
        "rewound": 0.0,
        "max_streak": 0,
        "resets": 0,
        "fresh_draws": 0,
        "rewind_requests": [],
        "result_miles": 0.0,
        "backtracks": 0,
        "root_returns": 0,
        "root_refills": 0,
        "backstop_refills": 0,
        "backstop_resets": 0,
        "backstop_checkpoint": 0,
        "backstop_hits": 0,
        "backstop_exhausted": 0,
        "deepest_rewind": 0.0,
        "deepest_steps": 0,
        "farthest": 0.0,
        "reject_reasons": {"border": 0, "height": 0, "other": 0},
        "trouble": {},
        "halted": 0,
    }


search_stats = _fresh_stats()

# initialize() sets the block sizes. create_rail_path calls it if the
# prepare stage was commented out. A search that never ran does not print
# a travel summary left over from an earlier call.
_initialized = False
_search_ran = False

# The root draw is the whole legal pool. A dead start is shuffled again
# this many times, then the search stops. The rollback backstop uses the
# same default. config.json can change both through
# trackhammer_root_and_backstop_redraw_limit.
ROOT_REFILL_LIMIT = 3

# One more block of rewind costs this many rejections against the same
# wall. Once the farthest point is past the backstop distance, rewind
# stops at the step on that limit instead of walking back to the start.
# A short streak still drops only the failed step.
REJECTIONS_PER_REWIND_BLOCK = 1000

# Trouble spots group by a quarter mile along the route.
_TROUBLE_BIN = 15840.0

_last_reject_reason = "other"

# IDE halt. Set while a search is running so F8 / the Halt button can
# stop the pass the same way the attempt cap does: keep the longest stub
# and let the later stages write the partial VMF.
_halt_event = threading.Event()
_halt_pump = None
_in_variation_loop = False


def request_halt():

    _halt_event.set()


def halt_requested():

    return _halt_event.is_set()


def clear_halt():

    _halt_event.clear()


def set_halt_pump(callback):

    global _halt_pump
    _halt_pump = callback


def _pump_halt():

    callback = _halt_pump
    if callback is not None:
        callback()


def _pos_key(node):

    # Pieces already popped at this joint. Rounded so two arrivals on the
    # same point and heading share one set. Heading is the direction string.
    return (tuple(round(float(c)) for c in node[0]), node[1])


def _mild_key(model):

    # |grade|. A stable sort keeps the shuffled order inside one grade.
    # generate_selection_of_possible_tracks sorts this descending, and the
    # search pops the tail, so the early tries are the mild end of the
    # band. Grade 1 is offered before grade 2. The steeper pieces show up
    # once the milder ones are gone.
    data = track.track_model_library.get(model)
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return 0
    try:
        return abs(int(data.get("GradeLevel", 0)))
    except (TypeError, ValueError):
        return 0


def reset_session():

    global HeightTable, search_stats, debug_overall_count, logLength
    global _border_override, _initialized, _search_ran, _last_reject_reason
    global _halt_pump, _in_variation_loop

    HeightTable = {}
    _border_override = None
    debug_overall_count = 0
    logLength = 0.0
    search_stats = _fresh_stats()
    _initialized = False
    _search_ran = False
    _last_reject_reason = "other"
    clear_halt()
    _halt_pump = None
    _in_variation_loop = False


def ensure_initialized():

    # The prepare stage is the normal place this runs. Calling it again
    # would drop the blocks exclude_existing just reserved.
    if not _initialized:
        initialize()


def announce_incomplete():

    # Called when the search stops short. Printing again before the VMF
    # write is deliberate: the first line scrolls away under sector compile.
    # No search this session means the hammer stage was commented out.
    if not _search_ran:
        return
    died = search_stats.get("died")
    stuck = search_stats.get("stuck")
    if not died and not stuck:
        return
    miles = search_stats.get("result_miles", 0)
    if died:
        kind = "DIED"
        refills = int(search_stats.get("root_refills", 0))
        returns = int(search_stats.get("root_returns", 0))
        reason = (
            f"Start pool ran out after {refills} refills "
            f"({returns} returns to the start). "
            "The file is only the longest stub, not a finished mainline."
        )
    else:
        kind = "STUCK"
        if search_stats.get("halted") or halt_requested():
            reason = (
                "Halted while still searching. "
                "The file is only the longest stub, not a finished mainline."
            )
        elif search_stats.get("backstop_exhausted"):
            refills = int(search_stats.get("backstop_refills", 0))
            reason = (
                f"Backstop redraws ran out after {refills} refills. "
                "The file is only the longest stub, not a finished mainline."
            )
        else:
            reason = (
                "Hit the attempt limit while still searching. "
                "The file is only the longest stub, not a finished mainline."
            )
    tools.warning(f"TRACKHAMMER {kind} at {miles} miles. {reason}")


def _clearance_failure(points):

    for point in points:
        if not point_inside_border((int(point[0]), int(point[1]))):
            return "border"
    if are_points_blocked(points):
        return "height"
    return None


def _spot_for(step):

    length = float(step.get("length") or 0.0)
    bucket = int(length // _TROUBLE_BIN) if _TROUBLE_BIN else 0
    spots = search_stats["trouble"]
    spot = spots.get(bucket)
    if spot is None:
        spot = {"n": 0, "miles": 0.0, "x": 0, "y": 0, "reasons": {}}
        spots[bucket] = spot
    origin = step["node"][0]
    spot["x"] = int(origin[0])
    spot["y"] = int(origin[1])
    spot["miles"] = round(tools.miles(length), 2)
    return spot


def _note_trouble_reject(step, reason):

    spot = _spot_for(step)
    reasons = spot["reasons"]
    reasons[reason] = reasons.get(reason, 0) + 1


def _note_trouble_backtrack(step):

    spot = _spot_for(step)
    spot["n"] += 1


def _dominant_reason(reasons):

    best = "other"
    best_n = -1
    for name in ("border", "height", "other"):
        count = int(reasons.get(name, 0))
        if count > best_n:
            best = name
            best_n = count
    if best == "height":
        return "height table"
    return best


def print_travel_summary():

    # Short end-of-run note. Counters are plain ints updated on reject and
    # backtrack; nothing here walks the route again. No search this session
    # means the hammer stage was commented out, so there is nothing to say.
    if not _search_ran:
        return
    reasons = search_stats.get("reject_reasons") or {}
    border = int(reasons.get("border", 0))
    height = int(reasons.get("height", 0))
    other = int(reasons.get("other", 0))
    farthest = round(tools.miles(float(search_stats.get("farthest") or 0.0)), 3)
    final = search_stats.get("result_miles", 0)
    deep = float(search_stats.get("deepest_rewind") or 0.0)
    deep_steps = int(search_stats.get("deepest_steps") or 0)
    step_word = "step" if deep_steps == 1 else "steps"
    items = [
        f"placements {search_stats.get('placements', 0)}"
        f"  rejections {search_stats.get('rejected', 0)}",
        f"rejections by reason: border {border},"
        f" height table {height}, other {other}",
        f"backtracks {search_stats.get('backtracks', 0)}"
        f"  deepest rewind {round(tools.miles(deep), 3)} mi"
        f" ({deep_steps} {step_word})",
        f"root returns {search_stats.get('root_returns', 0)}"
        f"  root refills {search_stats.get('root_refills', 0)}",
        f"backstop hits {search_stats.get('backstop_hits', 0)}"
        f"  backstop refills {search_stats.get('backstop_refills', 0)}"
        f"  backstop resets {search_stats.get('backstop_resets', 0)}",
        f"farthest {farthest} mi  final {final} mi",
    ]
    spots = [
        spot
        for spot in (search_stats.get("trouble") or {}).values()
        if spot.get("n")
    ]
    spots.sort(key=lambda spot: spot["n"], reverse=True)
    shown = spots[:5]
    if not shown:
        items.append("trouble: none")
        tools.details("Trackhammer travel", items)
        return
    items.append("trouble (by backtracks):")
    for spot in shown:
        items.append(
            f"{spot['miles']} mi near {tools.format_vector((spot['x'], spot['y']))}:"
            f" {spot['n']} backtracks, mostly {_dominant_reason(spot.get('reasons') or {})}"
        )
    tools.details("Trackhammer travel", items)


# From a set of real coordinates, get a block ID in exclusion block space and return a list of the nearest 2x2 of blocks in a list
def get_block_ids(point):

    x, y, z = point

    fx = x / BlockHorizontal
    fy = y / BlockHorizontal
    fz = z / BlockVertical

    bx = math.floor(fx)
    by = math.floor(fy)
    bz = math.floor(fz)

    # Decide which side of the block center we're on
    xs = [bx, bx + 1] if fx - bx > 0.5 else [bx - 1, bx]
    ys = [by, by + 1] if fy - by > 0.5 else [by - 1, by]
    zs = [bz, bz + 1] if fz - bz > 0.5 else [bz - 1, bz]

    return [f"{x},{y},{z}" for x in xs for y in ys for z in zs]


def height_going_down():

    return str(TEST.get("trackhammer_height_direction")) == "down"


def height_clearance():
    """Exact vertical gap used by height mode, in map units."""

    return float(TEST.get("trackhammer_height_clearance"))


def horizontal_cells(point):
    """The same 2x2 of horizontal cells get_block_ids would reserve.

    Height mode ignores the vertical pair and writes the rail's real z
    into these cells instead.
    """

    x, y, _z = point
    fx = float(x) / BlockHorizontal
    fy = float(y) / BlockHorizontal
    bx = math.floor(fx)
    by = math.floor(fy)
    xs = [bx, bx + 1] if fx - bx > 0.5 else [bx - 1, bx]
    ys = [by, by + 1] if fy - by > 0.5 else [by - 1, by]
    return [(cx, cy) for cx in xs for cy in ys]


def _height_extreme(current, z):

    if current is None:
        return z
    if height_going_down():
        return min(current, z)
    return max(current, z)


def blocks_new_height(list_of_points):
    """Reserve cells in the 2-D height table.

    Each returned record is (cell_x, cell_y, prior). prior is None when the
    cell was empty, otherwise the height this call replaced. A cell is
    recorded once per call: later samples in the same piece only move the
    stored extreme. Rollback restores `prior` and does not need another table.

    That restore is exact when undos run newest-first, which is what
    backtrack, the one-step pop, and update_blocks' backward walk all do.
    If an older step were removed while a newer overwrite of the same cell
    was still applied, restoring the older prior would wipe the newer height.
    His removal order does not do that.
    """

    records = []
    touched = set()

    for point in list_of_points:
        z = float(point[2])
        for cell in horizontal_cells(point):
            if cell in touched:
                current = HeightTable.get(cell)
                updated = _height_extreme(current, z)
                if updated != current:
                    HeightTable[cell] = updated
                continue

            prior = HeightTable.get(cell)
            updated = _height_extreme(prior, z)
            if prior is not None and updated == prior:
                continue

            HeightTable[cell] = updated
            records.append((cell[0], cell[1], prior))
            touched.add(cell)

    return records


# Undo one blocks_new. The records are height-table entries, not block ids.
def blocks_remove(records):

    for cell_x, cell_y, prior in records:
        cell = (cell_x, cell_y)
        if prior is None:
            HeightTable.pop(cell, None)
        else:
            HeightTable[cell] = prior


def points_violate_height(list_of_points):

    gap = height_clearance()
    downward = height_going_down()

    for point in list_of_points:
        z = float(point[2])
        for cell in horizontal_cells(point):
            stored = HeightTable.get(cell)
            if stored is None:
                continue
            if downward:
                if z > stored - gap:
                    return True
            elif z < stored + gap:
                return True

    return False


def clear_start_footprint(point):

    # The start of a new main should not be blocked by whatever was
    # already reserved on its horizontal cells.
    for cell in horizontal_cells(point):
        HeightTable.pop(cell, None)


# From a list of points, reserve the height cells that are not already
# spoken for and return the records a rollback can restore.
def blocks_new(list_of_points):

    return blocks_new_height(list_of_points)


# Patch function that takes all the imported points and prefills the Blocking system with them, ensuring future Trackhammers do not intersect with existing track.
def exclude_existing():

    current_points = lines.get_all_track_points()
    new_blocks = blocks_new(current_points)
    tools.note(
        f"Imported {len(current_points)} points, created {len(new_blocks)} blocks."
    )


# For this specific point, does the 2x2 of closest blocks contain any reserved blocks? If so, this space is not legal.
def are_points_blocked(list_of_points):

    return points_violate_height(list_of_points)


def _unit_xy(x, y):

    length = math.hypot(x, y)
    if length < 1e-9:
        return 0.0, 0.0
    return x / length, y / length


def _node_forward(node):

    # Same rotation the piece itself is placed with, so the tangent matches the step.
    local = track.move_in_trackspace(1024.0, node[1])
    world = tools.rot_orth((float(local[0]), float(local[1]), 0.0), node[2])
    return _unit_xy(float(world[0]), float(world[1]))


def point_one_block_ahead(start_node):

    # One BlockHorizontal step along the start node's heading.
    fx, fy = _node_forward(start_node)
    x, y, z = start_node[0]
    return (
        float(x) + fx * BlockHorizontal,
        float(y) + fy * BlockHorizontal,
        z,
    )


def _chord_fractions(start, end):

    # Same stations the old chord walk used. The count stays tied to the
    # block size, so a long piece still costs a handful of samples.
    dist = float(distance.euclidean(start, end))
    cutoff = BlockHorizontal * 0.85
    if cutoff <= 0:
        return []
    iterations = math.floor(dist / cutoff)
    if iterations <= 1:
        return []
    return [step / (iterations + 1) for step in range(1, iterations)]


def _chord_block_points(current_node, next_node):

    extras = []
    start = np.asarray(current_node[0])
    end = np.asarray(next_node[0])
    for fraction in _chord_fractions(start, end):
        extras.append(tools.linterp(start, end, fraction))
    return [next_node[0]] + extras


def _arc_frame(start, end, forward_s, forward_e):

    # Circle implied by the two tangents and the chord. A 90° piece bulges
    # off that chord by R*(1-cos(θ/2)); the old samples walked the chord.
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    fsx, fsy = forward_s
    fex, fey = forward_e
    theta = math.atan2(fsx * fey - fsy * fex, fsx * fex + fsy * fey)
    chord = math.hypot(ex - sx, ey - sy)
    sin_half = math.sin(abs(theta) / 2.0)
    if abs(theta) < 1e-3 or chord < 1.0 or sin_half < 1e-6:
        return None
    radius = (chord / 2.0) / sin_half
    sign = 1.0 if theta > 0.0 else -1.0
    cx = sx + sign * (-fsy) * radius
    cy = sy + sign * (fsx) * radius
    phi0 = math.atan2(sy - cy, sx - cx)
    return theta, radius, cx, cy, phi0, sign


def _arc_sample(frame, start, end, fraction):

    theta, radius, cx, cy, phi0, sign = frame
    phi = phi0 + theta * fraction
    z0 = float(start[2])
    z1 = float(end[2])
    if fraction >= 1.0:
        point = end
    else:
        point = (
            cx + radius * math.cos(phi),
            cy + radius * math.sin(phi),
            z0 + (z1 - z0) * fraction,
        )
    tangent = _unit_xy(-math.sin(phi) * sign, math.cos(phi) * sign)
    return point, tangent


def _outer_indices(mode):

    if not mode:
        return ()
    left, right = int(mode[0]), int(mode[1])
    found = []
    if left > 0:
        found.append(-left)
    if right > 0:
        found.append(right)
    return tuple(found)


def _shift_track(point, forward, index, spacing):

    # Right of the tangent, one track spacing (192 on 0fw) per index.
    fx, fy = forward
    offset = spacing * index
    return (
        float(point[0]) + fy * offset,
        float(point[1]) - fx * offset,
        float(point[2]),
    )


def _piece_samples(current_node, next_node):

    start = np.asarray(current_node[0], dtype=float)
    end = np.asarray(next_node[0], dtype=float)
    forward_s = _node_forward(current_node)
    forward_e = _node_forward(next_node)
    fractions = _chord_fractions(start, end)
    frame = _arc_frame(start, end, forward_s, forward_e)
    if frame is not None:
        theta, radius = frame[0], frame[1]
        sagitta = radius * (1.0 - math.cos(abs(theta) / 2.0))
        # No chord sample near the middle: one bulge point is the whole nudge.
        if sagitta > 16.0 and not any(
            abs(fraction - 0.5) <= 0.2 for fraction in fractions
        ):
            fractions.append(0.5)
    samples = [(current_node[0], forward_s)]
    if frame is None:
        for fraction in fractions:
            samples.append((tools.linterp(start, end, fraction), forward_s))
        samples.append((next_node[0], forward_e))
        return samples
    for fraction in fractions:
        samples.append(_arc_sample(frame, start, end, fraction))
    samples.append((next_node[0], forward_e))
    return samples


def _samples_clear(points):

    global _last_reject_reason
    reason = _clearance_failure(points)
    if reason is None:
        return True
    _last_reject_reason = reason
    return False


# From a pair of track nodes representing a piece of rail, return a short list
# of points for the block check. Straights stay on the chord. A curve samples
# the arc those tangents actually follow. `mode` adds the outermost parallel
# track on each side that has one, not every track in between.
def get_block_points_from_nodes(current_node, next_node, mode=None):

    outers = _outer_indices(mode)
    curved = current_node[1] != next_node[1] or current_node[2] != next_node[2]
    if not curved and not outers:
        return _chord_block_points(current_node, next_node)

    samples = _piece_samples(current_node, next_node)
    # The centerline check never included the start joint; the previous piece owned it.
    points = [sample[0] for sample in samples[1:]]
    if outers:
        spacing = float(track.move_in_trackspace(0, "0fw", 1)[1])
        for index in outers:
            for point, forward in samples:
                points.append(_shift_track(point, forward, index, spacing))
    return points


# From a model and a current node, return the resulting node, and whether the track is valid according to blocking and maximum border size.
def iterate_backbone(model, prev_node, mode):

    prev_direction = prev_node[1]
    end_direction = track.get_end_direction(model, prev_direction)
    current_direction = track.get_end_direction(model, end_direction)

    start_addlength, end_addlength = track.get_addlength(
        current_direction, end_direction, mode
    )

    current_node = track.get_new_node_from_node_and_model(
        model, prev_node, False, start_addlength, end_addlength
    )

    points = get_block_points_from_nodes(
        prev_node,
        current_node,
        mode,
    )

    if not _samples_clear(points):
        return None

    median_extra_length = 0
    track_length = track.get_length(model) + median_extra_length

    return (
        current_node,
        points,
        track_length,
    )


# Queries the track system to find valid tracks according to grade and curvature rules, then returns a randomized selection
def generate_selection_of_possible_tracks(node, count, current_run={}):

    # Direction, radius band, and grade band. Descending |grade| puts the
    # mild pieces at the tail. The search pops that tail, so grade 1 is
    # tried before grade 2, and grade 2 arrives as grade 1 runs out.
    possible_tracks = track.valid_next_tracks(node[1], current_run[2])
    options = tools.sprinkle_selector(possible_tracks, count)
    options.sort(key=_mild_key, reverse=True)

    if len(options) == 0:
        tools.warning(f"Failed to find selection: {node} {count} {current_run}")

    return options


def fit_run_length_enabled():

    try:
        return int(TEST.get("trackhammer_fit_run_length")) != 0
    except Exception:
        return True


def corridor_is_blocked(origin, direction, heading, mode, distance):
    """True when any parallel track in the stretch leaves the border or hits a block.

    A switch zone uses this before it is accepted. A rejected zone is not
    placed, and the pathfinder backtracks.
    """

    from railmancer import switches

    if distance <= 0:
        return False
    samples = []
    for start, end in switches.corridor_segments(
        origin, direction, heading, mode, distance
    ):
        samples.extend(
            get_block_points_from_nodes(
                (start, direction, heading, False),
                (end, direction, heading, False),
            )
        )
    # Same border-then-height test as a placed piece. The reason is kept
    # for the travel summary.
    return not _samples_clear(samples)


def point_inside_border(point_xy):

    # Same integer square test iterate_backbone used to call directly.
    # A benchmark can install a predicate (rectangle, L) without touching that test.
    x = int(point_xy[0])
    y = int(point_xy[1])
    if _border_override is not None:
        return bool(_border_override((x, y)))
    return tools.within2d((x, y), TEST.get("trackhammer_border"))


def set_border_override(predicate):

    global _border_override
    _border_override = predicate


def clear_occupied():

    global HeightTable

    HeightTable = {}


def seal_written_blocks(live_steps, written_steps):
    """Leave block volumes on the path that will be written.

    During the search, cells are reserved only a standoff behind the live
    head, and a search that dies or hits the attempt limit returns an
    earlier stub while the table still describes the rewound head.
    ``exclude_existing`` has already reserved input track, and those cells
    have no step record, so releasing the live steps does not drop them.
    The written path, including the tail inside the standoff, is then
    reserved the same way input track was.
    """

    for step in reversed(live_steps or []):
        blocks_remove(step.get("blocks_added") or [])
        step["blocks_added"] = []
    for step in written_steps or []:
        points = step.get("points") or ()
        if points:
            step["blocks_added"] = blocks_new(list(points))


def display_blocks_in_vmf():

    # One dev_measurewall brush per occupied cell, same texture and plan
    # size as the layer cubes. The slab starts at the stored rail height
    # and is one block-layer thick. Downward mode hangs the slab below the
    # rail, which is the side the exclusion actually reserves.
    thickness = float(BlockVertical)
    downward = height_going_down()

    TestCount = 0

    for (cell_x, cell_y), stored in HeightTable.items():
        TestCount += 1
        if TestCount > 1000000:
            break
        x = cell_x * BlockHorizontal
        y = cell_y * BlockHorizontal
        if downward:
            z0 = float(stored) - thickness
            z1 = float(stored)

            # to make it fill in the environment
            z1 = 16320
        else:
            z0 = float(stored)
            z1 = float(stored) + thickness

            # to make it fill in the environment
            z0 = -16320

        vmfpy.add_brush(
            [
                x,
                x + BlockHorizontal,
                y,
                y + BlockHorizontal,
                z0,
                z1,
                "dev/dev_measurewall01d",
                0,
                0,
                "24",
            ]
        )

    tools.note(f"Added {len(HeightTable)} height-mode block markers.")


# From the block queue, push up to the block that corresponds with the standoff length, forward or backward, then return the current step
def update_blocks(current_steps, blocks_step):

    current_length = current_steps[-1]["length"]

    if blocks_step >= len(current_steps):

        tools.warning("This should not be possible!")
        return blocks_step

    else:

        distance_away = current_length - current_steps[blocks_step]["length"]
        direction_to_go = (
            "Forward" if distance_away > Block_Standoff_Distance else "Backward"
        )

    step_to_test = blocks_step

    if direction_to_go == "Forward":
        while (
            current_length - current_steps[step_to_test + 1]["length"]
        ) > Block_Standoff_Distance:

            blocks_added = blocks_new(current_steps[step_to_test]["points"])

            existing_blocks = current_steps[step_to_test].get("blocks_added", [])
            current_steps[step_to_test]["blocks_added"] = existing_blocks + blocks_added
            step_to_test += 1

    if direction_to_go == "Backward":
        while (
            current_length - current_steps[step_to_test - 1]["length"]
        ) <= Block_Standoff_Distance and step_to_test > 0:

            blocks_remove(current_steps[step_to_test]["blocks_added"])

            current_steps[step_to_test]["blocks_added"] = []
            step_to_test -= 1

    return step_to_test


# Initializes the Trackhammer with relevant global fields.
def initialize():

    global BlockHorizontal
    global BlockVertical
    global Block_Standoff_Distance
    global _initialized

    BlockHorizontal = TEST.get("trackhammer_block_size_horizontal")
    BlockVertical = TEST.get("sector_minimum_height") * 1.05
    Block_Standoff_Distance = TEST.get("trackhammer_block_standoff_distance")
    _initialized = True

    clear_occupied()
    set_border_override(None)

    # Generate a mapping for finding the closest point relative to an existing point.
    # required for exclusion to work
    lines.encode_lines()


def generation_process(
    start_node,
    cumulative_track_profile,
    backtrack_distance,
    candidates_to_generate,
):

    # backtrack_distance is the old fixed rewind. Backup grows by one
    # horizontal block for every REJECTIONS_PER_REWIND_BLOCK rejections
    # against the same wall. The first failure still drops only the step
    # that just ran out.
    quantum = float(BlockHorizontal)
    progress_margin = float(Block_Standoff_Distance)
    tools.note(
        "Started permutation: "
        f"quantum {quantum}, margin {progress_margin}, "
        f"candidates {candidates_to_generate} "
        f"(legacy distance {backtrack_distance} unused)"
    )
    searching = tools.progress("Trackhammer search")

    global debug_overall_count, logLength, search_stats, _search_ran

    # The attempt limit is per search. A previous call must not spend it.
    # Tests call this directly, so a leftover halt from an earlier search
    # is cleared here. The variation loop keeps a halt so later pairs stop.
    if not _in_variation_loop:
        clear_halt()
    _search_ran = True
    debug_overall_count = 0
    search_stats = _fresh_stats()

    blocks_current_step_index = 0

    longest_fail = []
    longest_fail_length = 0

    debug_reporting_interval = 10000
    debug_maximum_count = int(TEST.get("trackhammer_attempt_limit"))

    def debug_logger(steps, new_length):

        global logLength
        global debug_overall_count

        if debug_overall_count % debug_reporting_interval == 0:
            logLength = max(logLength, round(tools.miles(new_length), 3))
            miles_now = round(tools.miles(new_length), 3)
            farthest = round(
                tools.miles(float(search_stats.get("farthest") or 0.0)), 3
            )
            rejected = int(search_stats.get("rejected", 0))
            backtracks = int(search_stats.get("backtracks", 0))
            if halt_requested():
                pace = "halting"
            elif miles_now + 0.001 < farthest:
                pace = "rewinding"
            elif farthest > 0 and miles_now + 0.001 < logLength:
                pace = "stuck"
            else:
                pace = "progressing"
            searching.status(
                f"{miles_now} mi, farthest {farthest} mi, "
                f"{rejected} rejected, {backtracks} backtracks, {pace}"
            )
        debug_overall_count += 1

    # helper function that produces a prefilled "step" for moving forward
    def new_step(
        start_node,
        current_run_id,
        current_run,
        existing_length=0,
        points=[],
        step_model="",
        is_first=False,
    ):

        return [
            {
                "node": start_node,
                "length": existing_length,
                "candidate_tracks": generate_selection_of_possible_tracks(
                    start_node,
                    99999 if is_first else candidates_to_generate,
                    current_run,
                ),
                "points": points,
                "blocks_added": [],
                "model": step_model,
                "current_run": current_run,
                "current_run_id": current_run_id,
                # Plain track since the previous ladder. Ladders stay at 0.
                "run_plain": 0,
            }
        ]

    def update_longest_fail(steps, new_length):
        nonlocal longest_fail
        nonlocal longest_fail_length

        if new_length <= longest_fail_length:
            return

        longest_fail_length = new_length
        longest_fail = steps[:]
        if new_length > search_stats["farthest"]:
            search_stats["farthest"] = float(new_length)
            _note_farthest_checkpoint()

    def determine_current_run_id(length):

        if len(cumulative_track_profile) == 1:
            return 0

        for runid in range(0, len(cumulative_track_profile)):
            if cumulative_track_profile[runid][1] > length:
                return runid

        return 0

    # anchor advances only while no wall is open, and only by the standoff.
    # wall_length is the length where the current stall started. Climbing
    # back toward it does not clear the streak, and a backtrack does not
    # move the anchor, so that climb cannot look like progress. Passing
    # the wall does. pos_tried remembers every piece popped at a point
    # and heading for the whole run. The root refill does not consult it.
    anchor = 0.0
    stuck = 0
    wall_length = None
    wall_rej = 0
    pos_tried = {}

    def note_progress(length):

        nonlocal anchor, stuck, wall_length

        if wall_length is not None and length > wall_length:
            anchor = float(length)
            stuck = 0
            wall_length = None
            search_stats["resets"] += 1
        elif wall_length is None and length > anchor + progress_margin:
            anchor = float(length)

    def _cfg_float(key, default):

        try:
            return float(TEST.CFG.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def _redraw_limit():

        try:
            return int(
                TEST.CFG.get(
                    "trackhammer_root_and_backstop_redraw_limit",
                    ROOT_REFILL_LIMIT,
                )
            )
        except (TypeError, ValueError):
            return ROOT_REFILL_LIMIT

    def _backstop_inches():

        return tools.inches(
            _cfg_float(
                "trackhammer_rollback_backstop_distance_behind_farthest_miles",
                2.0,
            )
        )

    def _reset_inches():

        return tools.inches(
            _cfg_float(
                "trackhammer_backstop_redraw_reset_every_miles_of_new_farthest_progress",
                1.0,
            )
        )

    def _backstop_floor():

        # Inactive while the farthest point is still within the backstop
        # distance of the start. The start can still be reached without
        # rewinding more than that distance, so root behavior stays.
        farthest = float(search_stats["farthest"])
        distance = _backstop_inches()
        if farthest <= distance:
            return None
        return farthest - distance

    def _on_backstop(steps):

        # The backstop is the earliest step whose route length is at least
        # the floor. If the floor falls between two joints, that later
        # joint is kept, so rewind never exceeds the backstop distance.
        floor = _backstop_floor()
        if floor is None or len(steps) <= 1:
            return False
        return float(steps[-2]["length"]) < floor

    def _note_farthest_checkpoint():

        # Checkpoints sit at fixed multiples of the reset distance. Each
        # one can fire once. Farthest only moves forward, so rewinding and
        # passing the same mile again does nothing. A reset clears the
        # backstop redraw count the way a field goal clears a down.
        reset = _reset_inches()
        if reset <= 0:
            return
        reached = int(float(search_stats["farthest"]) // reset)
        if reached <= int(search_stats["backstop_checkpoint"]):
            return
        search_stats["backstop_checkpoint"] = reached
        search_stats["backstop_refills"] = 0
        search_stats["backstop_resets"] += 1

    def _without_tried(node, models):

        tried = pos_tried.get(_pos_key(node))
        if not tried:
            return models
        return [model for model in models if model not in tried]

    def _full_untried(step):

        drawn = generate_selection_of_possible_tracks(
            step["node"],
            99999,
            step["current_run"],
        )
        return _without_tried(step["node"], drawn)

    def _arm_candidates(step):

        # The step was drawn from the normal sprinkle. Drop pieces already
        # popped at this point. An empty result takes the whole legal pool
        # and drops those same pieces, so a redraw cannot repeat them.
        kept = _without_tried(step["node"], step["candidate_tracks"])
        if not kept:
            kept = _full_untried(step)
        step["candidate_tracks"] = kept

    def _pop_candidate(step):

        model = step["candidate_tracks"].pop()
        pos_tried.setdefault(_pos_key(step["node"]), set()).add(model)
        return model

    def _remember(steps):

        reached = 0.0 if not steps else float(steps[-1]["length"])
        search_stats["result_miles"] = round(tools.miles(reached), 3)

    def backtrack(steps, blocks_current_step_index):

        # Rejections since the wall opened buy blocks of rewind. The first
        # backtrack of a wall has none yet, so the distance is 0 and the
        # loop still drops the failed step. Once the backstop is active,
        # that slow rewind still stops at the backstop step.
        nonlocal stuck, wall_length, wall_rej

        current_step = steps[-1]
        existing_length = float(current_step["length"])
        if wall_length is None:
            wall_length = existing_length
            wall_rej = debug_overall_count
        stuck += 1
        if stuck > search_stats["max_streak"]:
            search_stats["max_streak"] = stuck

        wall_rejections = debug_overall_count - wall_rej
        blocks = wall_rejections // REJECTIONS_PER_REWIND_BLOCK
        distance = blocks * quantum
        target_length = wall_length - distance
        search_stats["rewind_requests"].append(distance)
        search_stats["backtracks"] += 1
        _note_trouble_backtrack(current_step)

        popped = 0
        floor = _backstop_floor()
        while len(steps) > 1 and (
            float(steps[-1]["length"]) > target_length or popped == 0
        ):
            if floor is not None and float(steps[-2]["length"]) < floor:
                # Popping would leave a joint more than the backstop
                # distance behind the farthest point. Stay on this step.
                search_stats["backstop_hits"] += 1
                break
            blocks_remove(steps[-1]["blocks_added"])
            steps.pop()
            popped += 1
            blocks_current_step_index = min(
                blocks_current_step_index,
                len(steps) - 1,
            )

        landed = steps[-1]
        rewound_now = existing_length - float(landed["length"])
        search_stats["rewound"] += rewound_now
        if rewound_now > search_stats["deepest_rewind"]:
            search_stats["deepest_rewind"] = rewound_now
            search_stats["deepest_steps"] = popped
        if len(steps) == 1:
            search_stats["root_returns"] += 1
            # A fresh departure from the root is not still stuck at the wall.
            stuck = 0
            wall_length = None
        elif _on_backstop(steps):
            # The backstop acts like the root. A landing here is a fresh
            # departure, so the wall streak does not keep growing.
            stuck = 0
            wall_length = None
        # An empty landing would die on the next pass. Draw the whole pool
        # again and drop pieces already popped at this point, unless this
        # is the root or the backstop. Those two refill with the root
        # mechanism, which does not consult pos_tried.
        if (
            len(steps) > 1
            and not landed["candidate_tracks"]
            and not _on_backstop(steps)
        ):
            landed["candidate_tracks"] = _full_untried(landed)
            search_stats["fresh_draws"] += 1

        return blocks_current_step_index

    def _join_for_run(run_id):

        params = cumulative_track_profile[run_id][2]
        if isinstance(params, dict):
            return params.get("join")
        return None

    def _parallel_points(start_node, end_node, mode):

        from railmancer import switches

        distance = float(
            np.linalg.norm(
                np.subtract(np.asarray(end_node[0])[:2], np.asarray(start_node[0])[:2])
            )
        )
        points = []
        for start, end in switches.corridor_segments(
            start_node[0], start_node[1], start_node[2], mode, distance
        ):
            points.extend(
                get_block_points_from_nodes(
                    (start, start_node[1], start_node[2], False),
                    (end, start_node[1], start_node[2], False),
                )
            )
        return points

    def _run_target(run_id):

        # Specified plain length of this run, not a cumulative total.
        if run_id <= 0:
            return float(cumulative_track_profile[0][1])
        return float(
            cumulative_track_profile[run_id][1]
            - cumulative_track_profile[run_id - 1][1]
        )

    def _tolerance():

        return float(TEST.get("run_length_tolerance"))

    def _in_window(plain, target):

        tol = _tolerance()
        return (target - tol) <= plain <= (target + tol)

    def _route_finished(step):

        if not fit_run_length_enabled():
            return step["length"] >= cumulative_track_profile[-1][1]
        last = len(cumulative_track_profile) - 1
        if step["current_run_id"] != last:
            return False
        return _in_window(float(step.get("run_plain", 0)), _run_target(last))

    def append_switch_transition(
        current_step, steps, before, after, entered_run, join=None
    ):

        # The ladder sits after the plain track. Its length is not part of
        # either run, so a direction-dependent zone cannot blow the budget.
        from railmancer import switches

        node = current_step["node"]
        try:
            zone = switches.zone_length(before, after, node[1], join)
        except switches.SwitchGeometryError as exc:
            tools.warning(str(exc))
            return False

        span = (max(before[0], after[0]), max(before[1], after[1]))
        if zone > 0 and corridor_is_blocked(node[0], node[1], node[2], span, zone):
            # Off the map, in a block, or the outer tracks leave the border.
            return False
        if zone > 0:
            end = track.updated_position(
                node[0], track.move_in_trackspace(zone, node[1]), node[2]
            )
            end_node = (end, node[1], node[2], False)
            points = _parallel_points(node, end_node, span)
            length = current_step["length"] + zone
        else:
            # A stub join can have nothing to build. Still enter the run.
            end_node = node
            points = []
            length = current_step["length"]
        steps.extend(
            new_step(
                end_node,
                entered_run,
                cumulative_track_profile[entered_run],
                length,
                points,
                "",
            )
        )
        steps[-1]["switch_zone"] = (before, after)
        steps[-1]["switch_join"] = join
        steps[-1]["run_plain"] = 0
        return True

    def _settle(step, steps):

        # A run already inside its window gets its ladder now, or the next
        # run's parameters when the count does not change. Failure here is
        # a dead end: the caller backtracks. Nothing is laid past the boundary.
        # A blocked ladder that never touched the border or the height table
        # counts as other, not as a stale reason from the previous piece.
        global _last_reject_reason
        _last_reject_reason = "other"
        run_id = step["current_run_id"]
        if run_id >= len(cumulative_track_profile) - 1:
            return "building"
        plain = float(step.get("run_plain", 0))
        target = _run_target(run_id)
        if plain < target - _tolerance():
            return "building"
        if plain > target + _tolerance():
            return "blocked"
        entered = run_id + 1
        before = tuple(cumulative_track_profile[run_id][0])
        after = tuple(cumulative_track_profile[entered][0])
        if before != after:
            if not append_switch_transition(
                step, steps, before, after, entered, _join_for_run(entered)
            ):
                return "blocked"
            return "advanced"
        step["current_run_id"] = entered
        step["current_run"] = cumulative_track_profile[entered]
        step["run_plain"] = 0
        step["candidate_tracks"] = generate_selection_of_possible_tracks(
            step["node"], candidates_to_generate, step["current_run"]
        )
        return "advanced"

    def _reject(steps, step, reason="other"):

        if reason not in ("border", "height", "other"):
            reason = "other"
        search_stats["rejected"] += 1
        counts = search_stats["reject_reasons"]
        counts[reason] = counts.get(reason, 0) + 1
        _note_trouble_reject(step, reason)
        debug_logger(steps, step["length"])

    def _place_piece(current_step, steps, mode, mdl_to_test):

        result = iterate_backbone(mdl_to_test, current_step["node"], mode)
        if result is None:
            _reject(steps, current_step, _last_reject_reason)
            return False
        result_node, points, track_length = result
        landed = float(current_step.get("run_plain", 0)) + float(track_length)
        steps.extend(
            new_step(
                result_node,
                current_step["current_run_id"],
                current_step["current_run"],
                current_step["length"] + track_length,
                points,
                mdl_to_test,
            )
        )
        steps[-1]["run_plain"] = landed
        _arm_candidates(steps[-1])
        search_stats["placements"] += 1
        return True

    def _try_within_tolerance(current_step, steps, mode):

        state = _settle(current_step, steps)
        if state == "advanced":
            update_longest_fail(steps, steps[-1]["length"])
            return True
        if state == "blocked":
            # The run is finished and the ladder will not fit here. More
            # pieces would only cross the boundary. Drop the candidates so
            # a start node that cannot backtrack dies instead of spinning.
            current_step["candidate_tracks"] = []
            _reject(steps, current_step, _last_reject_reason)
            return False

        target = _run_target(current_step["current_run_id"])
        tol = _tolerance()
        while current_step["candidate_tracks"]:
            mdl_to_test = _pop_candidate(current_step)
            search_stats["attempts"] += 1
            plain = float(current_step.get("run_plain", 0))
            piece_length = float(track.get_length(mdl_to_test))
            # Past the far side of the window there is no legal ladder site.
            # A shorter candidate may still land; if none can, this is a dead end.
            if plain + piece_length > target + tol:
                _reject(steps, current_step, "other")
                continue
            if not _place_piece(current_step, steps, mode, mdl_to_test):
                continue
            landed = float(steps[-1]["run_plain"])
            if landed >= target - tol:
                state = _settle(steps[-1], steps)
                if state == "blocked":
                    steps.pop()
                    search_stats["placements"] -= 1
                    _reject(steps, current_step, _last_reject_reason)
                    continue
            update_longest_fail(steps, steps[-1]["length"])
            return True
        return False

    def _try_unfitted(current_step, steps, mode):

        # trackhammer_fit_run_length is off: place pieces, no ladders.
        while current_step["candidate_tracks"]:
            mdl_to_test = _pop_candidate(current_step)
            search_stats["attempts"] += 1
            result = iterate_backbone(mdl_to_test, current_step["node"], mode)
            if result is None:
                _reject(steps, current_step, _last_reject_reason)
                continue
            result_node, points, track_length = result
            new_length = current_step["length"] + track_length
            search_stats["placements"] += 1
            new_run_id = determine_current_run_id(new_length)
            if current_step["current_run_id"] != new_run_id:
                tools.warning(
                    "Went over a boundary! "
                    f"{result_node} {new_run_id} {current_step['current_run_id']}"
                )
            steps.extend(
                new_step(
                    result_node,
                    new_run_id,
                    cumulative_track_profile[new_run_id],
                    new_length,
                    points,
                    mdl_to_test,
                )
            )
            _arm_candidates(steps[-1])
            update_longest_fail(steps, new_length)
            return True
        return False

    def try_candidates(current_step, steps, mode):

        if fit_run_length_enabled():
            return _try_within_tolerance(current_step, steps, mode)
        return _try_unfitted(current_step, steps, mode)

    def _refill_root(step, counter="root_refills"):

        # The start pool and the backstop share this draw. Each has its
        # own counter, and both stop at the same redraw limit.
        if search_stats[counter] >= _redraw_limit():
            return False
        drawn = generate_selection_of_possible_tracks(
            step["node"],
            99999,
            step["current_run"],
        )
        search_stats[counter] += 1
        step["candidate_tracks"] = drawn
        return bool(drawn)

    def _die():

        search_stats["died"] = 1
        _remember(longest_fail)
        announce_incomplete()
        print_travel_summary()
        seal_written_blocks(steps, longest_fail)
        searching.finish()
        return longest_fail

    def _keep_partial(halted=False, backstop=False):

        # Same stub the attempt cap keeps: longest route so far, then the
        # later stages write that partial mainline into the VMF.
        report = longest_fail if longest_fail else steps
        reached = 0 if not report else round(tools.miles(report[-1]["length"]), 3)
        tools.note(f"Longest usable section loaded: {reached}")
        search_stats["stuck"] = 1
        if halted:
            search_stats["halted"] = 1
        if backstop:
            search_stats["backstop_exhausted"] = 1
        _remember(report)
        announce_incomplete()
        print_travel_summary()
        seal_written_blocks(steps, report)
        searching.finish()
        return report

    # START OF PROCESS
    steps = new_step(start_node, 0, cumulative_track_profile[0], 0, [], "", True)

    while (
        len(steps) > 0
        and not _route_finished(steps[-1])
        and debug_overall_count < debug_maximum_count
        and not halt_requested()
    ):

        _pump_halt()

        blocks_current_step_index = update_blocks(
            steps,
            blocks_current_step_index,
        )

        current_step = steps[-1]

        if try_candidates(current_step, steps, current_step["current_run"][0]):
            note_progress(float(steps[-1]["length"]))
            continue

        # The backstop holds the rewind. When its pieces run out, redraw
        # it with the same root refill. Exhausting those redraws keeps the
        # longest route, the same way the attempt limit does.
        if _on_backstop(steps) and not steps[-1]["candidate_tracks"]:

            if _refill_root(steps[-1], "backstop_refills"):
                # The start can ignore tried pieces only at the root joint.
                # A mid-route redraw has to let the stretch ahead be tried
                # again, or the same joints stay exhausted and the refill
                # cannot reach the wall that stopped the search.
                pos_tried.clear()
                continue
            return _keep_partial(backstop=True)

        # The root holds one full draw. When it is empty, shuffle that pool
        # again a few times. Dying means those redraws were used up, which
        # is not the same as every departure having been rewound.
        if len(steps) == 1 and not steps[-1]["candidate_tracks"]:

            if _refill_root(steps[-1]):
                continue
            return _die()

        blocks_current_step_index = backtrack(
            steps,
            blocks_current_step_index,
        )

        if len(steps) == 1 and not steps[-1]["candidate_tracks"]:

            if _refill_root(steps[-1]):
                continue
            return _die()

        if _on_backstop(steps) and not steps[-1]["candidate_tracks"]:

            if _refill_root(steps[-1], "backstop_refills"):
                pos_tried.clear()
                continue
            return _keep_partial(backstop=True)

    # if the process has concluded:
    finished = len(steps) > 0 and _route_finished(steps[-1])
    if not finished and (
        halt_requested() or debug_overall_count >= debug_maximum_count
    ):

        return _keep_partial(halted=halt_requested())

    tools.note(
        f"Trackhammer finished normally: "
        f"{round(steps[-1]['length']/(12*5280),2)} miles"
    )

    _remember(steps)
    print_travel_summary()
    seal_written_blocks(steps, steps)
    searching.finish()
    return steps


def normalize_variations(rollbacks, candidates):

    # None or an empty list is the normal search. Copies, so shuffling
    # below does not reorder the lists in railmancer.py.
    if not rollbacks:
        rollbacks = [0]
    if not candidates:
        candidates = [12]
    return list(rollbacks), list(candidates)


def create_rail_path(start_node, cumulative_track_profile, rollbacks=None, candidates=None):

    global _in_variation_loop

    ensure_initialized()

    # Clear the start cell and the cell one block ahead, so rails already
    # sitting on the first step do not block the main.
    clear_start_footprint(start_node[0])
    clear_start_footprint(point_one_block_ahead(start_node))

    # One candidate count is the normal search. Rewind distance is not a
    # search parameter: every REJECTIONS_PER_REWIND_BLOCK rejections against
    # the same wall add one trackhammer_block_size_horizontal. Extra values
    # are the old variation loop, tried in shuffled order. The last result
    # is the one returned.
    rollbacks, candidates = normalize_variations(rollbacks, candidates)
    random.shuffle(rollbacks)
    random.shuffle(candidates)

    steps_found = []
    _in_variation_loop = True
    try:
        for backtrack_distance in rollbacks:

            for candidates_to_generate in candidates:

                if halt_requested():
                    break

                steps_found = generation_process(
                    start_node,
                    cumulative_track_profile,
                    backtrack_distance,
                    candidates_to_generate,
                )
            else:
                continue
            break
    finally:
        _in_variation_loop = False

    return steps_found


def aggregate_track_profile(Runs):
    """
    each list entry:
    [(TracksLeft, TracksRight), Length(miles), {params}],
    """

    cumulative_track_profile = []
    prev = 0

    for Run in Runs:

        data = Run[:]
        prev = tools.inches(Run[1]) + prev
        data[1] = prev
        cumulative_track_profile += [data]

    return cumulative_track_profile


# Taking a node start and target length + parameters, generate a list of track models that coincides with grade, curvature, and block rules.
# warps is a list of {"mile", "name"} and is not part of the run tuples.
def generate_mainline(
    start_node, simple_track_profile, warps=None, rollbacks=None, candidates=None
):
    # FYI: Nodes are defined as [[x, y, z], "string TP3 direction", base rotation in 90 increments, IsReversed (compile relevant only)]

    cumulative_track_profile = aggregate_track_profile(simple_track_profile)

    tools.note(
        "Began working on generating "
        + str(round(tools.miles(cumulative_track_profile[-1][1]), 3))
        + " mile mainline at "
        + tools.format_vector(start_node[0])
    )

    from railmancer import halt_ui

    clear_halt()
    with halt_ui.watching():
        steps_found = create_rail_path(
            start_node,
            cumulative_track_profile,
            rollbacks=rollbacks,
            candidates=candidates,
        )

    display_blocks_in_vmf()

    track.write_track_from_trackhammer_steps(steps_found)

    # Markers snap to pathfinder piece origins. Mileposts and warps stay
    # two-option pairs until collapse_quantum_switchstands, which main
    # already runs after the lines are encoded.
    from railmancer import markers

    markers.place(steps_found, warps)

