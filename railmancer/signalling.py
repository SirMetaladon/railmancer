"""Automatic Trakpak3 ABS for the signaled track network.

Signaled track is every trackhammer prop (logical visgroup 23, New Track)
plus handmade props in a Hammer visgroup named ``signaled``. Railmancer does
not create that group. Hidden track is already left out of the import.

Blocks are the pieces of that network between switches. A switch with one
leg off the network still gets the normal mast set: two heads at the toe,
a master on the main heel, and a slave on the other heel. The head that
points off the network, standing on signaled track, owns a feeler block
over the switch and the unsignaled track beyond it. No signal is placed
on that feeler or further into dark track. The lever starts thrown when
the only signaled through route is the diverging leg.

A signal stands on the near side of the boundary it guards and faces the
approaching train. The block it protects is the one beyond that boundary,
switch included, the way a stop sign stands before an intersection. At a
toe, the top head is the straight leg and the lower head is the diverging
leg, and each head keeps its own aspect. At a heel, the main leg carries
the master and the other leg carries a slave that repeats it. A plain end of track has no signal. A head that points into a block which
merely ends shows green: nothing is in that block, and there is no lunar
for "end of unsignaled territory" and no signal facing trains leaving.

Aspects, in order: red when the block ahead is occupied; lunar when the
path leaves the network; yellow when the next signal is red or lunar;
flashing yellow when the next signal is yellow; otherwise green. The lever
is not an input. ``rx.mdl`` Color bodygroup 1 is off, red, flashing red,
lunar, yellow, flashing yellow, green, flashing green.

Nodes sit on the centerline, with the top at the railhead. A straight
keeps its ends. A curve is sampled so the chord stays within
``node_chord_deviation`` (default 32) of the rail. XY snaps to the 16-unit
grid; Z is the grade, not that grid. The block hull is 96 wide, so 32 is
still inside the scan.
"""

import json
import math
import os
import re

from railmancer import cfg, joincheck, lines, settings, tools, track, vmfparse, vmfpy

# Half of hull_lw (96). A chord inside this still covers the rail center.
HULL_HALF_WIDTH = 48
NODE_CHORD_DEVIATION = 32
FEELER_LENGTH = 2000
BLOCK_BACKOFF = 256
LATERAL = 96
MAST_OUT = 64
HEAD_AHEAD = 16
CS_DISTANCE = 1024
MAST_DROP = 16
BRACKET_SINGLE_Z = 142
BRACKET_DOUBLE_Z = 144
HEAD_TOP_Z = 152
HEAD_LOWER_Z = 96
# Interlocking masts sit 128 off the rail. The search walks the exit track
# (local tangent, not a straight push) out to 512. Rungs drop by 56.
MAST_CLEAR = 128.0
MAST_SCAN = 512.0
MAST_STEP = 16.0
RUNG_DROP = 56.0
ALIGN_DEG = 2.0
MAX_SLAVES = 2
DWARF_MODEL = "models/trakpak3_us/signals/colorlight/dwarf_rx.mdl"
DWARF_TOP = 16.0
DWARF_HEIGHT = 24.0
DWARF_ALONG = 16.0
DWARF_ACROSS = 48.0
CONCRETE_FLOOR = "CONCRETE/CONCRETEFLOOR009A"
NODRAW = "TOOLS/TOOLSNODRAW"

SPEED_FULL = 5
SPEED_RESTRICTED = 1
SPEED_STOP = 0

ASPECT_GREEN = "Green"
ASPECT_FLASHING = "Flashing Yellow"
ASPECT_YELLOW = "Yellow"
ASPECT_LUNAR = "Lunar"
ASPECT_RED = "Red"

SIGNAL_MODEL = "models/trakpak3_us/signals/colorlight/rx.mdl"
MAST_MODEL = "models/trakpak3_us/signals/generic/mast_type2_12ft.mdl"
BRACKET_SINGLE = "models/trakpak3_us/signals/generic/bracket_1_single.mdl"
BRACKET_DOUBLE = "models/trakpak3_us/signals/generic/bracket_1_double.mdl"
SYSTEM_NAME = "abs"
SIGNAL_TYPE = "rx"
# Color bodygroup, applied by Trakpak3 as SetBodygroup(1, n) because the
# exploded bg string is 1-indexed. Order is the rx.mdl Color submodels.
_BODY = {
    ASPECT_RED: "1",
    ASPECT_LUNAR: "3",
    ASPECT_YELLOW: "4",
    ASPECT_FLASHING: "5",
    ASPECT_GREEN: "6",
}

SIGNALED_VISGROUP_NAME = "signaled"
_MINR = re.compile(r"minr(\d+)", re.IGNORECASE)


def aspect(occupied, speed, next_aspect):
    """The ABS rule the generated signal system runs.

    ``speed`` is the Trakpak3 enum. 1 (and the no-path 0) means the path
    leaves the signaled network. ``next_aspect`` is None when this signal
    has no next signal. The lever is not an argument.
    """

    if occupied:
        return ASPECT_RED
    if speed == SPEED_RESTRICTED or speed == SPEED_STOP:
        return ASPECT_LUNAR
    if next_aspect in (ASPECT_RED, ASPECT_LUNAR):
        return ASPECT_YELLOW
    if next_aspect == ASPECT_YELLOW:
        return ASPECT_FLASHING
    return ASPECT_GREEN


def feeler_length():

    return _setting("feeler_length", FEELER_LENGTH)


def block_backoff():

    return _setting("block_backoff", BLOCK_BACKOFF)


def _setting(key, default):

    if not isinstance(cfg.CFG, dict) or key not in cfg.CFG or cfg.CFG.get(key) is None:
        return float(default)
    try:
        return max(0.0, float(cfg.CFG.get(key)))
    except (TypeError, ValueError):
        return float(default)


def chord_limit():

    if not isinstance(cfg.CFG, dict) or cfg.CFG.get("node_chord_deviation") is None:
        return float(NODE_CHORD_DEVIATION)
    try:
        return max(1.0, float(cfg.CFG.get("node_chord_deviation")))
    except (TypeError, ValueError):
        return float(NODE_CHORD_DEVIATION)


def enabled():

    if not isinstance(cfg.CFG, dict):
        return True
    return bool(cfg.CFG.get("abs_signalling_enabled", True))


def data_directory(output_dir=None):
    """Folder the three lua trees are written under.

    An explicit directory wins, then ``abs_data_dir`` when it is set.
    Otherwise the files sit next to the output VMF, which is the previous
    behavior.
    """

    if output_dir:
        return output_dir
    configured = ""
    if isinstance(cfg.CFG, dict):
        configured = str(cfg.CFG.get("abs_data_dir") or "").strip()
    if configured:
        return configured
    return settings.get("vmf_output_dir")


def plan(props, library, signaled_ids=None):
    """Blocks, signals, and paths for these props. Does not touch the VMF."""

    pieces = collect_pieces(props, library, signaled_ids or set())
    return compile_network(pieces)


