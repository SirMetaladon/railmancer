"""Automatic Trakpak3 ABS for the signaled track network.

Signaled track is every trackhammer prop (logical visgroup 23, New Track)
plus handmade props in a Hammer visgroup named ``signaled``. Railmancer does
not create that group. Hidden track is already left out of the import.

Blocks are the pieces of that network between switches. The switch prop is
not part of a block, and a node chain does not walk across it. Nodes sit on
the centerline about every 1024 units, on the 16-unit grid, including both
ends of the block. The dense bezier poll (the 25-unit samples) is not the
node list.

Each block end gets a ``tp3_signal_master`` facing into the block, mast on
the right of the direction of travel.

Placement, in map units:
- lateral offset ``LATERAL`` (128) to the right of travel
- head ``MAST_Z`` (96) above the rail
- ``cs_pos`` on the centerline, ``CS_BACK`` (192) before the mast, at rail
  height, which is inside the 128-256 window the FGD asks for

The head model is ``models/trakpak3_us/signals/colorlight/rygl.mdl``. Its
Color bodygroup is index 1: 1 red, 3 lunar, 4 yellow, 6 green. The face
points at the approaching train (Source yaw 0 is +X).

Names are ``block_sq_N``, ``sig_nb_N``, and ``sig_sb_N``. N is the block's
place when blocks are ordered by the northbound signal's position.
Northbound is the direction of travel whose heading is nearer +Y, or +X
when the block runs east-west. ``sq`` is the Squamish main this map is
built around. One number is one block: both signals that govern it share N.

Paths use the switch stand targetname already stored as the switch's lever
(``switch_N``). Normal (false) is the first turnout leg, at FULL (5).
Thrown (true) is the second leg, at RESTRICTED (1). A leg that leaves
signaled track is a restricted path with no block and no next signal.
``block`` on a path is the block this signal governs, the one it faces
into. ``nextsignal`` is the signal facing into the block beyond the switch.

Aspects (see ``aspect``): Stop if the block is occupied or the path speed
is STOP/DANGER; Restricting if the speed is RESTRICTED; Clear if the next
aspect is Clear or Approach; otherwise Approach. A signal with no next
signal therefore shows Approach when its block is clear. Clear includes
Approach so a yellow end-of-rail signal does not paint the whole line
yellow. Occupancy and a restricted speed still win over that.
"""

import json
import math
import os

from railmancer import cfg, joincheck, lines, settings, tools, track, vmfparse, vmfpy

NODE_SPACING = 1024
LATERAL = 128
MAST_Z = 96
CS_BACK = 192
SPEED_FULL = 5
SPEED_RESTRICTED = 1
SPEED_STOP = 0

ASPECT_CLEAR = "Clear"
ASPECT_APPROACH = "Approach"
ASPECT_RESTRICTING = "Restricting"
ASPECT_STOP = "Stop"

SIGNAL_MODEL = "models/trakpak3_us/signals/colorlight/rygl.mdl"
SYSTEM_NAME = "abs"
SIGNAL_TYPE = "colorlight"
# Color bodygroup index 1. See the module docstring.
_BODY = {
    ASPECT_STOP: "1",
    ASPECT_RESTRICTING: "3",
    ASPECT_APPROACH: "4",
    ASPECT_CLEAR: "6",
}

SIGNALED_VISGROUP_NAME = "signaled"


def aspect(occupied, speed, next_aspect):
    """The ABS rule the generated signal system runs.

    ``speed`` is the Trakpak3 enum: 5 full, 1 restricted, 0 stop/danger.
    ``next_aspect`` is None when this signal has no next signal.
    """

    if occupied or speed == SPEED_STOP:
        return ASPECT_STOP
    if speed == SPEED_RESTRICTED:
        return ASPECT_RESTRICTING
    if next_aspect in (ASPECT_CLEAR, ASPECT_APPROACH):
        return ASPECT_CLEAR
    return ASPECT_APPROACH


def enabled():

    if not isinstance(cfg.CFG, dict):
        return True
    return bool(cfg.CFG.get("abs_signalling_enabled", True))


