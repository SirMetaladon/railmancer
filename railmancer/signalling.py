"""Automatic Trakpak3 ABS for the signaled track network.

Signaled track is every trackhammer prop (logical visgroup 23, New Track)
plus handmade props in a Hammer visgroup named ``signaled``. Railmancer does
not create that group. Hidden track is already left out of the import.

Blocks are the pieces of that network between switches. A switch whose
third leg leaves the network is not a signal location: the two signaled
legs are one block, and the lever starts thrown when that through route is
the diverging leg. Every other switch keeps the legs apart.

A signal stands on the near side of the boundary it guards and faces the
approaching train. The block it protects is the one beyond that boundary,
switch included, the way a stop sign stands before an intersection. At a
toe, the top head is the straight leg and the lower head is the diverging
leg, and each head keeps its own aspect. At a heel, the main leg carries
the master and the other leg carries a slave that repeats it. A plain end
has an entrance signal facing trains coming in off the network and a lunar
signal facing trains about to leave it.

Aspects, in order: red when the block ahead is occupied; lunar when the
path leaves the network; yellow when the next signal is red or lunar;
flashing yellow when the next signal is yellow; otherwise green. The lever
is not an input. ``rx.mdl`` Color bodygroup 1 is off, red, flashing red,
lunar, yellow, flashing yellow, green, flashing green.

Nodes sit on the centerline. A straight stretch keeps only its ends. A
curve is sampled every radius/3, snapped to the 16-unit grid, and never
closer than 768.
"""

import json
import math
import os
import re

from railmancer import cfg, joincheck, lines, settings, tools, track, vmfparse, vmfpy

CURVE_SPACING_MIN = 768
LATERAL = 96
MAST_OUT = 64
HEAD_AHEAD = 16
CS_DISTANCE = 1024
MAST_DROP = 16
BRACKET_SINGLE_Z = 142
BRACKET_DOUBLE_Z = 144
HEAD_TOP_Z = 152
HEAD_LOWER_Z = 96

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


def curve_spacing(radius):

    snapped = _snap_component(float(radius) / 3.0)
    if snapped < CURVE_SPACING_MIN:
        return CURVE_SPACING_MIN
    return snapped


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
    root = data_directory(output_dir)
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

    absorbed, silent, thrown = _classify_switches(pieces)
    adj, bridges = _plain_adjacency(pieces, absorbed)
    chains = _walk_chains(pieces, adj, bridges)
    switch_at, silent_at = _switches_by_end(pieces, silent, set(absorbed))
    blocks = []
    for chain in chains:
        block = _block_from_chain(pieces, chain, switch_at, silent_at)
        if block:
            blocks.append(block)
    for block in blocks:
        _mark_direction(block)
    blocks.sort(key=lambda block: block["ends"][block["nb_end"]]["pos"])
    for number, block in enumerate(blocks, start=1):
        block["name"] = f"block_sq_{number}"
        block["number"] = number
        block["id"] = number - 1

    heads = []
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            heads.extend(_heads_at(pieces, blocks, block, end_index))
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
        "slaves": slaves,
        "paths": paths,
        "nodes": [_fmt(pos) for pos in node_list],
        "chains": chains_out,
        "switch_names": switch_names,
        "thrown_levers": thrown,
        "entities": _entities(blocks, signals, slaves),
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
        entities.append(
            {
                "classname": "prop_static",
                "mdl": MAST_MODEL,
                "pos": sample["mast"],
                "ang": (0, _angle(sample["yaw"]), 0),
                "skin": 0,
                "visgroup": vmfpy.VISGROUP_SIGNALS,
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
            }
        )
        for head in sorted(group, key=lambda item: -item["pos"][2]):
            entities.append(_head_entity(head))
    return entities


