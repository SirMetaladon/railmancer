import math

import numpy as np
from railmancer import tools, cfg

# Handles extraction of line and point data from given lists of track-objects. Handles everything related to said lists of points.

# Who laid the curve. Import writes handmade. Trackhammer writes trackhammer
# and stores logical visgroup 23 (New Track). consolidate rebuilds both from
# the prop: visgroup 23 stays trackhammer, and any other visgroup, including
# an imported prop's own id or none, is handmade.
SOURCE_HANDMADE = "handmade"
SOURCE_TRACKHAMMER = "trackhammer"

Beziers: list = []
sampled_points = []
# Parallel to sampled_points. id of the prop that owns the Bezier, or None
# for the empty-map placeholder and for staged foundation points.
sampled_owner = []
staged_points = []

# XY tree of track samples only. Staged points and the no-track placeholder
# stay out of it. lines_by_owner maps a prop id to that piece's polylines,
# in route order. _polylines is one list per Bezier, same order as Beziers.
_track_tree = None
_track_owners = []
_track_points = []
_polylines = []
lines_by_owner = {}


class TaggedBezier(tuple):

    # A bezier is still four control points. source rides along so a later
    # sample can tell handmade rail from generated rail without a side list
    # that drifts when a test replaces Beziers.

    def __new__(cls, points, source, owner=None):

        bezier = super().__new__(cls, points)
        bezier.source = source
        # id of the prop this curve belongs to. None until the writer knows it.
        bezier.owner = owner
        return bezier


def bezier_3d(t, Bez) -> tuple[float, float, float]:

    x = (
        (1 - t) ** 3 * Bez[0][0]
        + 3 * (1 - t) ** 2 * t * Bez[1][0]
        + 3 * (1 - t) * t**2 * Bez[2][0]
        + t**3 * Bez[3][0]
    )
    y = (
        (1 - t) ** 3 * Bez[0][1]
        + 3 * (1 - t) ** 2 * t * Bez[1][1]
        + 3 * (1 - t) * t**2 * Bez[2][1]
        + t**3 * Bez[3][1]
    )

    return x, y, Bez[0][2] + (Bez[3][2] - Bez[0][2]) * t



def convert_nodes_to_bezier(
    start_position, end_position, start_direction, end_direction
) -> list:

    # Convert to 2 dimensions, as the bezier pathing does not concern height (and it makes the math easier)
    p0 = np.array([start_position[0], start_position[1]])
    p3 = np.array([end_position[0], end_position[1]])

    # two dimensionalize
    dir1 = np.array([start_direction[0], start_direction[1]])
    dir2 = np.array([end_direction[0], end_direction[1]])

    # Normalize direction vectors
    d0 = dir1 / np.linalg.norm(dir1)
    d3 = -dir2 / np.linalg.norm(dir2)

    # z-component of the cross product. np.cross no longer accepts 2-vectors.
    cross_directions = d0[0] * d3[1] - d0[1] * d3[0]
    is_collinear_directions = np.isclose(cross_directions, 0)

    # Check if the points are aligned along the direction vector
    p3_p0 = p3 - p0
    p3_p0_dir = p3_p0 / np.linalg.norm(p3_p0)  # Unit vector in the direction of P3 - P0
    cross_points = d0[0] * p3_p0_dir[1] - d0[1] * p3_p0_dir[0]
    is_aligned_points = np.isclose(cross_points, 0)

    if is_collinear_directions and is_aligned_points:
        # make an attempt at a straight line
        p1 = p0 + d0 * np.linalg.norm(p3 - p0) / 2
        p2 = p1
        return [
            (
                start_position,
                p0 * (2 / 3) + p3 * (1 / 3),
                p0 * (1 / 3) + p3 * (2 / 3),
                end_position,
            )
        ]

    else:

        v = p3 - p0
        L = np.linalg.norm(v)

        # Angle between tangents
        dot = np.clip(np.dot(d0, d3), -1.0, 1.0)
        theta = np.arccos(dot)

        # Handle length for max-radius curve
        if theta < 1e-3:
            h = L / 2
        else:
            # this is a chatGPT component - I do not understand it.
            h = (2 * L / 3) * (1 - np.cos(theta / 2)) / (np.sin(theta / 2) ** 2)

        # Optional clamp (replaces optimizer bounds)
        h = np.clip(h, L / 5, 30000)

        p1 = p0 + h * d0
        p2 = p3 - h * d3

        return [(start_position, p1, p2, end_position)]