def plan(props, library, signaled_ids=None):
    """Blocks, signals, and paths for these props. Does not touch the VMF."""

    pieces = collect_pieces(props, library, signaled_ids or set())
    return compile_network(pieces)


def apply(map_name, output_dir=None, props=None, library=None):
    """Write the three lua files and add the block and signal entities.

    The map name is the VMF stem. Trakpak3 loads ``lua/trakpak3/.../<map>``.
    Previous entities in the Signals visgroup are dropped on the next import
    so a second run does not stack a second set.
    """

    if not enabled():
        return None

    if props is None:
        props = vmfpy.Entities
    if library is None:
        library = track.track_model_library
    signaled_ids = set()
    text = ""
    if vmfpy.base_map is not None and vmfpy.base_map.text:
        text = vmfpy.base_map.text
        signaled_ids = vmfparse.visgroup_ids_named(text, SIGNALED_VISGROUP_NAME)
    result = plan(props, library, signaled_ids)
    if text and vmfpy.base_map is not None:
        vmfpy.base_map.consumed_spans.extend(signal_member_spans(text))
    for entity in result["entities"]:
        vmfpy.add_entity(entity)
    root = output_dir if output_dir is not None else settings.get("vmf_output_dir")
    write_files(root, map_name, result)
    counts = result["counts"]
    print(
        "ABS signalling: "
        f"{counts['blocks']} blocks, {counts['signals']} signals, "
        f"{counts['nodes']} nodes, {counts['paths']} paths."
    )
    problems = validate(result)
    for problem in problems:
        print(f"ABS signalling: {problem}")
    return result


def signal_member_spans(text):
    """Entity spans already in the Signals visgroup, so a rerun replaces them."""

    ids = vmfparse.visgroup_ids_named(text, vmfpy.SIGNALS_VISGROUP_NAME)
    if not text or not ids:
        return []
    spans = []
    for block in vmfparse.parse_blocks(text):
        if block.name != "entity" or block.close_brace < 0:
            continue
        body = text[block.start : block.close_brace + 1]
        if not (vmfparse.block_visgroup_ids(body) & ids):
            continue
        spans.append((vmfparse.line_start(text, block.start), block.close_brace + 1))
    return spans


def collect_pieces(props, library, signaled_ids):
    """Track props with the same endpoint keys the joint census uses.

    A switch is three keys: the point, the first (normal) leg, and the
    second (thrown) leg. A plain piece is two. Unsignaled plain pieces stay
    in the list so a switch can see that a leg leaves the signaled network.
    """

    pieces = []
    for prop in props:
        if not isinstance(prop, dict) or "pos" not in prop:
            continue
        model = str(prop.get("mdl") or "").replace("\\", "/")
        if "/bumpers/" in model.lower():
            continue
        data = _geometry(model, library)
        routes = _routes_of(data)
        plain = None if routes else _plain_of(data)
        if routes is None and plain is None:
            continue
        piece = _make_piece(prop, routes, plain, _is_signaled(prop, signaled_ids))
        if piece:
            pieces.append(piece)
    return pieces


