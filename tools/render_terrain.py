#!/usr/bin/env python3

"""Preview Railmancer terrain from a finished VMF.

The script never imports Railmancer. It reads the map the same way Hammer
does, so a file from any revision can be drawn with the same camera.

    python3 tools/render_terrain.py map.vmf --out renders/ --label current

Writes overview.png, sections.png, and sweep_*.png. The overview is the
displacement surface. Cross-sections follow the longest path through the
track props in the file. Sweep views look down across that path from a
raised camera. Prints how often the horizon is hidden from rail height,
and how far the ground rises within 256, 512, and 1024 of the rails.

Side by side, after two renders:

    python3 tools/render_terrain.py --compare a.png b.png --out compare.png
"""

from __future__ import annotations

import argparse
import heapq
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy import ndimage

# One cell size and one set of section stations, so a later render of the
# same file hits the same places. Sweep cameras are chosen from the height
# grid by a fixed score, not by a random draw.
CELL = 32.0
SECTION_COUNT = 8
SECTION_HALF = 2000.0
EYE = 64.0
SWEEP_COUNT = 5
SWEEP_FOV = 80.0
SWEEP_WIDTH = 720
SWEEP_HEIGHT = 405
SWEEP_NEAR = 64.0
SWEEP_FAR = 12000.0
SWEEP_STEP = 48.0
HORIZON_FAN = 35.0
HORIZON_FAR = 8192.0
RISE_RADII = (256.0, 512.0, 1024.0)
TRACK_SAMPLE = 256.0
MAX_CELLS = 6_000_000

# Model folders that are rail, not signals or buildings. Switches live under
# switches/; the running rail is straights, arcs, bends, and the other
# track families. Bumpers and mileposts are outside this list.
_TRACK_FOLDERS = (
    "/switches/",
    "/straights/",
    "/arcs/",
    "/banked/",
    "/bends/",
    "/track/",
    "/turnouts/",
    "/sidings/",
    "/xovers/",
    "/wyes/",
    "/diamonds/",
    "/crossings/",
)
_MOVE = re.compile(r"([+-]?\d+)x([+-]?\d+)(?:x([+-]?\d+))?")
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_ROW = re.compile(r'"(row\d+)"\s+"([^"]*)"')
_KEY = re.compile(r'"([^"]+)"\s+"([^"]*)"')


class Block:
    """One brace block and where it sits in the file."""

    def __init__(self, name, start, open_brace, parent):
        self.name = name
        self.start = start
        self.open_brace = open_brace
        self.close_brace = -1
        self.parent = parent


def scan_blocks(text):
    """Walk the VMF and record every brace block.

    Quoted strings and // comments are skipped, so a brace inside a
    value cannot open or close a block. The block name is the last bare
    word before the opening brace, which is how VMF writes `solid` then
    `{` on the next line.
    """

    blocks = []
    stack = []
    in_string = False
    escaped = False
    in_comment = False
    ident_at = None
    pending = None
    pending_at = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_comment:
            if ch == "\n":
                in_comment = False
            i += 1
            continue
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            in_comment = True
            ident_at = None
            i += 2
            continue
        if ch == '"':
            in_string = True
            ident_at = None
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            if ident_at is None:
                ident_at = i
            i += 1
            continue
        if ident_at is not None:
            pending = text[ident_at:i]
            pending_at = ident_at
            ident_at = None
        if ch == "{":
            parent = stack[-1] if stack else None
            blocks.append(Block(pending or "", pending_at, i, parent))
            stack.append(len(blocks) - 1)
            pending = None
            i += 1
            continue
        if ch == "}":
            if stack:
                blocks[stack.pop()].close_brace = i
            i += 1
            continue
        i += 1
    return blocks


def _children(blocks):
    grouped = defaultdict(list)
    for index, block in enumerate(blocks):
        grouped[block.parent].append(index)
    return grouped


def _body(text, block):
    if block.close_brace < 0:
        return ""
    return text[block.open_brace + 1 : block.close_brace]


def _numbers(value):
    return [float(item) for item in _NUM.findall(value or "")]


def _vec3(value):
    nums = _numbers(value)
    if len(nums) < 3:
        return None
    return np.array(nums[:3], dtype=float)


def _rows(text, block, width):
    """Read row0, row1, ... into a list of float lists.

    Hammer stores each displacement row as one quoted string. `width` is
    how many vertices that string should hold (1 for distances, 3 for
    normals and offsets). A short row is padded with zeros.
    """

    found = {}
    for match in _ROW.finditer(_body(text, block)):
        name = match.group(1)
        if not name.startswith("row"):
            continue
        found[int(name[3:])] = _numbers(match.group(2))
    if not found:
        return []
    last = max(found)
    rows = []
    for index in range(last + 1):
        row = found.get(index, [])
        if len(row) < width:
            row = row + [0.0] * (width - len(row))
        rows.append(row)
    return rows


def _keyed(text, block):
    """First quoted value of each key in this block, ignoring nested blocks."""

    # Nested blocks are cut out so a side's material keys are not confused
    # with keys inside dispinfo. The cut is by child spans.
    return dict(_KEY.findall(_body(text, block)))


def _ancestor(blocks, index, name):
    current = blocks[index].parent
    while current is not None:
        if blocks[current].name == name:
            return True
        current = blocks[current].parent
    return False


def _plane_points(value):
    nums = _numbers(value)
    if len(nums) < 9:
        return []
    return [np.array(nums[i : i + 3], dtype=float) for i in range(0, 9, 3)]


def _side_points(text, blocks, children, side_index):
    """Corners of one brush side, in the order the side stores them.

    Hammer writes the face polygon in `vertices_plus` when it has one.
    The first three of those points are the plane, wound the same way.
    A side with only the plane contributes those three points; the quad
    is rebuilt later from the solid.
    """

    side = blocks[side_index]
    for child in children[side_index]:
        if blocks[child].name != "vertices_plus":
            continue
        points = []
        for match in re.finditer(r'"v"\s+"([^"]*)"', _body(text, blocks[child])):
            point = _vec3(match.group(1))
            if point is not None:
                points.append(point)
        if len(points) >= 3:
            return points
    keys = _keyed(text, side)
    return _plane_points(keys.get("plane", ""))


def _plane_of(points):
    """Inward-ish plane from the stored winding: n·x = d.

    Source writes the three plane points clockwise when you look at the
    face from outside the brush. The cross product of the first two edges
    then points back into the brush. The solid is every point with
    n·x >= d for every face. The centroid test later flips this if a
    file uses the other winding.
    """

    if len(points) < 3:
        return None
    normal = np.cross(points[1] - points[0], points[2] - points[0])
    length = np.linalg.norm(normal)
    if length < 1e-8:
        return None
    normal = normal / length
    return normal, float(np.dot(normal, points[0]))


def _quad_from_solid(text, blocks, children, solid_index, side_index, side_points):
    """The four corners of a side that has no vertices_plus quad.

    Each corner is where this face meets two other faces. A point is kept
    when it sits on the inner side of every plane of the solid. The points
    are then ordered in the same circulation as the side's own plane
    points, which is the winding Hammer rotates to the start position.
    """

    planes = []
    for child in children[solid_index]:
        if blocks[child].name != "side":
            continue
        points = _side_points(text, blocks, children, child)
        plane = _plane_of(points)
        if plane is not None:
            planes.append(plane)
    if len(planes) < 4:
        return None
    own = _plane_of(side_points)
    if own is None:
        return None
    corners = []
    for i in range(len(planes)):
        for j in range(i + 1, len(planes)):
            matrix = np.stack([own[0], planes[i][0], planes[j][0]])
            try:
                point = np.linalg.solve(matrix, [own[1], planes[i][1], planes[j][1]])
            except np.linalg.LinAlgError:
                continue
            if any(np.dot(normal, point) < dist - 0.5 for normal, dist in planes):
                continue
            if any(np.linalg.norm(point - old) < 0.5 for old in corners):
                continue
            corners.append(point)
    if len(corners) != 4:
        return None
    return _order_like(corners, side_points)