def bezier_source(bezier):

    return getattr(bezier, "source", SOURCE_HANDMADE)


def write_bezier_points(
    start_position,
    end_position,
    start_direction,
    end_direction,
    source=SOURCE_HANDMADE,
    owner=None,
):

    global Beziers
    for bezier in convert_nodes_to_bezier(
        start_position, end_position, start_direction, end_direction
    ):
        Beziers.append(TaggedBezier(bezier, source, owner))



def convert_bezier_to_points(Segment, line_maximum_poll_point_distance):

    # Both railheads are always in the sample. A chord shorter than the poll
    # distance used to keep only the start, which is not a polyline.
    start = np.asarray(Segment[0], dtype=float)
    end = np.asarray(Segment[3], dtype=float)
    span = float(np.linalg.norm(start - end))
    count = int(span / line_maximum_poll_point_distance) + 1
    if count < 2:
        count = 2
    ts = np.linspace(0, 1, count)
    raw = [bezier_3d(t, Segment) for t in ts]
    # Bezier t is not distance along the rail. Z follows plan distance from
    # one railhead to the other, or a graded curve sits high in the middle.
    return _regrade_z(raw, float(start[2]), float(end[2]))


def _regrade_z(points, z0, z1):

    if len(points) < 2:
        return [(_float_point(point)) for point in points]
    spans = []
    total = 0.0
    for left, right in zip(points, points[1:]):
        step = math.hypot(float(right[0]) - float(left[0]), float(right[1]) - float(left[1]))
        spans.append(step)
        total += step
    if total < 1e-6:
        return [(float(point[0]), float(point[1]), z0) for point in points]
    out = [(float(points[0][0]), float(points[0][1]), z0)]
    traveled = 0.0
    for point, step in zip(points[1:], spans):
        traveled += step
        out.append(
            (float(point[0]), float(point[1]), z0 + (z1 - z0) * (traveled / total))
        )
    out[-1] = (float(points[-1][0]), float(points[-1][1]), z1)
    return out


def stage_points(more_points):

    global staged_points
    staged_points += more_points


def insert_staged_points():

    # Foundations are not track. They join the sample the sector pass reads
    # and stay out of the track tree.
    global sampled_points, sampled_owner
    extra = list(staged_points)
    if len(sampled_owner) != len(sampled_points):
        sampled_owner = [None] * len(sampled_points)
    sampled_points += extra
    sampled_owner += [None] * len(extra)


def _float_point(point):

    return (float(point[0]), float(point[1]), float(point[2]))


def reset_track_index():

    global sampled_owner, _track_tree, _track_owners, _track_points, _polylines
    global lines_by_owner
    sampled_owner = []
    _track_tree = None
    _track_owners = []
    _track_points = []
    _polylines = []
    lines_by_owner = {}


def _rebuild_track_tree():

    global _track_tree, _track_owners, _track_points
    points = []
    owners = []
    for point, owner in zip(sampled_points, sampled_owner):
        points.append(_float_point(point))
        owners.append(owner)
    _track_points = points
    _track_owners = owners
    if not points:
        _track_tree = None
        return
    from scipy.spatial import cKDTree

    xy = np.array([(point[0], point[1]) for point in points], dtype=float)
    _track_tree = cKDTree(xy)