def compile_network(pieces):
    """Cut signaled plain track at switches and build the TP3 tables."""

    adj = _plain_adjacency(pieces)
    chains = _walk_chains(pieces, adj)
    switch_at = _switches_by_end(pieces)
    blocks = []
    for chain in chains:
        block = _block_from_chain(pieces, chain, switch_at)
        if block:
            blocks.append(block)
    for block in blocks:
        _mark_direction(block)
    blocks.sort(key=lambda block: block["ends"][block["nb_end"]]["pos"])
    signals = {}
    for number, block in enumerate(blocks, start=1):
        block["name"] = f"block_sq_{number}"
        block["number"] = number
        for end_index, end in enumerate(block["ends"]):
            name = (
                f"sig_nb_{number}"
                if end_index == block["nb_end"]
                else f"sig_sb_{number}"
            )
            end["signal"] = name
            mast, yaw, cs_pos = _mast(end["pos"], end["into"])
            signals[name] = {
                "name": name,
                "block": block["name"],
                "pos": mast,
                "yaw": yaw,
                "cs_pos": cs_pos,
                "end": end_index,
            }
    end_signal = {}
    for block in blocks:
        for end in block["ends"]:
            if end["owner"]:
                end_signal[end["owner"]] = end["signal"]
    paths = {}
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            paths[end["signal"]] = _paths_for(pieces, block, end_index, end_signal)
    for name, signal_paths in paths.items():
        signals[name]["paths"] = signal_paths
        signals[name]["nextsignal"] = _primary_next(signal_paths)

    node_index = {}
    node_list = []

    def node_id(pos):
        if pos not in node_index:
            node_list.append(pos)
            node_index[pos] = len(node_list)
        return node_index[pos]

    chains_out = {}
    for block in blocks:
        ids = [node_id(pos) for pos in block["nodes"]]
        chains_out[block["name"]] = {
            "Pos": _fmt(block["nodes"][0]),
            "Nodes": ids,
            "Skips": [False] * (len(ids) - 1),
        }
    switch_names = {piece["lever"] for piece in pieces if piece["switch"] and piece["lever"]}
    result = {
        "blocks": blocks,
        "signals": signals,
        "paths": paths,
        "nodes": [_fmt(pos) for pos in node_list],
        "chains": chains_out,
        "switch_names": switch_names,
        "entities": _entities(blocks, signals),
        "counts": {
            "blocks": len(blocks),
            "signals": len(signals),
            "nodes": len(node_list),
            "paths": sum(len(item) for item in paths.values()),
        },
    }
    return result


def validate(result):
    """Structural checks the cutout run and the tests both use."""

    errors = []
    signal_names = set(result["signals"])
    block_names = set(result["chains"])
    node_count = len(result["nodes"])
    for block_name, chain in result["chains"].items():
        nodes = chain["Nodes"]
        for left, right in zip(nodes, nodes[1:]):
            if left == right:
                errors.append(f"{block_name} has consecutive node {left}")
        if len(chain["Skips"]) != max(len(nodes) - 1, 0):
            errors.append(f"{block_name} skip count does not match its nodes")
        for node in nodes:
            if not (1 <= int(node) <= node_count):
                errors.append(f"{block_name} node {node} is not in the node list")
    for signal_name, signal_paths in result["paths"].items():
        if signal_name not in signal_names:
            errors.append(f"paths name an unknown signal {signal_name}")
        for path in signal_paths:
            nxt = path.get("nextsignal")
            if nxt and nxt not in signal_names:
                errors.append(f"{signal_name} nextsignal {nxt} does not exist")
            block_name = path.get("block")
            if block_name and block_name not in block_names:
                errors.append(f"{signal_name} block {block_name} does not exist")
            for key in path.get("switchlist", {}):
                if key not in result["switch_names"]:
                    errors.append(f"{signal_name} switchlist key {key} is not a switch")
    return errors


def write_files(root, map_name, result):
    """``lua/trakpak3/nodes``, ``pathconfig``, and ``signalsystems/<map>``."""

    paths = output_paths(root, map_name)
    _dump(paths["nodes"], {"NodeList": result["nodes"], "NodeChainList": result["chains"]})
    _dump(paths["paths"], _path_document(result["paths"]))
    _dump(paths["system"], signal_system())
    return paths


def output_paths(root, map_name):

    base = os.path.join(root, "lua", "trakpak3")
    return {
        "nodes": os.path.join(base, "nodes", f"{map_name}.lua"),
        "paths": os.path.join(base, "pathconfig", f"{map_name}.lua"),
        "system": os.path.join(base, "signalsystems", map_name, f"{SYSTEM_NAME}.lua"),
    }