def _head_entity(head):

    yaw = _angle(head["yaw"])
    cs = head["cs_pos"]
    if head["kind"] == "slave":
        return {
            "classname": "tp3_signal_slave",
            "targetname": head["name"],
            "pos": head["pos"],
            "ang": (0, yaw, 0),
            "mdl": SIGNAL_MODEL,
            "skin": 0,
            "dn_powered": "2",
            "up_powered": "0",
            "visgroup": vmfpy.VISGROUP_SIGNALS,
        }
    entity = {
        "classname": "tp3_signal_master",
        "targetname": head["name"],
        "pos": head["pos"],
        "ang": (0, yaw, 0),
        "mdl": SIGNAL_MODEL,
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


def _heads_at(pieces, blocks, block, end_index):

    end = block["ends"][end_index]
    if end.get("silent"):
        return []
    if end.get("switch"):
        return _switch_heads(pieces, blocks, block, end_index)
    return [
        _protecting_head(block, end_index, block, end_index, False, "entrance"),
        _lunar_head(block, end_index),
    ]


def _switch_heads(pieces, blocks, block, end_index):

    end = block["ends"][end_index]
    switch_index, leg = end["switch"]
    switch = pieces[switch_index]
    if leg == 0:
        built = []
        for other, diverging in ((1, False), (2, True)):
            owner = _signaled_owner(pieces, switch["ends"][other])
            target = _block_of_owner(blocks, owner) if owner else None
            if target is None:
                built.append(_lunar_head(block, end_index, diverging=diverging, switch=switch, leg=leg))
            else:
                far_block, far_end = target
                built.append(
                    _protecting_head(
                        block,
                        end_index,
                        far_block,
                        far_end,
                        diverging,
                        "head",
                        switch=switch,
                        leg=leg,
                    )
                )
        return built
    owner = _signaled_owner(pieces, switch["ends"][0])
    target = _block_of_owner(blocks, owner) if owner else None
    if target is None:
        return [_lunar_head(block, end_index, switch=switch, leg=leg)]
    far_block, far_end = target
    return [
        _protecting_head(
            block,
            end_index,
            far_block,
            far_end,
            False,
            "heel",
            switch=switch,
            leg=leg,
        )
    ]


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


def _lunar_head(stand_block, stand_end, diverging=False, switch=None, leg=0):

    placed = _placement(stand_block, stand_end, HEAD_TOP_Z, switch, leg, "exit")
    return {
        "kind": "master",
        "role": "exit",
        "diverging": bool(diverging),
        "stand": (stand_block["id"], stand_end),
        "protect": None,
        "leg": leg,
        "path": {
            "speed": SPEED_RESTRICTED,
            "divergence": bool(diverging),
            "switchlist": {},
        },
        "slave_names": [],
        **placed,
    }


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
    rail_z = float(end["pos"][2])
    mast_xy = (
        end["pos"][0] + face[0] * MAST_OUT + lateral[0] * LATERAL,
        end["pos"][1] + face[1] * MAST_OUT + lateral[1] * LATERAL,
    )
    mast = (_snap_component(mast_xy[0]), _snap_component(mast_xy[1]), rail_z - MAST_DROP)
    head = (
        _snap_component(mast_xy[0] + face[0] * HEAD_AHEAD),
        _snap_component(mast_xy[1] + face[1] * HEAD_AHEAD),
        int(round(rail_z + head_z)),
    )
    bracket_z = rail_z + (BRACKET_DOUBLE_Z if role == "head" and leg == 0 else BRACKET_SINGLE_Z)
    # A toe with one head still uses the single bracket. The double bracket
    # is applied later, when two heads share the mast.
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
        "yaw": _angle(_yaw_facing(face)),
        "cs_pos": cs,
        "mast_key": mast_key,
        "face": face,
    }


def _name_heads(blocks, heads):

    by_protect = {}
    for head in heads:
        if head["role"] != "heel" or not head["protect"]:
            continue
        by_protect.setdefault(head["protect"], []).append(head)
    for group in by_protect.values():
        group.sort(key=lambda head: (head["leg"], head["stand"]))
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
        if head["kind"] == "slave":
            continue
        if head["role"] == "exit":
            head["name"] = _exit_name(blocks[head["stand"][0]], head["stand"][1])
        else:
            block_id, end_index = head["protect"]
            head["name"] = _entry_name(blocks[block_id], end_index)
    seen = {}
    for head in heads:
        if head["kind"] == "slave":
            continue
        count = seen.get(head["name"], 0)
        seen[head["name"]] = count + 1
        if count:
            head["name"] = f"{head['name']}_{count + 1}"
    for head in heads:
        if head["kind"] != "slave":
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
        if head["kind"] == "slave" or head["role"] == "exit" or not head["protect"]:
            continue
        block_id, entry_end = head["protect"]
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