def _order_like(corners, guide):
    """Order `corners` so they circulate the same way as `guide`."""

    center = np.mean(corners, axis=0)
    normal = np.cross(guide[1] - guide[0], guide[2] - guide[0])
    if np.linalg.norm(normal) < 1e-8:
        normal = np.array([0.0, 0.0, 1.0])
    normal = normal / np.linalg.norm(normal)
    helper = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    axis_u = np.cross(normal, helper)
    axis_u /= np.linalg.norm(axis_u)
    axis_v = np.cross(normal, axis_u)

    def signed(points):
        total = 0.0
        for index, point in enumerate(points):
            nxt = points[(index + 1) % len(points)]
            au = float(np.dot(point - center, axis_u))
            av = float(np.dot(point - center, axis_v))
            bu = float(np.dot(nxt - center, axis_u))
            bv = float(np.dot(nxt - center, axis_v))
            total += au * bv - av * bu
        return total

    def angle(point):
        offset = point - center
        return math.atan2(float(np.dot(offset, axis_v)), float(np.dot(offset, axis_u)))

    ordered = sorted(corners, key=angle)
    if signed(ordered) * signed(guide) < 0:
        ordered.reverse()
    return ordered


def _outward_normal(corners, solid_points):
    """Unit normal pointing out of the brush, for the elevation shift."""

    normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
    length = np.linalg.norm(normal)
    if length < 1e-8:
        return np.array([0.0, 0.0, 1.0])
    normal = normal / length
    if len(solid_points):
        centroid = np.mean(solid_points, axis=0)
        # A normal that points at the centroid points into the brush.
        if float(np.dot(normal, centroid - corners[0])) > 0:
            normal = -normal
    return normal


def _rotate_to_start(corners, start):
    """Make corner 0 the face corner nearest the displacement start position.

    Hammer does not require the start position to sit on the face. It
    picks the closest of the four corners and rotates the winding so that
    corner becomes index 0. The other three keep their order.
    """

    distances = [float(np.dot(corner - start, corner - start)) for corner in corners]
    begin = int(np.argmin(distances))
    return corners[begin:] + corners[:begin]


def displacement_vertices(
    corners, start, power, normals, distances, offsets, elevation, solid_points
):
    """World positions of one displacement, in Hammer's row/column order.

    This is the construction in Hammer's displacement surface builder.

    The face is a quad. After the start corner is rotated to index 0, row
    `i` runs from corner 0 toward corner 1, and the opposite end of that
    row runs from corner 3 toward corner 2. Column `j` lerps across the
    row. The flat point on the base face is then shifted by:

        elevation * outward_normal
        + offset[row, col]
        + normal[row, col] * distance[row, col]

    `power` 2, 3, or 4 means 5, 9, or 17 vertices on a side. VMF row `i`
    is stored left to right as columns 0..n-1, and vertex (i, j) is index
    i * n + j. Offset normals are the subdivision field; they are not
    added again here. The offset vector already is the subdiv position
    Hammer adds.
    """

    count = (1 << int(power)) + 1
    if count < 2 or len(corners) != 4:
        return None
    corners = _rotate_to_start([np.asarray(c, dtype=float) for c in corners], start)
    outward = _outward_normal(corners, solid_points)
    lift = outward * float(elevation)
    step = 1.0 / (count - 1)
    grid = np.zeros((count, count, 3), dtype=float)
    for row in range(count):
        end_a = corners[0] + (corners[1] - corners[0]) * (row * step)
        end_b = corners[3] + (corners[2] - corners[3]) * (row * step)
        for col in range(count):
            flat = end_a + (end_b - end_a) * (col * step)
            normal = normals[row, col] if row < len(normals) and col < len(normals[row]) else 0
            distance = (
                distances[row, col]
                if row < len(distances) and col < len(distances[row])
                else 0.0
            )
            offset = offsets[row, col] if row < len(offsets) and col < len(offsets[row]) else 0
            grid[row, col] = flat + lift + offset + normal * distance
    return grid