def signal_system():
    """SigEdit graph plus the func_text Trakpak3 actually runs."""

    return {
        "sysname": SYSTEM_NAME,
        "panels": {"nodes": _logic_graph()},
        "sigtypes": {
            SIGNAL_TYPE: {
                "test": True,
                ASPECT_CLEAR: _appearance(_BODY[ASPECT_CLEAR]),
                ASPECT_APPROACH: _appearance(_BODY[ASPECT_APPROACH]),
                ASPECT_RESTRICTING: _appearance(_BODY[ASPECT_RESTRICTING]),
                ASPECT_STOP: _appearance(_BODY[ASPECT_STOP]),
            }
        },
        "tags": {},
        "func_text": _func_text(),
        "rules": [
            {
                "name": ASPECT_CLEAR,
                "speed": "FULL",
                "description": "Proceed.",
                "color": "Green",
            },
            {
                "name": ASPECT_APPROACH,
                "speed": "MEDIUM",
                "description": "Proceed prepared to stop at the next signal.",
                "color": "Yellow",
            },
            {
                "name": ASPECT_RESTRICTING,
                "speed": "RESTRICTED",
                "description": "Proceed at restricted speed.",
                "color": "Lunar",
            },
            {
                "name": ASPECT_STOP,
                "speed": "STOP/DANGER",
                "description": "Stop.",
                "color": "Red",
            },
        ],
    }


def _func_text():

    # Same branches as aspect(). Clear treats Approach as a proceed aspect
    # so the yellow signal at the end of signaled track does not force every
    # signal behind it to stay yellow.
    return (
        "function(OCCUPIED, DIVERGING, SPEED, NEXTASPECT, NEXTSPEED, TAGS, CTC, NEXTDIV)\n"
        "\tif ( OCCUPIED ) or ( SPEED == 0 ) then\n"
        '\t\treturn "Stop"\n'
        "\telse\n"
        "\t\tif ( SPEED == 1 ) then\n"
        '\t\t\treturn "Restricting"\n'
        "\t\telse\n"
        '\t\t\tif ( NEXTASPECT == "Clear" ) or ( NEXTASPECT == "Approach" ) then\n'
        '\t\t\t\treturn "Clear"\n'
        "\t\t\telse\n"
        '\t\t\t\treturn "Approach"\n'
        "\t\t\tend\n"
        "\t\tend\n"
        "\tend\n"
        "end"
    )


def _logic_graph():

    def start(node_id, parent, nxt):
        return {
            "icon": "icon16/bullet_go.png",
            "nextnode": float(nxt),
            "name": "START",
            "canattach": True,
            "parent": float(parent),
        }

    def cond(parent, then_id, else_id, tokens):
        return {
            "id_else": float(else_id),
            "id_then": float(then_id),
            "icon": "icon16/lightning.png",
            "isconditional": True,
            "conditions": tokens,
            "parent": float(parent),
            "name": "IF " + " ".join(tokens),
        }

    def branch(kind, parent, nxt):
        icon = "icon16/monitor_add.png" if kind == "THEN" else "icon16/monitor_delete.png"
        return {
            "icon": icon,
            "nextnode": float(nxt),
            "name": kind,
            "canattach": True,
            "parent": float(parent),
        }

    def leaf(parent, aspect_name):
        return {
            "icon": "icon16/book_open.png",
            "aspect": aspect_name,
            "parent": float(parent),
            "name": aspect_name,
        }

    occupied = ["(", "OCCUPIED", ")", "or", "(", "SPEED", "==", "STOP/DANGER", ")"]
    restricted = ["(", "SPEED", "==", "RESTRICTED", ")"]
    proceeding = [
        "(",
        "NEXTASPECT",
        "==",
        '"Clear"',
        ")",
        "or",
        "(",
        "NEXTASPECT",
        "==",
        '"Approach"',
        ")",
    ]
    nodes = {
        "1": start(1, 1, 2),
        "2": cond(1, 3, 4, occupied),
        "3": branch("THEN", 2, 5),
        "4": branch("ELSE", 2, 6),
        "5": leaf(3, ASPECT_STOP),
        "6": cond(4, 7, 8, restricted),
        "7": branch("THEN", 6, 9),
        "8": branch("ELSE", 6, 10),
        "9": leaf(7, ASPECT_RESTRICTING),
        "10": cond(8, 11, 12, proceeding),
        "11": branch("THEN", 10, 13),
        "12": branch("ELSE", 10, 14),
        "13": leaf(11, ASPECT_CLEAR),
        "14": leaf(12, ASPECT_APPROACH),
    }
    return nodes