def _classify_switches(pieces):

    absorbed = {}
    silent = set()
    thrown = set()
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        linked = []
        for leg in range(3):
            owner = _signaled_owner(pieces, piece["ends"][leg])
            if owner:
                linked.append((leg, owner))
        legs = {leg for leg, _owner in linked}
        if legs in ({0, 1}, {0, 2}):
            absorbed[index] = _bridge_links(piece, linked)
            if legs == {0, 2} and piece["lever"]:
                thrown.add(piece["lever"])
        elif len(legs) < 3:
            silent.add(index)
    return absorbed, silent, thrown


def _bridge_links(piece, linked):

    by_leg = {leg: owner for leg, owner in linked}
    other = 1 if 1 in by_leg else 2
    points, radius = _leg_polyline(piece, other)
    toe_owner = by_leg[0]
    far_owner = by_leg[other]
    return {
        toe_owner: (far_owner, {"points": points, "radius": radius}),
        far_owner: (toe_owner, {"points": list(reversed(points)), "radius": radius}),
    }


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


def _switches_by_end(pieces, silent, absorbed):

    found = {}
    quiet = {}
    for index, piece in enumerate(pieces):
        if not piece["switch"] or index in absorbed:
            continue
        target = quiet if index in silent else found
        for leg, key in enumerate(piece["ends"]):
            target.setdefault(key, []).append((index, leg))
    return found, quiet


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


def _block_from_chain(pieces, chain, switch_at, silent_at):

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
        _end_record(nodes[0], into_start, start_key, switch_at, silent_at, (first_index, first_enter)),
        _end_record(
            nodes[-1],
            into_finish,
            finish_key,
            switch_at,
            silent_at,
            (last_index, finish_which),
        ),
    ]
    return {"nodes": nodes, "polyline": polyline, "ends": ends}


def _extend(polyline, segments, points, radius):

    pts = list(points)
    if polyline and pts and _dist(polyline[-1], pts[0]) < 1.5:
        pts = pts[1:]
    if not pts:
        return
    polyline.extend(pts)
    segments.append((pts, radius))


def _end_record(pos, into, key, switch_at, silent_at, owner):

    hits = switch_at.get(key) or []
    quiet = silent_at.get(key) or []
    return {
        "pos": pos,
        "into": _unit(into) if _unit(into) != (0.0, 0.0) else (1.0, 0.0),
        "switch": hits[0] if hits else None,
        "silent": bool(quiet),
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

    flagged = []
    for points, radius in segments:
        if not points:
            continue
        if radius and radius > 0:
            picked = _nodes_along(points, curve_spacing(radius))
            sticky = True
        else:
            picked = [points[0], points[-1]]
            sticky = False
        if flagged and picked and _dist(flagged[-1][0], picked[0]) < 1.5:
            picked = picked[1:]
        for point in picked:
            flagged.append((point, sticky))
    snapped = []
    for point, sticky in flagged:
        grid = _snap_point(point)
        if snapped and grid == snapped[-1][0]:
            snapped[-1] = (grid, snapped[-1][1] or sticky)
            continue
        snapped.append((grid, sticky))
    if not snapped:
        snapped = [(_snap_point(segments[0][0][0]), True)]
    kept = [snapped[0]]
    for index in range(1, len(snapped) - 1):
        point, sticky = snapped[index]
        if sticky or not _nearly_collinear(kept[-1][0], point, snapped[index + 1][0]):
            kept.append(snapped[index])
    if len(snapped) > 1:
        kept.append(snapped[-1])
    return _ensure_two([point for point, _sticky in kept], direction)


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


def _yaw_facing(direction):

    tx, ty = _unit(direction)
    if tx == 0 and ty == 0:
        return 0.0
    return math.degrees(math.atan2(-ty, tx))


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

    return tuple(_snap_component(point[i]) for i in range(3))


def _fmt(pos):

    return f"[{int(pos[0])} {int(pos[1])} {int(pos[2])}]"


def _dump(path, payload):

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent="\t")
        handle.write("\n")