def _as_grid(rows, count, width):
    """Pack row strings into an array of `count` by `count` vertices.

    Distances are one number per vertex. Normals and offsets are three.
    A short or missing row stays zero, which is a flat spot on the base face.
    """

    grid = np.zeros((count, count, width), dtype=float)
    for row_index, row in enumerate(rows):
        if row_index >= count:
            break
        verts = min(count, len(row) // width)
        if verts <= 0:
            continue
        grid[row_index, :verts] = np.array(row[: verts * width], dtype=float).reshape(verts, width)
    if width == 1:
        return grid[:, :, 0]
    return grid


def parse_displacements(text, blocks=None):
    """Every displacement in the file, as an (n, n, 3) world-space grid."""

    if blocks is None:
        blocks = scan_blocks(text)
    children = _children(blocks)
    found = []
    for index, block in enumerate(blocks):
        if block.name != "solid" or block.close_brace < 0:
            continue
        solid_points = []
        side_ids = [child for child in children[index] if blocks[child].name == "side"]
        for side_index in side_ids:
            solid_points.extend(_side_points(text, blocks, children, side_index))
        for side_index in side_ids:
            disp_ids = [
                child for child in children[side_index] if blocks[child].name == "dispinfo"
            ]
            if not disp_ids:
                continue
            disp = blocks[disp_ids[0]]
            keys = dict(_KEY.findall(_body(text, disp)))
            try:
                power = int(float(keys.get("power", "0")))
            except ValueError:
                continue
            if power < 1 or power > 4:
                continue
            start = _vec3(keys.get("startposition", ""))
            if start is None:
                continue
            try:
                elevation = float(keys.get("elevation", "0") or 0)
            except ValueError:
                elevation = 0.0
            count = (1 << power) + 1
            normals = np.zeros((count, count, 3))
            distances = np.zeros((count, count))
            offsets = np.zeros((count, count, 3))
            for child in children[disp_ids[0]]:
                name = blocks[child].name
                if name == "normals":
                    normals = _as_grid(_rows(text, blocks[child], 3), count, 3)
                elif name == "distances":
                    distances = _as_grid(_rows(text, blocks[child], 1), count, 1)
                elif name == "offsets":
                    offsets = _as_grid(_rows(text, blocks[child], 3), count, 3)
            points = _side_points(text, blocks, children, side_index)
            if len(points) != 4:
                points = _quad_from_solid(
                    text, blocks, children, index, side_index, points
                )
            if not points or len(points) != 4:
                continue
            grid = displacement_vertices(
                points[:4],
                start,
                power,
                normals,
                distances,
                offsets,
                elevation,
                solid_points,
            )
            if grid is not None:
                found.append(grid)
    return found


def _is_track(model):
    lowered = model.lower().replace("\\", "/")
    return any(folder in lowered for folder in _TRACK_FOLDERS)


def _rot_orth(vector, yaw):
    """Rotate a track offset about Z in 90 degree steps.

    Track props store a full yaw, but the piece offset only has four
    orientations. A yaw within 0.001 degrees of a multiple of 90 snaps to
    it. Anything else truncates toward zero. Positive yaw is
    counterclockwise from above: 90 degrees takes (x, y) to (-y, x).
    The filename offset is mirrored on X before this rotation, because a
    zero-yaw piece points down -X while its Y component is already correct.
    """

    x, y, z = vector
    degrees = float(yaw)
    quotient = degrees / 90.0
    nearest = math.floor(quotient + 0.5) if quotient >= 0 else math.ceil(quotient - 0.5)
    if abs(degrees - nearest * 90.0) <= 0.001:
        turns = int(nearest) % 4
    else:
        turns = int(degrees / 90.0) % 4
    if turns == 1:
        return (-y, x, z)
    if turns == 2:
        return (-x, -y, z)
    if turns == 3:
        return (y, -x, z)
    return (x, y, z)


def _moves_from_model(model):
    """Piece offsets stored in a TrakPak filename.

    A straight or an arc has one `+2048x00000x+064` token. A switch has
    two, the main leg and the diverging leg, sometimes without a Z
    component. X in the name is mirrored. Z keeps the first four
    characters, which is how `+064up` becomes 64 and `+228up` becomes 228.
    """

    moves = []
    for match in _MOVE.finditer(Path(model).name):
        change_x = int(match.group(1))
        change_y = int(match.group(2))
        raw_z = match.group(3) or "0"
        change_z = int(raw_z[:4])
        moves.append((-change_x, change_y, change_z))
    return moves


def parse_track(text, blocks=None):
    """Track chords as (origin, end) pairs, one per leg of each prop.

    The chord is the prop origin plus the filename offset rotated by the
    entity yaw. That is the same pair of endpoints the piece contributes
    to the rail. Curves are the chord, not a sampled arc.
    """

    if blocks is None:
        blocks = scan_blocks(text)
    segments = []
    for block in blocks:
        if block.name != "entity" or block.close_brace < 0:
            continue
        keys = dict(_KEY.findall(_body(text, block)))
        model = keys.get("model", "")
        if not model or not _is_track(model):
            continue
        origin = _vec3(keys.get("origin", ""))
        angles = _numbers(keys.get("angles", "0 0 0"))
        if origin is None:
            continue
        yaw = angles[1] if len(angles) > 1 else 0.0
        for move in _moves_from_model(model):
            rotated = _rot_orth(move, yaw)
            end = origin + np.array(rotated, dtype=float)
            if float(np.linalg.norm(end - origin)) < 1.0:
                continue
            segments.append((origin.copy(), end))
    return segments


def _snap(point):
    return (
        int(round(float(point[0]))),
        int(round(float(point[1]))),
        int(round(float(point[2]))),
    )


def mainline(segments):
    """The longest simple path through the track graph.

    Endpoints are snapped to the nearest unit so two props that meet at a
    joint share a node. A switch is two edges leaving one origin. The path
    is the double-sweep farthest-point path of the largest component: from
    any node, walk to the farthest node, then from there to the farthest
    node again. On a rail line with short sidings that is the main line.
    The path is oriented to start at the lower end, which is the Vancouver
    end of a line that climbs out of the yard.
    """

    graph = defaultdict(list)
    for origin, end in segments:
        key_a = _snap(origin)
        key_b = _snap(end)
        if key_a == key_b:
            continue
        length = float(np.linalg.norm(end - origin))
        graph[key_a].append((key_b, length, origin, end))
        graph[key_b].append((key_a, length, end, origin))
    if not graph:
        return []

    def farthest(start):
        # Shortest-path distances. On a corridor with sidings the farthest
        # node is an end of the main line, and the walk cannot loop.
        dist = {start: 0.0}
        parent = {start: None}
        heap = [(0.0, start)]
        while heap:
            walked, node = heapq.heappop(heap)
            if walked > dist[node]:
                continue
            for nxt, length, _here, _there in graph[node]:
                nxt_dist = walked + length
                if nxt not in dist or nxt_dist < dist[nxt]:
                    dist[nxt] = nxt_dist
                    parent[nxt] = node
                    heapq.heappush(heap, (nxt_dist, nxt))
        end = max(dist, key=dist.get)
        return end, dist[end], parent

    best = None
    seen = set()
    for seed in list(graph):
        if seed in seen:
            continue
        far, _dist, parent = farthest(seed)
        for node in parent:
            seen.add(node)
        other, length, parent = farthest(far)
        if best is None or length > best[0]:
            best = (length, other, parent)
    if best is None:
        return []
    node = best[1]
    parent = best[2]
    keys = []
    while node is not None:
        keys.append(node)
        node = parent[node]
    keys.reverse()
    # Parent links know the nodes. The stored edge carries the real 3D ends,
    # so the line keeps the joint coordinates rather than the snapped keys.
    points = []
    for left, right in zip(keys, keys[1:]):
        chosen = None
        for nxt, _length, here, there in graph[left]:
            if nxt == right:
                chosen = (here, there)
                break
        if chosen is None:
            continue
        if not points:
            points.append(np.asarray(chosen[0], dtype=float))
        points.append(np.asarray(chosen[1], dtype=float))
    if len(points) >= 2 and points[-1][2] < points[0][2]:
        points.reverse()
    return points


def _polyline(points):
    """Cumulative arc length and the point at each vertex."""

    if len(points) < 2:
        return np.zeros((0, 4))
    out = np.zeros((len(points), 4))
    out[0, 1:] = points[0]
    for index in range(1, len(points)):
        step = points[index] - points[index - 1]
        out[index, 0] = out[index - 1, 0] + float(np.linalg.norm(step))
        out[index, 1:] = points[index]
    return out


def sample_line(poly, distance):
    """Position and horizontal tangent at an arc length along the main line."""

    if len(poly) < 2:
        return None
    distance = float(np.clip(distance, 0.0, poly[-1, 0]))
    index = int(np.searchsorted(poly[:, 0], distance, side="right"))
    index = min(max(index, 1), len(poly) - 1)
    span = poly[index, 0] - poly[index - 1, 0]
    frac = 0.0 if span <= 1e-6 else (distance - poly[index - 1, 0]) / span
    pos = poly[index - 1, 1:] + (poly[index, 1:] - poly[index - 1, 1:]) * frac
    tangent = poly[index, 1:] - poly[index - 1, 1:]
    horizontal = np.array([tangent[0], tangent[1], 0.0])
    length = float(np.linalg.norm(horizontal))
    if length < 1e-6:
        horizontal = np.array([1.0, 0.0, 0.0])
    else:
        horizontal /= length
    return pos, horizontal


def parse_sectors(text, blocks=None):
    """Axis-aligned outlines of the sector floors, or an empty list.

    A sector floor and its ceiling are the large flat brushes. Displacement
    tiles and walls are smaller in at least one axis, and the original
    map's buildings usually sit in some other visgroup. When a visgroup is
    named Terrain or Sector, only those brushes are measured. Otherwise
    every world brush is measured and the brushes near the largest
    footprint are kept. The same rectangle from a floor and a ceiling is
    drawn once.
    """

    if blocks is None:
        blocks = scan_blocks(text)
    children = _children(blocks)
    vis_ids = set()
    for index, block in enumerate(blocks):
        if block.name != "visgroup":
            continue
        keys = dict(_KEY.findall(_body(text, block)))
        name = keys.get("name", "").lower()
        if "terrain" in name or "sector" in name:
            if keys.get("visgroupid"):
                vis_ids.add(keys["visgroupid"])
    rects = []
    for index, block in enumerate(blocks):
        if block.name != "solid" or block.close_brace < 0:
            continue
        if _ancestor(blocks, index, "entity"):
            continue
        if vis_ids:
            editor = [child for child in children[index] if blocks[child].name == "editor"]
            if not editor:
                continue
            keys = dict(_KEY.findall(_body(text, blocks[editor[0]])))
            # read_keys style: every visgroupid, not only the first.
            ids = re.findall(r'"visgroupid"\s+"([^"]*)"', _body(text, blocks[editor[0]]))
            if keys.get("visgroupid"):
                ids.append(keys["visgroupid"])
            if not vis_ids.intersection(ids):
                continue
        points = []
        for side_index in children[index]:
            if blocks[side_index].name == "side":
                points.extend(_side_points(text, blocks, children, side_index))
        if len(points) < 3:
            continue
        stack = np.stack(points)
        min_x, min_y = stack[:, 0].min(), stack[:, 1].min()
        max_x, max_y = stack[:, 0].max(), stack[:, 1].max()
        span_x = max_x - min_x
        span_y = max_y - min_y
        if min(span_x, span_y) < 64:
            continue
        rects.append((min_x, min_y, max_x, max_y))
    if not rects:
        return []
    largest = max(min(rect[2] - rect[0], rect[3] - rect[1]) for rect in rects)
    kept = []
    seen = set()
    for rect in rects:
        short = min(rect[2] - rect[0], rect[3] - rect[1])
        if short < largest * 0.75:
            continue
        key = tuple(int(round(value)) for value in rect)
        if key in seen:
            continue
        seen.add(key)
        kept.append(rect)
    return kept


def _raster_one(grid, height_sum, height_count, origin, cell):
    """Paint one displacement by bilinear interpolation on its own grid.

    The vertices are already in world space, in Hammer's row and column
    order. Row 0 and column 0 meet at one corner, and for these brushes
    those two edges are straight, so a world (x, y) turns into a fractional
    row and column with one 2x2 solve. Height is the bilinear value of the
    four surrounding vertices. That is the displacement surface itself.

    A Delaunay fill of the same points splits every cell on a diagonal and
    drops pixels that land just inside an edge, which reads as facets and
    seams even when the vertex heights are smooth. Shared edges are
    averaged, and a shared edge already carries the same height on both
    displacements. Nothing is invented in the gap between sectors.
    """

    count = grid.shape[0]
    if count < 2:
        return
    corner = grid[0, 0, :2]
    axis_col = grid[0, -1, :2] - corner
    axis_row = grid[-1, 0, :2] - corner
    det = float(axis_col[0] * axis_row[1] - axis_col[1] * axis_row[0])
    if abs(det) < 1.0:
        return
    corners = np.stack(
        [grid[0, 0, :2], grid[0, -1, :2], grid[-1, 0, :2], grid[-1, -1, :2]]
    )
    min_xy = corners.min(axis=0)
    max_xy = corners.max(axis=0)
    ix0 = max(int(math.floor((min_xy[0] - origin[0]) / cell)), 0)
    iy0 = max(int(math.floor((min_xy[1] - origin[1]) / cell)), 0)
    ix1 = min(int(math.floor((max_xy[0] - origin[0]) / cell)), height_sum.shape[1] - 1)
    iy1 = min(int(math.floor((max_xy[1] - origin[1]) / cell)), height_sum.shape[0] - 1)
    if ix1 < ix0 or iy1 < iy0:
        return
    xs = origin[0] + (np.arange(ix0, ix1 + 1) + 0.5) * cell
    ys = origin[1] + (np.arange(iy0, iy1 + 1) + 0.5) * cell
    qx, qy = np.meshgrid(xs, ys)
    dx = qx - corner[0]
    dy = qy - corner[1]
    # [axis_col axis_row] @ [u, v] = (dx, dy), with u along columns and v along rows.
    along_col = (dx * axis_row[1] - dy * axis_row[0]) / det
    along_row = (axis_col[0] * dy - axis_col[1] * dx) / det
    inside = (
        (along_col >= -1e-4)
        & (along_col <= 1.0 + 1e-4)
        & (along_row >= -1e-4)
        & (along_row <= 1.0 + 1e-4)
    )
    if not np.any(inside):
        return
    along_col = np.clip(along_col, 0.0, 1.0)
    along_row = np.clip(along_row, 0.0, 1.0)
    col_f = along_col * (count - 1)
    row_f = along_row * (count - 1)
    col0 = np.minimum(np.floor(col_f).astype(int), count - 2)
    row0 = np.minimum(np.floor(row_f).astype(int), count - 2)
    col_frac = col_f - col0
    row_frac = row_f - row0
    heights = grid[:, :, 2]
    row_i = row0[inside]
    col_i = col0[inside]
    tc = col_frac[inside]
    tr = row_frac[inside]
    sampled = (
        heights[row_i, col_i] * (1.0 - tc) * (1.0 - tr)
        + heights[row_i, col_i + 1] * tc * (1.0 - tr)
        + heights[row_i + 1, col_i] * (1.0 - tc) * tr
        + heights[row_i + 1, col_i + 1] * tc * tr
    )
    height_sum[iy0 : iy1 + 1, ix0 : ix1 + 1][inside] += sampled
    height_count[iy0 : iy1 + 1, ix0 : ix1 + 1][inside] += 1


def build_height(displacements, cell):
    """One height grid covering every displacement. Empty cells stay NaN."""

    if not displacements:
        empty = np.full((1, 1), np.nan)
        return empty, np.array([0.0, 0.0]), cell
    points = np.concatenate([grid.reshape(-1, 3) for grid in displacements], axis=0)
    min_x, min_y = float(points[:, 0].min()), float(points[:, 1].min())
    max_x, max_y = float(points[:, 0].max()), float(points[:, 1].max())
    used = float(cell)
    while True:
        origin = np.array(
            [
                math.floor(min_x / used) * used - used,
                math.floor(min_y / used) * used - used,
            ]
        )
        nx = int(math.ceil((max_x - origin[0]) / used)) + 2
        ny = int(math.ceil((max_y - origin[1]) / used)) + 2
        if nx * ny <= MAX_CELLS or used > 4096:
            break
        used *= 2.0
    height_sum = np.zeros((ny, nx), dtype=np.float64)
    height_count = np.zeros((ny, nx), dtype=np.int32)
    for grid in displacements:
        _raster_one(grid, height_sum, height_count, origin, used)
    height = np.full((ny, nx), np.nan, dtype=np.float64)
    mask = height_count > 0
    height[mask] = height_sum[mask] / height_count[mask]
    return height, origin, used


def sample_many(height, origin, cell, xs, ys):
    """Bilinear height at many XY positions. Outside the grid is NaN."""

    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    fx = (xs - origin[0]) / cell - 0.5
    fy = (ys - origin[1]) / cell - 0.5
    x0 = np.floor(fx).astype(int)
    y0 = np.floor(fy).astype(int)
    x1 = x0 + 1
    y1 = y0 + 1
    ny, nx = height.shape
    valid = (x0 >= 0) & (y0 >= 0) & (x1 < nx) & (y1 < ny)
    out = np.full(xs.shape, np.nan, dtype=float)
    if not np.any(valid):
        return out
    tx = fx[valid] - x0[valid]
    ty = fy[valid] - y0[valid]
    v00 = height[y0[valid], x0[valid]]
    v10 = height[y0[valid], x1[valid]]
    v01 = height[y1[valid], x0[valid]]
    v11 = height[y1[valid], x1[valid]]
    mixed = (
        v00 * (1 - tx) * (1 - ty)
        + v10 * tx * (1 - ty)
        + v01 * (1 - tx) * ty
        + v11 * tx * ty
    )
    good = np.isfinite(v00) & np.isfinite(v10) & np.isfinite(v01) & np.isfinite(v11)
    mixed = np.where(good, mixed, np.nan)
    out[valid] = mixed
    return out


def _hillshade(height, cell):
    """Standard relief shade. Light comes from the upper left, 45 degrees up.

    NaN neighbors are left neutral so the edge of a sector is not a black cliff.
    """

    finite = np.isfinite(height)
    if height.shape[0] < 2 or height.shape[1] < 2:
        return np.full(height.shape, 0.7, dtype=float)
    filled = np.where(finite, height, 0.0)
    dy, dx = np.gradient(filled, cell, cell)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    azimuth = math.radians(315.0)
    altitude = math.radians(45.0)
    shade = np.sin(altitude) * np.cos(slope) + np.cos(altitude) * np.sin(slope) * np.cos(
        azimuth - aspect
    )
    shade = np.clip(shade, 0.0, 1.0)
    shade[~finite] = 0.7
    return shade


def _section_distances(length):
    if length <= 0:
        return []
    return [length * (index + 0.5) / SECTION_COUNT for index in range(SECTION_COUNT)]


def _profile(height, origin, cell, pos, tangent):
    """Terrain heights along a line perpendicular to the rail, ±SECTION_HALF.

    Positive offset is to the right of the direction of travel. The step
    is one height cell, so the profile is the grid and not a second interpolation.
    """

    right = np.array([tangent[1], -tangent[0]], dtype=float)
    offsets = np.linspace(-SECTION_HALF, SECTION_HALF, int(SECTION_HALF * 2 / cell) + 1)
    xs = pos[0] + right[0] * offsets
    ys = pos[1] + right[1] * offsets
    return offsets, sample_many(height, origin, cell, xs, ys)


def _horizon_hidden(height, origin, cell, pos, tangent):
    """Whether the forward view's horizon is behind terrain.

    The eye is EYE units above the rail. Rays fan ±HORIZON_FAN degrees
    from the direction of travel and walk out to HORIZON_FAR. A ray is
    blocked when any sample is at or above the eye. The horizon counts as
    hidden when the center ray is blocked, or when at least half the fan is.
    A trench wall beside the rail blocks the side rays. Ground below the
    eye, including a plateau at rail height, does not.
    """

    eye_z = float(pos[2]) + EYE
    yaw = math.atan2(float(tangent[1]), float(tangent[0]))
    angles = np.linspace(-HORIZON_FAN, HORIZON_FAN, int(HORIZON_FAN * 2 / 5) + 1)
    distances = np.arange(96.0, HORIZON_FAR, 32.0)
    blocked = 0
    center_blocked = False
    for angle in angles:
        heading = yaw + math.radians(float(angle))
        xs = pos[0] + np.cos(heading) * distances
        ys = pos[1] + np.sin(heading) * distances
        heights = sample_many(height, origin, cell, xs, ys)
        hit = np.isfinite(heights) & (heights >= eye_z)
        is_blocked = bool(np.any(hit))
        blocked += int(is_blocked)
        if abs(float(angle)) < 1e-6:
            center_blocked = is_blocked
    fraction = blocked / max(len(angles), 1)
    return center_blocked or fraction >= 0.5, fraction


def _rises(height, origin, cell, pos):
    """Mean of (terrain z - rail z) inside each radius, for one rail point."""

    rail_z = float(pos[2])
    out = []
    for radius in RISE_RADII:
        reach = int(math.ceil(radius / cell))
        cx = int(round((pos[0] - origin[0]) / cell - 0.5))
        cy = int(round((pos[1] - origin[1]) / cell - 0.5))
        y0 = max(cy - reach, 0)
        y1 = min(cy + reach + 1, height.shape[0])
        x0 = max(cx - reach, 0)
        x1 = min(cx + reach + 1, height.shape[1])
        if y1 <= y0 or x1 <= x0:
            out.append(np.nan)
            continue
        window = height[y0:y1, x0:x1]
        yy, xx = np.mgrid[y0:y1, x0:x1]
        world_x = origin[0] + (xx + 0.5) * cell
        world_y = origin[1] + (yy + 0.5) * cell
        inside = (world_x - pos[0]) ** 2 + (world_y - pos[1]) ** 2 <= radius ** 2
        values = window[inside & np.isfinite(window)]
        if values.size == 0:
            out.append(np.nan)
        else:
            out.append(float(np.mean(values) - rail_z))
    return out


def terrain_stats(height, origin, cell, poly):
    """Horizon-hidden share and mean rise, sampled every TRACK_SAMPLE units."""

    stats = {
        "samples": 0,
        "horizon_hidden": float("nan"),
        "horizon_blocked_fraction": float("nan"),
        "rise": {radius: float("nan") for radius in RISE_RADII},
    }
    if len(poly) < 2 or not np.isfinite(height).any():
        return stats
    length = float(poly[-1, 0])
    distances = np.arange(0.0, length + 1e-6, TRACK_SAMPLE)
    if distances.size == 0 or distances[-1] < length:
        distances = np.append(distances, length)
    hidden = []
    blocked_fraction = []
    rise_buckets = {radius: [] for radius in RISE_RADII}
    for distance in distances:
        sampled = sample_line(poly, float(distance))
        if sampled is None:
            continue
        pos, tangent = sampled
        is_hidden, fraction = _horizon_hidden(height, origin, cell, pos, tangent)
        hidden.append(is_hidden)
        blocked_fraction.append(fraction)
        for radius, rise in zip(RISE_RADII, _rises(height, origin, cell, pos)):
            if np.isfinite(rise):
                rise_buckets[radius].append(rise)
    stats["samples"] = len(hidden)
    if hidden:
        stats["horizon_hidden"] = float(np.mean(hidden))
        stats["horizon_blocked_fraction"] = float(np.mean(blocked_fraction))
    for radius, values in rise_buckets.items():
        if values:
            stats["rise"][radius] = float(np.mean(values))
    return stats


def _terrain_masks(height, cell):
    """Slope magnitude, and cells that sit on the edge of the height field.

    A border cell is ground with an empty neighbor. That is the edge of a
    displacement patch, which is where one terrain system stops. Slope
    comes from a Sobel filter so a smooth ramp and a step are both visible
    to the camera picker. Empty cells stay NaN and do not pull the slope.
    """

    finite = np.isfinite(height)
    work = np.where(finite, height, 0.0)
    gx = ndimage.sobel(work, axis=1, mode="nearest") / (8.0 * cell)
    gy = ndimage.sobel(work, axis=0, mode="nearest") / (8.0 * cell)
    slope = np.hypot(gx, gy)
    slope[~finite] = np.nan
    empty = ~finite
    # Dilate the empty set by one cell. Ground that the dilation newly
    # covers is the border. The outer frame of the array counts as empty
    # so the map edge is a border too.
    padded = np.pad(empty, 1, constant_values=True)
    nearby_empty = ndimage.binary_dilation(padded)[1:-1, 1:-1]
    border = finite & nearby_empty
    return slope, border


def _window_score(height, origin, cell, slope, border, pos):
    """How much is going on around one point on the rail.

    The window is 4000 units across. Score prefers a place that has all
    of: a wide height range, slopes that are not all the same, terrain
    edge close to the rail, and terrain edge farther out. A flat pad next
    to a mountainside outranks either one alone. The numbers are fixed,
    so the same grid always picks the same points.
    """

    radius = 4000.0
    reach = int(math.ceil(radius / cell))
    cx = int(round((pos[0] - origin[0]) / cell - 0.5))
    cy = int(round((pos[1] - origin[1]) / cell - 0.5))
    y0 = max(cy - reach, 0)
    y1 = min(cy + reach + 1, height.shape[0])
    x0 = max(cx - reach, 0)
    x1 = min(cx + reach + 1, height.shape[1])
    if y1 <= y0 or x1 <= x0:
        return None
    window = height[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    world_x = origin[0] + (xx + 0.5) * cell
    world_y = origin[1] + (yy + 0.5) * cell
    dist = np.hypot(world_x - pos[0], world_y - pos[1])
    inside = dist <= radius
    values = window[inside & np.isfinite(window)]
    if values.size < 8:
        return None
    height_range = float(values.max() - values.min())
    slopes = slope[y0:y1, x0:x1]
    slope_values = slopes[inside & np.isfinite(slopes)]
    slope_std = float(np.std(slope_values)) if slope_values.size else 0.0
    borders = border[y0:y1, x0:x1]
    near = borders & inside & (dist <= 800.0)
    far = borders & inside & (dist >= 1800.0) & (dist <= 4000.0)
    near_count = int(near.sum())
    far_count = int(far.sum())
    near_term = min(near_count / 12.0, 1.0)
    far_term = min(far_count / 12.0, 1.0)
    both = 1.0 if near_count > 0 and far_count > 0 else 0.0
    score = (
        height_range / 400.0
        + slope_std / 0.15
        + 2.0 * near_term
        + 2.0 * far_term
        + 1.5 * both
    )
    return {
        "score": float(score),
        "height_range": height_range,
        "slope_std": slope_std,
        "near_borders": near_count,
        "far_borders": far_count,
    }


def choose_sweep_spots(poly, height, origin, cell, count=SWEEP_COUNT):
    """Four to six look-down cameras, chosen the same way every time.

    Candidates are stations along the track already in the file, every
    few hundred units. Each one is scored, then taken in score order as
    long as it sits far enough along the rail from the ones already
    taken. The list is returned in track order so sweep_0 is the first
    spot down the line, not the highest score.
    """

    if len(poly) < 2 or not np.isfinite(height).any():
        return []
    length = float(poly[-1, 0])
    if length < 1.0:
        return []
    step = max(length / 64.0, float(cell) * 8.0)
    distances = np.arange(step * 0.5, length, step)
    if distances.size == 0:
        distances = np.array([length * 0.5])
    slope, border = _terrain_masks(height, cell)
    candidates = []
    for distance in distances:
        sampled = sample_line(poly, float(distance))
        if sampled is None:
            continue
        pos, tangent = sampled
        metrics = _window_score(height, origin, cell, slope, border, pos)
        if metrics is None:
            continue
        span = metrics["height_range"]
        eye_height = 1500.0 + 2500.0 * min(max(span, 0.0) / 2000.0, 1.0)
        pitch = 25.0 + 20.0 * min(max(metrics["slope_std"], 0.0) / 0.6, 1.0)
        candidates.append(
            {
                "distance": float(distance),
                "pos": np.asarray(pos, dtype=float),
                "tangent": np.asarray(tangent, dtype=float),
                "eye_height": float(eye_height),
                "pitch": float(pitch),
                **metrics,
            }
        )
    if not candidates:
        return []
    candidates.sort(key=lambda item: (-item["score"], item["distance"]))
    want = int(min(max(count, 4), 6))
    if len(candidates) < 4:
        want = len(candidates)
    separation = max(length / (want + 1.0), 1200.0)
    chosen = []
    for candidate in candidates:
        if all(abs(candidate["distance"] - other["distance"]) >= separation for other in chosen):
            chosen.append(candidate)
        if len(chosen) == want:
            break
    if len(chosen) < min(4, len(candidates)):
        taken = {item["distance"] for item in chosen}
        for candidate in candidates:
            if candidate["distance"] in taken:
                continue
            chosen.append(candidate)
            taken.add(candidate["distance"])
            if len(chosen) == min(4, len(candidates)):
                break
    chosen.sort(key=lambda item: item["distance"])
    for index, spot in enumerate(chosen):
        eye, look = _sweep_camera(spot["pos"], spot["tangent"], spot["eye_height"], spot["pitch"], index)
        spot["eye"] = eye
        spot["look"] = look
        spot["index"] = index
    return chosen


def _sweep_camera(pos, tangent, eye_height, pitch_deg, index):
    """Eye and look-at for one oblique view.

    The eye is `eye_height` above the rail, between 1500 and 4000. The
    look-at sits on the rail ahead, and the horizontal run is
    eye_height / tan(pitch), so the view is pitched down by `pitch`
    degrees, between 25 and 45. A small step to the side, alternating
    by spot index, keeps the rails from hiding under the camera.
    """

    pitch = math.radians(float(pitch_deg))
    horizontal = float(eye_height) / math.tan(pitch)
    back = horizontal * 0.42
    ahead = horizontal * 0.58
    side_sign = -1.0 if index % 2 else 1.0
    side = horizontal * 0.16 * side_sign
    right = np.array([tangent[1], -tangent[0]], dtype=float)
    eye = np.array(
        [
            pos[0] - tangent[0] * back + right[0] * side,
            pos[1] - tangent[1] * back + right[1] * side,
            pos[2] + eye_height,
        ],
        dtype=float,
    )
    look = np.array(
        [
            pos[0] + tangent[0] * ahead + right[0] * side * 0.25,
            pos[1] + tangent[1] * ahead + right[1] * side * 0.25,
            pos[2],
        ],
        dtype=float,
    )
    return eye, look


def _camera_basis(eye, look):
    """Forward, right, and up. Up is the world-up projected off the look."""

    forward = np.asarray(look, dtype=float) - np.asarray(eye, dtype=float)
    forward = forward / max(float(np.linalg.norm(forward)), 1e-6)
    world_up = np.array([0.0, 0.0, 1.0])
    right = np.cross(forward, world_up)
    if float(np.linalg.norm(right)) < 1e-6:
        right = np.array([1.0, 0.0, 0.0])
    right = right / np.linalg.norm(right)
    up = np.cross(right, forward)
    up = up / np.linalg.norm(up)
    return forward, right, up


def _render_sweep(height, origin, cell, shade, spot, segments, label, path):
    """One wide view looking down across the rail and the ground around it.

    Every pixel is a ray from the raised eye through a wide field of view.
    The ray walks forward until its height drops to the displacement
    surface. Near ground is drawn first, so a ridge hides what is behind
    it. The track props are projected on top of that picture.
    """

    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    eye = np.asarray(spot["eye"], dtype=float)
    look = np.asarray(spot["look"], dtype=float)
    forward, right, up = _camera_basis(eye, look)
    width, height_px = SWEEP_WIDTH, SWEEP_HEIGHT
    tan_h = math.tan(math.radians(SWEEP_FOV) / 2.0)
    tan_v = tan_h * (height_px / width)
    px = (np.arange(width) - (width - 1) / 2.0) / ((width - 1) / 2.0)
    py = ((height_px - 1) / 2.0 - np.arange(height_px)) / ((height_px - 1) / 2.0)
    ndc_x, ndc_y = np.meshgrid(px, py)
    dirs = (
        forward
        + right * ndc_x[..., None] * tan_h
        + up * ndc_y[..., None] * tan_v
    )
    dirs /= np.linalg.norm(dirs, axis=-1, keepdims=True)
    image = np.zeros((height_px, width, 3), dtype=float)
    image[:] = (0.62, 0.74, 0.84)
    hit_z = np.full((height_px, width), np.nan)
    hit_dist = np.full((height_px, width), np.nan)
    filled = np.zeros((height_px, width), dtype=bool)
    finite = height[np.isfinite(height)]
    low = float(np.percentile(finite, 2)) if finite.size else 0.0
    high = float(np.percentile(finite, 98)) if finite.size else 1.0
    if high <= low:
        high = low + 1.0
    cmap = matplotlib.colormaps["terrain"]
    steps = np.arange(SWEEP_NEAR, SWEEP_FAR, SWEEP_STEP)
    band = 36
    for row0 in range(0, height_px, band):
        row1 = min(height_px, row0 + band)
        bundle = dirs[row0:row1]
        pending = ~filled[row0:row1]
        for dist in steps:
            if not np.any(pending):
                break
            pos = eye + bundle * float(dist)
            sampled = sample_many(
                height, origin, cell, pos[:, :, 0].ravel(), pos[:, :, 1].ravel()
            ).reshape(pos.shape[:2])
            hit = pending & np.isfinite(sampled) & (pos[:, :, 2] <= sampled)
            if not np.any(hit):
                continue
            # The step that first goes underground is up to SWEEP_STEP too far.
            # Five bisections put the hit on the surface, so a grazing view
            # does not draw the march interval as a sawtooth against the sky.
            lo = np.full(hit.shape, float(dist) - SWEEP_STEP)
            hi = np.full(hit.shape, float(dist))
            refined = sampled
            for _ in range(5):
                mid = (lo + hi) * 0.5
                probe = eye + bundle * mid[:, :, None]
                probed = sample_many(
                    height, origin, cell, probe[:, :, 0].ravel(), probe[:, :, 1].ravel()
                ).reshape(probe.shape[:2])
                under = np.isfinite(probed) & (probe[:, :, 2] <= probed)
                lo = np.where(under, lo, mid)
                hi = np.where(under, mid, hi)
                refined = np.where(under, probed, refined)
            block_z = hit_z[row0:row1]
            block_d = hit_dist[row0:row1]
            block_z[hit] = refined[hit]
            block_d[hit] = hi[hit]
            pending[hit] = False
            filled[row0:row1] = ~pending
    known = np.isfinite(hit_z)
    if np.any(known):
        shade_at = sample_many(
            shade, origin, cell,
            # shade is sampled in the same grid as height; reuse hit positions
            # by walking the stored distance back to XY.
            (eye[0] + dirs[:, :, 0] * np.where(known, hit_dist, 0.0)).ravel(),
            (eye[1] + dirs[:, :, 1] * np.where(known, hit_dist, 0.0)).ravel(),
        ).reshape(hit_z.shape)
        shade_at = np.where(np.isfinite(shade_at), shade_at, 0.7)
        tone = (np.clip(hit_z, low, high) - low) / (high - low)
        color = cmap(np.where(known, tone, 0.0))[..., :3]
        fog = 0.50 + 0.50 * (1.0 - np.clip(hit_dist / SWEEP_FAR, 0.0, 1.0))
        lit = (0.35 + 0.65 * shade_at) * fog
        color *= lit[..., None]
        image[known] = color[known]
    fig, ax = plt.subplots(figsize=(8.0, 4.5), dpi=110)
    ax.imshow(np.clip(image, 0.0, 1.0), origin="upper")
    # Project the track that is actually in the file. A segment behind the
    # eye, or off the frame, is dropped.
    for start, end in segments:
        count = max(int(np.linalg.norm(end - start) / 64.0), 2)
        samples = np.linspace(0.0, 1.0, count)
        screen_x = []
        screen_y = []
        for frac in samples:
            point = start + (end - start) * frac
            rel = point - eye
            depth = float(np.dot(rel, forward))
            if depth < SWEEP_NEAR:
                if len(screen_x) > 1:
                    ax.plot(screen_x, screen_y, color="#f4f1ea", linewidth=2.2, solid_capstyle="round")
                    ax.plot(screen_x, screen_y, color="#8c1d18", linewidth=1.1, solid_capstyle="round")
                screen_x, screen_y = [], []
                continue
            cam_x = float(np.dot(rel, right))
            cam_y = float(np.dot(rel, up))
            sx = (width - 1) / 2.0 + (cam_x / depth) / tan_h * ((width - 1) / 2.0)
            sy = (height_px - 1) / 2.0 - (cam_y / depth) / tan_v * ((height_px - 1) / 2.0)
            if sx < -40 or sx > width + 40 or sy < -40 or sy > height_px + 40:
                if len(screen_x) > 1:
                    ax.plot(screen_x, screen_y, color="#f4f1ea", linewidth=2.2, solid_capstyle="round")
                    ax.plot(screen_x, screen_y, color="#8c1d18", linewidth=1.1, solid_capstyle="round")
                screen_x, screen_y = [], []
                continue
            screen_x.append(sx)
            screen_y.append(sy)
        if len(screen_x) > 1:
            ax.plot(screen_x, screen_y, color="#f4f1ea", linewidth=2.2, solid_capstyle="round")
            ax.plot(screen_x, screen_y, color="#8c1d18", linewidth=1.1, solid_capstyle="round")
    title = label or "sweep"
    ax.set_title(
        f"{title}  sweep {spot['index'] + 1}  "
        f"+{spot['eye_height']:.0f}  pitch {spot['pitch']:.0f}°"
    )
    ax.set_xlim(0, width - 1)
    ax.set_ylim(height_px - 1, 0)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def render(vmf_path, out_dir, label="", cell=CELL):
    """Read one VMF and write the preview images. Returns the stats dict."""

    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.patches import Rectangle

    text = Path(vmf_path).read_text(encoding="utf-8", errors="replace")
    blocks = scan_blocks(text)
    displacements = parse_displacements(text, blocks)
    segments = parse_track(text, blocks)
    sectors = parse_sectors(text, blocks)
    points = mainline(segments)
    poly = _polyline(points)
    height, origin, used_cell = build_height(displacements, cell)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    finite = height[np.isfinite(height)]
    shade = _hillshade(height, used_cell)
    fig, ax = plt.subplots(figsize=(8.5, 8.0), dpi=120)
    ax.set_facecolor("#d9d3c7")
    if finite.size:
        low = float(np.percentile(finite, 2))
        high = float(np.percentile(finite, 98))
        if high <= low:
            high = low + 1.0
        normal = Normalize(vmin=low, vmax=high)
        colored = matplotlib.colormaps["terrain"](normal(np.where(np.isfinite(height), height, low)))
        colored[..., :3] *= (0.30 + 0.70 * shade)[..., None]
        colored[..., 3] = np.isfinite(height)
        extent = [
            origin[0],
            origin[0] + height.shape[1] * used_cell,
            origin[1],
            origin[1] + height.shape[0] * used_cell,
        ]
        # Bilinear display of the 32-unit samples. The samples themselves are
        # the displacement surface; nearest-neighbor drawing turned each
        # sample into a hard square.
        ax.imshow(colored, origin="lower", extent=extent, interpolation="bilinear")
        # The pixels are hillshaded, so the colorbar is the height scale itself.
        fig.colorbar(
            matplotlib.cm.ScalarMappable(norm=normal, cmap="terrain"),
            ax=ax,
            fraction=0.046,
            pad=0.04,
            label="height",
        )
    else:
        xs = [point[0] for segment in segments for point in segment]
        ys = [point[1] for segment in segments for point in segment]
        for rect in sectors:
            xs.extend((rect[0], rect[2]))
            ys.extend((rect[1], rect[3]))
        if xs:
            ax.set_xlim(min(xs) - 100, max(xs) + 100)
            ax.set_ylim(min(ys) - 100, max(ys) + 100)
    for rect in sectors:
        ax.add_patch(
            Rectangle(
                (rect[0], rect[1]),
                rect[2] - rect[0],
                rect[3] - rect[1],
                fill=False,
                edgecolor="#123047",
                linewidth=0.25,
                alpha=0.35,
            )
        )
    if segments:
        for origin_point, end_point in segments:
            ax.plot(
                [origin_point[0], end_point[0]],
                [origin_point[1], end_point[1]],
                color="#f4f1ea",
                linewidth=0.6,
                solid_capstyle="round",
            )
            ax.plot(
                [origin_point[0], end_point[0]],
                [origin_point[1], end_point[1]],
                color="#8c1d18",
                linewidth=0.35,
                solid_capstyle="round",
            )
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    span = max(abs(x1 - x0), abs(y1 - y0))
    bar = 512.0
    for candidate in (256, 512, 1024, 2048, 4096, 8192):
        if candidate <= span / 5.0:
            bar = float(candidate)
    left = min(x0, x1) + 0.05 * abs(x1 - x0)
    bottom = min(y0, y1) + 0.06 * abs(y1 - y0)
    ax.plot([left, left + bar], [bottom, bottom], color="black", linewidth=4, solid_capstyle="butt")
    ax.plot([left, left + bar], [bottom, bottom], color="white", linewidth=1.5, solid_capstyle="butt")
    ax.text(left, bottom + 0.015 * abs(y1 - y0), f"{bar:.0f} units", color="black", fontsize=8)
    title = label or Path(vmf_path).stem
    spots = choose_sweep_spots(poly, height, origin, used_cell)
    for spot in spots:
        number = spot["index"] + 1
        ax.scatter(
            [spot["pos"][0]],
            [spot["pos"][1]],
            s=36,
            c="white",
            edgecolors="black",
            linewidths=0.6,
            zorder=6,
        )
        ax.annotate(
            str(number),
            (spot["pos"][0], spot["pos"][1]),
            textcoords="offset points",
            xytext=(4, 4),
            fontsize=8,
            color="black",
            zorder=7,
        )
        ax.annotate(
            "",
            xy=(spot["look"][0], spot["look"][1]),
            xytext=(spot["pos"][0], spot["pos"][1]),
            arrowprops={"arrowstyle": "->", "color": "black", "lw": 0.7},
            zorder=6,
        )
    ax.set_title(f"{title}  cell {used_cell:.0f}")
    ax.set_aspect("equal")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    fig.tight_layout()
    fig.savefig(out / "overview.png")
    plt.close(fig)

    distances = _section_distances(float(poly[-1, 0]) if len(poly) else 0.0)
    fig, axes = plt.subplots(2, 4, figsize=(12.5, 6.2), dpi=120, sharex=True)
    for index, axis in enumerate(axes.ravel()):
        axis.set_facecolor("#f6f3ee")
        axis.axvline(0, color="#c8c2b8", linewidth=0.6)
        if index >= len(distances):
            axis.axis("off")
            continue
        sampled = sample_line(poly, distances[index])
        if sampled is None:
            axis.set_title(f"{distances[index]:.0f}")
            continue
        pos, tangent = sampled
        offsets, profile = _profile(height, origin, used_cell, pos, tangent)
        axis.plot(offsets, profile, color="#2f5d50", linewidth=1.0)
        axis.axhline(pos[2], color="#8c1d18", linewidth=0.6, linestyle=":")
        axis.scatter([0], [pos[2]], color="#8c1d18", s=18, zorder=3)
        axis.set_title(f"{distances[index]:.0f} u")
        axis.set_xlim(-SECTION_HALF, SECTION_HALF)
        if index >= 4:
            axis.set_xlabel("right of travel")
        if index % 4 == 0:
            axis.set_ylabel("z")
    fig.suptitle(f"{title}  cross-sections ±{SECTION_HALF:.0f}")
    fig.tight_layout()
    fig.savefig(out / "sections.png")
    plt.close(fig)

    for spot in spots:
        _render_sweep(
            height,
            origin,
            used_cell,
            shade,
            spot,
            segments,
            title,
            out / f"sweep_{spot['index']}.png",
        )

    stats = terrain_stats(height, origin, used_cell, poly)
    stats.update(
        {
            "label": title,
            "displacements": len(displacements),
            "vertices": int(sum(grid.shape[0] * grid.shape[1] for grid in displacements)),
            "segments": len(segments),
            "sectors": len(sectors),
            "mainline": float(poly[-1, 0]) if len(poly) else 0.0,
            "cell": used_cell,
            "grid": list(height.shape),
            "sections": distances,
            "sweeps": [
                {
                    "distance": spot["distance"],
                    "eye_height": spot["eye_height"],
                    "pitch": spot["pitch"],
                    "score": spot["score"],
                }
                for spot in spots
            ],
            "height_min": float(finite.min()) if finite.size else float("nan"),
            "height_max": float(finite.max()) if finite.size else float("nan"),
        }
    )
    _write_stats(out / "stats.txt", stats)
    _print_stats(stats)
    return stats


def _format_stats(stats):
    rises = "  ".join(
        f"{int(radius)}:{stats['rise'][radius]:.1f}" for radius in RISE_RADII
    )
    hidden = stats["horizon_hidden"]
    hidden_text = "n/a" if not np.isfinite(hidden) else f"{hidden:.3f}"
    lines = [
        f"label: {stats['label']}",
        f"displacements: {stats['displacements']}  vertices: {stats['vertices']}",
        f"grid: {stats['grid'][0]}x{stats['grid'][1]}  cell: {stats['cell']:.0f}",
        f"height: {stats['height_min']:.1f} .. {stats['height_max']:.1f}",
        f"track segments: {stats['segments']}  sectors: {stats['sectors']}",
        f"mainline: {stats['mainline']:.1f}",
        f"sections: {', '.join(f'{item:.1f}' for item in stats['sections'])}",
        "sweeps: "
        + ", ".join(
            f"{item['distance']:.0f}(+{item['eye_height']:.0f}/{item['pitch']:.0f}°)"
            for item in stats.get("sweeps", [])
        ),
        f"horizon hidden: {hidden_text}  ({stats['samples']} samples)",
        f"mean blocked fraction: {stats['horizon_blocked_fraction']:.3f}"
        if np.isfinite(stats["horizon_blocked_fraction"])
        else "mean blocked fraction: n/a",
        f"mean terrain-rail {rises}",
    ]
    return "\n".join(lines)


def _print_stats(stats):
    print(_format_stats(stats))


def _write_stats(path, stats):
    path.write_text(_format_stats(stats) + "\n", encoding="utf-8")


def write_compare(left, right, dest):
    """Place two already-rendered images next to each other."""

    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(14, 7), dpi=120)
    for axis, path in zip(axes, (left, right)):
        axis.imshow(plt.imread(path))
        axis.set_title(Path(path).parent.name + " / " + Path(path).name)
        axis.axis("off")
    fig.tight_layout()
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(dest)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Render a terrain preview from a VMF.")
    parser.add_argument("vmf", nargs="?", help="Output VMF to read.")
    parser.add_argument("--out", required=True, help="Directory for the PNGs, or the compare file.")
    parser.add_argument("--label", default="", help="Name drawn on the images.")
    parser.add_argument("--cell", type=float, default=CELL, help="Height-grid units per pixel.")
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("LEFT", "RIGHT"),
        help="Write a side-by-side image of two PNGs to --out.",
    )
    args = parser.parse_args()
    if args.compare:
        write_compare(args.compare[0], args.compare[1], args.out)
        return
    if not args.vmf:
        parser.error("a VMF path is required")
    render(args.vmf, args.out, label=args.label, cell=args.cell)


if __name__ == "__main__":
    main()