def _appearance(bodygroup):

    return {
        "cycle1": "",
        "skin1": "",
        "bg1": bodygroup,
        "skin2": "",
        "cycle3": "",
        "skin3": "",
        "bg2": "",
        "bg3": "",
        "cycle2": "",
    }


def _path_document(paths):

    document = {}
    for name in sorted(paths):
        document[name] = []
        for path in paths[name]:
            item = {
                "speed": path["speed"],
                "divergence": path["divergence"],
                "switchlist": path["switchlist"],
            }
            if path.get("block"):
                item["block"] = path["block"]
            if path.get("nextsignal"):
                item["nextsignal"] = path["nextsignal"]
            document[name].append(item)
    return document


def _entities(blocks, signals):

    entities = []
    for block in blocks:
        entities.append(
            {
                "classname": "tp3_signal_block",
                "targetname": block["name"],
                "pos": block["nodes"][0],
                "ang": (0, 0, 0),
                "visgroup": vmfpy.VISGROUP_SIGNALS,
                "blockmode": "0",
                "scaninterval": "100",
                "hull_lw": "96",
                "hull_h": "192",
                "hull_offset": "0",
            }
        )
    for name in sorted(signals):
        signal = signals[name]
        cs = signal["cs_pos"]
        entities.append(
            {
                "classname": "tp3_signal_master",
                "targetname": name,
                "pos": signal["pos"],
                "ang": (0, round(signal["yaw"], 2), 0),
                "mdl": SIGNAL_MODEL,
                "skin": 0,
                "bodygroups": "0 1",
                "sysname": SYSTEM_NAME,
                "sigtype": SIGNAL_TYPE,
                "block": signal["block"],
                "nextsignal": signal.get("nextsignal") or "",
                "automatic": "1",
                "ctc_state": "2",
                "interlock": "0",
                "cs_pos": f"{cs[0]} {cs[1]} {cs[2]}",
                "visgroup": vmfpy.VISGROUP_SIGNALS,
            }
        )
    return entities


def _primary_next(signal_paths):

    for path in signal_paths:
        if path.get("nextsignal") and path["speed"] == SPEED_FULL:
            return path["nextsignal"]
    for path in signal_paths:
        if path.get("nextsignal"):
            return path["nextsignal"]
    return ""


def _paths_for(pieces, block, entry_end, end_signal):

    exit_end = block["ends"][1 - entry_end]
    switch = exit_end["switch"]
    governed = {
        "block": block["name"],
        "speed": SPEED_FULL,
        "divergence": False,
        "switchlist": {},
    }
    if switch is None:
        return [governed]
    piece_index, leg = switch
    piece = pieces[piece_index]
    lever = piece["lever"]
    if not lever:
        return [governed]
    # Point is leg 0, the first route is leg 1 (normal), the second is leg 2.
    if leg == 0:
        candidates = ((1, False), (2, True))
    elif leg == 1:
        candidates = ((0, False),)
    else:
        candidates = ((0, True),)
    built = []
    for other_leg, thrown in candidates:
        key = piece["ends"][other_leg]
        owner = _signaled_owner(pieces, key)
        unsignaled = _unsignaled_piece(pieces, key)
        if owner is None and not unsignaled:
            continue
        path = {
            "speed": SPEED_RESTRICTED if thrown or owner is None else SPEED_FULL,
            "divergence": thrown,
            "switchlist": {lever: thrown},
        }
        if owner is not None:
            path["block"] = block["name"]
            nxt = end_signal.get(owner)
            if nxt:
                path["nextsignal"] = nxt
        built.append(path)
    return built or [governed]


def _signaled_owner(pieces, key):

    for index, piece in enumerate(pieces):
        if piece["switch"] or not piece["signaled"]:
            continue
        for which, end in enumerate(piece["ends"]):
            if end == key:
                return (index, which)
    return None


