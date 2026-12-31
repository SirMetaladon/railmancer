from railmancer import track, lines, tools, vmfpy, vmfparse, cfg, switches
import numpy as np
import os
import re
import itertools
import math

# Subsystem for taking raw VMFs and converting them into usable dictionaries of data.

lever_id_incrementor = 0
# Lever names already on stands in the input map. New turnouts skip these.
reserved_lever_names = set()


def get_lever():

    global lever_id_incrementor
    while True:
        lever_id_incrementor += 1
        name = f"switch_{lever_id_incrementor}"
        if name not in reserved_lever_names:
            return name


def add_entity_to_new_map(Entity, Data, keep=False):

    Pos = Entity["pos"]

    if not "switches" in Entity["mdl"]:

        vmfpy.add_entity(Entity)

    elif keep:

        # The original switch stays in the input file. Keep the lever and
        # the _dv or _mn model, and do not add another stand or gravel pile.
        Entity["classname"] = "tp3_switch"
        Entity["kept"] = True
        vmfpy.add_entity(Entity)

    else:

        lever_id = get_lever()
        Entity["lever"] = lever_id
        Entity["classname"] = "tp3_switch"

        vmfpy.add_entity(Entity)

        switches.add_switch_stand(
            Pos,
            Entity["ang"][1],
            Data[0]["StartDirection"],
            lever_id,
            Entity["mdl"],
        )

    # The prop is in the map, so each curve can name it. encode_lines
    # groups those curves into the shared centerline signalling reads.
    # Consolidation rebuilds the same tags when that stage runs.
    for trackdata_chunk in Data:

        track.add_lines_from_track(
            Pos,
            trackdata_chunk,
            Entity["ang"][1],
            lines.SOURCE_HANDMADE,
            owner=id(Entity),
        )


def existing_stand_lever_names(text):
    """targetname of every tp3_switch_lever_anim already in the VMF.

    A turnout is matched to a stand by this lever name. Hidden stands
    count: they are still on the map, so that turnout already has a stand.
    """

    names = set()
    if not text:
        return names
    blocks = vmfparse.parse_blocks(text)
    for block in blocks:
        if block.name != "entity" or block.close_brace < 0:
            continue
        keys = vmfparse.read_keys(text[block.start : block.close_brace + 1])
        if keys.get("classname") != "tp3_switch_lever_anim":
            continue
        name = keys.get("targetname")
        if name:
            names.add(str(name))
    return names


def _keep_imported_switch(raw_ent, stand_levers):

    if "switches" not in (raw_ent.get("model") or ""):
        return False
    lever = raw_ent.get("lever")
    return bool(lever) and str(lever) in stand_levers


def reprocess_raw_data(raw_ents, stand_levers=None):

    stand_levers = stand_levers or set()
    # recompile
    rebuilding = tools.progress("Importing track", len(raw_ents))
    kept = 0
    for index, raw_ent in enumerate(raw_ents, 1):

        Pos = tuple(map(float, raw_ent["origin"].split()))
        Ang = tuple(map(float, raw_ent["angles"].split()))

        Entity = {
            "pos": Pos,
            "mdl": raw_ent["model"],
            "skin": raw_ent.get("skin"),
            "ang": Ang,
        }
        # The file's own visgroup ids, written back unchanged. Logical 23
        # stays the in-memory mark rebuild uses for trackhammer; these ids
        # are not run through resolve_visgroup. No visgroup means the
        # rebuilt prop joins none, which is still handmade.
        visgroupids = list(raw_ent.get("visgroupids") or [])
        if visgroupids:
            Entity["visgroups"] = visgroupids
            Entity["visgroup"] = visgroupids[0]

        keep = _keep_imported_switch(raw_ent, stand_levers)
        if keep:
            Entity["lever"] = str(raw_ent["lever"])
            kept += 1

        # import_track already parsed the path. Calling process_file again
        # would write the straight cache a second time for the same model.
        Data = raw_ent.get("data")
        if Data is None:
            Data = track.process_file(Entity["mdl"])

        if Data:

            add_entity_to_new_map(Entity, Data, keep=keep)
        rebuilding(index)
    rebuilding.finish()
    if kept:
        tools.note(
            f"Kept {kept} turnout"
            f"{'' if kept == 1 else 's'} that already "
            f"{'has' if kept == 1 else 'have'} a stand."
        )


