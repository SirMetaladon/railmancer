# Mileposts for imported track marked with the Hammer visgroup
# "milepost path". The props are joined end to end, both legs of every
# switch stay in the tree, short dead-end stubs are pruned, milepost 0
# is the lowest-Z open end, and the walk follows the tree without
# preferring a straight leg over a diverging one. A dead end capped
# with a track-end piece is a terminus of the imported line, so it
# stays even when the walk to the next junction is shorter than the
# stub cutoff. Each surviving branch inherits the mileage already
# reached at its switch. Placement itself is markers.place_pieces, the
# same pass generate_mainline uses.

import math

from railmancer import cfg, joincheck, markers, tools, track, vmfparse, vmfpy

# Input maps that already carry these are left alone. Adding a second set
# would stack posts on the ones Hammer already has.
_MILEPOST_MODEL_MARKERS = ("/milepost/", "milestone")


def place(skip_if_already_marked=True):

    # No import means there is no handmade milepost path. A generated
    # mainline already placed its own mileposts inside generate_mainline.
    if vmfpy.base_map is None or not vmfpy.base_map.text:
        return None
    text = vmfpy.base_map.text
    # The map run splices into the input, so a second set would stack.
    # The standalone tool writes a separate blank file and passes False.
    if skip_if_already_marked and _input_already_marked(text):
        tools.note(
            "Imported mileposts: the input VMF already has mileposts or "
            "mile markers; leaving those and not placing another set."
        )
        return None
    path_ids = vmfparse.visgroup_ids_named(text, vmfpy.MILEPOST_PATH_VISGROUP_NAME)
    if not path_ids:
        return None
    props = _path_props(vmfpy.get_entities(), path_ids)
    if not props:
        return None
    library = _library_for(props)
    graph = _build_graph(props, library)
    if not graph["edges"]:
        return None
    cutoff = float(tools.inches(cfg.get("milepost_path_stub_miles")))
    pruned = _prune_stubs(graph, cutoff)
    walks = _walk_components(graph)
    placed = 0
    for walk in walks:
        pieces = walk["pieces"]
        if not pieces:
            continue
        skip = walk["skip_before"]
        markers.place_pieces(
            pieces,
            warps=None,
            skip_before=skip,
        )
        placed += 1
    paths = _path_summaries(graph)
    _print_paths(len(props), pruned, paths)
    return {
        "props": len(props),
        "pruned": pruned,
        "walks": placed,
        "paths": len(paths),
    }


def _input_already_marked(text):

    lowered = text.lower()
    if any(token in lowered for token in _MILEPOST_MODEL_MARKERS):
        return True
    if '"classname" "info_null"' in lowered and '"targetname" "mp_' in lowered:
        return True
    if '"targetname" "post_' in lowered:
        return True
    return False


def _prop_visgroup_ids(prop):

    ids = {str(item) for item in (prop.get("visgroups") or [])}
    if prop.get("visgroup") not in (None, ""):
        ids.add(str(prop["visgroup"]))
    return ids


def _path_props(entities, path_ids):

    wanted = {str(item) for item in path_ids}
    found = []
    for ent in entities:
        if not isinstance(ent, dict) or "mdl" not in ent or "pos" not in ent:
            continue
        # Generated Trackhammer props this run already received mileposts
        # from generate_mainline. Imported props keep the file's visgroup
        # list, which is what this stage reads.
        if not ent.get("visgroups"):
            continue
        if _prop_visgroup_ids(ent) & wanted:
            found.append(ent)
    return found


def _library_for(props):

    library, _unknown = joincheck.library_from_prop_names(props)
    for model, data in track.track_model_library.items():
        library.setdefault(model, data)
    return library


def _yaw(prop):

    ang = prop.get("ang", (0, 0, 0))
    if isinstance(ang, (int, float)):
        return float(ang)
    return float(ang[1])


def _shift(origin, move, yaw):

    move = list(move) + [0] * (3 - len(list(move)))
    rotated = tools.rot_orth(move, yaw)
    return (
        float(origin[0]) + float(rotated[0]),
        float(origin[1]) + float(rotated[1]),
        float(origin[2]) + float(rotated[2] if len(rotated) > 2 else 0),
    )


def _parsed_routes(model):

    try:
        parsed = track.process_file(model, announce=False)
    except (IndexError, ValueError, ZeroDivisionError):
        parsed = []
    return parsed or []


def _both_legs_known(data):

    if isinstance(data, list) and len(data) >= 2:
        return True
    if isinstance(data, dict) and (
        data.get("kind") == "switch"
        or ("MainMove" in data and "DivMove" in data)
        or data.get("routes")
    ):
        return True
    return False