def _unsignaled_piece(pieces, key):

    for piece in pieces:
        if piece["switch"] or piece["signaled"]:
            continue
        if key in piece["ends"]:
            return True
    return False


def _block_from_chain(pieces, chain, switch_at):

    polys = []
    for index, (piece_index, enter) in enumerate(chain):
        pts = _centerline(pieces[piece_index])
        if enter == 1:
            pts = list(reversed(pts))
        if polys and pts and _dist(polys[-1], pts[0]) < 1.5:
            pts = pts[1:]
        polys.extend(pts)
    if len(polys) < 2:
        return None
    first_index, first_enter = chain[0]
    last_index, last_enter = chain[-1]
    finish_which = 1 - last_enter
    into_start = pieces[first_index]["outward"][first_enter]
    into_finish = pieces[last_index]["outward"][finish_which]
    nodes = _chain_nodes(polys, into_start)
    start_key = pieces[first_index]["ends"][first_enter]
    finish_key = pieces[last_index]["ends"][finish_which]
    ends = [
        _end_record(nodes[0], into_start, start_key, switch_at, (first_index, first_enter)),
        _end_record(
            nodes[-1], into_finish, finish_key, switch_at, (last_index, finish_which)
        ),
    ]
    return {"nodes": nodes, "ends": ends}


def _end_record(pos, into, key, switch_at, owner):

    hits = switch_at.get(key) or []
    switch = hits[0] if hits else None
    return {
        "pos": pos,
        "into": into,
        "switch": switch,
        "owner": owner,
        "key": key,
    }


def _mark_direction(block):

    score = _north_score(block["ends"][0]["into"])
    block["nb_end"] = 0 if score >= 0 else 1


def _north_score(into):

    if abs(into[1]) >= 0.25:
        return into[1]
    return into[0]


def _chain_nodes(points, direction):

    raw = _nodes_along(points, NODE_SPACING)
    snapped = []
    for point in raw:
        grid = _snap_point(point)
        if snapped and grid == snapped[-1]:
            continue
        snapped.append(grid)
    if not snapped:
        snapped = [_snap_point(points[0])]
    return _ensure_two(snapped, direction)


def _ensure_two(snapped, direction):

    if len(snapped) >= 2:
        return snapped
    base = snapped[0]
    tx, ty = _unit(direction)
    if tx == 0 and ty == 0:
        tx = 1.0
    nxt = _snap_point((base[0] + tx * 16, base[1] + ty * 16, base[2]))
    if nxt == base:
        nxt = (base[0] + 16, base[1], base[2])
    return [base, nxt]


def _nodes_along(points, spacing):

    out = [points[0]]
    traveled = 0.0
    next_at = float(spacing)
    previous = points[0]
    for point in points[1:]:
        segment = _dist(previous, point)
        if segment < 1e-6:
            previous = point
            continue
        while traveled + segment >= next_at - 1e-6:
            frac = (next_at - traveled) / segment
            out.append(_lerp(previous, point, frac))
            next_at += spacing
        traveled += segment
        previous = point
    if _dist(out[-1], points[-1]) > 1.0:
        out.append(points[-1])
    return out


def _centerline(piece):

    plain = piece["plain"]
    origin = piece["positions"][0]
    far = piece["positions"][1]
    start_dir = plain.get("StartDirection") or "0fw"
    end_dir = plain.get("EndDirection") or start_dir
    yaw = piece["yaw"]
    start_vec = tools.rot_orth(track.get_heading(start_dir), yaw)
    end_heading = tools.rot_orth(track.get_heading(end_dir), yaw)
    if joincheck.canonical_tangent(start_vec) == joincheck.canonical_tangent(end_heading):
        chord = (far[0] - origin[0], far[1] - origin[1], far[2] - origin[2])
        if _dist(origin, far) < 1 or joincheck.canonical_tangent(chord) == joincheck.canonical_tangent(
            start_vec
        ):
            return [origin, far]
    # The bezier is only a measuring tape. Nodes are picked every 1024 after this.
    end_vec = tools.rot_orth(track.get_heading(end_dir), yaw + 180)
    curves = lines.convert_nodes_to_bezier(origin, far, start_vec, end_vec)
    if not curves:
        return [origin, far]
    steps = max(4, int(_dist(origin, far) / 128) + 1)
    points = []
    for step in range(steps + 1):
        point = lines.bezier_3d(step / steps, curves[0])
        points.append((float(point[0]), float(point[1]), float(point[2])))
    points[0] = origin
    points[-1] = far
    return points