def extract_vertices(text):

    pattern = r'"v"\s+"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)"'

    vertices = {tuple(map(float, match)) for match in re.findall(pattern, text)}

    return list(vertices)


import math


import math


def fill_convex_polygon_3d(vertices, spacing):
    """Generates a grid of 3D points filling the area of a convex polygon.

    :param vertices: List of (x, y, z) tuples representing the unordered polygon
    vertices.
    :param spacing: Distance between grid points.
    :return: List of (x, y, z) tuples covering the polygon area.
    """
    if not vertices or spacing <= 0:
        return []

    # 1. Extract the common z height
    z = vertices[0][2]

    # 2. Order the unordered vertices by their polar angle around the centroid
    cx = sum(v[0] for v in vertices) / len(vertices)
    cy = sum(v[1] for v in vertices) / len(vertices)
    ordered = sorted(vertices, key=lambda v: math.atan2(v[1] - cy, v[0] - cx))

    # 3. Find the 2D bounding box
    xs = [v[0] for v in ordered]
    ys = [v[1] for v in ordered]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    # 4. Helper: Check if a 2D point is inside/on a convex polygon using cross products
    def is_inside(px, py):
        n = len(ordered)
        sign = None
        for i in range(n):
            v1 = ordered[i]
            v2 = ordered[(i + 1) % n]

            # Edge vector and point vector
            dx = v2[0] - v1[0]
            dy = v2[1] - v1[1]
            pdx = px - v1[0]
            pdy = py - v1[1]

            # 2D cross product
            cross = dx * pdy - dy * pdx

            # Skip points exactly on collinear edges (within floating-point tolerance)
            if abs(cross) < 1e-9:
                continue

            current_sign = cross > 0
            if sign is None:
                sign = current_sign
            elif sign != current_sign:
                return False
        return True

    # 5. Generate grid points and filter
    filled_points = []
    y = min_y
    while y <= max_y:
        x = min_x
        while x <= max_x:
            if is_inside(x, y):
                filled_points.append((x, y, z))
            x += spacing
        y += spacing

    return filled_points


def track_entities_to_rebuild(text, include_hidden=False):
    """Trakpak entities this import will replace with rebuilt copies.

    The block parser supplies the entity. Hidden track is left out, so its
    span is not consumed and the wrapper and visgroup stay in the
    passthrough. Hidden means a ``hidden { }`` ancestor, ``visgroupshown``
    0, or ``visgroupautoshown`` 0. A model ``process_file`` refuses
    (bumpers, unknown families) stays in the file. So does a prop in the
    Build Sheds visgroup: it is not mainline, and it is not a line, so it
    does not grow a sector.

    ``include_hidden`` is for the signals tool and the mileposts tool.
    Those tools read the track and never write it back, so a visgroup
    hidden while the terrain is edited still has to be visible. The map
    import leaves the default off.
    """

    blocks = vmfparse.parse_blocks(text)
    # Shed track lives in the "Build Sheds" visgroup. The id is whatever
    # Hammer or resolve_visgroup wrote, so the name is the test, not "31".
    shed_ids = set()
    for vis_name in (vmfpy.BUILD_SHEDS_VISGROUP_NAME, vmfpy.SHEDS_VISGROUP_NAME):
        shed_ids |= vmfparse.visgroup_ids_named(text, vis_name)
    found = []
    for index, block in enumerate(blocks):
        if block.name != "entity" or block.close_brace < 0:
            continue
        block_text = text[block.start : block.close_brace + 1]
        keys = vmfparse.read_keys(block_text)
        if not include_hidden and vmfparse.entity_is_hidden(blocks, index, keys):
            continue
        if shed_ids and set(keys.get("visgroupids") or []) & shed_ids:
            continue
        model = keys.get("model")
        if not (
            model and keys.get("origin") and keys.get("angles") and "trakpak3_rsg" in model
        ):
            continue
        data = track.process_file(model)
        if not data:
            continue
        start = vmfparse.line_start(text, block.start)
        found.append(
            {
                "model": model,
                "origin": keys.get("origin"),
                "angles": keys.get("angles"),
                "skin": keys.get("skin"),
                "classname": keys.get("classname"),
                "lever": keys.get("lever"),
                "visgroupids": list(keys.get("visgroupids") or []),
                "hidden": vmfparse.entity_is_hidden(blocks, index, keys),
                "data": data,
                "span": (start, block.close_brace + 1),
                "raw": block_text,
            }
        )
    return found


