"""Read-only check: which props stick out of their sector.

Does not move a prop or resize a sector. It rebuilds each sector interior
from the world brushes (the floor, ceiling, and wall shells ``compile.py``
writes) and tests each ``prop_static`` world box against that interior.

A side with a full-height wall is sealed. The interior stops on the inner
face of that wall (16 units in on a Railmancer shell). A side with no
full-height wall is open. A prop may cross into a neighbor across an open
side when the neighbor is open toward it as well, and the prop stays inside
the union of those linked sectors. Crossing a sealed wall, the floor, the
ceiling, or into a sector that is not linked is a breach.

Usage, from the repo root::

    python -m railmancer.bounds_check path/to/map.vmf
    python -m railmancer.bounds_check path/to/map.vmf --mount D:/Steam/steamapps/common/GarrysMod/garrysmod
    python -m railmancer.bounds_check path/to/map.vmf --mount D:/hl2/hl2_misc_dir.vpk --override boxes.json

``--mount`` may be repeated. Each value is a folder, a ``*_dir.vpk``, or a
``.gma``. ``model_search_paths`` in settings is added after those, then the
Steam folders implied by the track-library paths (see ``model_bounds.py``).

Manual boxes for models that are not mounted: a JSON object, or the
``model_bounds`` object in ``railmancer/config.json``. Each value is either
``[min_x, min_y, min_z, max_x, max_y, max_z]`` or hull and view vectors.
The checker does not guess a box. A model it could not open is listed.

Exit status is 0 when every mounted prop is inside, 1 when something
breaches or a model is missing, and 2 when the arguments are wrong.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from railmancer import model_bounds, vmfparse

# A remainder thinner than this on the axis it sticks out is numeric dust.
BREACH_EPSILON = 0.01
# Railmancer shells are 16 units. A little thicker still counts as a wall.
_WALL_THICK = 24.0
_SLAB_THICK = (12.0, 20.0)
_MIN_SPAN = 64.0
_SIDE_EPS = 0.5

# Slot order matches sectors.link and vmfpy.wall: north, east, south, west.
_SIDE_NAMES = ("N", "E", "S", "W")

_TRACK_FOLDERS = (
    "/straights/",
    "/curves/",
    "/switches/",
    "/diamonds/",
    "/bumpers/",
    "/crossings/",
    "/turnouts/",
    "trakpak3_rsg",
)


def categorize(model_path):
    """``track``, ``tree``, ``rock``, or ``other`` from the model path."""

    text = model_bounds.normalize_model_path(model_path).lower()
    if "rock" in text:
        return "rock"
    if "tree" in text or "foliage" in text:
        return "tree"
    if any(token in text for token in _TRACK_FOLDERS) or "/track/" in text:
        return "track"
    return "other"


def _vec3(text):

    parts = (text or "").split()
    if len(parts) < 3:
        return (0.0, 0.0, 0.0)
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError:
        return (0.0, 0.0, 0.0)


def _scale_of(keys):

    raw = keys.get("uniformscale")
    if raw is None or raw == "":
        raw = keys.get("modelscale")
    if raw is None or raw == "":
        return 1.0
    try:
        return float(raw)
    except ValueError:
        return 1.0


class _Solid:

    def __init__(self, mins, maxs, sky_bottom, any_sky):

        self.mins = mins
        self.maxs = maxs
        self.sky_bottom = sky_bottom
        self.any_sky = any_sky

    def span(self, axis):

        return self.maxs[axis] - self.mins[axis]


def _axis_aligned(points, mins, maxs):

    for point in points:
        for axis in range(3):
            if abs(point[axis] - mins[axis]) > _SIDE_EPS and abs(point[axis] - maxs[axis]) > _SIDE_EPS:
                return False
    return True


def _faces(text):

    # A side holds vertices_plus { } between the plane and the material, so a
    # pattern that stops at the next brace never sees the material.
    planes = [
        (match.start(), match.group(1))
        for match in re.finditer(r'"plane"\s+"([^"]*)"', text, flags=re.IGNORECASE)
    ]
    materials = [
        (match.start(), match.group(1))
        for match in re.finditer(r'"material"\s+"([^"]*)"', text, flags=re.IGNORECASE)
    ]
    faces = []
    for position, plane in planes:
        material = ""
        for material_at, name in materials:
            if material_at > position:
                material = name
                break
        faces.append((plane, material.lower()))
    return faces


def _parse_solid(text):

    if "dispinfo" in text.lower():
        return None
    points = [
        (float(x), float(y), float(z))
        for x, y, z in re.findall(
            r"\(([-0-9.eE+]+)\s+([-0-9.eE+]+)\s+([-0-9.eE+]+)\)",
            text,
        )
    ]
    if len(points) < 4:
        return None
    mins = [min(point[axis] for point in points) for axis in range(3)]
    maxs = [max(point[axis] for point in points) for axis in range(3)]
    if not _axis_aligned(points, mins, maxs):
        return None
    sky_bottom = False
    any_sky = False
    for plane, material in _faces(text):
        if "skybox" not in material:
            continue
        any_sky = True
        coords = [
            (float(x), float(y), float(z))
            for x, y, z in re.findall(
                r"([-0-9.eE+]+)\s+([-0-9.eE+]+)\s+([-0-9.eE+]+)",
                plane,
            )
        ]
        if len(coords) < 3:
            continue
        zs = [coord[2] for coord in coords]
        if max(zs) - min(zs) <= _SIDE_EPS and abs(zs[0] - mins[2]) <= _SIDE_EPS:
            sky_bottom = True
    return _Solid(mins, maxs, sky_bottom, any_sky)


def _is_slab(solid):

    thick = solid.span(2)
    return (
        _SLAB_THICK[0] <= thick <= _SLAB_THICK[1]
        and solid.span(0) >= _MIN_SPAN
        and solid.span(1) >= _MIN_SPAN
    )


def _xy_key(solid):

    return tuple(int(round(solid.mins[axis])) for axis in (0, 1)) + tuple(
        int(round(solid.maxs[axis])) for axis in (0, 1)
    )


class Sector:

    def __init__(self, x0, y0, x1, y1, z0, z1):

        self.x0 = float(x0)
        self.y0 = float(y0)
        self.x1 = float(x1)
        self.y1 = float(y1)
        self.z0 = float(z0)
        self.z1 = float(z1)
        self.ix0 = float(x0)
        self.iy0 = float(y0)
        self.ix1 = float(x1)
        self.iy1 = float(y1)
        self.sealed = [False, False, False, False]
        self.group = 0
        self.id = f"{int(round(x0))}x{int(round(y0))}x{int(round(z0))}"

    def contains_origin(self, point):

        # Same open interval as sectors.get_sector_id_at_position: the floor
        # plane and the ceiling plane belong to neither stacked sector.
        x, y, z = point
        return self.x0 <= x < self.x1 and self.y0 <= y < self.y1 and self.z0 < z < self.z1

    def interior(self):

        return (self.ix0, self.iy0, self.z0, self.ix1, self.iy1, self.z1)


def _on_side(solid, sector, slot):

    if slot == 0:
        return (
            abs(solid.maxs[1] - sector.y1) <= _SIDE_EPS
            and solid.span(1) <= _WALL_THICK
            and solid.mins[0] <= sector.x0 + _SIDE_EPS
            and solid.maxs[0] >= sector.x1 - _SIDE_EPS
        )
    if slot == 1:
        return (
            abs(solid.maxs[0] - sector.x1) <= _SIDE_EPS
            and solid.span(0) <= _WALL_THICK
            and solid.mins[1] <= sector.y0 + _SIDE_EPS
            and solid.maxs[1] >= sector.y1 - _SIDE_EPS
        )
    if slot == 2:
        return (
            abs(solid.mins[1] - sector.y0) <= _SIDE_EPS
            and solid.span(1) <= _WALL_THICK
            and solid.mins[0] <= sector.x0 + _SIDE_EPS
            and solid.maxs[0] >= sector.x1 - _SIDE_EPS
        )
    return (
        abs(solid.mins[0] - sector.x0) <= _SIDE_EPS
        and solid.span(0) <= _WALL_THICK
        and solid.mins[1] <= sector.y0 + _SIDE_EPS
        and solid.maxs[1] >= sector.y1 - _SIDE_EPS
    )


def _covers(intervals, start, end):

    cursor = start
    for low, high in sorted(intervals):
        if high < cursor - _SIDE_EPS:
            continue
        if low > cursor + _SIDE_EPS:
            return False
        cursor = max(cursor, high)
        if cursor >= end - _SIDE_EPS:
            return True
    return cursor >= end - _SIDE_EPS


def _apply_walls(sector, solids):

    for slot in range(4):
        brushes = [solid for solid in solids if _on_side(solid, sector, slot)]
        intervals = [(solid.mins[2], solid.maxs[2]) for solid in brushes]
        if not _covers(intervals, sector.z0, sector.z1):
            continue
        sector.sealed[slot] = True
        if slot == 0:
            sector.iy1 = min(solid.mins[1] for solid in brushes)
        elif slot == 1:
            sector.ix1 = min(solid.mins[0] for solid in brushes)
        elif slot == 2:
            sector.iy0 = max(solid.maxs[1] for solid in brushes)
        else:
            sector.ix0 = max(solid.maxs[0] for solid in brushes)


def _shared_side(first, second):

    same_y = abs(first.y0 - second.y0) <= _SIDE_EPS and abs(first.y1 - second.y1) <= _SIDE_EPS
    same_x = abs(first.x0 - second.x0) <= _SIDE_EPS and abs(first.x1 - second.x1) <= _SIDE_EPS
    if same_y and abs(first.x1 - second.x0) <= _SIDE_EPS:
        return 1, 3
    if same_y and abs(second.x1 - first.x0) <= _SIDE_EPS:
        return 3, 1
    if same_x and abs(first.y1 - second.y0) <= _SIDE_EPS:
        return 0, 2
    if same_x and abs(second.y1 - first.y0) <= _SIDE_EPS:
        return 2, 0
    return None


def _link(sectors):

    parent = list(range(len(sectors)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left_index, left in enumerate(sectors):
        for right_index in range(left_index + 1, len(sectors)):
            right = sectors[right_index]
            pair = _shared_side(left, right)
            if pair is None:
                continue
            if left.sealed[pair[0]] or right.sealed[pair[1]]:
                continue
            root_left, root_right = find(left_index), find(right_index)
            if root_left != root_right:
                parent[root_right] = root_left
    for index, sector in enumerate(sectors):
        sector.group = find(index)


def reconstruct_sectors(text):
    """Sector interiors from world floor, ceiling, and wall brushes."""

    sections = vmfparse.split_vmf_text(text)
    solids = []
    for brush in sections.Brushes:
        solid = _parse_solid(brush)
        if solid is not None:
            solids.append(solid)
    groups = {}
    for solid in solids:
        if _is_slab(solid):
            groups.setdefault(_xy_key(solid), []).append(solid)
    sectors = []
    for slabs in groups.values():
        floors = [solid for solid in slabs if not solid.any_sky]
        ceilings = [solid for solid in slabs if solid.sky_bottom]
        floors.sort(key=lambda solid: solid.maxs[2])
        ceilings.sort(key=lambda solid: solid.mins[2])
        used = set()
        for floor in floors:
            match = None
            for index, ceiling in enumerate(ceilings):
                if index in used:
                    continue
                if ceiling.mins[2] <= floor.maxs[2] + _SIDE_EPS:
                    continue
                match = index
                break
            if match is None:
                continue
            used.add(match)
            ceiling = ceilings[match]
            sector = Sector(
                floor.mins[0],
                floor.mins[1],
                floor.maxs[0],
                floor.maxs[1],
                floor.maxs[2],
                ceiling.mins[2],
            )
            _apply_walls(sector, solids)
            sectors.append(sector)
    sectors.sort(key=lambda sector: (sector.z0, sector.y0, sector.x0))
    _link(sectors)
    return sectors


def _owner(sectors, origin):

    for sector in sectors:
        if sector.contains_origin(origin):
            return sector
    return None


def _overlap(a0, a1, b0, b1):

    return a0 <= b1 and b0 <= a1


def _intersection(box, other):

    low = [max(box[axis], other[axis]) for axis in range(3)]
    high = [min(box[axis + 3], other[axis + 3]) for axis in range(3)]
    if low[0] > high[0] or low[1] > high[1] or low[2] > high[2]:
        return None
    return (low[0], low[1], low[2], high[0], high[1], high[2])


def _subtract(box, cutter):

    inter = _intersection(box, cutter)
    if inter is None:
        return [box]
    pieces = []
    if box[0] < inter[0] - BREACH_EPSILON:
        pieces.append((box[0], box[1], box[2], inter[0], box[4], box[5]))
    if box[3] > inter[3] + BREACH_EPSILON:
        pieces.append((inter[3], box[1], box[2], box[3], box[4], box[5]))
    x0, x1 = inter[0], inter[3]
    if box[1] < inter[1] - BREACH_EPSILON:
        pieces.append((x0, box[1], box[2], x1, inter[1], box[5]))
    if box[4] > inter[4] + BREACH_EPSILON:
        pieces.append((x0, inter[4], box[2], x1, box[4], box[5]))
    y0, y1 = inter[1], inter[4]
    if box[2] < inter[2] - BREACH_EPSILON:
        pieces.append((x0, y0, box[2], x1, y1, inter[2]))
    if box[5] > inter[5] + BREACH_EPSILON:
        pieces.append((x0, y0, inter[5], x1, y1, box[5]))
    return pieces


def _remainder(box, cutters):

    pieces = [box]
    for cutter in cutters:
        nxt = []
        for piece in pieces:
            nxt.extend(_subtract(piece, cutter))
        pieces = nxt
        if not pieces:
            break
    return pieces


def _point_box_distance(point, box):

    total = 0.0
    for axis in range(3):
        if point[axis] < box[axis]:
            delta = box[axis] - point[axis]
        elif point[axis] > box[axis + 3]:
            delta = point[axis] - box[axis + 3]
        else:
            delta = 0.0
        total += delta * delta
    return total**0.5


def _xy_hits(box, sector):

    return _overlap(box[0], box[3], sector.x0, sector.x1) and _overlap(
        box[1], box[4], sector.y0, sector.y1
    )


def _past_footprint(box, sector):

    depth = 0.0
    if box[3] > sector.x1:
        depth = max(depth, box[3] - sector.x1)
    if box[0] < sector.x0:
        depth = max(depth, sector.x0 - box[0])
    if box[4] > sector.y1:
        depth = max(depth, box[4] - sector.y1)
    if box[1] < sector.y0:
        depth = max(depth, sector.y0 - box[1])
    if box[5] > sector.z1:
        depth = max(depth, box[5] - sector.z1)
    if box[2] < sector.z0:
        depth = max(depth, sector.z0 - box[2])
    return depth


def _through_sealed_wall(box, sector):

    # Past the inner face of a sealed side. Empty space beyond that wall is
    # still the wall breach; another sector is classified on its own.
    if not _overlap(box[2], box[5], sector.z0, sector.z1):
        return False
    if sector.sealed[0] and _overlap(box[0], box[3], sector.x0, sector.x1) and box[4] > sector.iy1 + BREACH_EPSILON:
        return True
    if sector.sealed[1] and _overlap(box[1], box[4], sector.y0, sector.y1) and box[3] > sector.ix1 + BREACH_EPSILON:
        return True
    if sector.sealed[2] and _overlap(box[0], box[3], sector.x0, sector.x1) and box[1] < sector.iy0 - BREACH_EPSILON:
        return True
    if sector.sealed[3] and _overlap(box[1], box[4], sector.y0, sector.y1) and box[0] < sector.ix0 - BREACH_EPSILON:
        return True
    return False


def _in_wall_band(box, sector):

    # Inside the footprint, and only past an inner face, not through the floor
    # or the ceiling. That piece is the sealed-wall breach, not "outside".
    if box[0] < sector.x0 - _SIDE_EPS or box[3] > sector.x1 + _SIDE_EPS:
        return False
    if box[1] < sector.y0 - _SIDE_EPS or box[4] > sector.y1 + _SIDE_EPS:
        return False
    if box[2] < sector.z0 - _SIDE_EPS or box[5] > sector.z1 + _SIDE_EPS:
        return False
    return True


def _same_column(first, second):

    return (
        abs(first.x0 - second.x0) <= _SIDE_EPS
        and abs(first.x1 - second.x1) <= _SIDE_EPS
        and abs(first.y0 - second.y0) <= _SIDE_EPS
        and abs(first.y1 - second.y1) <= _SIDE_EPS
    )


def _foreign_depth(box, owner, sectors):

    # How far this uncovered piece sits inside a sector that is not linked.
    # Along a shared edge that is the thickness of the overlap. In a stack
    # it is the vertical overlap. A point of contact is not a breach.
    depth = 0.0
    hit = False
    for sector in sectors:
        if sector.group == owner.group:
            continue
        inter = _intersection(box, sector.interior())
        if inter is None:
            continue
        if _same_column(owner, sector):
            reach = inter[5] - inter[2]
        elif abs(sector.y0 - owner.y1) <= 1 or abs(sector.y1 - owner.y0) <= 1:
            reach = inter[4] - inter[1]
        elif abs(sector.x0 - owner.x1) <= 1 or abs(sector.x1 - owner.x0) <= 1:
            reach = inter[3] - inter[0]
        else:
            reach = _past_footprint(inter, owner)
        if reach > BREACH_EPSILON:
            hit = True
            depth = max(depth, reach)
    return hit, depth


class PropResult:

    def __init__(self, entity_id, model, category, origin, angles, sector_id, breaches, wall_sides, status):

        self.entity_id = entity_id
        self.model = model
        self.category = category
        self.origin = origin
        self.angles = angles
        self.sector_id = sector_id
        self.breaches = breaches
        self.wall_sides = wall_sides
        self.status = status


class Report:

    def __init__(self, path, props, missing, unreadable, limit):

        self.path = path
        self.props = props
        self.missing = missing
        self.unreadable = unreadable
        self.limit = limit


def _classify(world, origin, owner, sectors):

    if owner is None:
        interiors = [sector.interior() for sector in sectors]
        if interiors:
            distance = min(_point_box_distance(origin, box) for box in interiors)
        else:
            distance = 0.0
        return {"outside": distance}, ()
    allowed = [sector.interior() for sector in sectors if sector.group == owner.group]
    breaches = {}
    wall_sides = []
    for piece in _remainder(world, allowed):
        if piece[5] > owner.z1 + BREACH_EPSILON and _xy_hits(piece, owner):
            breaches["ceiling"] = max(breaches.get("ceiling", 0.0), piece[5] - owner.z1)
        if piece[2] < owner.z0 - BREACH_EPSILON and _xy_hits(piece, owner):
            breaches["floor"] = max(breaches.get("floor", 0.0), owner.z0 - piece[2])
        if _overlap(piece[2], piece[5], owner.z0, owner.z1):
            if owner.sealed[0] and _overlap(piece[0], piece[3], owner.x0, owner.x1):
                if piece[4] > owner.iy1 + BREACH_EPSILON:
                    wall_sides.append("N")
                    breaches["wall"] = max(breaches.get("wall", 0.0), piece[4] - owner.iy1)
            if owner.sealed[1] and _overlap(piece[1], piece[4], owner.y0, owner.y1):
                if piece[3] > owner.ix1 + BREACH_EPSILON:
                    wall_sides.append("E")
                    breaches["wall"] = max(breaches.get("wall", 0.0), piece[3] - owner.ix1)
            if owner.sealed[2] and _overlap(piece[0], piece[3], owner.x0, owner.x1):
                if piece[1] < owner.iy0 - BREACH_EPSILON:
                    wall_sides.append("S")
                    breaches["wall"] = max(breaches.get("wall", 0.0), owner.iy0 - piece[1])
            if owner.sealed[3] and _overlap(piece[1], piece[4], owner.y0, owner.y1):
                if piece[0] < owner.ix0 - BREACH_EPSILON:
                    wall_sides.append("W")
                    breaches["wall"] = max(breaches.get("wall", 0.0), owner.ix0 - piece[0])
        foreign, foreign_depth = _foreign_depth(piece, owner, sectors)
        if foreign:
            # Through a sealed wall into another room counts as both.
            breaches["outside"] = max(breaches.get("outside", 0.0), foreign_depth)
        elif not _in_wall_band(piece, owner) and not _through_sealed_wall(piece, owner):
            above = piece[2] >= owner.z1 - _SIDE_EPS and _xy_hits(piece, owner)
            below = piece[5] <= owner.z0 + _SIDE_EPS and _xy_hits(piece, owner)
            if not above and not below:
                depth = _past_footprint(piece, owner)
                if depth > BREACH_EPSILON:
                    breaches["outside"] = max(breaches.get("outside", 0.0), depth)
    # One side can be hit by several remainder pieces. Keep first-seen order.
    ordered = []
    for name in _SIDE_NAMES:
        if name in wall_sides and name not in ordered:
            ordered.append(name)
    return breaches, tuple(ordered)


def _props(text):

    blocks = vmfparse.parse_blocks(text)
    found = []
    for block in blocks:
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[block.start : block.close_brace + 1]
        keys = vmfparse.read_keys(body)
        if keys.get("classname") != "prop_static":
            continue
        found.append(keys)
    return found


def check_text(text, index, limit=20, path=""):
    """Check one VMF document. ``index`` supplies model bounds."""

    sectors = reconstruct_sectors(text)
    props = []
    for keys in _props(text):
        model = keys.get("model") or ""
        origin = _vec3(keys.get("origin"))
        angles = _vec3(keys.get("angles"))
        category = categorize(model)
        bounds = index.bounds_for(model)
        if bounds is None:
            status = "unreadable" if model_bounds.normalize_model_path(model).lower() in {
                item.lower() for item in index.unreadable
            } else "missing"
            props.append(
                PropResult(
                    keys.get("id", ""),
                    model,
                    category,
                    origin,
                    angles,
                    None,
                    {},
                    (),
                    status,
                )
            )
            continue
        world = model_bounds.world_aabb(bounds.aabb, origin, angles, _scale_of(keys))
        owner = _owner(sectors, origin)
        breaches, sides = _classify(world, origin, owner, sectors)
        props.append(
            PropResult(
                keys.get("id", ""),
                model,
                category,
                origin,
                angles,
                owner.id if owner else None,
                breaches,
                sides,
                "ok",
            )
        )
    return Report(path, props, list(index.missing), list(index.unreadable), limit)


def check_vmf(path, index, limit=20):

    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    return check_text(text, index, limit=limit, path=path)


def _fmt_vec(values):

    return " ".join(f"{value:.2f}" for value in values)


def _breach_text(prop):

    parts = []
    for kind in ("ceiling", "floor", "wall", "outside"):
        if kind not in prop.breaches:
            continue
        text = f"{kind} {prop.breaches[kind]:.2f}"
        if kind == "wall" and prop.wall_sides:
            text += " " + "+".join(prop.wall_sides)
        parts.append(text)
    return ", ".join(parts)


def format_report(report):
    """Totals, the worst breaches, and every model that had no box."""

    counts = {"track": 0, "tree": 0, "rock": 0, "other": 0}
    kind_counts = {"ceiling": 0, "floor": 0, "wall": 0, "outside": 0}
    breached = []
    for prop in report.props:
        counts[prop.category] = counts.get(prop.category, 0) + 1
        if prop.breaches:
            breached.append(prop)
            for kind in prop.breaches:
                kind_counts[kind] = kind_counts.get(kind, 0) + 1
    lines = [
        f"Sector containment: {report.path}",
        (
            f"Props: {len(report.props)}  "
            f"track {counts['track']}  tree {counts['tree']}  "
            f"rock {counts['rock']}  other {counts['other']}"
        ),
        (
            f"Breaches: {len(breached)}  "
            f"ceiling {kind_counts['ceiling']}  floor {kind_counts['floor']}  "
            f"wall {kind_counts['wall']}  outside {kind_counts['outside']}"
        ),
        f"Missing models: {len(report.missing) + len(report.unreadable)}",
    ]
    if breached:
        lines.append("")
        lines.append("Worst breaches")
        ordered = sorted(breached, key=lambda prop: max(prop.breaches.values()), reverse=True)
        shown = ordered[: report.limit]
        for prop in shown:
            sector = prop.sector_id or "-"
            lines.append(
                f"  id {prop.entity_id}  {prop.category}  {_breach_text(prop)}  sector {sector}"
            )
            lines.append(f"    {prop.model}")
            lines.append(f"    origin {_fmt_vec(prop.origin)}  angles {_fmt_vec(prop.angles)}")
        if len(ordered) > len(shown):
            lines.append(f"  ... {len(ordered) - len(shown)} more")
    unnamed = [("missing", path) for path in report.missing] + [
        ("unreadable", path) for path in report.unreadable
    ]
    if unnamed:
        lines.append("")
        lines.append("Missing models")
        for status, path in unnamed:
            if status == "unreadable":
                lines.append(f"  {path}  (unreadable)")
            else:
                lines.append(f"  {path}")
    if not breached and not unnamed:
        lines.append("No out-of-bounds props.")
    return "\n".join(lines) + "\n"


def _load_overrides(config_path, override_path):

    merged = {}
    if config_path and os.path.isfile(config_path):
        try:
            merged.update(model_bounds.load_override_file(config_path))
        except (OSError, ValueError) as exc:
            print(f"Could not read overrides from {config_path}: {exc}", file=sys.stderr)
    if override_path:
        merged.update(model_bounds.load_override_file(override_path))
    return merged


def main(argv=None):

    parser = argparse.ArgumentParser(
        description="Report props and track whose bounds leave their sector. Does not edit the VMF."
    )
    parser.add_argument("vmf", help="Map to check")
    parser.add_argument(
        "--mount",
        action="append",
        default=[],
        help="Folder, *_dir.vpk, or .gma to search. May be repeated.",
    )
    parser.add_argument("--cache", help="Bounds cache JSON. Default: railmancer/model_bounds.cache.json")
    parser.add_argument("--no-cache", action="store_true", help="Do not read or write the bounds cache")
    parser.add_argument("--override", help="JSON file of manual model bounds")
    parser.add_argument("--limit", type=int, default=20, help="Worst breaches to print")
    args = parser.parse_args(argv)
    if not os.path.isfile(args.vmf):
        print(f"VMF not found: {args.vmf}", file=sys.stderr)
        return 2
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    try:
        overrides = _load_overrides(config_path, args.override)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    cache_path = None if args.no_cache else (args.cache or model_bounds.default_cache_path())
    index = model_bounds.ModelIndex(
        mounts=model_bounds.mounts_from_settings(args.mount),
        cache_path=cache_path,
        overrides=overrides,
    )
    try:
        report = check_vmf(args.vmf, index, limit=args.limit)
    finally:
        index.save()
    sys.stdout.write(format_report(report))
    if report.missing or report.unreadable or any(prop.breaches for prop in report.props):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