def _walk_chains(pieces, adj):

    unused = set(adj)
    chains = []
    while unused:
        start = _pick_start(unused, adj, pieces)
        if len(adj[start]) == 1:
            enter = 1 - adj[start][0][0]
        else:
            enter = 0
        chain = []
        current = start
        while current is not None and current in unused:
            unused.discard(current)
            chain.append((current, enter))
            nxt = None
            next_enter = None
            for end_which, other, other_end in adj[current]:
                if end_which == enter:
                    continue
                if other not in unused:
                    continue
                nxt = other
                next_enter = other_end
                break
            current = nxt
            enter = next_enter
        if chain:
            chains.append(chain)
    return chains


def _pick_start(unused, adj, pieces):

    ends = [index for index in unused if len(adj[index]) <= 1]
    pool = ends or list(unused)

    def key(index):
        pos = pieces[index]["positions"][0]
        return (pos[0], pos[1], pos[2], index)

    return min(pool, key=key)


def _plain_adjacency(pieces):

    by_end = {}
    signaled = [
        index
        for index, piece in enumerate(pieces)
        if piece["signaled"] and not piece["switch"]
    ]
    for index in signaled:
        for which, key in enumerate(pieces[index]["ends"]):
            by_end.setdefault(key, []).append((index, which))
    adj = {index: [] for index in signaled}
    for hits in by_end.values():
        if len(hits) != 2:
            continue
        (left, left_end), (right, right_end) = hits
        if left == right:
            continue
        adj[left].append((left_end, right, right_end))
        adj[right].append((right_end, left, left_end))
    return adj


def _switches_by_end(pieces):

    found = {}
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        for leg, key in enumerate(piece["ends"]):
            found.setdefault(key, []).append((index, leg))
    return found


def _make_piece(prop, routes, plain, signaled):

    origin = _origin(prop)
    yaw = _yaw(prop)
    if routes:
        start = routes[0].get("StartDirection") or "0fw"
        if track.get_heading(start) is None:
            return None
        tangent = _heading(start, yaw)
        ends = [joincheck.endpoint_key(origin, tangent)]
        positions = [origin]
        for route in routes:
            far = _shift(origin, route.get("Move") or (0, 0, 0), yaw)
            end_dir = route.get("EndDirection") or start
            if track.get_heading(end_dir) is None:
                end_tangent = tangent
            else:
                end_tangent = _heading(end_dir, yaw)
            ends.append(joincheck.endpoint_key(far, end_tangent))
            positions.append(far)
        return {
            "prop": prop,
            "switch": True,
            "signaled": signaled,
            "ends": tuple(ends),
            "positions": positions,
            "lever": str(prop.get("lever") or ""),
            "yaw": yaw,
        }
    start = plain.get("StartDirection") or "0fw"
    end_dir = plain.get("EndDirection") or start
    if track.get_heading(start) is None or track.get_heading(end_dir) is None:
        return None
    far = _shift(origin, plain.get("Move") or (0, 0, 0), yaw)
    start_t = _heading(start, yaw)
    end_t = _heading(end_dir, yaw)
    return {
        "prop": prop,
        "switch": False,
        "signaled": signaled,
        "ends": (
            joincheck.endpoint_key(origin, start_t),
            joincheck.endpoint_key(far, end_t),
        ),
        "positions": [origin, far],
        "outward": [start_t, _neg(end_t)],
        "plain": plain,
        "yaw": yaw,
    }