def _routes_of(model, library):

    data = library.get(model)
    # joincheck.library_from_prop_names stores only the first route of a
    # turnout, and setdefault will not replace that with a two-leg list.
    # Ask the model parser whenever the stored record is a single leg.
    if not _both_legs_known(data):
        parsed = _parsed_routes(model)
        if len(parsed) >= 2:
            return list(parsed[:2])
        if data is None:
            data = parsed
    if not data:
        return []
    if isinstance(data, dict) and data.get("kind") == "switch":
        routes = data.get("routes")
        if routes:
            return list(routes[:2])
        if "MainMove" in data and "DivMove" in data:
            direction = data.get("StartDirection") or "0fw"
            return [
                {
                    "Move": data["MainMove"],
                    "Length": 0,
                    "StartDirection": direction,
                    "EndDirection": direction,
                },
                {
                    "Move": data["DivMove"],
                    "Length": 0,
                    "StartDirection": direction,
                    "EndDirection": data.get("EndDirection") or direction,
                },
            ]
        return []
    if isinstance(data, list):
        if len(data) >= 2:
            return list(data[:2])
        if len(data) == 1:
            return [data[0]]
        return []
    if isinstance(data, dict) and "Move" in data:
        return [data]
    return []


def _leg_length(route):

    # A switch stores Length 0. Distance through it is the leg chord.
    try:
        stored = float(route.get("Length") or 0)
    except (TypeError, ValueError):
        stored = 0.0
    if stored > 0:
        return stored
    move = list(route.get("Move") or (0, 0, 0))
    while len(move) < 3:
        move.append(0)
    return math.sqrt(
        float(move[0]) ** 2 + float(move[1]) ** 2 + float(move[2]) ** 2
    )


def _build_graph(props, library):

    edges = []
    nodes = {}
    adjacency = {}

    def node_at(point):
        key = joincheck.position_key(point)
        nodes[key] = (
            float(point[0]),
            float(point[1]),
            float(point[2]),
        )
        adjacency.setdefault(key, [])
        return key

    for prop in props:
        model = str(prop.get("mdl") or "").replace("\\", "/")
        routes = _routes_of(model, library)
        if not routes:
            continue
        origin = prop["pos"]
        yaw = _yaw(prop)
        switch = len(routes) >= 2
        point = node_at(origin)
        for route in routes[:2] if switch else routes[:1]:
            far_pos = _shift(origin, route.get("Move") or (0, 0, 0), yaw)
            far = node_at(far_pos)
            start_dir = route.get("StartDirection") or "0fw"
            end_dir = route.get("EndDirection") or start_dir
            edge = {
                "id": len(edges),
                "a": point,
                "b": far,
                "length": _leg_length(route),
                "switch": switch,
                "origin": (
                    float(origin[0]),
                    float(origin[1]),
                    float(origin[2]),
                ),
                "far": far_pos,
                "yaw": yaw,
                "start_dir": start_dir,
                "end_dir": end_dir,
                "model": model,
            }
            edges.append(edge)
            adjacency[point].append(edge["id"])
            adjacency[far].append(edge["id"])
    return {
        "edges": edges,
        "nodes": nodes,
        "adjacency": adjacency,
    }


def _live_adjacency(graph):

    live = {key: [] for key in graph["nodes"]}
    for edge in graph["edges"]:
        if edge.get("pruned"):
            continue
        live[edge["a"]].append(edge["id"])
        live[edge["b"]].append(edge["id"])
    return live


def _other(edge, node):

    return edge["b"] if edge["a"] == node else edge["a"]


def _is_track_end(edge):

    model = str(edge.get("model") or "").replace("\\", "/")
    return "/trackends/" in model


def _prune_stubs(graph, cutoff):

    # A dead-end shorter than the cutoff is a switch stub. A siding that
    # rejoins is a loop, so its ends are not leaves and it stays. A plain
    # path with two open ends is the imported line, even when it is short.
    # A branch that includes a track-end piece is a capped terminus, not a
    # stub, even when a switch sits inside the cutoff.
    pruned = 0
    changed = True
    while changed:
        changed = False
        live = _live_adjacency(graph)
        leaves = [key for key, ids in live.items() if len(ids) == 1]
        for leaf in leaves:
            walk_edges = []
            length = 0.0
            node = leaf
            prev = None
            hit_junction = False
            capped = False
            while True:
                options = [
                    edge_id
                    for edge_id in live.get(node, [])
                    if edge_id != prev
                ]
                if len(live.get(node, [])) >= 3:
                    hit_junction = True
                    break
                if len(options) != 1:
                    break
                edge_id = options[0]
                edge = graph["edges"][edge_id]
                walk_edges.append(edge_id)
                length += float(edge["length"])
                if _is_track_end(edge):
                    capped = True
                prev = edge_id
                node = _other(edge, node)
                if length >= cutoff:
                    break
            if hit_junction and length < cutoff and walk_edges and not capped:
                for edge_id in walk_edges:
                    if not graph["edges"][edge_id].get("pruned"):
                        graph["edges"][edge_id]["pruned"] = True
                        pruned += 1
                        changed = True
    return pruned