def import_track(path):

    if path == "":
        # No input file: the next write is a fresh VMF, same as before.
        reserved_lever_names.clear()
        vmfpy.clear_base_map()
        return [], []

    if not os.path.isfile(path):
        tools.warning(f"INPUT VMF NOT FOUND: {path}")
        tools.warning("The import was skipped. Fix vmf_input or RAILMANCER_VMF_INPUT.")
        reserved_lever_names.clear()
        vmfpy.clear_base_map()
        return [], []

    # newline="" keeps the input's own line endings for the passthrough.
    try:
        with open(path, "r", encoding="utf-8", newline="") as file:
            content = file.read()
    except OSError as exc:
        tools.warning(f"COULD NOT READ INPUT VMF: {path}")
        tools.warning(str(exc))
        tools.warning("The import was skipped.")
        reserved_lever_names.clear()
        vmfpy.clear_base_map()
        return [], []

    # Kept stands stay in this text. Correct the model before spans are
    # measured: left and right filenames are not the same length.
    if switches.kept_stand_correction_enabled():
        content, swaps = switches.correct_switch_stand_models(content)
        if swaps:
            tools.note(
                f"Corrected {len(swaps)} kept switch stand "
                f"model{'' if len(swaps) == 1 else 's'}."
            )

    sections = vmfparse.split_vmf_text(content)

    imported_brushes = sections.Brushes

    pattern = r'"name"\s+"groundhints"\s*\n\s*"visgroupid"\s*"(\d+)"'
    match = re.search(pattern, sections.Start)

    if match:
        visgroupnumber = match.group(1)
    else:
        visgroupnumber = "0"

    # Same rule as track import. A hint inside hidden { }, or with
    # visgroupshown / visgroupautoshown 0, is not carved ground.
    blocks = vmfparse.parse_blocks(content)
    hidden_solids = set()
    for index, block in enumerate(blocks):
        if block.name != "solid" or block.close_brace < 0:
            continue
        keys = vmfparse.read_keys(content[block.start : block.close_brace + 1])
        if vmfparse.entity_is_hidden(blocks, index, keys):
            hidden_solids.add(vmfparse.line_start(content, block.start))

    cursor = 0
    for brush in imported_brushes:

        origin = content.find(brush, cursor)
        if origin < 0:
            continue
        cursor = origin + len(brush)

        if '''"visgroupid" "''' + visgroupnumber + '''"''' in brush:

            if origin in hidden_solids:
                continue

            vertices = extract_vertices(brush)
            verts2 = []
            verts3 = []

            if not vertices:
                tools.warning("Imported brush has no vertices")

            vertices = [(x, y, z + 35) for x, y, z in vertices]
            min_z = min(z for _, _, z in vertices)

            verts2 = [(x, y, z) for x, y, z in vertices if z == min_z]

            verts3 = fill_convex_polygon_3d(
                verts2, cfg.get("line_maximum_poll_point_distance") * 2
            )

            lines.stage_points(verts2 + verts3)

    raw_ents = track_entities_to_rebuild(content)
    stand_levers = existing_stand_lever_names(content)
    reserved_lever_names.clear()
    reserved_lever_names.update(stand_levers)
    kept_spans = []
    consumed_spans = []
    for ent in raw_ents:
        if _keep_imported_switch(ent, stand_levers):
            kept_spans.append(ent["span"])
        else:
            consumed_spans.append(ent["span"])
    # The writer keeps this text and cuts consumed spans so the rebuilt
    # props are not added on top of the originals. A turnout whose lever
    # already names a stand stays in the file, with that stand.
    vmfpy.set_base_map(content, consumed_spans, kept_spans=kept_spans)

    tools.note(f"Imported {path}, {len(raw_ents)} entities.")

    reprocess_raw_data(raw_ents, stand_levers)