def _geometry(model, library):

    if model in library:
        return library[model]
    lowered = model.lower()
    if not any(
        part in lowered
        for part in ("/arcs/", "/straights/", "/banked/", "/switches/", "/bends/", "/trackends/")
    ):
        # A test double is a bare filename that the library did not hold.
        if "/" in model:
            return None
    try:
        return track.process_file(model)
    except (IndexError, ValueError, ZeroDivisionError):
        return None


def _routes_of(data):

    if isinstance(data, list):
        if len(data) >= 2 and all(isinstance(item, dict) and "Move" in item for item in data[:2]):
            return data[:2]
        return None
    if not isinstance(data, dict):
        return None
    routes = data.get("routes")
    if routes and len(routes) >= 2:
        return list(routes[:2])
    if "MainMove" in data and "DivMove" in data:
        direction = data.get("StartDirection") or "0fw"
        return [
            {
                "Move": data["MainMove"],
                "StartDirection": direction,
                "EndDirection": direction,
            },
            {
                "Move": data["DivMove"],
                "StartDirection": direction,
                "EndDirection": data.get("EndDirection") or direction,
            },
        ]
    return None


def _plain_of(data):

    if isinstance(data, list):
        if len(data) == 1 and isinstance(data[0], dict) and "Move" in data[0]:
            return data[0]
        return None
    if isinstance(data, dict) and "Move" in data and "MainMove" not in data:
        return data
    return None


def _is_signaled(prop, signaled_ids):

    ids = [str(item) for item in (prop.get("visgroups") or [])]
    if prop.get("visgroup") not in (None, ""):
        ids.append(str(prop["visgroup"]))
    if vmfpy.VISGROUP_NEW_TRACK in ids:
        return True
    return bool(signaled_ids and (set(ids) & set(str(item) for item in signaled_ids)))


def _mast(pos, into):

    tx, ty = _unit(into)
    if tx == 0 and ty == 0:
        tx, ty = (1.0, 0.0)
    # Right of the direction of travel, z-up: (ty, -tx).
    mast = _snap_point((pos[0] + ty * LATERAL, pos[1] - tx * LATERAL, pos[2] + MAST_Z))
    yaw = math.degrees(math.atan2(-ty, -tx))
    cs_pos = _snap_point((pos[0] - tx * CS_BACK, pos[1] - ty * CS_BACK, pos[2]))
    return mast, yaw, cs_pos


def _origin(prop):

    pos = prop["pos"]
    return (float(pos[0]), float(pos[1]), float(pos[2]))


def _yaw(prop):

    ang = prop.get("ang", (0, 0, 0))
    if isinstance(ang, (int, float)):
        return float(ang)
    return float(ang[1])


def _shift(origin, move, yaw):

    rotated = tools.rot_orth(list(move) + [0] * (3 - len(list(move))), yaw)
    return (
        float(origin[0]) + float(rotated[0]),
        float(origin[1]) + float(rotated[1]),
        float(origin[2]) + float(rotated[2] if len(rotated) > 2 else 0),
    )


def _heading(direction, yaw):

    raw = track.get_heading(direction)
    if raw is None:
        return (0.0, 0.0)
    return _unit(tools.rot_orth(raw, yaw))


def _unit(vector):

    x = float(vector[0])
    y = float(vector[1])
    length = math.hypot(x, y)
    if length < 1e-9:
        return (0.0, 0.0)
    return (x / length, y / length)


def _neg(vector):

    return (-vector[0], -vector[1])


def _dist(left, right):

    return math.dist(left, right)


def _lerp(left, right, frac):

    return tuple(left[i] + (right[i] - left[i]) * frac for i in range(3))


def _snap_component(value):

    quotient = float(value) / 16.0
    if quotient >= 0:
        return int(math.floor(quotient + 0.5)) * 16
    return int(math.ceil(quotient - 0.5)) * 16


def _snap_point(point):

    return tuple(_snap_component(point[i]) for i in range(3))


def _fmt(pos):

    return f"[{int(pos[0])} {int(pos[1])} {int(pos[2])}]"


def _dump(path, payload):

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