def encode_lines():

    global sampled_points, sampled_owner, _polylines, lines_by_owner
    global _track_tree, _track_points, _track_owners

    line_maximum_poll_point_distance = cfg.get("line_maximum_poll_point_distance")
    _polylines = []
    lines_by_owner = {}

    if not len(Beziers):
        # placeholder value for maps with no track. It is not a rail.
        sampled_points = [[100000, 100000, 100000]]
        sampled_owner = [None]
        _track_tree = None
        _track_points = []
        _track_owners = []
        tools.stopwatch_click("submodule", "Lines encoded")
        return

    sampled_points = []
    sampled_owner = []

    encoding = tools.progress("Encoding lines", len(Beziers))
    for index, Segment in enumerate(Beziers, 1):

        poly = [
            _float_point(point)
            for point in convert_bezier_to_points(
                Segment, line_maximum_poll_point_distance
            )
        ]
        owner = getattr(Segment, "owner", None)
        sampled_points.extend(poly)
        sampled_owner.extend([owner] * len(poly))
        _polylines.append(poly)
        if owner is not None:
            lines_by_owner.setdefault(owner, []).append(poly)
        encoding(index)
    encoding.finish()

    _rebuild_track_tree()

    tools.stopwatch_click("submodule", "Lines encoded")


def track_tree():

    return _track_tree


def track_owner(i):

    return sampled_owner[i]


def track_polyline(index):

    return _polylines[index]


def tracks_near(xy, radius):

    # Prop ids whose samples fall in the radius. The placeholder has no tree.
    if _track_tree is None:
        return set()
    hits = _track_tree.query_ball_point((float(xy[0]), float(xy[1])), float(radius))
    found = set()
    for hit in hits:
        owner = _track_owners[int(hit)]
        if owner is not None:
            found.add(owner)
    return found


def track_points_near(xy, radius):

    # 3D samples whose plan position falls in the radius. Z stays with the
    # sample so a later check can tell stacked rail from rail beside the spot.
    if _track_tree is None:
        return []
    hits = _track_tree.query_ball_point((float(xy[0]), float(xy[1])), float(radius))
    return [_track_points[int(hit)] for hit in hits]


def distance_to_track(pos):

    # 3D distance to the nearest track sample. The shared tree is XY, so the
    # nearest XY sample sets a radius and the exact distance is the minimum
    # 3D length inside it. A point farther in XY cannot be closer in 3D.
    # No track, including the empty-map placeholder, ties at 0 so the stand
    # pass keeps the second option.
    if _track_tree is None:
        return 0.0
    x, y, z = float(pos[0]), float(pos[1]), float(pos[2])
    _gap, idx = _track_tree.query((x, y))
    best = math.dist((x, y, z), _track_points[int(idx)])
    for hit in _track_tree.query_ball_point((x, y), best + 1e-6):
        dist = math.dist((x, y, z), _track_points[int(hit)])
        if dist < best:
            best = dist
    return float(best)


def get_all_track_points():

    return sampled_points


def get_terrain_points_from_sample(points_to_analyze):
    # gets non-bridge from a list of points

    from scipy.spatial import cKDTree

    """
    Optimized separation of points into two lists using a cKDTree.
    A: points that have another point in a 4/1 slope cone below them
    B: points that do not
    """
    pts = np.array(points_to_analyze)  # shape (n, 3)

    if not hasattr(pts, "ndim") or pts.ndim != 2:
        print(
            "DEBUG: pts has wrong shape",
            type(pts),
            getattr(pts, "shape", None),
            repr(pts)[:500],
        )

    xy = pts[:, :2]  # (x, y)
    all_points_z_values = pts[:, 2]  # z values

    cone_slope = 1.5

    tree = cKDTree(xy)

    non_bridge_points = []

    for i, (x, y, current_point_height) in enumerate(pts):
        # candidate points must be below in z
        below_mask = all_points_z_values < current_point_height
        # aha! It's needed because being the lowest point breaks the other system (division by 0?)
        if not np.any(below_mask):
            non_bridge_points.append(tuple(pts[i]))
            continue

        # farthest possible radius we might need: cone_slope * (current_point_height - min(z_below))
        max_vert_diff = current_point_height - np.min(all_points_z_values[below_mask])
        search_radius = max_vert_diff / cone_slope

        # query candidates within this XY radius
        idxs = tree.query_ball_point([x, y], search_radius)

        found = False
        for j in idxs:
            if all_points_z_values[j] < current_point_height:
                lateral_dist = np.hypot(x - pts[j, 0], y - pts[j, 1])
                vertical_diff = current_point_height - all_points_z_values[j]
                if (lateral_dist * cone_slope) < vertical_diff:
                    found = True
                    break

        if found is False:
            non_bridge_points.append(tuple(pts[i]))

    return non_bridge_points