def _open_end(graph, live, component_nodes):

    candidates = []
    for key in component_nodes:
        if len(live.get(key, [])) == 1:
            candidates.append(key)
    if not candidates:
        candidates = list(component_nodes)
    def rank(key):
        point = graph["nodes"][key]
        return (point[2], point[0], point[1], key)
    return min(candidates, key=rank)


def _components(graph, live):

    seen = set()
    groups = []
    for start in graph["nodes"]:
        if start in seen or not live.get(start):
            continue
        stack = [start]
        seen.add(start)
        group = []
        while stack:
            node = stack.pop()
            group.append(node)
            for edge_id in live.get(node, []):
                edge = graph["edges"][edge_id]
                nxt = _other(edge, node)
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        groups.append(group)
    return groups


def _piece_from_edge(edge, enter, station):

    # markers.place_pieces snaps to piece origins and uses direction plus
    # heading for the two side options. Walking onto the far end reverses
    # both so the sides still sit across the rail.
    if enter == edge["a"]:
        origin = edge["origin"]
        direction = edge["start_dir"]
        heading = edge["yaw"]
    else:
        origin = edge["far"]
        direction = edge["end_dir"]
        heading = edge["yaw"] + 180.0
    return {
        "station": float(station),
        "origin": origin,
        "direction": direction,
        "heading": heading,
        "length": float(edge["length"]),
        "model": edge["model"],
    }


def _choose_exit(live, node, came_edge, used):

    unused = [
        edge_id
        for edge_id in live.get(node, [])
        if edge_id not in used and edge_id != came_edge
    ]
    if not unused:
        return None, []
    # Straight and diverging legs are the same kind of exit. Keep a
    # stable order so a rebuild walks the same tree.
    unused.sort()
    chosen = unused[0]
    branches = unused[1:]
    return chosen, branches


def _walk_from(graph, live, start, first_edge, station0, used):

    pieces = []
    branches = []
    station = float(station0)
    node = start
    edge_id = first_edge
    came = None
    while edge_id is not None:
        if edge_id in used:
            break
        used.add(edge_id)
        edge = graph["edges"][edge_id]
        pieces.append(_piece_from_edge(edge, node, station))
        station += float(edge["length"])
        came = edge_id
        node = _other(edge, node)
        nxt, extra = _choose_exit(live, node, came, used)
        for branch_id in extra:
            branches.append((node, branch_id, station))
        edge_id = nxt
    return pieces, branches, station


def _walk_components(graph):

    live = _live_adjacency(graph)
    walks = []
    for component in _components(graph, live):
        start = _open_end(graph, live, component)
        start_edges = [
            edge_id
            for edge_id in live.get(start, [])
        ]
        if not start_edges:
            continue
        used = set()
        start_edges.sort()
        first = start_edges[0]
        pieces, queued, _end = _walk_from(graph, live, start, first, 0.0, used)
        walks.append({"pieces": pieces, "skip_before": None})
        pending = list(queued)
        for edge_id in start_edges[1:]:
            pending.append((start, edge_id, 0.0))
        while pending:
            node, edge_id, station = pending.pop(0)
            if edge_id in used:
                continue
            branch_pieces, extra, _end = _walk_from(
                graph, live, node, edge_id, station, used
            )
            if branch_pieces:
                walks.append(
                    {
                        "pieces": branch_pieces,
                        "skip_before": station,
                    }
                )
            pending.extend(extra)
    return walks


def _fmt_point(point):

    return tools.format_vector(point)


def _path_summaries(graph):

    live = _live_adjacency(graph)
    summaries = []
    for component in _components(graph, live):
        nodes = set(component)
        pieces = 0
        for edge in graph["edges"]:
            if edge.get("pruned"):
                continue
            if edge["a"] in nodes or edge["b"] in nodes:
                pieces += 1
        ends = [
            key for key in component if len(live.get(key, [])) == 1
        ]
        start = _open_end(graph, live, component)
        summaries.append(
            {
                "pieces": pieces,
                "ends": [graph["nodes"][key] for key in ends],
                "start": graph["nodes"][start],
            }
        )
    return summaries


def _print_paths(prop_count, pruned, paths):

    tools.note(
        f"Imported mileposts: {len(paths)} connected path"
        f"{'' if len(paths) == 1 else 's'}, "
        f"{prop_count} props, {pruned} stubs pruned."
    )
    for index, path in enumerate(paths, 1):
        ends = path["ends"] or [path["start"]]
        end_text = ", ".join(_fmt_point(point) for point in ends)
        tools.note(
            f"Imported mileposts: path {index}: {path['pieces']} pieces, "
            f"milepost 0 at {_fmt_point(path['start'])}, ends {end_text}."
        )