def apply(map_name, output_dir=None, props=None, library=None):
    """Write the three lua files and add the block and signal entities.

    ``map_name`` is the output VMF stem. Trakpak3 loads
    ``lua/trakpak3/.../<map>`` for the map that was compiled. Previous
    entities in the Signals visgroup are dropped on the next import so a
    second run does not stack a second set.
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
    _throw_levers(result["thrown_levers"])
    for entity in result["entities"]:
        vmfpy.add_entity(entity)
    for brush in result.get("brushes") or []:
        vmfpy.add_faced_brush(
            brush["x0"],
            brush["x1"],
            brush["y0"],
            brush["y1"],
            brush["z0"],
            brush["z1"],
            brush["faces"],
            brush.get("visgroup"),
            brush.get("group_key"),
        )
    root = data_directory(output_dir)
    write_files(root, map_name, result)
    counts = result["counts"]
    print(
        "ABS signalling: "
        f"{counts['blocks']} blocks, {counts['signals']} signals, "
        f"{counts['nodes']} nodes, {counts['paths']} paths."
    )
    for warning in result.get("warnings") or []:
        print(warning)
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

    layout, thrown = _layout_switches(pieces)
    adj, bridges = _plain_adjacency(pieces, {})
    chains = _walk_chains(pieces, adj, bridges)
    switch_at = _switches_by_end(pieces, layout)
    blocks = []
    for chain in chains:
        block = _block_from_chain(pieces, chain, switch_at)
        if block:
            blocks.append(block)
    clusters = _backoff_blocks(blocks, pieces)
    for block in blocks:
        if block.get("cluster"):
            for index in block.get("pieces") or []:
                pieces[index]["bridge"] = True
    groups = _interlocking_groups(pieces, blocks)
    group_of = {}
    for members in groups:
        for index in members:
            group_of[index] = members
            pieces[index]["interlocking"] = True
    blocks = [block for block in blocks if not _block_inside_group(block, group_of)]
    for block in blocks:
        _mark_direction(block)
    blocks.sort(key=lambda block: block["ends"][block["nb_end"]]["pos"])
    for number, block in enumerate(blocks, start=1):
        block["name"] = f"block_sq_{number}"
        block["number"] = number
        block["id"] = number - 1

    feelers = []
    heads = []
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            heads.extend(_heads_at(pieces, blocks, block, end_index, feelers))
    _missing_heels(pieces, blocks, heads)
    for members in groups:
        heads.extend(_interlocking_heads(pieces, blocks, members, feelers))
    _link_interlocking(heads)
    heads = [
        head
        for head in heads
        if head.get("interlocking") or head.get("switch_index") not in clusters
    ]
    used_feelers = {
        id(head["path"]["feeler"])
        for head in heads
        if head["path"].get("feeler") is not None
    }
    feelers = [feeler for feeler in feelers if id(feeler) in used_feelers]
    _nudge_masts(pieces, heads)
    _name_feelers(blocks, feelers)
    _bind_feelers(heads)
    blocks.extend(feelers)
    _name_heads(blocks, heads)
    _wire_next(blocks, heads)

    signals = {}
    slaves = []
    paths = {}
    for head in heads:
        if head["kind"] == "slave":
            slaves.append(head)
            continue
        signals[head["name"]] = head
        paths[head["name"]] = [head["path"]]

    node_index = {}
    node_list = []

    def node_id(pos):
        if pos not in node_index:
            node_list.append(pos)
            node_index[pos] = len(node_list)
        return node_index[pos]

    chains_out = {}
    for block in blocks:
        ids, skips = _chain_ids(node_id, block["nodes"], block.get("skips"))
        chains_out[block["name"]] = {
            "Pos": _fmt(block["nodes"][0]),
            "Nodes": ids,
            "Skips": skips,
        }
    switch_names = {piece["lever"] for piece in pieces if piece["switch"] and piece["lever"]}
    entities, brushes = _entities(blocks, signals, slaves)
    result = {
        "blocks": blocks,
        "signals": signals,
        "slaves": slaves,
        "paths": paths,
        "nodes": [_fmt(pos) for pos in node_list],
        "chains": chains_out,
        "switch_names": switch_names,
        "thrown_levers": thrown,
        "warnings": _cluster_warnings(pieces, set(clusters) - set(group_of)),
        "entities": entities,
        "brushes": brushes,
        "counts": {
            "blocks": len(blocks),
            "signals": len(signals) + len(slaves),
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
                ASPECT_GREEN: _appearance(_BODY[ASPECT_GREEN]),
                ASPECT_FLASHING: _appearance(_BODY[ASPECT_FLASHING]),
                ASPECT_YELLOW: _appearance(_BODY[ASPECT_YELLOW]),
                ASPECT_LUNAR: _appearance(_BODY[ASPECT_LUNAR]),
                ASPECT_RED: _appearance(_BODY[ASPECT_RED]),
            }
        },
        "tags": {},
        "func_text": _func_text(),
        "rules": [
            {
                "name": ASPECT_GREEN,
                "speed": "FULL",
                "description": "Proceed.",
                "color": "Green",
            },
            {
                "name": ASPECT_FLASHING,
                "speed": "MEDIUM",
                "description": "The next block is clear and the block after it is not.",
                "color": "Yellow",
            },
            {
                "name": ASPECT_YELLOW,
                "speed": "MEDIUM",
                "description": "The next block is red or lunar.",
                "color": "Yellow",
            },
            {
                "name": ASPECT_LUNAR,
                "speed": "RESTRICTED",
                "description": "The path leaves the signaled network.",
                "color": "Lunar",
            },
            {
                "name": ASPECT_RED,
                "speed": "STOP/DANGER",
                "description": "The block ahead is occupied.",
                "color": "Red",
            },
        ],
    }


def _func_text():

    return (
        "function(OCCUPIED, DIVERGING, SPEED, NEXTASPECT, NEXTSPEED, TAGS, CTC, NEXTDIV)\n"
        "\tif ( OCCUPIED ) then\n"
        '\t\treturn "Red"\n'
        "\telse\n"
        "\t\tif ( SPEED == 1 ) or ( SPEED == 0 ) then\n"
        '\t\t\treturn "Lunar"\n'
        "\t\telse\n"
        '\t\t\tif ( NEXTASPECT == "Red" ) or ( NEXTASPECT == "Lunar" ) then\n'
        '\t\t\t\treturn "Yellow"\n'
        "\t\t\telse\n"
        '\t\t\t\tif ( NEXTASPECT == "Yellow" ) then\n'
        '\t\t\t\t\treturn "Flashing Yellow"\n'
        "\t\t\t\telse\n"
        '\t\t\t\t\treturn "Green"\n'
        "\t\t\t\tend\n"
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

    occupied = ["(", "OCCUPIED", ")"]
    off_network = [
        "(",
        "SPEED",
        "==",
        "RESTRICTED",
        ")",
        "or",
        "(",
        "SPEED",
        "==",
        "STOP/DANGER",
        ")",
    ]
    yellow = [
        "(",
        "NEXTASPECT",
        "==",
        '"Red"',
        ")",
        "or",
        "(",
        "NEXTASPECT",
        "==",
        '"Lunar"',
        ")",
    ]
    flashing = ["(", "NEXTASPECT", "==", '"Yellow"', ")"]
    return {
        "1": start(1, 1, 2),
        "2": cond(1, 3, 4, occupied),
        "3": branch("THEN", 2, 5),
        "4": branch("ELSE", 2, 6),
        "5": leaf(3, ASPECT_RED),
        "6": cond(4, 7, 8, off_network),
        "7": branch("THEN", 6, 9),
        "8": branch("ELSE", 6, 10),
        "9": leaf(7, ASPECT_LUNAR),
        "10": cond(8, 11, 12, yellow),
        "11": branch("THEN", 10, 13),
        "12": branch("ELSE", 10, 14),
        "13": leaf(11, ASPECT_YELLOW),
        "14": cond(12, 15, 16, flashing),
        "15": branch("THEN", 14, 17),
        "16": branch("ELSE", 14, 18),
        "17": leaf(15, ASPECT_FLASHING),
        "18": leaf(16, ASPECT_GREEN),
    }


def _appearance(bodygroup):

    # bg2 and bg3 repeat the color on a slave head. A master with no slave
    # ignores them. Trakpak3 only has two slave slots.
    return {
        "cycle1": "",
        "skin1": "",
        "bg1": bodygroup,
        "skin2": "",
        "cycle3": "",
        "skin3": "",
        "bg2": bodygroup,
        "bg3": bodygroup,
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


def _entities(blocks, signals, slaves):

    entities = []
    brushes = []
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
    masts = {}
    ordered = list(signals.values()) + list(slaves)
    for head in ordered:
        key = head["mast_key"]
        masts.setdefault(key, []).append(head)
    for key in sorted(masts, key=lambda item: (item[0], item[1], item[2])):
        group = masts[key]
        sample = group[0]
        group_key = ("mast", key)
        if sample.get("interlocking"):
            _append_interlocking_entities(entities, brushes, group, group_key)
            continue
        entities.append(
            {
                "classname": "prop_static",
                "mdl": MAST_MODEL,
                "pos": sample["mast"],
                "ang": (0, _angle(sample["yaw"]), 0),
                "skin": 0,
                "visgroup": vmfpy.VISGROUP_SIGNALS,
                "group_key": group_key,
            }
        )
        entities.append(
            {
                "classname": "prop_static",
                "mdl": BRACKET_DOUBLE if len(group) > 1 else BRACKET_SINGLE,
                "pos": sample["bracket"],
                "ang": (0, _angle(sample["yaw"]), 0),
                "skin": 0,
                "visgroup": vmfpy.VISGROUP_SIGNALS,
                "group_key": group_key,
            }
        )
        for head in sorted(group, key=lambda item: -item["pos"][2]):
            head["group_key"] = group_key
            entities.append(_head_entity(head))
    return entities, brushes


def _head_entity(head):

    yaw = _angle(head["yaw"])
    cs = head["cs_pos"]
    if head["kind"] == "slave":
        return {
            "classname": "tp3_signal_slave",
            "targetname": head["name"],
            "pos": head["pos"],
            "ang": (0, yaw, 0),
            "mdl": head.get("mdl") or SIGNAL_MODEL,
            "skin": 0,
            "dn_powered": "2",
            "up_powered": "0",
            "visgroup": vmfpy.VISGROUP_SIGNALS,
            "group_key": head.get("group_key"),
        }
    entity = {
        "classname": "tp3_signal_master",
        "targetname": head["name"],
        "pos": head["pos"],
        "ang": (0, yaw, 0),
        "mdl": head.get("mdl") or SIGNAL_MODEL,
        "skin": 0,
        "bodygroups": "0 1",
        "sysname": SYSTEM_NAME,
        "sigtype": SIGNAL_TYPE,
        "block": head["path"].get("block") or "",
        "nextsignal": head["path"].get("nextsignal") or "",
        "automatic": "1",
        "ctc_state": "2",
        "interlock": "0",
        "dn_powered": "2",
        "up_powered": "0",
        "cs_pos": f"{cs[0]} {cs[1]} {cs[2]}",
        "visgroup": vmfpy.VISGROUP_SIGNALS,
        "group_key": head.get("group_key"),
    }
    if head.get("slave_names"):
        entity["slave_1"] = head["slave_names"][0]
        if len(head["slave_names"]) > 1:
            entity["slave_2"] = head["slave_names"][1]
    return entity


def _throw_levers(names):

    if not names:
        return
    for entity in vmfpy.Entities:
        _mark_lever(entity, names)


def _mark_lever(entity, names):

    if isinstance(entity, list):
        for item in entity:
            _mark_lever(item, names)
        return
    if not isinstance(entity, dict):
        return
    if entity.get("classname") != "tp3_switch_lever_anim":
        return
    if entity.get("lever") in names:
        entity["targetstate"] = "1"


def _heads_at(pieces, blocks, block, end_index, feelers):

    end = block["ends"][end_index]
    switched = end.get("switch")
    if switched and pieces[switched[0]].get("interlocking"):
        return []
    if end.get("layout"):
        return _switch_heads(pieces, blocks, block, end_index, feelers)
    # A plain end of the rails is just the end. No mast faces trains
    # leaving, and none guards a block that is not there. A head at the
    # other end, pointing into this block, stays green because the path
    # speed is full and there is no next signal.
    if end.get("switch") or _dark_beyond(pieces, end["key"]):
        feeler = _feeler_from_end(pieces, end, feelers)
        return [
            _protecting_head(block, end_index, block, end_index, False, "entrance"),
            _feeler_head(block, end_index, feeler, False, None, 0, "exit"),
        ]
    return []


def _switch_heads(pieces, blocks, block, end_index, feelers):

    end = block["ends"][end_index]
    switch_index, leg = end["switch"]
    switch = pieces[switch_index]
    if leg == 0:
        built = []
        for other, diverging in ((1, False), (2, True)):
            owner = _signaled_owner(pieces, switch["ends"][other])
            target = _block_of_owner(blocks, owner) if owner else None
            if target is None:
                if _dark_beyond(pieces, switch["ends"][other]):
                    feeler = _feeler_for_leg(pieces, switch, switch_index, other, feelers)
                    # Both toe heads share the toe mast. `other` is only which route.
                    head = _feeler_head(block, end_index, feeler, diverging, switch, 0, "head", switch_index)
                else:
                    # The leg just ends. Green, no feeler, no lunar.
                    head = _ending_head(block, end_index, diverging, switch, 0, "head", switch_index)
                head["name_key"] = ("fy", switch_index, other)
                head["leg"] = 0
                built.append(head)
            else:
                far_block, far_end = target
                head = _protecting_head(
                    block,
                    end_index,
                    far_block,
                    far_end,
                    diverging,
                    "head",
                    switch=switch,
                    leg=0,
                )
                head["switch_index"] = switch_index
                head["leg"] = 0
                built.append(head)
        return built
    owner = _signaled_owner(pieces, switch["ends"][0])
    target = _block_of_owner(blocks, owner) if owner else None
    if target is None:
        if _dark_beyond(pieces, switch["ends"][0]):
            feeler = _feeler_for_leg(pieces, switch, switch_index, 0, feelers)
            head = _feeler_head(block, end_index, feeler, False, switch, leg, "heel", switch_index)
            head["protect"] = ("feeler", switch_index)
        else:
            head = _ending_head(block, end_index, False, switch, leg, "heel", switch_index)
        return [head]
    far_block, far_end = target
    head = _protecting_head(
        block,
        end_index,
        far_block,
        far_end,
        False,
        "heel",
        switch=switch,
        leg=leg,
    )
    head["switch_index"] = switch_index
    return [head]


def _protecting_head(stand_block, stand_end, far_block, far_end, diverging, role, switch=None, leg=0):

    head_z = HEAD_LOWER_Z if diverging else HEAD_TOP_Z
    placed = _placement(stand_block, stand_end, head_z, switch, leg, role)
    path = {
        "speed": SPEED_FULL,
        "divergence": bool(diverging),
        "switchlist": {},
        "block": far_block["name"],
    }
    return {
        "kind": "master",
        "role": role,
        "diverging": bool(diverging),
        "stand": (stand_block["id"], stand_end),
        "protect": (far_block["id"], far_end),
        "leg": leg,
        "path": path,
        "slave_names": [],
        **placed,
    }


def _ending_head(block, end_index, diverging, switch, leg, role, switch_index):

    head_z = HEAD_LOWER_Z if diverging else HEAD_TOP_Z
    placed = _placement(block, end_index, head_z, switch, leg, role)
    return {
        "kind": "master",
        "role": role,
        "diverging": bool(diverging),
        "stand": (block["id"], end_index),
        "protect": None,
        "leg": leg,
        "path": {
            "speed": SPEED_FULL,
            "divergence": bool(diverging),
            "switchlist": {},
        },
        "slave_names": [],
        "switch_index": switch_index,
        **placed,
    }


def _feeler_head(block, end_index, feeler, diverging, switch, leg, role, switch_index=None):

    # Stands on signaled track and points off it. The feeler has no signal of
    # its own, and nothing is placed where the feeler runs out of budget.
    head_z = HEAD_LOWER_Z if diverging else HEAD_TOP_Z
    placed = _placement(block, end_index, head_z, switch, leg, role)
    path = {
        "speed": SPEED_RESTRICTED,
        "divergence": bool(diverging),
        "switchlist": {},
    }
    if feeler is not None:
        path["feeler"] = feeler
    return {
        "kind": "master",
        "role": role,
        "diverging": bool(diverging),
        "stand": (block["id"], end_index),
        "protect": None,
        "leg": leg,
        "path": path,
        "slave_names": [],
        "switch_index": switch_index,
        **placed,
    }


def _missing_heels(pieces, blocks, heads):
    """A yard heel is a slave of the main-leg master, not a feeler signal.

    It stands at that switch leg. It does not sprout more signals down the
    unsignaled track.
    """

    present = {
        (head.get("switch_index"), head.get("leg"))
        for head in heads
        if head.get("role") == "heel"
    }
    for index, piece in enumerate(pieces):
        if not piece["switch"] or piece.get("interlocking"):
            continue
        owners = []
        for leg in range(3):
            owners.append(_signaled_owner(pieces, piece["ends"][leg]))
        signaled = {leg for leg, owner in enumerate(owners) if owner}
        if len(signaled) < 2 or 0 not in signaled:
            continue
        toe = _block_of_owner(blocks, owners[0])
        if not toe:
            continue
        for leg in (1, 2):
            if leg in signaled or (index, leg) in present:
                continue
            heads.append(_geometric_heel(pieces, piece, index, leg, toe))


def _geometric_heel(pieces, switch, index, leg, toe_target):

    far_block, far_end = toe_target
    anchor = switch["positions"][leg]
    toe = switch["positions"][0]
    face = _unit((anchor[0] - toe[0], anchor[1] - toe[1]))
    if face == (0.0, 0.0):
        face = (-1.0, 0.0)
    lateral = _lateral(face, switch, leg)
    rail_z = float(anchor[2])
    mast_xy = (
        anchor[0] + face[0] * MAST_OUT + lateral[0] * LATERAL,
        anchor[1] + face[1] * MAST_OUT + lateral[1] * LATERAL,
    )
    yaw = _angle(_yaw_facing(face))
    mast = (_snap_component(mast_xy[0]), _snap_component(mast_xy[1]), rail_z - MAST_DROP)
    # Snap the mast only. Snapping the head as well pulls it onto the axis
    # whenever the yaw is within about 30 degrees of one.
    ahead = _rotate_xy(HEAD_AHEAD, 0.0, yaw)
    head = (mast[0] + ahead[0], mast[1] + ahead[1], int(round(rail_z + HEAD_TOP_Z)))
    rail = _cs_from_leg(pieces, switch, leg, face, anchor)
    return {
        "kind": "master",
        "role": "heel",
        "diverging": False,
        "stand": ("sw", index, leg),
        "protect": (far_block["id"], far_end),
        "leg": leg,
        "switch_index": index,
        "path": {
            "speed": SPEED_FULL,
            "divergence": False,
            "switchlist": {},
            "block": far_block["name"],
        },
        "slave_names": [],
        "mast": mast,
        "bracket": (mast[0], mast[1], rail_z + BRACKET_SINGLE_Z),
        "pos": head,
        "yaw": yaw,
        "cs_pos": (
            _snap_component(rail[0]),
            _snap_component(rail[1]),
            int(round(float(rail[2]) + HEAD_TOP_Z)),
        ),
        "mast_key": (900000 + index, leg, 3),
        "face": face,
        "head_offset": (float(HEAD_AHEAD), 0.0),
    }


def _name_feelers(blocks, feelers):

    start = len(blocks) + 1
    for offset, feeler in enumerate(feelers):
        number = start + offset
        feeler["name"] = "block_sq_%s" % number
        feeler["number"] = number
        feeler["id"] = number - 1


def _bind_feelers(heads):

    for head in heads:
        feeler = head["path"].pop("feeler", None)
        if feeler is not None and feeler.get("name"):
            head["path"]["block"] = feeler["name"]


def _chain_ids(node_id, positions, skips):

    ids = [node_id(pos) for pos in positions]
    flags = list(skips) if skips else []
    kept = []
    kept_flags = []
    for index, ident in enumerate(ids):
        if kept and ident == kept[-1]:
            continue
        if kept:
            kept_flags.append(bool(flags[index - 1]) if index - 1 < len(flags) else False)
        kept.append(ident)
    if len(kept) < 2 and kept:
        kept.append(kept[0])
        kept_flags.append(False)
    return kept, kept_flags


def _placement(block, end_index, head_z, switch, leg, role):

    end = block["ends"][end_index]
    into = _unit(end["into"])
    if role == "entrance":
        face = _neg(into)
        rail = _outward_rail(block, end_index, CS_DISTANCE)
    else:
        face = into
        rail = _inward_rail(block, end_index, CS_DISTANCE)
    if face == (0.0, 0.0):
        face = (1.0, 0.0)
    lateral = _lateral(face, switch, leg)
    # The mast stays 64 from the switch joint. Backoff moves only the block
    # end, which is what cs_pos is measured from.
    anchor = end.get("joint") or end["pos"]
    rail_z = float(anchor[2])
    mast_xy = (
        anchor[0] + face[0] * MAST_OUT + lateral[0] * LATERAL,
        anchor[1] + face[1] * MAST_OUT + lateral[1] * LATERAL,
    )
    yaw = _angle(_yaw_facing(face))
    mast = (_snap_component(mast_xy[0]), _snap_component(mast_xy[1]), rail_z - MAST_DROP)
    ahead = _rotate_xy(HEAD_AHEAD, 0.0, yaw)
    head = (mast[0] + ahead[0], mast[1] + ahead[1], int(round(rail_z + head_z)))
    bracket_z = rail_z + (BRACKET_DOUBLE_Z if role == "head" and leg == 0 else BRACKET_SINGLE_Z)
    # A toe with one head still uses the single bracket. The double bracket
    # is applied later, when two heads share the mast. The bracket shares
    # the mast origin; only its height changes, so the yaw does not move it.
    bracket = (mast[0], mast[1], bracket_z)
    cs = (
        _snap_component(rail[0]),
        _snap_component(rail[1]),
        int(round(float(rail[2]) + head_z)),
    )
    mast_key = (block["id"], end_index, 0 if role == "entrance" else 1 if role == "exit" else 2)
    return {
        "mast": mast,
        "bracket": bracket,
        "pos": head,
        "yaw": yaw,
        "cs_pos": cs,
        "mast_key": mast_key,
        "face": face,
        "head_offset": (float(HEAD_AHEAD), 0.0),
    }


def _name_heads(blocks, heads):

    by_protect = {}
    for head in heads:
        if head.get("role") == "interlocking":
            continue
        if head["role"] != "heel" or not head["protect"]:
            continue
        by_protect.setdefault(head["protect"], []).append(head)
    for group in by_protect.values():
        group.sort(key=lambda head: head["leg"])
        master = group[0]
        slaves = group[1:]
        # Trakpak3 gives a master two slave slots. A further approach to the
        # same block stays its own master with the same path, so it shows
        # the same aspect.
        linked = slaves[:2]
        for extra in slaves[2:]:
            extra["role"] = "head"
        master["slave_names"] = []
        for slave in linked:
            slave["kind"] = "slave"
            slave["master"] = master
        master["_slaves"] = linked

    for head in heads:
        if head.get("role") == "interlocking" or head["kind"] == "slave":
            continue
        if head.get("name"):
            continue
        if head.get("name_key"):
            head["name"] = "sig_fy_%s_%s" % (head["name_key"][1], head["name_key"][2])
        elif isinstance(head.get("protect"), tuple) and not isinstance(head["protect"][0], int):
            head["name"] = "sig_fy_toe_%s" % head["protect"][1]
        elif head["role"] == "exit":
            head["name"] = _exit_name(blocks[head["stand"][0]], head["stand"][1])
        else:
            block_id, end_index = head["protect"]
            head["name"] = _entry_name(blocks[block_id], end_index)
    seen = {}
    for head in heads:
        if head.get("role") == "interlocking" or head["kind"] == "slave":
            continue
        count = seen.get(head["name"], 0)
        seen[head["name"]] = count + 1
        if count:
            head["name"] = f"{head['name']}_{count + 1}"
    for head in heads:
        if head.get("role") == "interlocking" or head["kind"] != "slave":
            continue
        master = head["master"]
        slot = master["slave_names"]
        suffix = "_slave" if not slot else f"_slave{len(slot) + 1}"
        head["name"] = master["name"] + suffix
        # A second slave is slave_2 in the FGD, and the first keeps _slave
        # so a single heel matches the hand-built name.
        if len(slot) == 1:
            head["name"] = master["name"] + "_slave2"
        slot.append(head["name"])


def _entry_name(block, end_index):

    number = block["number"]
    if end_index == block["nb_end"]:
        return f"sig_nb_{number}"
    return f"sig_sb_{number}"


def _exit_name(block, end_index):

    number = block["number"]
    # Leaving through the northbound end is a southbound move.
    if end_index == block["nb_end"]:
        return f"sig_sb_{number}_out"
    return f"sig_nb_{number}_out"


def _wire_next(blocks, heads):

    by_stand = {}
    for head in heads:
        if head["role"] == "entrance":
            continue
        # A slave repeats its master. Trains on that leg take the master's
        # aspect as their next signal, so the stand maps to the master.
        shown = head["master"] if head["kind"] == "slave" else head
        by_stand.setdefault(head["stand"], []).append(shown)
    for head in heads:
        protect = head.get("protect")
        if (
            head["kind"] == "slave"
            or head["role"] == "exit"
            or not protect
            or not isinstance(protect[0], int)
        ):
            continue
        block_id, entry_end = protect
        other = 1 - entry_end
        chosen = _primary(by_stand.get((block_id, other)) or [])
        if chosen:
            head["path"]["nextsignal"] = chosen["name"]


def _primary(heads):

    plain = [head for head in heads if not head["diverging"]]
    pool = plain or list(heads)
    if not pool:
        return None
    return pool[0]


def _lateral(face, switch, leg):

    right = (-face[1], face[0])
    if switch is None:
        return right
    toe = switch["positions"][0]
    main = switch["positions"][1]
    diverge = switch["positions"][2]
    main_dir = _unit((main[0] - toe[0], main[1] - toe[1]))
    div_dir = _unit((diverge[0] - toe[0], diverge[1] - toe[1]))
    if main_dir == (0.0, 0.0):
        return right
    cross = main_dir[0] * div_dir[1] - main_dir[1] * div_dir[0]
    if cross >= 0:
        diverge_side = (-main_dir[1], main_dir[0])
    else:
        diverge_side = (main_dir[1], -main_dir[0])
    if leg == 2:
        want = diverge_side
    else:
        want = (-diverge_side[0], -diverge_side[1])
    left = (face[1], -face[0])
    if _dot(left, want) > _dot(right, want):
        return left
    return right


def _backoff_blocks(blocks, pieces):

    # Two signaled switches with nothing between them used to raise.
    # Those switches are a cluster: the block and its nodes stay, and no
    # mast is built for either switch. The warning names the levers.
    backoff = block_backoff()
    clusters = set()
    if backoff <= 0:
        return clusters
    for block in blocks:
        ends = block["ends"]
        switched = [end for end in ends if end.get("switch")]
        for end in switched:
            end["joint"] = end["pos"]
        length = _polyline_length(block["polyline"])
        if len(switched) == 2 and length - 2 * backoff <= 0:
            for end in switched:
                clusters.add(end["switch"][0])
            block["cluster"] = True
            continue
        segments = block.get("segments") or [(block["polyline"], 0)]
        if ends[0].get("switch"):
            segments = _trim_segments(segments, backoff, from_end=False)
        if ends[1].get("switch"):
            segments = _trim_segments(segments, backoff, from_end=True)
        polyline = _segments_polyline(segments)
        if len(polyline) < 2:
            for end in switched:
                clusters.add(end["switch"][0])
            block["cluster"] = True
            continue
        nodes = _chain_nodes(segments, ends[0]["into"])
        if len(nodes) < 2 or nodes[0] == nodes[-1]:
            for end in switched:
                clusters.add(end["switch"][0])
            block["cluster"] = True
            continue
        block["segments"] = segments
        block["polyline"] = polyline
        block["nodes"] = nodes
        ends[0]["pos"] = nodes[0]
        ends[1]["pos"] = nodes[-1]
    return clusters


def _cluster_warnings(pieces, clusters):

    if not clusters:
        return []
    bits = []
    for index in sorted(clusters):
        piece = pieces[index]
        lever = piece["lever"] or "(no lever)"
        pos = piece["positions"][0]
        bits.append("%s at (%.0f %.0f %.0f)" % (lever, pos[0], pos[1], pos[2]))
    return [
        "ABS signalling: connected signaled switches, no masts placed. "
        + " and ".join(bits)
    ]


def _trim_segments(segments, distance, from_end):

    segs = [(list(points), radius) for points, radius in segments]
    if from_end:
        segs = [(list(reversed(points)), radius) for points, radius in reversed(segs)]
    remain = float(distance)
    out = []
    for points, radius in segs:
        if remain <= 1e-6:
            out.append((points, radius))
            continue
        trimmed, used = _drop_prefix(points, remain)
        remain -= used
        if len(trimmed) >= 2 or (trimmed and remain <= 1e-6):
            out.append((trimmed, radius))
    if from_end:
        out = [(list(reversed(points)), radius) for points, radius in reversed(out)]
    return [(points, radius) for points, radius in out if len(points) >= 2]


def _drop_prefix(points, distance):

    if not points:
        return [], 0.0
    if len(points) == 1 or distance <= 0:
        return list(points), 0.0
    traveled = 0.0
    previous = points[0]
    for index, point in enumerate(points[1:], start=1):
        step = _dist(previous, point)
        if traveled + step >= distance - 1e-6:
            frac = 0.0 if step < 1e-6 else (distance - traveled) / step
            cut = _lerp(previous, point, min(max(frac, 0.0), 1.0))
            return [cut] + list(points[index:]), float(distance)
        traveled += step
        previous = point
    return [points[-1]], traveled


def _segments_polyline(segments):

    polyline = []
    for points, _radius in segments:
        chunk = list(points)
        if polyline and chunk and _dist(polyline[-1], chunk[0]) < 1.5:
            chunk = chunk[1:]
        polyline.extend(chunk)
    return polyline


def _polyline_length(points):

    total = 0.0
    for left, right in zip(points, points[1:]):
        total += _dist(left, right)
    return total


def _dark_beyond(pieces, key):

    plains, switches = _dark_at(pieces, key, set())
    return bool(plains or switches)


def _feeler_from_end(pieces, end, feelers):

    if feeler_length() <= 0:
        return None
    if end.get("switch"):
        index, leg = end["switch"]
        return _feeler_for_leg(pieces, pieces[index], index, leg, feelers)
    if not _dark_beyond(pieces, end["key"]):
        return None
    # The countdown and the first node are the backed-off block end, not
    # the switch joint. The joint stays out of the hull.
    anchor = end["pos"]
    additions, skips = _walk_dark(pieces, end["key"], None, feeler_length(), set())
    nodes = [_snap_point(anchor)] + list(additions)
    flags = list(skips)
    return _store_feeler(feelers, nodes, flags, ("end", end["key"]))


def _feeler_for_leg(pieces, switch, index, leg, feelers):

    if feeler_length() <= 0:
        return None
    key = ("leg", index, leg)
    for feeler in feelers:
        if feeler.get("feeler_key") == key:
            return feeler
    seen = {id(switch)}
    # The whole origin switch stays out of the hull, including a long
    # turnout whose frog is still more than a backoff ahead. The first
    # node belongs to the dark track past the leg end.
    dark, dark_skips = _walk_dark(pieces, switch["ends"][leg], switch, feeler_length(), seen)
    if not dark:
        return None
    return _store_feeler(feelers, list(dark), list(dark_skips), key)


def _store_feeler(feelers, nodes, skips, key):

    cleaned, flags = _collapse_walk(nodes, skips)
    if len(cleaned) < 2:
        return None
    feeler = {
        "feeler": True,
        "feeler_key": key,
        "nodes": cleaned,
        "skips": flags,
        "ends": [{"pos": cleaned[0], "into": (1.0, 0.0)}],
        "nb_end": 0,
    }
    feelers.append(feeler)
    return feeler


def _collapse_walk(nodes, skips):

    cleaned = []
    flags = []
    count = len(nodes)
    for index, point in enumerate(nodes):
        grid = _snap_point(point)
        if cleaned and grid == cleaned[-1]:
            continue
        if cleaned:
            if len(skips) == count and index < len(skips):
                flags.append(bool(skips[index]))
            elif index - 1 < len(skips):
                flags.append(bool(skips[index - 1]))
            else:
                flags.append(False)
        cleaned.append(grid)
    return cleaned, flags


def _walk_dark(pieces, key, origin, budget, seen):

    if budget <= 1 or len(seen) > 64:
        return [], []
    plains, switches = _dark_at(pieces, key, seen)
    if len(plains) == 1 and not switches:
        piece, which = plains[0]
        seen.add(id(piece))
        points = _centerline(piece)
        if which == 1:
            points = list(reversed(points))
        clipped, used = _prefix(points, budget)
        nodes = _sample_nodes(clipped, piece["radius"])
        if nodes:
            nodes = nodes[1:]
        # The joint is the origin switch. Keep the chain off that hull, and
        # still leave two nodes when the dark piece is a single straight.
        if clipped:
            origin = clipped[0]
            nodes = [node for node in nodes if _dist(node, origin) > HULL_HALF_WIDTH]
            span = _polyline_length(clipped)
            if span > HULL_HALF_WIDTH + 32 and (not nodes or _dist(nodes[0], origin) > HULL_HALF_WIDTH + 32):
                planted, _left = _walk_points(clipped, HULL_HALF_WIDTH + 16)
                if planted is not None:
                    grid = _snap_point(planted)
                    if not nodes or grid != nodes[0]:
                        nodes = [grid] + list(nodes)
        far_key = piece["ends"][1 - which]
        more, more_skips = _walk_dark(pieces, far_key, origin, budget - used, seen)
        return _cat_walk(nodes, more, more_skips)
    if switches:
        # A signaled switch is an interlocking (or a plain signaled plant).
        # Feeler nodes never land on one. Unsignaled switches still do.
        open_switches = [item for item in switches if not item[0]["signaled"]]
        if not open_switches:
            return [], []
        switch, arrived = open_switches[0]
        seen.add(id(switch))
        return _branch_switch(pieces, switch, arrived, budget, seen, beyond=True, return_last=False)
    return [], []


def _toe_polyline(switch):

    # The toe has no route of its own. A short step along the incoming
    # heading gives the backoff a direction away from the frog.
    toe = switch["positions"][0]
    far = switch["positions"][1]
    direction = (toe[0] - far[0], toe[1] - far[1], toe[2] - far[2])
    if _dist(toe, far) < 1:
        direction = (-1.0, 0.0, 0.0)
    return [toe, _point_from(toe, direction, max(block_backoff(), 16.0))]


def _branch_switch(pieces, switch, arrived_leg, budget, seen, beyond, return_last=False):

    # Arriving on a leg: keep going out the tail. The other leg is the one
    # that runs back to the main, and taking it folds the feeler onto track
    # the walk already left. Arriving at the tail still opens both legs.
    del return_last
    if arrived_leg in (1, 2):
        return _through_tail(pieces, switch, arrived_leg, budget, seen, beyond)
    base = _snap_point(switch["positions"][0])
    legs = []
    for leg in (1, 2):
        if budget <= 1:
            legs.append(([], []))
            continue
        points, radius = _leg_polyline(switch, leg)
        route_len = _polyline_length(points)
        limit = budget if beyond else max(route_len, budget)
        clipped, used = _prefix(points, limit)
        nodes = _sample_nodes(clipped, radius)
        if nodes:
            nodes = nodes[1:]
        extra = []
        extra_skips = []
        if beyond and budget - route_len > 1 and used + 1 >= route_len:
            extra, extra_skips = _walk_dark(
                pieces, switch["ends"][leg], switch, budget - route_len, seen
            )
        body, flags = _cat_walk(nodes, extra, extra_skips)
        legs.append((body, flags))
    return _toe_skip_tree(base, legs)


def _through_tail(pieces, switch, arrived_leg, budget, seen, beyond):

    points, radius = _leg_polyline(switch, arrived_leg)
    points = list(reversed(points))
    route_len = _polyline_length(points)
    limit = budget if beyond else max(route_len, budget)
    clipped, used = _prefix(points, limit)
    nodes = _sample_nodes(clipped, radius)
    if nodes:
        nodes = nodes[1:]
    extra = []
    extra_skips = []
    if beyond and budget - route_len > 1 and used + 1 >= route_len:
        extra, extra_skips = _walk_dark(
            pieces, switch["ends"][0], switch, budget - route_len, seen
        )
    return _cat_walk(nodes, extra, extra_skips)


def _toe_skip_tree(base, legs):

    points = [base]
    skips = []
    present = [(body, flags) for body, flags in legs if body]
    for index, (body, flags) in enumerate(present):
        points.extend(body)
        skips.append(False)
        for step in range(1, len(body)):
            skips.append(bool(flags[step]) if step < len(flags) else False)
        if index < len(present) - 1:
            points.append(base)
            skips.append(True)
    return points, skips


def _cat_walk(nodes, more, more_skips):

    points = list(nodes)
    skips = [False] * len(points)
    points.extend(more)
    skips.extend(list(more_skips))
    return points, skips


def _sample_nodes(points, radius):

    del radius
    if not points:
        return []
    if len(points) == 1 or _polyline_length(points) < 1:
        picked = [points[0]]
    else:
        limit = chord_limit()
        picked = _prune_aligned(_nodes_by_deviation(points, limit), limit)
    out = []
    for point in picked:
        grid = _snap_point(point)
        if out and grid == out[-1]:
            continue
        out.append(grid)
    return out


def _prefix(points, budget):

    if not points:
        return [], 0.0
    if len(points) == 1 or budget <= 0:
        return [points[0]], 0.0
    out = [points[0]]
    traveled = 0.0
    previous = points[0]
    for point in points[1:]:
        step = _dist(previous, point)
        if traveled + step >= budget - 1e-6:
            frac = 0.0 if step < 1e-6 else (budget - traveled) / step
            out.append(_lerp(previous, point, min(max(frac, 0.0), 1.0)))
            return out, float(budget)
        traveled += step
        out.append(point)
        previous = point
    return out, traveled


def _dark_at(pieces, key, seen):

    plains = []
    switches = []
    for piece in pieces:
        if id(piece) in seen:
            continue
        if piece["switch"]:
            for leg, end in enumerate(piece["ends"]):
                if end == key:
                    switches.append((piece, leg))
                    break
        elif not piece["signaled"]:
            for which, end in enumerate(piece["ends"]):
                if end == key:
                    plains.append((piece, which))
                    break
    return plains, switches


def _cs_from_leg(pieces, switch, leg, face, anchor):

    extra, _skips = _walk_dark(pieces, switch["ends"][leg], switch, CS_DISTANCE, {id(switch)})
    polyline = [anchor] + list(extra)
    point, left = _walk_points(polyline, CS_DISTANCE)
    if point is None:
        return _point_from(anchor, face, CS_DISTANCE)
    if left > 1:
        point = _point_from(point, face, left)
    return point


def _layout_switches(pieces):
    """Switches with two or three signaled legs get the full mast set.

    One leg off the network is still that set. The lever starts thrown
    when the main leg is the one that is off and the toe and diverging
    leg are on.
    """

    layout = set()
    thrown = set()
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        legs = set()
        for leg in range(3):
            if _signaled_owner(pieces, piece["ends"][leg]):
                legs.add(leg)
        if len(legs) >= 2:
            layout.add(index)
        if legs == {0, 2} and piece["lever"]:
            thrown.add(piece["lever"])
    return layout, thrown


def _leg_polyline(piece, leg):

    route = piece["routes"][leg - 1]
    fake = {
        "positions": [piece["positions"][0], piece["positions"][leg]],
        "plain": route,
        "yaw": piece["yaw"],
    }
    return _centerline(fake), _route_radius(piece.get("model") or "", route)


def _block_of_owner(blocks, owner):

    if owner is None:
        return None
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            if end["owner"] == owner:
                return block, end_index
    return None


def _plain_adjacency(pieces, absorbed):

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
    bridges = {}
    for links in absorbed.values():
        for owner, (other, geometry) in links.items():
            piece_index, end_which = owner
            other_index, other_end = other
            if piece_index == other_index:
                continue
            adj[piece_index].append((end_which, other_index, other_end))
            bridges[(piece_index, end_which)] = geometry
    return adj, bridges


def _switches_by_end(pieces, layout):

    found = {}
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        for leg, key in enumerate(piece["ends"]):
            found.setdefault(key, []).append((index, leg, index in layout))
    return found


def _walk_chains(pieces, adj, bridges):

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
        incoming = None
        while current is not None and current in unused:
            unused.discard(current)
            chain.append((current, enter, incoming))
            nxt = None
            next_enter = None
            incoming = None
            for end_which, other, other_end in adj[current]:
                if end_which == enter:
                    continue
                if other not in unused:
                    continue
                nxt = other
                next_enter = other_end
                incoming = bridges.get((current, end_which))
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


def _block_from_chain(pieces, chain, switch_at):

    segments = []
    polyline = []
    for piece_index, enter, bridge in chain:
        if bridge:
            _extend(polyline, segments, bridge["points"], bridge["radius"])
        pts = _centerline(pieces[piece_index])
        if enter == 1:
            pts = list(reversed(pts))
        _extend(polyline, segments, pts, pieces[piece_index]["radius"])
    if len(polyline) < 2:
        return None
    first_index, first_enter, _bridge = chain[0]
    last_index, last_enter, _last_bridge = chain[-1]
    finish_which = 1 - last_enter
    into_start = pieces[first_index]["outward"][first_enter]
    into_finish = pieces[last_index]["outward"][finish_which]
    nodes = _chain_nodes(segments, into_start)
    start_key = pieces[first_index]["ends"][first_enter]
    finish_key = pieces[last_index]["ends"][finish_which]
    ends = [
        _end_record(nodes[0], into_start, start_key, switch_at, (first_index, first_enter)),
        _end_record(
            nodes[-1],
            into_finish,
            finish_key,
            switch_at,
            (last_index, finish_which),
        ),
    ]
    return {
        "nodes": nodes,
        "polyline": polyline,
        "segments": segments,
        "ends": ends,
        "pieces": [index for index, _enter, _bridge in chain],
    }


def _extend(polyline, segments, points, radius):

    pts = list(points)
    if polyline and pts and _dist(polyline[-1], pts[0]) < 1.5:
        pts = pts[1:]
    if not pts:
        return
    polyline.extend(pts)
    segments.append((pts, radius))


def _end_record(pos, into, key, switch_at, owner):

    hits = switch_at.get(key) or []
    switch = None
    layout = False
    if hits:
        index, leg, layout = hits[0]
        switch = (index, leg)
    return {
        "pos": pos,
        "into": _unit(into) if _unit(into) != (0.0, 0.0) else (1.0, 0.0),
        "switch": switch,
        "layout": layout,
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


def _chain_nodes(segments, direction):

    # One pass over the whole polyline. Per-radius spacing restarted at
    # every piece and left a cluster of nodes on a smooth transition.
    points = _segments_polyline(segments)
    if not points:
        points = list(segments[0][0])
    limit = chord_limit()
    picked = _prune_aligned(_nodes_by_deviation(points, limit), limit)
    snapped = []
    for point in picked:
        grid = _snap_point(point)
        if snapped and grid[0] == snapped[-1][0] and grid[1] == snapped[-1][1]:
            if abs(grid[2] - snapped[-1][2]) < 1:
                continue
        snapped.append(grid)
    if not snapped:
        snapped = [_snap_point(points[0])]
    return _ensure_two(snapped, direction)


def _nearly_collinear(left, mid, right):

    ab = [mid[i] - left[i] for i in range(3)]
    bc = [right[i] - mid[i] for i in range(3)]
    lab = math.dist(left, mid)
    lbc = math.dist(mid, right)
    if lab < 1 or lbc < 1:
        return True
    cross = (
        ab[1] * bc[2] - ab[2] * bc[1],
        ab[2] * bc[0] - ab[0] * bc[2],
        ab[0] * bc[1] - ab[1] * bc[0],
    )
    sine = math.sqrt(sum(value * value for value in cross)) / (lab * lbc)
    return sine < 0.02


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


def _xy_seg_dist(point, start, end):

    ax, ay = float(start[0]), float(start[1])
    bx, by = float(end[0]), float(end[1])
    px, py = float(point[0]), float(point[1])
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1e-9:
        return math.hypot(px - ax, py - ay)
    frac = ((px - ax) * dx + (py - ay) * dy) / length2
    frac = min(max(frac, 0.0), 1.0)
    return math.hypot(px - (ax + frac * dx), py - (ay + frac * dy))


def _chord_deviation(points):

    if len(points) < 3:
        return 0.0
    start, end = points[0], points[-1]
    worst = 0.0
    for point in points[1:-1]:
        worst = max(worst, _xy_seg_dist(point, start, end))
    return worst


def _nodes_by_deviation(points, limit):

    if len(points) <= 2:
        return list(points)
    out = [points[0]]
    anchor = 0
    last = len(points) - 1
    while anchor < last:
        nxt = anchor + 1
        while nxt < last and _chord_deviation(points[anchor : nxt + 2]) <= limit:
            nxt += 1
        out.append(points[nxt])
        anchor = nxt
    return out


def _prune_aligned(nodes, limit):

    # Drop a node that sits in a tight, nearly straight cluster. The chord
    # across it still has to stay inside the deviation limit.
    if len(nodes) <= 2:
        return list(nodes)
    current = list(nodes)
    changed = True
    while changed and len(current) > 2:
        changed = False
        kept = [current[0]]
        index = 1
        while index < len(current) - 1:
            prev = kept[-1]
            mid = current[index]
            nxt = current[index + 1]
            # Both neighbors. One close end used to eat the last node of a
            # long straight, the one that sits just before a switch.
            near = _dist(prev, mid) < 128 and _dist(mid, nxt) < 128
            if (
                near
                and _nearly_collinear(prev, mid, nxt)
                and _chord_deviation([prev, mid, nxt]) <= limit
            ):
                changed = True
                index += 1
                continue
            kept.append(mid)
            index += 1
        kept.append(current[-1])
        current = kept
    return current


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
    return _regrade(points, float(origin[2]), float(far[2]))


def _regrade(points, z0, z1):

    # Bezier t is not distance along the rail, so a graded curve used to
    # sit high in the middle. Z follows plan distance from one railhead
    # to the other.
    if len(points) < 2:
        return points
    spans = []
    total = 0.0
    for left, right in zip(points, points[1:]):
        step = math.hypot(right[0] - left[0], right[1] - left[1])
        spans.append(step)
        total += step
    if total < 1e-6:
        return [(point[0], point[1], z0) for point in points]
    out = [(points[0][0], points[0][1], z0)]
    traveled = 0.0
    for point, step in zip(points[1:], spans):
        traveled += step
        out.append((point[0], point[1], z0 + (z1 - z0) * (traveled / total)))
    out[-1] = (points[-1][0], points[-1][1], z1)
    return out


def _inward_rail(block, end_index, distance):

    points = list(block["polyline"])
    if end_index == 1:
        points = list(reversed(points))
    point, left = _walk_points(points, distance)
    end = block["ends"][end_index]
    if point is None:
        return _point_from(end["pos"], end["into"], distance)
    if left > 1:
        direction = end["into"]
        if len(points) > 1:
            direction = (
                points[-1][0] - points[-2][0],
                points[-1][1] - points[-2][1],
                points[-1][2] - points[-2][2],
            )
        point = _point_from(point, direction, left)
    return point


def _outward_rail(block, end_index, distance):

    # The entrance signal's cab point is out where the train is. The block
    # polyline points the other way, so this walks one unsignaled piece when
    # one is there and otherwise keeps the outward heading.
    end = block["ends"][end_index]
    return _point_from(end["pos"], _neg(end["into"]), distance)


def _walk_points(points, distance):

    if not points:
        return None, distance
    traveled = 0.0
    previous = points[0]
    if distance <= 0:
        return previous, 0
    for point in points[1:]:
        step = _dist(previous, point)
        if step < 1e-6:
            previous = point
            continue
        if traveled + step >= distance - 1e-6:
            return _lerp(previous, point, (distance - traveled) / step), 0
        traveled += step
        previous = point
    return points[-1], distance - traveled


def _point_from(origin, direction, distance):

    step = _unit(direction)
    if step == (0.0, 0.0):
        step = (1.0, 0.0)
    z = float(origin[2])
    if len(direction) > 2 and _dist((0, 0, 0), direction) > 1e-6:
        length = math.sqrt(direction[0] ** 2 + direction[1] ** 2 + direction[2] ** 2)
        z = float(origin[2]) + float(direction[2]) / length * distance
    return (
        float(origin[0]) + step[0] * distance,
        float(origin[1]) + step[1] * distance,
        z,
    )


def _signaled_owner(pieces, key):

    for index, piece in enumerate(pieces):
        if piece["switch"] or not piece["signaled"]:
            continue
        for which, end in enumerate(piece["ends"]):
            if end == key:
                return (index, which)
    return None


def _make_piece(prop, routes, plain, signaled):

    origin = _origin(prop)
    yaw = _yaw(prop)
    model = str(prop.get("mdl") or "")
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
            "model": model,
            "switch": True,
            "signaled": signaled,
            "ends": tuple(ends),
            "positions": positions,
            "routes": list(routes[:2]),
            "lever": str(prop.get("lever") or ""),
            "yaw": yaw,
            "radius": 0,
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
        "model": model,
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
        "radius": _route_radius(model, plain),
    }


def _route_radius(model, route):

    try:
        radius = float(route.get("Radius") or 0)
    except (TypeError, ValueError):
        radius = 0
    if radius > 0:
        return radius
    if _chord_is_straight(route):
        return 0
    found = _MINR.search(str(model))
    if not found:
        return 0
    return float(found.group(1))


def _chord_is_straight(route):

    start = track.get_heading(route.get("StartDirection") or "0fw")
    end_name = route.get("EndDirection") or route.get("StartDirection") or "0fw"
    end = track.get_heading(end_name)
    if start is None or end is None:
        return True
    if joincheck.canonical_tangent(start) != joincheck.canonical_tangent(end):
        return False
    move = route.get("Move") or (0, 0, 0)
    if math.hypot(float(move[0]), float(move[1])) < 1:
        return True
    return joincheck.canonical_tangent(start) == joincheck.canonical_tangent(move)


def _geometry(model, library):

    if model in library:
        return library[model]
    lowered = model.lower()
    if not any(
        part in lowered
        for part in ("/arcs/", "/straights/", "/banked/", "/switches/", "/bends/", "/trackends/")
    ):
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

    # A generated parallel track can stay in New Track and still be outside
    # the run's signaling range. ``signaled`` False is that mark.
    if prop.get("signaled") is False:
        return False
    ids = [str(item) for item in (prop.get("visgroups") or [])]
    if prop.get("visgroup") not in (None, ""):
        ids.append(str(prop["visgroup"]))
    if vmfpy.VISGROUP_NEW_TRACK in ids:
        return True
    return bool(signaled_ids and (set(ids) & set(str(item) for item in signaled_ids)))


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


def _track_segments(pieces):

    segments = []
    for piece in pieces:
        if piece["switch"]:
            for leg in (1, 2):
                segments.append(_leg_polyline(piece, leg)[0])
        else:
            segments.append(_centerline(piece))
    return segments


def _on_track(point, segments, clearance=48.0):

    for segment in segments:
        for left, right in zip(segment, segment[1:]):
            if _xy_seg_dist(point, left, right) < clearance:
                return True
    return False


def _end_links(pieces):

    found = {}
    for index, piece in enumerate(pieces):
        for leg, key in enumerate(piece["ends"]):
            found.setdefault(key, []).append((index, leg))
    return found


def _interlocking_groups(pieces, blocks):

    # A lone signaled switch stays on the existing toe and heel masts.
    # Two or more that share a joint, or a block too short to hold nodes,
    # are one interlocking.
    switches = [index for index, piece in enumerate(pieces) if piece["switch"] and piece["signaled"]]
    parent = {index: index for index in switches}

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left, right):
        ra, rb = find(left), find(right)
        if ra != rb:
            parent[rb] = ra

    for hits in _end_links(pieces).values():
        joined = [index for index, _leg in hits if index in parent]
        for other in joined[1:]:
            union(joined[0], other)
    for block in blocks:
        if not block.get("cluster"):
            continue
        joined = []
        for end in block["ends"]:
            sw = end.get("switch")
            if sw and sw[0] in parent:
                joined.append(sw[0])
        for other in joined[1:]:
            union(joined[0], other)
    buckets = {}
    for index in switches:
        buckets.setdefault(find(index), []).append(index)
    return [sorted(members) for members in buckets.values() if len(members) >= 2]


def _block_inside_group(block, group_of):

    if not block.get("cluster"):
        return False
    owners = []
    for end in block["ends"]:
        sw = end.get("switch")
        if not sw or sw[0] not in group_of:
            return False
        owners.append(group_of[sw[0]])
    return len(owners) >= 2 and all(owner is owners[0] for owner in owners)


def _outward_port(piece, leg):

    # Direction leaving the switch through this port, away from the frog.
    if not piece["switch"]:
        return _unit(piece["outward"][leg])
    if leg == 0:
        toe = piece["positions"][0]
        main = piece["positions"][1]
        away = _unit((toe[0] - main[0], toe[1] - main[1]))
        return away if away != (0.0, 0.0) else (-1.0, 0.0)
    route = piece["routes"][leg - 1]
    end = route.get("EndDirection") or route.get("StartDirection") or "0fw"
    heading = _heading(end, piece["yaw"])
    toe = piece["positions"][0]
    far = piece["positions"][leg]
    chord = (far[0] - toe[0], far[1] - toe[1])
    if heading == (0.0, 0.0) or _dot(heading, chord) < 0:
        flipped = _neg(heading) if heading != (0.0, 0.0) else _unit(chord)
        heading = flipped if flipped != (0.0, 0.0) else (1.0, 0.0)
    return heading


def _port_is_exit(pieces, links, group, index, leg):

    # Open ports, ports that meet track outside the plant, and a toe whose
    # only in-plant neighbor is a diverging leg. That last one is the
    # crossover tail: the straight track ends and the other switch ties in.
    key = pieces[index]["ends"][leg]
    switches = []
    bridges = []
    outside = []
    for ni, nleg in links.get(key, []):
        if (ni, nleg) == (index, leg):
            continue
        other = pieces[ni]
        if other["switch"] and ni in group:
            switches.append(nleg)
        elif other.get("bridge"):
            bridges.append(ni)
        else:
            outside.append(ni)
    if outside or not (switches or bridges):
        return True
    if leg == 0 and switches and all(nleg == 2 for nleg in switches) and not bridges:
        return True
    return False


def _bridge_targets(pieces, links, group, plain_index, entered_end):

    other = 1 - entered_end
    found = []
    for ni, nleg in links.get(pieces[plain_index]["ends"][other], []):
        if pieces[ni]["switch"] and ni in group:
            found.append((ni, nleg))
    return found


def _depart(pieces, links, group, index, leg):

    # Where a train goes after leaving this switch through `leg`.
    if _port_is_exit(pieces, links, group, index, leg):
        return [("exit", (index, leg), 0.0)]
    travel = _outward_port(pieces[index], leg)
    steps = []
    for ni, nleg in links.get(pieces[index]["ends"][leg], []):
        if (ni, nleg) == (index, leg):
            continue
        other = pieces[ni]
        if other.get("bridge"):
            into = _unit(other["outward"][nleg])
            if _dot(travel, into) <= 0.2:
                continue
            for target in _bridge_targets(pieces, links, group, ni, nleg):
                kind = "exit" if _port_is_exit(pieces, links, group, target[0], target[1]) else "enter"
                steps.append((kind, target, _polyline_length(_centerline(other))))
            continue
        if not other["switch"] or ni not in group:
            steps.append(("exit", (index, leg), 0.0))
            continue
        if _dot(travel, _neg(_outward_port(other, nleg))) <= 0.2:
            continue
        kind = "exit" if _port_is_exit(pieces, links, group, ni, nleg) else "enter"
        steps.append((kind, (ni, nleg), 0.0))
    if not steps:
        steps.append(("exit", (index, leg), 0.0))
    return steps


def _port_span(piece, entered, leave):

    leg = leave or entered
    if not leg:
        return 0.0
    return _polyline_length(_leg_polyline(piece, leg)[0])


def _routes_from(pieces, links, group, start):

    found = {}

    def walk(sw, entered, used, length, levers):
        leaves = (1, 2) if entered == 0 else (0,)
        for leg in leaves:
            span = _port_span(pieces[sw], entered, leg)
            thrown = bool(leg == 2 or entered == 2)
            base = dict(levers)
            lever = pieces[sw]["lever"]
            if lever:
                base[lever] = thrown
            for kind, payload, extra in _depart(pieces, links, group, sw, leg):
                if kind == "exit":
                    if payload == start:
                        continue
                    item = found.get(payload)
                    total = length + span + extra
                    if item is None or total < item["length"]:
                        found[payload] = {
                            "dest": payload,
                            "length": total,
                            "switchlist": base,
                        }
                    continue
                nsw, nleg = payload
                if nsw in used:
                    continue
                walk(nsw, nleg, used | {nsw}, length + span + extra, base)

    walk(start[0], start[1], {start[0]}, 0.0, {})
    return list(found.values())


def _outside_block(blocks, pieces, index, leg):

    key = pieces[index]["ends"][leg]
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            if end.get("key") == key:
                return block, end_index
    return None, None


def _exit_guide(block, end_index):

    points = list(block["polyline"])
    if end_index == 1:
        points = list(reversed(points))
    return points


def _interlocking_heads(pieces, blocks, members, feelers):

    group = set(members)
    links = _end_links(pieces)
    exits = []
    for index in members:
        for leg in range(3):
            if _port_is_exit(pieces, links, group, index, leg):
                exits.append((index, leg))
    described = []
    for index, leg in exits:
        block, end_index = _outside_block(blocks, pieces, index, leg)
        feeler = None
        if block is None and _dark_beyond(pieces, pieces[index]["ends"][leg]):
            feeler = _feeler_for_leg(pieces, pieces[index], index, leg, feelers)
        pos = pieces[index]["positions"][leg]
        face = _outward_port(pieces[index], leg)
        described.append(
            {
                "port": (index, leg),
                "pos": pos,
                "face": face,
                "travel": _neg(face),
                "block": block,
                "end_index": end_index,
                "feeler": feeler,
                "guide": _exit_guide(block, end_index) if block is not None else [pos],
            }
        )
    by_port = {item["port"]: item for item in described}
    heads = []
    ordinal = 0
    for entrance in described:
        routes = _routes_from(pieces, links, group, entrance["port"])
        usable = []
        for route in routes:
            dest = by_port.get(route["dest"])
            if dest is None:
                continue
            delta = (
                dest["pos"][0] - entrance["pos"][0],
                dest["pos"][1] - entrance["pos"][1],
            )
            travel = entrance["travel"]
            cross = travel[0] * delta[1] - travel[1] * delta[0]
            dot = travel[0] * delta[0] + travel[1] * delta[1]
            route = dict(route)
            route["angle"] = math.degrees(math.atan2(cross, dot)) if _dist((0, 0), delta) > 1 else 0.0
            route["info"] = dest
            usable.append(route)
        if not usable:
            continue
        ordered = sorted(usable, key=lambda item: (abs(item["angle"]), item["length"], item["dest"]))
        has_main = len(usable) == 1 or abs(ordered[0]["angle"]) <= ALIGN_DEG
        main = ordered[0] if has_main else None
        others = [item for item in usable if item is not main]
        lefts = sorted([item for item in others if item["angle"] >= 0], key=lambda item: item["angle"])
        rights = sorted([item for item in others if item["angle"] < 0], key=lambda item: -item["angle"])
        placed = []
        if main is not None:
            placed.append((main, 0))
        for slot, item in enumerate(lefts, start=1):
            placed.append((item, -slot))
        for slot, item in enumerate(rights, start=1):
            placed.append((item, slot))
        esw, eleg = entrance["port"]
        for item, slot in placed:
            step = 0 if slot == 0 else abs(slot) - (0 if has_main else 1)
            rung = HEAD_TOP_Z if slot == 0 else HEAD_TOP_Z - step * RUNG_DROP
            # Side heads share one lateral offset. A further route drops a
            # rung; it does not step further out from the mast.
            if slot == 0:
                offset = (float(HEAD_AHEAD), 0.0)
            elif slot > 0:
                offset = (0.0, float(HEAD_AHEAD))
            else:
                offset = (0.0, -float(HEAD_AHEAD))
            dest = item["info"]
            path = {
                "speed": SPEED_FULL,
                "divergence": slot != 0,
                "switchlist": {key: bool(value) for key, value in item["switchlist"].items()},
            }
            if dest["block"] is not None:
                path["block"] = dest["block"]["name"]
            elif dest["feeler"] is not None:
                path["feeler"] = dest["feeler"]
            stand = (
                (entrance["block"]["id"], entrance["end_index"])
                if entrance["block"] is not None
                else ("ix", esw, eleg)
            )
            protect = (
                (dest["block"]["id"], dest["end_index"])
                if dest["block"] is not None
                else ("ix", dest["port"][0], dest["port"][1])
            )
            ordinal += 1
            rail_z = float(entrance["pos"][2])
            yaw = _angle(_yaw_facing(entrance["face"]))
            heads.append(
                {
                    "kind": "master",
                    "role": "interlocking",
                    "interlocking": True,
                    "ordinal": ordinal,
                    "entrance": entrance["port"],
                    "dest": dest["port"],
                    "aligned": bool(main is not None and item is main and abs(item["angle"]) <= ALIGN_DEG),
                    "center_head": slot == 0,
                    "slot": slot,
                    "head_offset": offset,
                    "rung": rung,
                    "route_length": item["length"],
                    "angle": item["angle"],
                    "face": entrance["face"],
                    "guide": entrance["guide"],
                    "exit_pos": entrance["pos"],
                    "rail_z": rail_z,
                    "mast_key": (700000 + esw, eleg, 0),
                    "mast": (entrance["pos"][0], entrance["pos"][1], rail_z - MAST_DROP),
                    "pos": (entrance["pos"][0], entrance["pos"][1], rail_z + rung),
                    "bracket": (entrance["pos"][0], entrance["pos"][1], rail_z + rung - 8),
                    "bracket_yaw": yaw,
                    "yaw": yaw,
                    "cs_pos": (0, 0, 0),
                    "path": path,
                    "slave_names": [],
                    "stand": stand,
                    "protect": protect,
                    "leg": eleg,
                    "switch_index": esw,
                    "diverging": slot != 0,
                }
            )
    return heads


def _link_interlocking(heads):

    # One master per destination. Straight-through (the top head) wins,
    # then the shortest route, then the earliest head. Trakpak3 stores two
    # slave names on the master; a third head keeps its own path as a master.
    # SigEdit's appearance block has bg1 plus bg2 and bg3, and the entity
    # writer only emits slave_1 and slave_2.
    by_dest = {}
    for head in heads:
        if head.get("role") != "interlocking":
            continue
        by_dest.setdefault(head["dest"], []).append(head)
    for group in by_dest.values():
        group.sort(
            key=lambda head: (
                0 if head.get("aligned") else 1 if head.get("center_head") else 2,
                head.get("route_length", 0.0),
                head.get("ordinal", 0),
            )
        )
        master = group[0]
        linked = group[1 : 1 + MAX_SLAVES]
        master["kind"] = "master"
        master["slave_names"] = []
        esw, eleg = master["entrance"]
        dsw, dleg = master["dest"]
        master["name"] = "sig_ix_%s_%s_%s_%s" % (esw, eleg, dsw, dleg)
        for extra in group[1 + MAX_SLAVES :]:
            extra["kind"] = "master"
            extra["slave_names"] = []
            extra["name"] = "sig_ix_%s_%s_%s_%s" % (
                extra["entrance"][0],
                extra["entrance"][1],
                extra["dest"][0],
                extra["dest"][1],
            )
        seen = {}
        for head in [master] + group[1 + MAX_SLAVES :]:
            count = seen.get(head["name"], 0)
            seen[head["name"]] = count + 1
            if count:
                head["name"] = "%s_%s" % (head["name"], count + 1)
        for slot, slave in enumerate(linked):
            slave["kind"] = "slave"
            slave["master"] = master
            slave["name"] = master["name"] + ("_slave" if slot == 0 else "_slave%d" % (slot + 1))
            master["slave_names"].append(slave["name"])


def _pose_at(points, distance):

    traveled = 0.0
    previous = points[0]
    for point in points[1:]:
        step = _dist(previous, point)
        if step < 1e-6:
            previous = point
            continue
        if traveled + step >= distance - 1e-6:
            frac = 0.0 if step < 1e-6 else (distance - traveled) / step
            pos = _lerp(previous, point, min(max(frac, 0.0), 1.0))
            tangent = _unit((point[0] - previous[0], point[1] - previous[1]))
            if tangent == (0.0, 0.0):
                return None
            return pos, tangent
        traveled += step
        previous = point
    return None


def _mast_stations(guide, face):

    # Stations follow the exit track. Past the last rail point there is one
    # station, 64 out along the end tangent, still parallel to that heading.
    # The search does not invent a straight ray for the rest of the 512.
    length = _polyline_length(guide) if guide and len(guide) >= 2 else 0.0
    if length < 1:
        origin = guide[0] if guide else (0.0, 0.0, 0.0)
        point = _point_from(origin, face, MAST_OUT)
        yield point, (_unit(face) or (1.0, 0.0))
        return
    distance = float(MAST_OUT)
    limit = min(float(MAST_SCAN), length)
    while distance <= limit + 1e-6:
        pose = _pose_at(guide, distance)
        if pose is None:
            break
        yield pose
        distance += MAST_STEP


def _track_clear(point, segments):

    best = 1e9
    for segment in segments:
        for left, right in zip(segment, segment[1:]):
            best = min(best, _xy_seg_dist(point, left, right))
            if best < MAST_CLEAR - 0.5:
                return False
    return True


def _choose_mast_spot(guide, face, segments):

    # Every right-side station, near to far, before any left-side station.
    # A pushed-back right spot therefore beats a nearer left spot.
    stations = list(_mast_stations(guide, face))
    for side in (1.0, -1.0):
        for point, tangent in stations:
            normal = (tangent[1] * side, -tangent[0] * side)
            mast = (point[0] + normal[0] * MAST_CLEAR, point[1] + normal[1] * MAST_CLEAR)
            if _track_clear(mast, segments):
                return mast, tangent
    return None


def _dwarf_bounds(origin, face, rail_z, half_lat):

    along = _unit(face) or (1.0, 0.0)
    right = (along[1], -along[0])
    xs = []
    ys = []
    for along_step in (-DWARF_ALONG / 2.0, DWARF_ALONG / 2.0):
        for side_step in (-half_lat, half_lat):
            xs.append(origin[0] + along[0] * along_step + right[0] * side_step)
            ys.append(origin[1] + along[1] * along_step + right[1] * side_step)
    top = float(rail_z) - DWARF_TOP
    return {
        "x0": min(xs),
        "x1": max(xs),
        "y0": min(ys),
        "y1": max(ys),
        "z0": top - DWARF_HEIGHT,
        "z1": top,
        "faces": {
            "top": CONCRETE_FLOOR,
            "bottom": NODRAW,
            "nx": CONCRETE_FLOOR,
            "px": CONCRETE_FLOOR,
            "py": CONCRETE_FLOOR,
            "ny": CONCRETE_FLOOR,
        },
    }


def _apply_dwarf(group, origin, face, rail_z):

    yaw = _angle(_yaw_facing(face))
    outer = max(abs(head.get("slot") or 0) for head in group)
    half = max(DWARF_ACROSS / 2.0, outer * HEAD_AHEAD + 8.0)
    brush = _dwarf_bounds(origin, face, rail_z, half)
    ox, oy = float(origin[0]), float(origin[1])
    for head in group:
        slot = head.get("slot") or 0
        head["dwarf"] = True
        head["mdl"] = DWARF_MODEL
        head["head_offset"] = (0.0, float(HEAD_AHEAD) * slot)
        head["mast"] = (ox, oy, rail_z)
        head["yaw"] = yaw
        head["face"] = _unit(face) or (1.0, 0.0)
        head["pos"] = (ox, oy, rail_z)
        head["bracket"] = None
        _seat_head(head)
        head["dwarf_brush"] = brush
        cs = _point_from(head["pos"], head["face"], CS_DISTANCE)
        head["cs_pos"] = (
            _snap_component(cs[0]),
            _snap_component(cs[1]),
            int(round(rail_z)),
        )


def _place_interlocking_group(group, segments):

    sample = group[0]
    face = sample.get("face") or (1.0, 0.0)
    guide = sample.get("guide") or [sample.get("exit_pos") or sample["mast"]]
    rail_z = float(sample.get("rail_z") or 0.0)
    spot = _choose_mast_spot(guide, face, segments)
    if spot is None:
        _apply_dwarf(group, sample.get("exit_pos") or guide[0], face, rail_z)
        return
    mast_xy, tangent = spot
    yaw = _angle(_yaw_facing(tangent))
    mx = _snap_component(mast_xy[0])
    my = _snap_component(mast_xy[1])
    for head in group:
        head["dwarf"] = False
        head["yaw"] = yaw
        head["face"] = tangent
        z = rail_z + float(head.get("rung") or HEAD_TOP_Z)
        head["mast"] = (mx, my, rail_z - MAST_DROP)
        head["pos"] = (mx, my, z)
        head["bracket"] = (mx, my, z - 8)
        dy = head["head_offset"][1]
        extra = 0.0 if abs(dy) < 1e-6 else (90.0 if dy > 0 else -90.0)
        head["bracket_yaw"] = _angle(yaw + extra)
        _seat_head(head)
        cs = _point_from((mx, my, rail_z), tangent, CS_DISTANCE)
        head["cs_pos"] = (
            _snap_component(cs[0]),
            _snap_component(cs[1]),
            int(round(z)),
        )


def _append_interlocking_entities(entities, brushes, group, group_key):

    sample = group[0]
    if sample.get("dwarf"):
        brush = sample.get("dwarf_brush")
        if brush is not None and brush not in brushes:
            brush["group_key"] = group_key
            brush["visgroup"] = vmfpy.VISGROUP_SIGNALS
            brushes.append(brush)
        ordered = sorted(group, key=lambda head: head.get("ordinal", 0))
        for head in ordered:
            head["group_key"] = group_key
            head["mdl"] = DWARF_MODEL
            entities.append(_head_entity(head))
        return
    entities.append(
        {
            "classname": "prop_static",
            "mdl": MAST_MODEL,
            "pos": sample["mast"],
            "ang": (0, _angle(sample["yaw"]), 0),
            "skin": 0,
            "visgroup": vmfpy.VISGROUP_SIGNALS,
            "group_key": group_key,
        }
    )
    ordered = sorted(group, key=lambda head: (-head["pos"][2], head.get("ordinal", 0)))
    for head in ordered:
        entities.append(
            {
                "classname": "prop_static",
                "mdl": BRACKET_SINGLE,
                "pos": head["bracket"],
                "ang": (0, _angle(head.get("bracket_yaw", head["yaw"])), 0),
                "skin": 0,
                "visgroup": vmfpy.VISGROUP_SIGNALS,
                "group_key": group_key,
            }
        )
        head["group_key"] = group_key
        entities.append(_head_entity(head))


def _nudge_masts(pieces, heads):

    # One pusher. An interlocking mast walks the exit track, right side
    # first, and stays parallel to the local tangent. Anything else still
    # steps forward off a rail it landed on. Heads are reseated from the
    # mast plus the unsnapped offset either way.
    segments = _track_segments(pieces)
    grouped = {}
    for head in heads:
        grouped.setdefault(head["mast_key"], []).append(head)
    if not segments:
        for group in grouped.values():
            if group[0].get("interlocking"):
                _place_interlocking_group(group, [])
            else:
                for head in group:
                    _seat_head(head)
        return
    for group in grouped.values():
        if group[0].get("interlocking"):
            _place_interlocking_group(group, segments)
            continue
        face = group[0].get("face") or (1.0, 0.0)
        for _step in range(40):
            blocked = False
            for head in group:
                if _on_track(head["mast"], segments) or _on_track(head["pos"], segments):
                    blocked = True
                    break
            if not blocked:
                break
            for head in group:
                mast = head["mast"]
                head["mast"] = (
                    _snap_component(mast[0] + face[0] * 16),
                    _snap_component(mast[1] + face[1] * 16),
                    mast[2],
                )
                _seat_head(head)


def _yaw_facing(direction):

    tx, ty = _unit(direction)
    if tx == 0 and ty == 0:
        return 0.0
    # atan2(-ty, tx) mirrors the mast across the X axis, so a signal that
    # is not aimed along X cants away from the rail. East and west (ty == 0)
    # are unchanged.
    return math.degrees(math.atan2(ty, tx))


def _rotate_xy(dx, dy, yaw):

    # Mast-frame offset into world. yaw 0 keeps +X, yaw 90 turns it to +Y,
    # which is the same direction _yaw_facing just chose. A hair under 1e-9
    # is the leftover of sin/cos at a right angle; it is not a real offset.
    rad = math.radians(float(yaw))
    c = math.cos(rad)
    s = math.sin(rad)
    x = dx * c - dy * s
    y = dx * s + dy * c
    if abs(x) < 1e-9:
        x = 0.0
    if abs(y) < 1e-9:
        y = 0.0
    return (x, y)


def _seat_head(head):

    # Head and bracket follow the mast. The head is mast + rot(offset),
    # never snapped, so a later push does not cardinalize it.
    mast = head["mast"]
    yaw = head["yaw"]
    offset = head.get("head_offset") or (float(HEAD_AHEAD), 0.0)
    world = _rotate_xy(offset[0], offset[1], yaw)
    z = head["pos"][2] if head.get("pos") else mast[2]
    head["pos"] = (mast[0] + world[0], mast[1] + world[1], z)
    if head.get("bracket"):
        head["bracket"] = (mast[0], mast[1], head["bracket"][2])


def _angle(yaw):

    value = round(float(yaw), 2)
    if value > 180 or value <= -180:
        value = ((value + 180) % 360) - 180
    # atan2 of a west-facing vector is -180 when the Y component is -0.
    if value == -180:
        return 180.0
    return value


def _unit(vector):

    x = float(vector[0])
    y = float(vector[1])
    length = math.hypot(x, y)
    if length < 1e-9:
        return (0.0, 0.0)
    return (x / length, y / length)


def _neg(vector):

    return (-vector[0], -vector[1])


def _dot(left, right):

    return left[0] * right[0] + left[1] * right[1]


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

    # XY stays on the hammer grid. Z is the railhead; snapping it to 16
    # lifted graded nodes (and int() then made a negative grade even higher).
    return (
        _snap_component(point[0]),
        _snap_component(point[1]),
        int(round(float(point[2]))),
    )


def _fmt(pos):

    return f"[{int(round(pos[0]))} {int(round(pos[1]))} {int(round(pos[2]))}]"


def _dump(path, payload):

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent="\t")
        handle.write("\n")
