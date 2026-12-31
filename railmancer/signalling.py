"""Automatic Trakpak3 signals for the signaled track network.

``signal_system`` in config selects the ruleset. ``boss`` is the default
homebrew Block Occupancy Signaling System; ``abs`` is an alias. ``snagroar``
(alias ``cror``) is TrakPak3 CROR speed signalling. Track graph, blocks,
placement, and lua writing stay shared.

Signaled track is every trackhammer prop (logical visgroup 23, New Track)
plus handmade props in a Hammer visgroup named ``signaled``. Trackhammer
writes signaled props into that visgroup, creating it when the input map
does not already have one. A generated parallel marked unsignaled stays
out of ``signaled``. A visgroup named ``interlocking`` is signaled too,
and each connected set of those pieces is one interlocking. Railmancer
does not create ``interlocking``. Hidden track is already left out of
the import.

One signal system covers every site: each signaled switch, and each joint
where signaled track meets unsignaled track. Sites joined by signaled
track shorter than ``interlock_span()`` are one interlocking, including a
single switch. A plain joint that stands alone is a zero-length
interlocking. Its two signals stand the plain-joint distance from the
joint and face away from each other. Nothing else is signaled. A
plain end of track with no dark track beyond has no signal.

In ``boss``, each head is its own master and keeps its own path. The
aligned route is the top head. Diverging routes step down a rung and
stagger left or right. A head that protects a block which merely ends
shows green. Lunar is the path into a feeler. An interlocking head
leaves its own switchlist empty, so every head on the mast stays lit
and shows that block or feeler. Its next signal is the one head at the
far end of that block. In ``snagroar``, every mast stacks three heads
16 units forward of the mast: the top is the master, the two below are
slaves, and each route is a path with a switchlist.

Aspects, in order: red when the block ahead is occupied; lunar when the
path leaves the network; yellow when the next signal is red or lunar;
flashing yellow when the next signal is yellow; otherwise green. The lever
is not an input. ``rx.mdl`` Color bodygroup 1 is off, red, flashing red,
lunar, yellow, flashing yellow, green, flashing green.

Nodes sit on the centerline at the railhead. The RSG mesh puts that
railhead 8 units below the prop origin, so node z is the origin grade
minus that constant. A straight keeps its ends. A curve is sampled so the
chord stays within ``signal_node_maximum_chord_deviation_from_rail``
(default 32) of the rail. XY snaps to the 16-unit grid; Z is the grade,
not that grid. The block hull is 96 wide, so 32 is still inside the scan.
Cab-signal points use that same railhead, on the approach spline.
"""

import json
import math
import os
import re
import time

from railmancer import cfg, joincheck, lines, settings, tools, track, vmfparse, vmfpy

# Half of hull_lw (96). A chord inside this still covers the rail center.
HULL_HALF_WIDTH = 48
NODE_CHORD_DEVIATION = 32
FEELER_LENGTH = 2000
HEAD_AHEAD = 16
CS_DISTANCE = 1024
RUNG_DROP = 56.0
HEAD_STEP = RUNG_DROP
ALIGN_DEG = 2.0
MIN_BLOCK_LENGTH = 1024.0
LEGS_SIDE_DISTANCE = 512.0
POINTS_SIDE_DISTANCE = 512.0
PLAIN_JOINT_DISTANCE = 64.0
MAST_LATERAL = 192.0
DWARF_LATERAL = 96.0
DWARF_VERTICAL = 10.0
CLEARANCE_MARGIN = 15.0
CLEARANCE_HEIGHT = 256.0
SEARCH_STEP = 64.0
SEARCH_BUDGET = 512.0
SPLIT_BLOCK_MILES = 0.6
SPLIT_SEARCH_MILES = 0.1
MAST_VERTICAL_OFFSET = 16.0
# Hull tops from the TrakPak mast models, relative to the model origin.
# The 24 ft stack is the seating reference: bracket 3 below the mast top,
# top head 8 above the bracket, heads 56 apart.
MAST_HULL_TOP_24FT = 307.0
MAST_HULL_TOP_18FT = 235.0
MAST_HULL_TOP_12FT = 163.0
BRACKET_ABOVE_GROUND_24FT = 320.0
HEAD_Z_FROM_GROUND_24FT = (328.0, 272.0, 216.0)
GROUND_BELOW_TRACK = -35.0
# Names the older tests still import. Placement uses the CROR distances.
MAST_CLEAR = MAST_LATERAL
DWARF_CLEAR = DWARF_LATERAL - CLEARANCE_MARGIN
MAST_OUT = PLAIN_JOINT_DISTANCE
HEAD_TOP_Z = HEAD_Z_FROM_GROUND_24FT[0] - (MAST_HULL_TOP_24FT - MAST_HULL_TOP_18FT)
HEAD_TOP = HEAD_TOP_Z
HEAD_STEP = 56.0
HULL_CLEAR = 16
DWARF_ALONG = 16.0
# Flat RSG straights and turnouts put their highest rail vertex at local
# z=-8. The prop origin is that far above the railhead.
RAILHEAD_BELOW_ORIGIN = 8
DWARF_MODEL = "models/trakpak3_us/signals/colorlight/dwarf_rx.mdl"

SPEED_FULL = 5
SPEED_MEDIUM = 3
SPEED_RESTRICTED = 1
SPEED_STOP = 0

ASPECT_GREEN = "Green"
ASPECT_FLASHING = "Flashing Yellow"
ASPECT_YELLOW = "Yellow"
ASPECT_LUNAR = "Lunar"
ASPECT_RED = "Red"

SIGNAL_MODEL = "models/trakpak3_us/signals/searchlight/searchlight.mdl"
SNAGROAR_DWARF_MODEL = "models/trakpak3_us/signals/searchlight/dwarf_searchlight_2x.mdl"
MAST_MODEL_18FT = "models/trakpak3_us/signals/generic/mast_type2_18ft.mdl"
MAST_MODEL_12FT = "models/trakpak3_us/signals/generic/mast_type2_12ft.mdl"
MAST_MODEL = MAST_MODEL_18FT
BRACKET_SINGLE = "models/trakpak3_us/signals/generic/bracket_1_single.mdl"
BRACKET_DOUBLE = "models/trakpak3_us/signals/generic/bracket_1_double.mdl"
BRACKET_TRIPLE = "models/trakpak3_us/signals/generic/bracket_1_triple.mdl"
BRACKET_TRIPLE_Z = 304.0
SYSTEM_NAME = "boss"
SIGNAL_TYPE = "rx"
DWARF_SIGNAL_TYPE = "dwarf_rx"
SNAGROAR_NAME = "snagroar"
# One master drives both lamps of dwarf_searchlight_2x. Bodygroup 1 is the
# bottom lamp and bodygroup 2 is the top lamp. The type is the two-head
# CROR mapping with lunar on the bottom lamp.
SNAGROAR_DWARF_TYPE = "sl_dwarf_2x"
_PLACED_SIGNAL_POINTS = []
_SIGNAL_ATTEMPTS = []
_ACTIVE_SYSTEM = None
# Color bodygroup, applied by Trakpak3 as SetBodygroup(1, n) because the
# exploded bg string is 1-indexed. Order is the rx.mdl Color submodels.
_BODY = {
    ASPECT_RED: "1",
    ASPECT_LUNAR: "3",
    ASPECT_YELLOW: "4",
    ASPECT_FLASHING: "5",
    ASPECT_GREEN: "6",
}
# dwarf_rx.mdl splits the color across two lenses. Bodygroup 1 is only the
# red lens (off=0, red=1; 3-7 are off). Bodygroup 2 is the other lens
# (0-2 off, lun=3, yel=4, yel_fl=5, grn=6, grn_fl=7). Trakpak3 splits the
# bg string on spaces into SetBodygroup(1, n1), SetBodygroup(2, n2).
_DWARF_BODY = {
    ASPECT_RED: "1 0",
    ASPECT_LUNAR: "0 3",
    ASPECT_YELLOW: "0 4",
    ASPECT_FLASHING: "0 5",
    ASPECT_GREEN: "0 6",
}

SIGNALED_VISGROUP_NAME = "signaled"
INTERLOCK_VISGROUP_NAME = "interlocking"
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

    return _setting("signal_feeler_length_onto_dark_track_beyond_mast", FEELER_LENGTH)


def min_block_length():

    return _setting(
        "signaled_stretch_shorter_than_this_is_one_interlocking", MIN_BLOCK_LENGTH
    )


def interlock_span():

    # A signaled stretch shorter than this is one interlocking.
    return min_block_length()


def legs_side_distance():

    return _setting(
        "cror_signal_distance_past_the_longest_switch_leg_when_placed_on_the_legs_side",
        LEGS_SIDE_DISTANCE,
    )


def points_side_distance():

    return _setting(
        "cror_signal_distance_from_switch_points_when_placed_on_the_points_side",
        POINTS_SIDE_DISTANCE,
    )


def plain_joint_distance():

    return _setting("cror_signal_distance_from_plain_joint", PLAIN_JOINT_DISTANCE)


def mast_lateral():

    return _setting("cror_signal_lateral_distance_from_track_centerline", MAST_LATERAL)


def dwarf_lateral():

    return _setting("cror_dwarf_lateral_distance_from_track_centerline", DWARF_LATERAL)


def dwarf_vertical():

    return _setting("cror_dwarf_vertical_offset_from_track_centerline", DWARF_VERTICAL)


def clearance_margin():

    return _setting("cror_signal_clearance_margin_of_error", CLEARANCE_MARGIN)


def clearance_height():

    return _setting(
        "cror_signal_clearance_maximum_height_difference_from_the_station_track",
        CLEARANCE_HEIGHT,
    )


def search_step():

    return max(_setting("cror_signal_search_step_along_track", SEARCH_STEP), 1.0)


def search_budget():

    return _setting(
        "cror_signal_search_distance_forward_along_track_before_giving_up",
        SEARCH_BUDGET,
    )


def cab_distance():

    return _setting("cror_cab_signal_distance_along_approach", CS_DISTANCE)


def mast_vertical_offset():

    return _setting("cror_mast_vertical_offset_from_ground", MAST_VERTICAL_OFFSET)


def split_block_miles():

    return _setting(
        "cror_longest_single_block_before_splitting_miles", SPLIT_BLOCK_MILES
    )


def split_search_miles():

    return _setting(
        "cror_split_signal_search_distance_either_side_of_even_split_miles",
        SPLIT_SEARCH_MILES,
    )


def _exit_standoff(mast_dist):

    # Nodes stop at the signal. The retreat is the mast's distance from
    # the portal, along the rail.
    return max(0.0, float(mast_dist))


def _setting(key, default):

    if not isinstance(cfg.CFG, dict) or key not in cfg.CFG or cfg.CFG.get(key) is None:
        return float(default)
    try:
        return max(0.0, float(cfg.CFG.get(key)))
    except (TypeError, ValueError):
        return float(default)


def chord_limit():

    key = "signal_node_maximum_chord_deviation_from_rail"
    if not isinstance(cfg.CFG, dict) or cfg.CFG.get(key) is None:
        return float(NODE_CHORD_DEVIATION)
    try:
        return max(1.0, float(cfg.CFG.get(key)))
    except (TypeError, ValueError):
        return float(NODE_CHORD_DEVIATION)


def enabled():

    if not isinstance(cfg.CFG, dict):
        return True
    return bool(cfg.CFG.get("abs_signalling_enabled", True))


def place_signal_attempt_frogs():

    key = "place_frog_markers_at_every_signal_placement_attempt"
    if not isinstance(cfg.CFG, dict) or key not in cfg.CFG or cfg.CFG.get(key) is None:
        return True
    value = cfg.CFG.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return True


def signal_system_name(name=None):
    """``boss`` (default) or ``snagroar``.

    ``abs`` is an alias for ``boss``. ``cror`` is an alias for ``snagroar``.
    """

    if name is None:
        if isinstance(cfg.CFG, dict):
            name = cfg.CFG.get("signal_system", SYSTEM_NAME)
        else:
            name = SYSTEM_NAME
    text = str(name or SYSTEM_NAME).strip().lower()
    if text in ("abs", SYSTEM_NAME):
        return SYSTEM_NAME
    if text in ("cror", SNAGROAR_NAME):
        return SNAGROAR_NAME
    return SYSTEM_NAME


def _is_snagroar(name=None):

    if name is None and _ACTIVE_SYSTEM:
        name = _ACTIVE_SYSTEM
    return signal_system_name(name) == SNAGROAR_NAME


def data_directory(output_dir=None):
    """Folder the three lua trees are written under.

    An explicit directory wins, then ``abs_data_dir`` from config or settings.
    An empty value writes the files next to the output VMF.
    """

    if output_dir:
        return output_dir
    configured = ""
    if isinstance(cfg.CFG, dict):
        configured = str(cfg.CFG.get("abs_data_dir") or "").strip()
    if configured:
        return configured
    return settings.get("vmf_output_dir")


def plan(props, library, signaled_ids=None, interlocking_ids=None, signal_system=None):
    """Blocks, signals, and paths for these props. Does not touch the VMF."""

    pieces = collect_pieces(
        props, library, signaled_ids or set(), interlocking_ids or set()
    )
    return compile_network(pieces, signal_system=signal_system)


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
    interlocking_ids = set()
    text = ""
    if vmfpy.base_map is not None and vmfpy.base_map.text:
        text = vmfpy.base_map.text
        signaled_ids = vmfparse.visgroup_ids_named(text, SIGNALED_VISGROUP_NAME)
        interlocking_ids = vmfparse.visgroup_ids_named(text, INTERLOCK_VISGROUP_NAME)
    result = plan(
        props,
        library,
        signaled_ids,
        interlocking_ids,
        signal_system=signal_system_name(),
    )
    if text and vmfpy.base_map is not None:
        vmfpy.base_map.consumed_spans.extend(signal_member_spans(text))
        vmfpy.base_map.consumed_spans.extend(signal_attempt_spans(text))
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
    tools.note(
        "ABS signalling: "
        f"{counts['blocks']} blocks, {counts['signals']} signals, "
        f"{counts['nodes']} nodes, {counts['paths']} paths."
    )
    _print_warnings(result.get("warnings") or [])
    _place_signal_attempt_frogs()
    problems = validate(result)
    for problem in problems:
        tools.warning(f"ABS signalling: {problem}")
    return result


def _print_warnings(warnings):

    # The dwarf fallback sentence is the same on every line. Print it once,
    # then one compact line per entrance so the station and head count stay.
    fallback = []
    other = []
    marker = "no clear mast or dwarf; placed a dwarf on the engineer's right at the start distance, "
    for warning in warnings:
        if marker in warning:
            fallback.append(warning)
        else:
            other.append(warning)
    for warning in other:
        tools.warning(warning)
    if not fallback:
        return
    items = []
    for warning in fallback:
        head, tail = warning.split(marker, 1)
        entrance = head.split("Interlocking entrance ", 1)[-1].rstrip(": ")
        items.append(f"entrance {entrance}, {tail}")
    tools.details(
        f"Dwarf fallbacks ({len(fallback)}): no clear mast or dwarf; "
        "placed a dwarf on the engineer's right at the start distance.",
        items,
    )


def _visgroup_member_spans(text, visgroup_name):
    """Entity spans already in the named visgroup, so a rerun replaces them."""

    ids = vmfparse.visgroup_ids_named(text, visgroup_name)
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


def signal_member_spans(text):
    """Entity spans already in the Signals visgroup, so a rerun replaces them."""

    return _visgroup_member_spans(text, vmfpy.SIGNALS_VISGROUP_NAME)


def signal_attempt_spans(text):
    """Entity spans already in the Signal Attempts visgroup."""

    return _visgroup_member_spans(text, vmfpy.SIGNAL_ATTEMPTS_VISGROUP_NAME)


def collect_pieces(props, library, signaled_ids, interlocking_ids=None):
    """Track props with the same endpoint keys the joint census uses.

    A switch is three keys: the point, the first (normal) leg, and the
    second (thrown) leg. A plain piece is two. Unsignaled plain pieces stay
    in the list so a switch can see that a leg leaves the signaled network.
    Props in the interlocking visgroup count as signaled.
    """

    pieces = []
    collecting = tools.progress("Collecting signal track", len(props))
    for index, prop in enumerate(props, 1):
        collecting(index)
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
        manual = _in_visgroups(prop, interlocking_ids or set())
        piece = _make_piece(
            prop, routes, plain, _is_signaled(prop, signaled_ids) or manual
        )
        if piece:
            piece["manual_interlock"] = manual
            pieces.append(piece)
    collecting.finish()
    return pieces


def compile_network(pieces, signal_system=None):
    """Cut signaled plain track at switches and build the TP3 tables."""

    global _ACTIVE_SYSTEM
    system = signal_system_name(signal_system)
    previous = _ACTIVE_SYSTEM
    _ACTIVE_SYSTEM = system
    try:
        return _compile_network(pieces, system)
    finally:
        _ACTIVE_SYSTEM = previous


def _compile_network(pieces, system):

    global _PLACED_SIGNAL_POINTS
    _PLACED_SIGNAL_POINTS = []
    _SIGNAL_ATTEMPTS.clear()
    layout = _layout_switches(pieces)
    adj = _plain_adjacency(pieces)
    chains = _walk_chains(pieces, adj)
    switch_at = _switches_by_end(pieces, layout)
    blocks = []
    for chain in chains:
        block = _block_from_chain(pieces, chain, switch_at)
        if block:
            blocks.append(block)
    blocks = _split_long_blocks(blocks)
    groups, internal = _build_interlockings(pieces, blocks)
    for group in groups:
        for index in group["switches"]:
            pieces[index]["interlocking"] = True
    blocks = [block for index, block in enumerate(blocks) if index not in internal]
    for block in blocks:
        _mark_direction(block)
    blocks.sort(key=lambda block: block["ends"][block["nb_end"]]["pos"])
    for number, block in enumerate(blocks, start=1):
        block["name"] = f"block_sq_{number}"
        block["number"] = number
        block["id"] = number - 1
    # Place every mast on the full approach, then pull the block or feeler
    # back past it. Doing the retreat first would move the guide the mast
    # measures from.
    feelers = []
    heads = []
    planting = tools.progress("Placing signals", len(groups))
    for index, group in enumerate(groups, 1):
        heads.extend(_signal_group(pieces, blocks, group, feelers))
        planting(index)
    planting.finish()
    heads.extend(_split_heads(blocks))
    _assign_head_counts(blocks, heads)
    warnings = _nudge_masts(pieces, heads)
    _retreat_exits(pieces, heads, feelers)
    used_feelers = {
        id(head["path"]["feeler"])
        for head in heads
        if head["path"].get("feeler") is not None
    }
    feelers = [
        feeler
        for feeler in feelers
        if id(feeler) in used_feelers and len(feeler.get("nodes") or []) >= 2
    ]
    _name_feelers(blocks, feelers)
    _bind_feelers(heads)
    blocks.extend(feelers)
    _invade_interlockings(pieces, blocks, groups)
    _name_heads(heads)
    _wire_next(blocks, heads)
    heads = _group_heads(heads, system)

    signals = {}
    paths = {}
    for head in heads:
        head["kind"] = "master"
        signals[head["name"]] = head
        paths[head["name"]] = list(head.get("paths") or [head["path"]])
    # Speeds and divergence flags are already chosen from the route.
    # A switch placed as _dv starts thrown the other way, so only the
    # pathconfig lever states swap.
    _swap_placed_diverging_switchlists(pieces, paths)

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
    switch_names = {
        piece["lever"] for piece in pieces if piece["switch"] and piece["lever"]
    }
    entities, brushes = _entities(blocks, signals, system)
    result = {
        "blocks": blocks,
        "signals": signals,
        "paths": paths,
        "nodes": [_fmt(pos) for pos in node_list],
        "chains": chains_out,
        "switch_names": switch_names,
        "thrown_levers": set(),
        "warnings": warnings,
        "entities": entities,
        "brushes": brushes,
        "signal_system": system,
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

    paths = output_paths(root, map_name, result.get("signal_system"))
    _dump(
        paths["nodes"], {"NodeList": result["nodes"], "NodeChainList": result["chains"]}
    )
    _dump(paths["paths"], _path_document(result["paths"]))
    _dump(paths["system"], signal_system(result.get("signal_system")))
    return paths


def output_paths(root, map_name, signal_system=None):

    base = os.path.join(root, "lua", "trakpak3")
    sysname = signal_system_name(signal_system)
    return {
        "nodes": os.path.join(base, "nodes", f"{map_name}.lua"),
        "paths": os.path.join(base, "pathconfig", f"{map_name}.lua"),
        "system": os.path.join(base, "signalsystems", map_name, f"{sysname}.lua"),
    }


def signal_system(name=None):
    """SigEdit graph plus the func_text Trakpak3 actually runs."""

    if _is_snagroar(name):
        return _snagroar_system()
    return _abs_system()


def _abs_system():

    return {
        "sysname": SYSTEM_NAME,
        "panels": {"nodes": _logic_graph()},
        "sigtypes": {
            SIGNAL_TYPE: _sigtype(_BODY),
            DWARF_SIGNAL_TYPE: _sigtype(_DWARF_BODY),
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
        icon = (
            "icon16/monitor_add.png" if kind == "THEN" else "icon16/monitor_delete.png"
        )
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


def _sigtype(body):

    return {
        "test": True,
        ASPECT_GREEN: _appearance(body[ASPECT_GREEN]),
        ASPECT_FLASHING: _appearance(body[ASPECT_FLASHING]),
        ASPECT_YELLOW: _appearance(body[ASPECT_YELLOW]),
        ASPECT_LUNAR: _appearance(body[ASPECT_LUNAR]),
        ASPECT_RED: _appearance(body[ASPECT_RED]),
    }


def _appearance(bodygroup):

    # bg2 and bg3 stay in the SigEdit schema. Every head is its own master,
    # so they repeat this head's color and do not drive another prop.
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


def _heads_appearance(bg1, bg2="1", bg3="1"):

    return {
        "cycle1": "",
        "skin1": "",
        "bg1": str(bg1),
        "skin2": "",
        "cycle3": "",
        "skin3": "",
        "bg2": str(bg2),
        "bg3": str(bg3),
        "cycle2": "",
    }


def _override_appearance(aspect_name):

    item = _heads_appearance("", "", "")
    item["override"] = aspect_name
    return item


# CROR aspects on a three-head colorlight. Restricting lunar moves to the
# numbered head on cl_high_l1 / l2 / l3.
_SNAGROAR_HIGH = {
    "278 Clear": (6, 1, 1),
    "279 Advance Approach": (5, 1, 1),
    "280 Approach Limited": (4, 7, 1),
    "281 Approach Medium": (4, 6, 1),
    "282 Approach Slow": (4, 4, 1),
    "283 Approach": (4, 1, 1),
    "284 Limited Clear": (1, 7, 1),
    "285 Limited Approach": (1, 5, 1),
    "286 Medium Clear": (1, 6, 1),
    "287 Medium Approach": (1, 4, 1),
    "288 Slow Clear": (1, 1, 6),
    "289 Slow Approach": (1, 1, 4),
    "290a Restricting": (2, 1, 1),
    "290b Grade Signal": (1, 1, 1),
    "291 Stop And Proceed": (1, 1, 1),
    "292 Stop": (1, 1, 1),
}
_SNAGROAR_DWARF = {
    "292 Stop": "1 1 1 1",
    "291 Stop And Proceed": "1 1 1 1",
    "290b Grade Signal": "1 1 1 1",
    "288 Slow Clear": "6 6 6 6",
    "289 Slow Approach": "4 4 4 4",
    "286 Medium Clear": "1 6 6 6",
    "287 Medium Approach": "1 4 4 4",
    "284 Limited Clear": "1 7 7 7",
    "285 Limited Approach": "1 5 5 5",
}
_SNAGROAR_DWARF_OVERRIDE = {
    "278 Clear": "284 Limited Clear",
    "279 Advance Approach": "284 Limited Clear",
    "280 Approach Limited": "284 Limited Clear",
    "281 Approach Medium": "286 Medium Clear",
    "282 Approach Slow": "288 Slow Clear",
    "283 Approach": "285 Limited Approach",
}


def _snagroar_high(restricting):

    types = {}
    for name, body in _SNAGROAR_HIGH.items():
        bg1, bg2, bg3 = restricting if name == "290a Restricting" else body
        types[name] = _heads_appearance(bg1, bg2, bg3)
    types["test"] = True
    return types


def _two_head_lamps(top, mid, bottom):

    # Two-head CROR: the lower lamp carries the middle indication when that
    # head is lit, otherwise the bottom indication.
    lower = mid if str(mid) not in ("0", "1", "") else bottom
    return top, lower


def _snagroar_searchlight_dwarf():

    # dwarf_searchlight_2x: bodygroup 1 is the bottom lamp, bodygroup 2 the
    # top. Aspects follow a two-head CROR mast with lunar on the bottom.
    types = {"test": True}
    for name, body in _SNAGROAR_HIGH.items():
        top, mid, bottom = body
        if name == "290a Restricting":
            top, bottom = 1, 3
            mid = 1
        top, lower = _two_head_lamps(top, mid, bottom)
        types[name] = _heads_appearance("%s %s" % (lower, top), "0", "0")
    return types


def _snagroar_dwarf(restricting):

    types = {"test": True}
    for name, body in _SNAGROAR_DWARF.items():
        types[name] = _heads_appearance(body, "0", "0")
    types["290a Restricting"] = _heads_appearance(restricting, "0", "0")
    for name, target in _SNAGROAR_DWARF_OVERRIDE.items():
        types[name] = _override_appearance(target)
    return types


def _snagroar_system():
    """TrakPak3 snagroar ruleset in the same JSON shape as boss.lua."""

    return {
        "sysname": SNAGROAR_NAME,
        "panels": {"nodes": {}},
        "sigtypes": {
            "cl_high": _snagroar_high((2, 1, 1)),
            "cl_high_l1": _snagroar_high((3, 1, 1)),
            "cl_high_l2": _snagroar_high((1, 3, 1)),
            "cl_high_l3": _snagroar_high((1, 1, 3)),
            "cl_dwarf": _snagroar_dwarf("2 2 2 2"),
            "cl_dwarf_l": _snagroar_dwarf("3 3 3 3"),
            SNAGROAR_DWARF_TYPE: _snagroar_searchlight_dwarf(),
        },
        "tags": {
            "restricted": True,
            "slow": True,
            "grade": True,
            "limited": True,
            "abs": True,
            "medium": True,
            "permissive": True,
        },
        "func_text": _snagroar_func_text(),
        "rules": [
            {
                "name": "292 Stop",
                "speed": "STOP/DANGER",
                "description": "Stop.",
                "color": "Red",
            },
            {
                "name": "291 Stop And Proceed",
                "speed": "RESTRICTED",
                "description": "Stop, then proceed at restricted speed.",
                "color": "Red",
            },
            {
                "name": "290b Grade Signal",
                "speed": "RESTRICTED",
                "description": "Grade signal.",
                "color": "Red",
            },
            {
                "name": "290a Restricting",
                "speed": "RESTRICTED",
                "description": "Proceed at restricted speed.",
                "color": "Lunar White",
            },
            {
                "name": "289 Slow Approach",
                "speed": "SLOW",
                "description": "Proceed at slow speed prepared to stop at the next signal.",
                "color": "Amber",
            },
            {
                "name": "288 Slow Clear",
                "speed": "SLOW",
                "description": "Proceed at slow speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "287 Medium Approach",
                "speed": "MEDIUM",
                "description": "Proceed at medium speed prepared to stop at the next signal.",
                "color": "Amber",
            },
            {
                "name": "286 Medium Clear",
                "speed": "MEDIUM",
                "description": "Proceed at medium speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "285 Limited Approach",
                "speed": "LIMITED",
                "description": "Proceed at limited speed prepared to stop at the next signal.",
                "color": "Amber",
            },
            {
                "name": "284 Limited Clear",
                "speed": "LIMITED",
                "description": "Proceed at limited speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "283 Approach",
                "speed": "FULL",
                "description": "Proceed prepared to stop at the next signal.",
                "color": "Amber",
            },
            {
                "name": "282 Approach Slow",
                "speed": "FULL",
                "description": "Proceed prepared to pass the next signal at slow speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "281 Approach Medium",
                "speed": "FULL",
                "description": "Proceed prepared to pass the next signal at medium speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "280 Approach Limited",
                "speed": "FULL",
                "description": "Proceed prepared to pass the next signal at limited speed.",
                "color": "Yellow-Green",
            },
            {
                "name": "279 Advance Approach",
                "speed": "FULL",
                "description": "Next signal is Approach. Proceed.",
                "color": "Green",
            },
            {
                "name": "278 Clear",
                "speed": "FULL",
                "description": "Proceed.",
                "color": "Green",
            },
        ],
    }


def _snagroar_func_text():

    # tp3_signal_master remaps Hammer CTC Allow (2) to 1 and Force (3) to 2
    # before this function runs. CTC == 2 is Force. CTC == 0 is Hold.
    return (
        "function(OCCUPIED, DIVERGING, SPEED, NEXTASPECT, NEXTSPEED, TAGS, CTC, NEXTDIV)\n"
        "\tif ( CTC == 2 ) then\n"
        '\t\treturn "290a Restricting"\n'
        "\telse\n"
        "\t\tif ( CTC == 0 ) then\n"
        '\t\t\treturn "292 Stop"\n'
        "\t\telse\n"
        "\t\t\tif ( OCCUPIED ) or ( SPEED == 0 ) then\n"
        "\t\t\t\tif ( TAGS.grade ) then\n"
        '\t\t\t\t\treturn "290b Grade Signal"\n'
        "\t\t\t\telseif ( TAGS.abs ) or ( TAGS.permissive ) then\n"
        '\t\t\t\t\treturn "291 Stop And Proceed"\n'
        "\t\t\t\telse\n"
        '\t\t\t\t\treturn "292 Stop"\n'
        "\t\t\t\tend\n"
        "\t\t\telseif ( SPEED == 1 ) or ( TAGS.restricted ) then\n"
        '\t\t\t\treturn "290a Restricting"\n'
        "\t\t\telseif ( SPEED == 2 ) or ( TAGS.slow ) then\n"
        "\t\t\t\tif ( NEXTSPEED < 2 ) then\n"
        '\t\t\t\t\treturn "289 Slow Approach"\n'
        "\t\t\t\telse\n"
        '\t\t\t\t\treturn "288 Slow Clear"\n'
        "\t\t\t\tend\n"
        "\t\t\telseif ( SPEED == 3 ) or ( TAGS.medium ) then\n"
        "\t\t\t\tif ( NEXTSPEED < 2 ) then\n"
        '\t\t\t\t\treturn "287 Medium Approach"\n'
        "\t\t\t\telseif ( NEXTSPEED == 2 ) then\n"
        '\t\t\t\t\treturn "288 Slow Clear"\n'
        "\t\t\t\telse\n"
        '\t\t\t\t\treturn "286 Medium Clear"\n'
        "\t\t\t\tend\n"
        "\t\t\telseif ( SPEED == 4 ) or ( TAGS.limited ) then\n"
        "\t\t\t\tif ( NEXTSPEED < 2 ) then\n"
        '\t\t\t\t\treturn "285 Limited Approach"\n'
        "\t\t\t\telseif ( NEXTSPEED == 2 ) then\n"
        '\t\t\t\t\treturn "288 Slow Clear"\n'
        "\t\t\t\telseif ( NEXTSPEED == 3 ) then\n"
        '\t\t\t\t\treturn "286 Medium Clear"\n'
        "\t\t\t\telse\n"
        '\t\t\t\t\treturn "284 Limited Clear"\n'
        "\t\t\t\tend\n"
        "\t\t\telseif ( NEXTSPEED < 2 ) then\n"
        '\t\t\t\treturn "283 Approach"\n'
        "\t\t\telseif ( NEXTSPEED == 2 ) then\n"
        '\t\t\t\treturn "282 Approach Slow"\n'
        "\t\t\telseif ( NEXTSPEED == 3 ) then\n"
        '\t\t\t\treturn "281 Approach Medium"\n'
        "\t\t\telseif ( NEXTSPEED == 4 ) then\n"
        '\t\t\t\treturn "280 Approach Limited"\n'
        '\t\t\telseif ( NEXTASPECT == "283 Approach" ) then\n'
        '\t\t\t\treturn "279 Advance Approach"\n'
        "\t\t\telse\n"
        '\t\t\t\treturn "278 Clear"\n'
        "\t\t\tend\n"
        "\t\tend\n"
        "\tend\n"
        "end"
    )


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


def _entities(blocks, signals, system=None):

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
    ordered = list(signals.values())
    for head in ordered:
        key = head["mast_key"]
        masts.setdefault(key, []).append(head)
    for key in sorted(masts, key=lambda item: (item[0], item[1], item[2])):
        _append_interlocking_entities(
            entities, brushes, masts[key], ("mast", key), system
        )
    return entities, brushes


def _signal_bodygroups(model):

    # Searchlight bodygroup 1 is the lamp. "0" is the dark default and keeps
    # TrakPak from calling SetBodygroup with nil. The two-lamp dwarf uses
    # both lamp bodygroups. Colorlights still take "0 1": color off, and the
    # old Vader-guard bodygroup on.
    text = str(model or "")
    if "dwarf_searchlight_2x" in text:
        return "0 0"
    if "searchlight" in text:
        return "0"
    return "0 1"


def _head_entity(head):

    yaw = _angle(head["yaw"])
    cs = head["cs_pos"]
    model = head.get("mdl") or SIGNAL_MODEL
    entity = {
        "classname": "tp3_signal_master",
        "targetname": head["name"],
        "pos": head["pos"],
        "ang": (0, yaw, 0),
        "mdl": model,
        "skin": 0,
        "bodygroups": _signal_bodygroups(model),
        "sysname": head.get("sysname") or SYSTEM_NAME,
        "sigtype": head.get("sigtype")
        or (DWARF_SIGNAL_TYPE if head.get("dwarf") else SIGNAL_TYPE),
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
    if head.get("tags"):
        entity["tags"] = head["tags"]
    slaves = head.get("slaves") or []
    if slaves:
        entity["slave_1"] = slaves[0]["name"]
    if len(slaves) > 1:
        entity["slave_2"] = slaves[1]["name"]
    return entity


def _slave_entity(slave, group_key):

    return {
        "classname": "tp3_signal_slave",
        "targetname": slave["name"],
        "pos": slave["pos"],
        "ang": (0, _angle(slave["yaw"]), 0),
        "mdl": SIGNAL_MODEL,
        "skin": 0,
        "bodygroups": _signal_bodygroups(SIGNAL_MODEL),
        "visgroup": vmfpy.VISGROUP_SIGNALS,
        "group_key": group_key,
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
            kept_flags.append(
                bool(flags[index - 1]) if index - 1 < len(flags) else False
            )
        kept.append(ident)
    if len(kept) < 2 and kept:
        kept.append(kept[0])
        kept_flags.append(False)
    return kept, kept_flags


def _name_heads(heads):

    seen = {}
    for head in heads:
        if not head.get("name"):
            head["name"] = "sig_%s" % head.get("ordinal", 0)
        count = seen.get(head["name"], 0)
        seen[head["name"]] = count + 1
        if count:
            head["name"] = "%s_%s" % (head["name"], count + 1)


def _wire_next(blocks, heads):

    # One next signal: the head at the far end of this block that faces
    # back into it. The path switchlist stays empty.
    by_stand = {}
    for head in heads:
        stand = head.get("stand")
        if isinstance(stand, tuple) and len(stand) == 2 and isinstance(stand[0], int):
            by_stand.setdefault(stand, []).append(head)
    named = {block["name"]: block for block in blocks if block.get("name")}
    for head in heads:
        block = named.get(head["path"].get("block"))
        enter = head.get("enter_end")
        if block is None or block.get("feeler") or enter is None:
            continue
        other = 1 - enter
        into = block["ends"][other]["into"]
        for candidate in by_stand.get((block["id"], other), []):
            if _dot(candidate.get("face") or (0.0, 0.0), into) > 0.5:
                head["path"]["nextsignal"] = candidate["name"]
                break


def _plain_joint(head):

    entrance = head.get("entrance")
    return isinstance(entrance, tuple) and entrance and entrance[0] == "jn"


def _snagroar_path(head):

    path = dict(head["path"])
    switches = dict(head.get("route_switches") or {})
    diverging = bool(head.get("diverging"))
    path["switchlist"] = switches
    path["divergence"] = diverging
    if path.get("speed") == SPEED_RESTRICTED:
        path["speed"] = SPEED_RESTRICTED
    elif diverging or any(switches.values()):
        path["speed"] = SPEED_MEDIUM
    else:
        path["speed"] = SPEED_FULL
    return path


def _head_count_of(master):

    count = int(master.get("head_count") or 3)
    return min(max(count, 1), 3)


def _bracket_model(count):

    if count >= 3:
        return BRACKET_TRIPLE
    if count == 2:
        return BRACKET_DOUBLE
    return BRACKET_SINGLE


def _mast_drop(count):

    # Three-head masts use the 18 ft model. One and two heads use 12 ft.
    # Drop the 24 ft stack by the hull-top difference so the bracket and
    # heads keep the same seat on the shorter mast.
    if int(count) >= 3:
        return MAST_HULL_TOP_24FT - MAST_HULL_TOP_18FT
    return MAST_HULL_TOP_24FT - MAST_HULL_TOP_12FT


def _mast_model(count):

    if int(count) >= 3:
        return MAST_MODEL_18FT
    return MAST_MODEL_12FT


def _stack_heights(count):

    drop = _mast_drop(count)
    heads = tuple(height - drop for height in HEAD_Z_FROM_GROUND_24FT)
    return heads, BRACKET_ABOVE_GROUND_24FT - drop


def _sigtype_for_heads(count):

    if count >= 3:
        return "cl_high_l3"
    if count == 2:
        return "cl_high_l2"
    return "cl_high_l1"


def _center_snagroar_stack(master):

    # Heads sit HEAD_AHEAD forward. Heights are the VMF stack, shifted with
    # the mast when cror_mast_vertical_offset_from_ground moves.
    mast = master.get("mast") or master["pos"]
    yaw = master["yaw"]
    master["mast"] = mast
    count = _head_count_of(master)
    shift = float(mast[2]) - MAST_VERTICAL_OFFSET
    head_heights, bracket_z = _stack_heights(count)
    stack = []
    slaves = []
    for slot in range(count):
        z = head_heights[slot] + shift
        pose = master if slot == 0 else {"yaw": yaw, "mast": mast}
        pose["slot"] = slot
        pose["head_offset"] = (float(HEAD_AHEAD), 0.0)
        pose["yaw"] = yaw
        pose["mast"] = mast
        pose["pos"] = (mast[0], mast[1], z)
        pose["bracket"] = None
        pose["bracket_yaw"] = yaw
        if slot:
            pose["name"] = "%s_s%s" % (master["name"], slot)
            slaves.append(pose)
        _seat_head(pose)
        stack.append(pose)
    master["slaves"] = slaves
    master["stack"] = stack
    master["sigtype"] = _sigtype_for_heads(count)
    master["head_count"] = count
    master["bracket"] = (mast[0], mast[1], bracket_z + shift)
    master["bracket_model"] = _bracket_model(count)
    master["bracket_yaw"] = yaw
    master["mast_model"] = _mast_model(count)


def _group_heads(heads, system):

    # boss keeps one master per head. snagroar keeps one master per mast
    # and always stacks three heads 16 units forward, the lower two as slaves.
    if system != SNAGROAR_NAME:
        return heads
    by_mast = {}
    order = []
    for head in heads:
        key = head["mast_key"]
        if key not in by_mast:
            order.append(key)
            by_mast[key] = []
        by_mast[key].append(head)
    rename = {}
    masters = []
    for key in order:
        ordered = sorted(
            by_mast[key],
            key=lambda item: (-float(item["pos"][2]), item.get("ordinal") or 0),
        )
        master = ordered[0]
        dwarf = bool(master.get("dwarf"))
        paths = [_snagroar_path(item) for item in ordered]
        master["paths"] = paths
        master["path"] = paths[0]
        master["sysname"] = SNAGROAR_NAME
        for item in ordered:
            rename[item["name"]] = master["name"]
        if dwarf:
            master["sigtype"] = SNAGROAR_DWARF_TYPE
            master["mdl"] = SNAGROAR_DWARF_MODEL
            master["slaves"] = []
            master["stack"] = []
            master["head_offset"] = (0.0, 0.0)
            master["pos"] = (
                master["mast"][0],
                master["mast"][1],
                master["mast"][2],
            )
            if master.get("intermediate"):
                master["tags"] = "abs"
            _seat_head(master)
        else:
            master["mdl"] = SIGNAL_MODEL
            if _plain_joint(master) or master.get("intermediate"):
                master["tags"] = "abs"
            _center_snagroar_stack(master)
        masters.append(master)
    for master in masters:
        for path in master["paths"]:
            nxt = path.get("nextsignal")
            if nxt in rename:
                path["nextsignal"] = rename[nxt]
        nxt = master["path"].get("nextsignal")
        if nxt in rename:
            master["path"]["nextsignal"] = rename[nxt]
    return masters


def _trim_segments(segments, distance, from_end):

    # Trim the combined polyline. _extend drops the shared joint, so a
    # following straight is stored as one point and its length lives in the
    # gap. Trimming each segment on its own never sees that gap and deletes
    # the run.
    points = _segments_polyline(segments)
    if len(points) < 2:
        return []
    if from_end:
        points = list(reversed(points))
    trimmed, _used = _drop_prefix(points, distance)
    if from_end:
        trimmed = list(reversed(trimmed))
    if len(trimmed) < 2:
        return []
    return [(trimmed, 0)]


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
    return _shell_feeler(feelers, ("end", end["key"]))


def _feeler_for_leg(pieces, switch, index, leg, feelers):

    del switch
    if feeler_length() <= 0:
        return None
    return _shell_feeler(feelers, ("leg", index, leg))


def _shell_feeler(feelers, key):

    # Nodes wait until the mast is placed. The standoff is the mast's
    # distance plus the hull clearance, and the 2,000 starts after that.
    for feeler in feelers:
        if feeler.get("feeler_key") == key:
            return feeler
    feeler = {
        "feeler": True,
        "feeler_key": key,
        "nodes": [],
        "skips": [],
        "ends": [{"pos": (0.0, 0.0, 0.0), "into": (1.0, 0.0)}],
        "nb_end": 0,
    }
    feelers.append(feeler)
    return feeler


def _fill_feeler(pieces, feeler, standoff):

    key = feeler["feeler_key"]
    if key[0] == "leg":
        _kind, index, leg = key
        switch = pieces[index]
        nodes, skips = _walk_dark(
            pieces,
            switch["ends"][leg],
            None,
            feeler_length(),
            {id(switch)},
            inset=standoff,
            fresh=True,
        )
    else:
        _kind, end_key = key
        nodes, skips = _walk_dark(
            pieces, end_key, None, feeler_length(), set(), inset=standoff, fresh=True
        )
    cleaned, flags = _collapse_walk(nodes, skips)
    if len(cleaned) < 2:
        feeler["nodes"] = []
        feeler["skips"] = []
        return
    feeler["nodes"] = cleaned
    feeler["skips"] = flags
    feeler["ends"] = [{"pos": cleaned[0], "into": (1.0, 0.0)}]


def _collapse_walk(nodes, skips):

    cleaned = []
    flags = []
    count = len(nodes)
    for index, point in enumerate(nodes):
        # These points were already dropped to the railhead. Snapping again
        # would take another 8 units off.
        grid = (
            _snap_component(point[0]),
            _snap_component(point[1]),
            int(round(float(point[2]))),
        )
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


def _consume_inset(points, inset):

    # Drop the standoff off the front of this polyline. None means the
    # piece ended first and the leftover inset still has to be walked.
    if not points or inset <= 1:
        return points, 0.0, False
    length = _polyline_length(points)
    if length <= inset + 1e-6:
        return None, max(0.0, inset - length), False
    trimmed, _used = _drop_prefix(points, inset)
    if len(trimmed) < 2:
        return None, 0.0, False
    return trimmed, 0.0, True


def _walk_dark(pieces, key, origin, budget, seen, inset=0.0, fresh=False):

    # ``inset`` is consumed before ``budget`` starts, and only from the
    # portal. Later pieces are not inset again. ``fresh`` keeps the first
    # node when nothing has been emitted yet. ``seen`` stops cycles; each
    # switch leg gets its own copy so a rejoin does not end the sibling.
    del origin
    if budget <= 1 and inset <= 1:
        return [], []
    plains, switches = _dark_at(pieces, key, seen)
    if len(plains) == 1 and not switches:
        piece, which = plains[0]
        seen.add(id(piece))
        points = list(_centerline(piece))
        if which == 1:
            points = list(reversed(points))
        points, inset, opened = _consume_inset(points, inset)
        far_key = piece["ends"][1 - which]
        if points is None:
            return _walk_dark(pieces, far_key, None, budget, seen, inset, fresh)
        clipped, used = _prefix(points, budget)
        nodes = _sample_nodes(clipped)
        if nodes and not (fresh or opened):
            nodes = nodes[1:]
        more, more_skips = _walk_dark(
            pieces, far_key, None, budget - used, seen, 0.0, False
        )
        return _cat_walk(nodes, more, more_skips)
    if switches:
        # A signaled switch is an interlocking. Feeler nodes never land on
        # one. Unsignaled switches still do.
        open_switches = [item for item in switches if not item[0]["signaled"]]
        if not open_switches:
            return [], []
        switch, arrived = open_switches[0]
        seen.add(id(switch))
        return _branch_switch(
            pieces,
            switch,
            arrived,
            budget,
            seen,
            beyond=True,
            inset=inset,
            fresh=fresh,
        )
    return [], []


def _branch_switch(
    pieces, switch, arrived_leg, budget, seen, beyond, inset=0.0, fresh=False
):

    # Arriving on a leg: keep going out the tail. The other leg is the one
    # that runs back to the main, and taking it folds the feeler onto track
    # the walk already left. Arriving at the tail still opens both legs.
    if arrived_leg in (1, 2):
        return _through_tail(
            pieces, switch, arrived_leg, budget, seen, beyond, inset, fresh
        )
    base = _snap_point(switch["positions"][0])
    legs = []
    for leg in (1, 2):
        if budget <= 1 and inset <= 1:
            legs.append(([], []))
            continue
        # A copy, so this leg's pieces do not hide the other leg's rejoin.
        leg_seen = set(seen)
        points = _leg_polyline(switch, leg)[0]
        points, leg_inset, opened = _consume_inset(points, inset)
        if points is None:
            extra, extra_skips = ([], [])
            if beyond:
                extra, extra_skips = _walk_dark(
                    pieces,
                    switch["ends"][leg],
                    None,
                    budget,
                    leg_seen,
                    leg_inset,
                    fresh,
                )
            legs.append((extra, extra_skips))
            continue
        route_len = _polyline_length(points)
        limit = budget if beyond else max(route_len, budget)
        clipped, used = _prefix(points, limit)
        nodes = _sample_nodes(clipped)
        if nodes and not opened:
            nodes = nodes[1:]
        extra = []
        extra_skips = []
        if beyond and budget - used > 1 and used + 1 >= route_len:
            extra, extra_skips = _walk_dark(
                pieces, switch["ends"][leg], None, budget - used, leg_seen, 0.0, False
            )
        legs.append(_cat_walk(nodes, extra, extra_skips))
    if inset > 1:
        return _skip_join(legs)
    return _points_skip_tree(base, legs)


def _through_tail(
    pieces, switch, arrived_leg, budget, seen, beyond, inset=0.0, fresh=False
):

    points = _leg_polyline(switch, arrived_leg)[0]
    points = list(reversed(points))
    points, inset, opened = _consume_inset(points, inset)
    if points is None:
        if not beyond:
            return [], []
        return _walk_dark(pieces, switch["ends"][0], None, budget, seen, inset, fresh)
    route_len = _polyline_length(points)
    limit = budget if beyond else max(route_len, budget)
    clipped, used = _prefix(points, limit)
    nodes = _sample_nodes(clipped)
    if nodes and not (fresh or opened):
        nodes = nodes[1:]
    extra = []
    extra_skips = []
    if beyond and budget - used > 1 and used + 1 >= route_len:
        extra, extra_skips = _walk_dark(
            pieces, switch["ends"][0], None, budget - used, seen, 0.0, False
        )
    return _cat_walk(nodes, extra, extra_skips)


def _skip_join(legs):

    # The points themselves sit inside the standoff, so the branches do not share
    # a node. A skip edge jumps from one branch to the next.
    present = [(body, flags) for body, flags in legs if body]
    if not present:
        return [], []
    if len(present) == 1:
        return present[0]
    points = []
    skips = []
    for index, (body, flags) in enumerate(present):
        if points:
            skips.append(True)
        points.extend(body)
        for step in range(1, len(body)):
            skips.append(bool(flags[step]) if step < len(flags) else False)
    return points, skips


def _points_skip_tree(base, legs):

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


def _sample_nodes(points):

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


def _layout_switches(pieces):
    """Switches with two or three signaled legs get the full mast set.

    One leg off the network is still that set. Stock switch direction
    stays as laid.
    """

    layout = set()
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        legs = set()
        for leg in range(3):
            if _signaled_owner(pieces, piece["ends"][leg]):
                legs.add(leg)
        if len(legs) >= 2:
            layout.add(index)
    return layout


def _piece_lines(piece):

    # encode_lines grouped each prop's routes, in the order they were written.
    prop = piece.get("prop")
    found = lines.lines_by_owner.get(id(prop)) if prop is not None else None
    if not found:
        raise RuntimeError("track piece has no shared centerline")
    return found


def _leg_polyline(piece, leg):

    # One Bezier per switch route, so the leg is that owner's sample.
    # The radius is still returned for the callers that unpack it. The node
    # pass ignores the value, and lines does not store it.
    route = piece["routes"][leg - 1]
    cached = _piece_lines(piece)
    if leg > len(cached):
        raise RuntimeError("switch leg has no shared centerline")
    return list(cached[leg - 1]), _route_radius(piece.get("model") or "", route)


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


def _switches_by_end(pieces, layout):

    found = {}
    for index, piece in enumerate(pieces):
        if not piece["switch"]:
            continue
        for leg, key in enumerate(piece["ends"]):
            found.setdefault(key, []).append((index, leg, index in layout))
    return found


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


def _block_from_chain(pieces, chain, switch_at):

    segments = []
    polyline = []
    for piece_index, enter in chain:
        pts = _centerline(pieces[piece_index])
        if enter == 1:
            pts = list(reversed(pts))
        _extend(polyline, segments, pts, pieces[piece_index]["radius"])
    if len(polyline) < 2:
        return None
    first_index, first_enter = chain[0]
    last_index, last_enter = chain[-1]
    finish_which = 1 - last_enter
    into_start = pieces[first_index]["outward"][first_enter]
    into_finish = pieces[last_index]["outward"][finish_which]
    nodes = _chain_nodes(segments, into_start)
    start_key = pieces[first_index]["ends"][first_enter]
    finish_key = pieces[last_index]["ends"][finish_which]
    ends = [
        _end_record(
            nodes[0], into_start, start_key, switch_at, (first_index, first_enter)
        ),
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
        "pieces": [index for index, _enter in chain],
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

    # The encoded sample for this piece. The same points are in the track tree.
    return list(_piece_lines(piece)[0])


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


def _placed_as_diverging(model):
    """True when the VMF left this switch on its _dv model.

    TrakPak starts every lever at state false and leaves the model as
    placed. For _mn, false is the main leg. For _dv, false is the
    diverging leg, because throwing the lever swaps the model to _mn.
    """

    name = str(model or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.endswith("_dv.mdl")


def _swap_placed_diverging_switchlists(pieces, paths):
    """Invert pathconfig lever states for switches placed as _dv."""

    levers = {
        piece["lever"]
        for piece in pieces
        if piece.get("switch")
        and piece.get("lever")
        and _placed_as_diverging(piece.get("model"))
    }
    if not levers:
        return
    seen = set()
    for signal_paths in paths.values():
        for path in signal_paths:
            switchlist = path.get("switchlist")
            if not isinstance(switchlist, dict):
                continue
            ident = id(switchlist)
            if ident in seen:
                continue
            seen.add(ident)
            for lever in levers:
                if lever in switchlist:
                    switchlist[lever] = not bool(switchlist[lever])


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
        for part in (
            "/arcs/",
            "/straights/",
            "/banked/",
            "/switches/",
            "/bends/",
            "/trackends/",
        )
    ):
        if "/" in model:
            return None
    try:
        return track.process_file(model)
    except (IndexError, ValueError, ZeroDivisionError):
        return None


def _routes_of(data):

    if isinstance(data, list):
        if len(data) >= 2 and all(
            isinstance(item, dict) and "Move" in item for item in data[:2]
        ):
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


def _in_visgroups(prop, ids):

    if not ids:
        return False
    have = {str(item) for item in (prop.get("visgroups") or [])}
    if prop.get("visgroup") not in (None, ""):
        have.add(str(prop["visgroup"]))
    return bool(have & {str(item) for item in ids})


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


def _route_owner(piece, route_index):

    # Both legs of a switch share the prop. A nearby sample of either leg
    # pulls the whole piece into the clearance check.
    del route_index
    prop = piece.get("prop")
    if prop is None:
        return None
    return id(prop)


def _track_segments(pieces):

    segments = []
    owners = []
    for piece in pieces:
        if piece["switch"]:
            for leg in (1, 2):
                segments.append(_leg_polyline(piece, leg)[0])
                owners.append(_route_owner(piece, leg - 1))
        else:
            segments.append(_centerline(piece))
            owners.append(_route_owner(piece, 0))
    return segments, owners


def _segments_near(point, segments, owners, limit):

    # Samples of one Bezier are at most about two poll steps apart, so a
    # point within ``limit`` of the polyline is inside limit + one poll
    # step of some sample. A keep or a reject does not change. A clearance
    # figure can miss a gap wider than that radius.
    if owners is None or limit is None:
        return segments
    spacing = float(cfg.get("line_maximum_poll_point_distance"))
    near = lines.tracks_near(point, float(limit) + spacing)
    chosen = []
    for segment, owner in zip(segments, owners):
        if owner is None or owner in near:
            chosen.append(segment)
    if len(owners) < len(segments):
        chosen.extend(segments[len(owners) :])
    return chosen


def _end_links(pieces):

    found = {}
    for index, piece in enumerate(pieces):
        for leg, key in enumerate(piece["ends"]):
            found.setdefault(key, []).append((index, leg))
    return found


def _outward_port(piece, leg):

    # Direction leaving the switch through this port, away from the frog.
    if not piece["switch"]:
        return _unit(piece["outward"][leg])
    if leg == 0:
        points = piece["positions"][0]
        main = piece["positions"][1]
        away = _unit((points[0] - main[0], points[1] - main[1]))
        return away if away != (0.0, 0.0) else (-1.0, 0.0)
    route = piece["routes"][leg - 1]
    end = route.get("EndDirection") or route.get("StartDirection") or "0fw"
    heading = _heading(end, piece["yaw"])
    points = piece["positions"][0]
    far = piece["positions"][leg]
    chord = (far[0] - points[0], far[1] - points[1])
    if heading == (0.0, 0.0) or _dot(heading, chord) < 0:
        flipped = _neg(heading) if heading != (0.0, 0.0) else _unit(chord)
        heading = flipped if flipped != (0.0, 0.0) else (1.0, 0.0)
    return heading


def _build_interlockings(pieces, blocks):

    # Sites are signaled switches and plain joints where signaled track
    # meets unsignaled track. Track shorter than interlock_span() merges
    # the sites it joins. A visgroup named interlocking forces its whole
    # connected set, plus any site it touches, into one plant.
    span = interlock_span()
    parent = {}

    def find(item):
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left, right):
        ra, rb = find(left), find(right)
        if ra != rb:
            parent[rb] = ra

    switches = [
        index
        for index, piece in enumerate(pieces)
        if piece["switch"] and piece["signaled"]
    ]
    for index in switches:
        find(("sw", index))
    joint_at = set()
    for bi, block in enumerate(blocks):
        for ei, end in enumerate(block["ends"]):
            if end.get("switch"):
                continue
            if _dark_beyond(pieces, end["key"]):
                joint_at.add((bi, ei))
                find(("jn", bi, ei))
    links = _end_links(pieces)
    for hits in links.values():
        joined = [
            index
            for index, _leg in hits
            if pieces[index]["switch"] and pieces[index]["signaled"]
        ]
        for other in joined[1:]:
            union(("sw", joined[0]), ("sw", other))
    internal = set()
    for bi, block in enumerate(blocks):
        if _polyline_length(block["polyline"]) >= span:
            continue
        sites = []
        for ei, end in enumerate(block["ends"]):
            sw = end.get("switch")
            if sw and pieces[sw[0]]["signaled"]:
                sites.append(("sw", sw[0]))
            elif (bi, ei) in joint_at:
                sites.append(("jn", bi, ei))
        if len(sites) < 2:
            continue
        for other in sites[1:]:
            union(sites[0], other)
        internal.add(bi)

    manual = [
        index for index, piece in enumerate(pieces) if piece.get("manual_interlock")
    ]
    seen = set()
    manual_comps = []
    for start in manual:
        if start in seen:
            continue
        comp = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen or not pieces[cur].get("manual_interlock"):
                continue
            seen.add(cur)
            comp.add(cur)
            for leg in range(len(pieces[cur]["ends"])):
                for ni, _nleg in links.get(pieces[cur]["ends"][leg], []):
                    if ni not in seen and pieces[ni].get("manual_interlock"):
                        stack.append(ni)
        if not comp:
            continue
        manual_comps.append(comp)
        anchor = ("man", min(comp))
        find(anchor)
        for index in comp:
            if pieces[index]["switch"] and pieces[index]["signaled"]:
                union(anchor, ("sw", index))
            for leg in range(len(pieces[index]["ends"])):
                for ni, _nleg in links.get(pieces[index]["ends"][leg], []):
                    if pieces[ni]["switch"] and pieces[ni]["signaled"]:
                        union(anchor, ("sw", ni))
        for bi, block in enumerate(blocks):
            owned = block.get("pieces") or []
            if owned and all(index in comp for index in owned):
                internal.add(bi)
                for ei, end in enumerate(block["ends"]):
                    sw = end.get("switch")
                    if sw and pieces[sw[0]]["signaled"]:
                        union(anchor, ("sw", sw[0]))

    root_pieces = {}
    for index in switches:
        root_pieces.setdefault(find(("sw", index)), set()).add(index)
    for comp in manual_comps:
        root_pieces.setdefault(find(("man", min(comp))), set()).update(comp)
    for bi in internal:
        block = blocks[bi]
        sites = []
        for ei, end in enumerate(block["ends"]):
            sw = end.get("switch")
            if sw and pieces[sw[0]]["signaled"]:
                sites.append(("sw", sw[0]))
            elif (bi, ei) in joint_at:
                sites.append(("jn", bi, ei))
        if sites:
            root = find(sites[0])
        else:
            owned = [
                index
                for index in (block.get("pieces") or [])
                if pieces[index].get("manual_interlock")
            ]
            if not owned:
                continue
            root = find(("man", min(owned)))
        bucket = root_pieces.setdefault(root, set())
        bucket.update(block.get("pieces") or [])
        for site in sites:
            if site[0] == "sw":
                bucket.add(site[1])

    groups = []
    used = set()
    for root, members in root_pieces.items():
        if not members:
            continue
        used.add(root)
        groups.append(
            {
                "switches": {
                    index
                    for index in members
                    if pieces[index]["switch"] and pieces[index]["signaled"]
                },
                "pieces": set(members),
                "joints": [],
            }
        )
    for bi, ei in sorted(joint_at):
        if bi in internal:
            continue
        root = find(("jn", bi, ei))
        if root in used:
            continue
        groups.append(
            {"switches": set(), "pieces": set(), "joints": [(blocks[bi], ei)]}
        )
        used.add(root)
    return groups, internal


def _port_leads_out(pieces, links, group, index, leg):

    key = pieces[index]["ends"][leg]
    inside = False
    outside = False
    for ni, nleg in links.get(key, []):
        if (ni, nleg) == (index, leg):
            continue
        if ni in group:
            inside = True
        else:
            outside = True
    if outside or not inside:
        return True
    return False


def _travel_out(piece, leg):

    if piece["switch"]:
        return _outward_port(piece, leg)
    away = _neg(piece["outward"][leg])
    if away == (0.0, 0.0):
        return (1.0, 0.0)
    return _unit(away)


def _feeler_for_port(pieces, index, leg, feelers):

    piece = pieces[index]
    if piece["switch"]:
        return _feeler_for_leg(pieces, piece, index, leg, feelers)
    end = {"pos": piece["positions"][leg], "key": piece["ends"][leg]}
    return _feeler_from_end(pieces, end, feelers)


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


def _signal_group(pieces, blocks, group, feelers):

    heads = []
    if group["pieces"]:
        heads.extend(_plant_heads(pieces, blocks, group, feelers))
    for block, end_index in group["joints"]:
        heads.extend(_plain_joint_heads(pieces, block, end_index, feelers))
    return heads


def _plant_heads(pieces, blocks, group, feelers):

    member = set(group["pieces"])
    links = _end_links(pieces)
    exits = []
    for index in sorted(member):
        legs = 3 if pieces[index]["switch"] else 2
        for leg in range(legs):
            if _port_leads_out(pieces, links, member, index, leg):
                exits.append((index, leg))
    described = []
    for index, leg in exits:
        piece = pieces[index]
        block, end_index = _outside_block(blocks, pieces, index, leg)
        feeler = None
        if block is None and _dark_beyond(pieces, piece["ends"][leg]):
            feeler = _feeler_for_port(pieces, index, leg, feelers)
        pos = piece["positions"][leg]
        face = _travel_out(piece, leg)
        if block is not None:
            guide = _exit_guide(block, end_index)
        elif _dark_beyond(pieces, piece["ends"][leg]):
            # Feeler nodes are snapped chords. Offset a mast from those and
            # it reads short of the real curve, so both sides fail.
            guide = _portal_guide(
                pieces,
                piece["ends"][leg],
                pos,
                face,
                _portal_reach(piece, leg),
            )
        else:
            guide = [
                pos,
                _point_from(
                    pos, face, max(_portal_reach(piece, leg) - cab_distance(), 0.0)
                ),
            ]
        described.append(
            {
                "port": (index, leg),
                "pos": pos,
                "face": face,
                "travel": _neg(face),
                "block": block,
                "end_index": end_index,
                "feeler": feeler,
                "guide": guide,
            }
        )
    by_port = {item["port"]: item for item in described}
    heads = []
    ordinal = 0
    for entrance in described:
        routes = _routes_from(pieces, links, member, entrance["port"])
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
            route["angle"] = (
                math.degrees(math.atan2(cross, dot))
                if _dist((0, 0), delta) > 1
                else 0.0
            )
            route["info"] = dest
            usable.append(route)
        if not usable:
            continue
        ordered = sorted(
            usable, key=lambda item: (abs(item["angle"]), item["length"], item["dest"])
        )
        has_main = len(usable) == 1 or abs(ordered[0]["angle"]) <= ALIGN_DEG
        main = ordered[0] if has_main else None
        others = [item for item in usable if item is not main]
        lefts = sorted(
            [item for item in others if item["angle"] >= 0],
            key=lambda item: item["angle"],
        )
        rights = sorted(
            [item for item in others if item["angle"] < 0],
            key=lambda item: -item["angle"],
        )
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
            rung = 0.0 if slot == 0 else -step * RUNG_DROP
            if slot == 0:
                offset = (float(HEAD_AHEAD), 0.0)
            elif slot > 0:
                offset = (0.0, float(HEAD_AHEAD))
            else:
                offset = (0.0, -float(HEAD_AHEAD))
            dest = item["info"]
            dark = dest["feeler"] is not None or (
                dest["block"] is None
                and _dark_beyond(
                    pieces, pieces[dest["port"][0]]["ends"][dest["port"][1]]
                )
            )
            # An empty path switchlist keeps every head on the mast lit
            # for its own block or feeler.
            path = {
                "speed": SPEED_RESTRICTED if dark else SPEED_FULL,
                "divergence": slot != 0,
                "switchlist": {},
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
            ordinal += 1
            rail_z = float(entrance["pos"][2])
            yaw = _angle(_yaw_facing(entrance["face"]))
            dsw, dleg = dest["port"]
            heads.append(
                {
                    "kind": "master",
                    "interlocking": True,
                    "ordinal": ordinal,
                    "entrance": entrance["port"],
                    "dest": dest["port"],
                    "slot": slot,
                    "head_offset": offset,
                    "rung": rung,
                    "angle": item["angle"],
                    "face": entrance["face"],
                    "guide": entrance["guide"],
                    "exit_pos": entrance["pos"],
                    "rail_z": rail_z,
                    "mast_key": (700000 + esw, eleg, 0),
                    "mast": (
                        entrance["pos"][0],
                        entrance["pos"][1],
                        rail_z,
                    ),
                    "pos": (entrance["pos"][0], entrance["pos"][1], rail_z + rung),
                    "bracket": (
                        entrance["pos"][0],
                        entrance["pos"][1],
                        rail_z + rung,
                    ),
                    "bracket_yaw": yaw,
                    "yaw": yaw,
                    "cs_pos": _rail_cs(entrance["pos"]),
                    "path": path,
                    "route_switches": dict(item.get("switches") or {}),
                    "stand": stand,
                    "approach_block": entrance["block"],
                    "approach_end": entrance["end_index"],
                    "approach_feeler": entrance["feeler"],
                    "enter_end": (
                        dest["end_index"] if dest["block"] is not None else None
                    ),
                    "diverging": slot != 0,
                    "name": "sig_%s_%s_%s_%s" % (esw, eleg, dsw, dleg),
                }
            )
    return heads


def _portal_guide(pieces, key, origin, face, reach=None):

    # The mast and the cab point share this polyline. It starts at the
    # portal and follows dark rail. It does not invent track past the end.
    reach = float(
        (points_side_distance() + search_budget() + cab_distance())
        if reach is None
        else reach
    )
    points = []
    seen = set()
    remain = reach
    cursor = key
    for _step in range(8):
        if remain <= 1 or cursor is None:
            break
        plains, switches = _dark_at(pieces, cursor, seen)
        # The portal key also belongs to the signaled switch we just left.
        # That switch is not the exit. The dark rail on the same key is.
        switches = [item for item in switches if not item[0]["signaled"]]
        chunk = None
        nxt = None
        if len(plains) == 1 and not switches:
            piece, which = plains[0]
            seen.add(id(piece))
            chunk = list(_centerline(piece))
            if which == 1:
                chunk = list(reversed(chunk))
            nxt = piece["ends"][1 - which]
        elif (
            switches
            and not switches[0][0]["signaled"]
            and id(switches[0][0]) not in seen
        ):
            switch, arrived = switches[0]
            seen.add(id(switch))
            if arrived in (1, 2):
                chunk = list(reversed(_leg_polyline(switch, arrived)[0]))
                nxt = switch["ends"][0]
            else:
                chunk = list(_leg_polyline(switch, 1)[0])
                nxt = switch["ends"][1]
        else:
            break
        if not chunk:
            break
        if points and _dist(points[-1], chunk[0]) < 1.5:
            chunk = chunk[1:]
        if not chunk:
            break
        clipped, used = _prefix(chunk, remain)
        points.extend(clipped)
        remain -= used
        if used + 1 < _polyline_length(chunk):
            break
        cursor = nxt
    origin = tuple(origin)
    if not points:
        return [origin, _point_from(origin, face, reach)]
    if _dist(points[0], origin) > 1.5:
        points = [origin] + list(points)
    if len(points) < 2:
        points = [points[0], _point_from(points[0], face, reach)]
    return points


def _retreat_exits(pieces, heads, feelers):

    # Each exit's mast is already placed. Pull the approach back by the
    # backoff or, when the mast was pushed further, by the mast plus the
    # hull clearance. The longer cut on a short block goes first.
    block_cuts = {}
    feeler_cuts = {}
    for head in heads:
        dist = head.get("mast_dist")
        if dist is None:
            dist = 0.0
        need = _exit_standoff(dist)
        block = head.get("approach_block")
        end_index = head.get("approach_end")
        feeler = head.get("approach_feeler")
        if block is not None and end_index is not None:
            key = (id(block), end_index)
            current = block_cuts.get(key)
            if current is None or need > current[0]:
                block_cuts[key] = (need, block, end_index)
        elif feeler is not None:
            current = feeler_cuts.get(id(feeler))
            if current is None or need > current[0]:
                feeler_cuts[id(feeler)] = (need, feeler)
        head.pop("approach_block", None)
        head.pop("approach_end", None)
        head.pop("approach_feeler", None)
        head.pop("mast_dist", None)
    for need, block, end_index in sorted(
        block_cuts.values(), key=lambda item: -item[0]
    ):
        _retreat_block_end(block, end_index, need)
    filled = set()
    for need, feeler in feeler_cuts.values():
        _fill_feeler(pieces, feeler, need)
        filled.add(id(feeler))
    for feeler in feelers:
        if id(feeler) not in filled:
            _fill_feeler(pieces, feeler, _exit_standoff(0.0))


# One grid step. Opposing invasion chains stop this close to each other,
# inside the 96-wide block hull, so the interlocking has no detection gap.
INVASION_MEET = 16.0


def _block_end_for_key(block, key):

    for index, end in enumerate(block.get("ends") or []):
        if end.get("key") == key:
            return index
    return None


def _anchor_node(block, end_index):

    nodes = block.get("nodes") or []
    if not nodes:
        return None
    if end_index == 0:
        return nodes[0]
    return nodes[-1]


def _invasion_anchors(pieces, blocks, members, links):

    anchors = []
    exits = []
    for index in sorted(members):
        legs = 3 if pieces[index]["switch"] else 2
        for leg in range(legs):
            if _port_leads_out(pieces, links, members, index, leg):
                exits.append((index, leg))
    for index, leg in exits:
        key = pieces[index]["ends"][leg]
        portal = tuple(pieces[index]["positions"][leg])
        found = None
        for block in blocks:
            if block.get("feeler"):
                feeler_key = block.get("feeler_key")
                if feeler_key == ("leg", index, leg) or feeler_key == ("end", key):
                    found = block
                    break
                continue
            end_index = _block_end_for_key(block, key)
            if end_index is not None:
                found = block
                break
        if found is None or not found.get("nodes"):
            continue
        if found.get("feeler"):
            end_index = 0
            target = min(
                found["nodes"],
                key=lambda node: _dist(node, portal),
            )
        else:
            end_index = _block_end_for_key(found, key)
            target = _anchor_node(found, end_index)
        if target is None:
            continue
        anchors.append(
            {
                "block": found,
                "end_index": end_index,
                "key": key,
                "portal": portal,
                "target": tuple(target),
                "exit": (index, leg),
            }
        )
    return anchors


def _outside_polyline(pieces, links, members, index, leg, target):

    # From the interlocking portal out along the adjacent track until the
    # walk is next to that entrance's node.
    portal = tuple(pieces[index]["positions"][leg])
    points = [portal]
    if _dist(portal, target) <= INVASION_MEET:
        return points
    key = pieces[index]["ends"][leg]
    seen = set()
    cursor_key = key
    for _step in range(32):
        nxt = None
        for ni, nleg in links.get(cursor_key, []):
            if ni in members or ni in seen:
                continue
            nxt = (ni, nleg)
            break
        if nxt is None:
            break
        ni, nleg = nxt
        seen.add(ni)
        piece = pieces[ni]
        if piece["switch"]:
            break
        chunk = list(_centerline(piece))
        if nleg == 1:
            chunk = list(reversed(chunk))
        if points and chunk and _dist(points[-1], chunk[0]) < 1.5:
            chunk = chunk[1:]
        for point in chunk:
            previous = points[-1]
            hit = _segment_meet(previous, point, target)
            if hit is not None:
                points.append(hit)
                return points
            points.append(tuple(point))
        cursor_key = piece["ends"][1 - nleg]
    return points


def _inside_routes(pieces, links, members, index, leg, seen):

    # Walk into the interlocking from this port. A legs-side port continues
    # to the points. A points-side port opens both legs. Plain pieces inside
    # the plant stay on the route. Each exit from the plant ends one route.
    piece = pieces[index]
    routes = []
    if piece["switch"]:
        if leg == 0:
            starts = (1, 2)
            arrive = 0
        else:
            starts = (leg,)
            arrive = leg
        for start_leg in starts:
            if arrive == 0:
                chunk = list(_leg_polyline(piece, start_leg)[0])
                leave = start_leg
            else:
                chunk = list(reversed(_leg_polyline(piece, start_leg)[0]))
                leave = 0
            routes.extend(
                _continue_inside(pieces, links, members, piece, leave, chunk, set(seen))
            )
        return routes
    chunk = list(_centerline(piece))
    if leg == 1:
        chunk = list(reversed(chunk))
    leave = 1 - leg
    return _continue_inside(pieces, links, members, piece, leave, chunk, set(seen))


def _continue_inside(pieces, links, members, piece, leave, chunk, seen):

    seen.add(id(piece))
    key = piece["ends"][leave]
    if _port_leads_out(pieces, links, members, pieces.index(piece), leave):
        return [(key, chunk)]
    routes = []
    for ni, nleg in links.get(key, []):
        if ni not in members or id(pieces[ni]) in seen:
            continue
        for exit_key, tail in _inside_routes(pieces, links, members, ni, nleg, seen):
            joined = list(chunk)
            extra = list(tail)
            if joined and extra and _dist(joined[-1], extra[0]) < 1.5:
                extra = extra[1:]
            joined.extend(extra)
            routes.append((exit_key, joined))
    if not routes:
        return [(key, chunk)]
    return routes


def _segment_meet(start, end, target):

    # Stop on this rail segment once it is within one grid step of the
    # opposing entrance node. Vertex tests miss a target that sits between
    # two samples.
    if _dist(start, target) <= INVASION_MEET:
        return tuple(start)
    ax, ay = float(start[0]), float(start[1])
    bx, by = float(end[0]), float(end[1])
    px, py = float(target[0]), float(target[1])
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1e-9:
        return tuple(end) if _dist(end, target) <= INVASION_MEET else None
    frac = ((px - ax) * dx + (py - ay) * dy) / length2
    frac = min(max(frac, 0.0), 1.0)
    closest = (
        ax + dx * frac,
        ay + dy * frac,
        float(start[2]) + (float(end[2]) - float(start[2])) * frac,
    )
    if _dist(closest, target) <= INVASION_MEET:
        # Leave Z at the prop origin. _sample_nodes drops it to the railhead.
        return closest
    if _dist(end, target) <= INVASION_MEET:
        return tuple(end)
    return None


def _trim_route_to_target(points, target):

    if not points:
        return []
    out = [tuple(points[0])]
    if _dist(out[0], target) <= INVASION_MEET:
        return out
    for point in points[1:]:
        hit = _segment_meet(out[-1], point, target)
        if hit is not None:
            if _dist(hit, out[-1]) >= 1.0:
                out.append(hit)
            return out
        out.append(tuple(point))
    return out


def _attach_invasion(block, end_index, routes):

    if not routes or not block.get("nodes"):
        return
    nodes = list(block["nodes"])
    skips = list(block.get("skips") or [False] * max(len(nodes) - 1, 0))
    reverse = end_index == 0
    if reverse:
        nodes = list(reversed(nodes))
        skips = list(reversed(skips))
    join = nodes[-1]
    for route_index, route in enumerate(routes):
        sampled = _sample_nodes(route)
        if not sampled:
            continue
        if route_index:
            nodes.append(join)
            skips.append(True)
        if _dist(sampled[0], nodes[-1]) < 1.5:
            sampled = sampled[1:]
        for point in sampled:
            if nodes and point == nodes[-1]:
                continue
            nodes.append(point)
            skips.append(False)
    if reverse:
        nodes = list(reversed(nodes))
        skips = list(reversed(skips))
    if len(nodes) < 2:
        return
    block["nodes"] = nodes
    block["skips"] = skips


def _invade_interlockings(pieces, blocks, groups):

    # Each block beside an interlocking keeps its approach nodes, then
    # continues through every route until it is next to the node at the
    # far entrance. A train on that route occupies both blocks.
    links = _end_links(pieces)
    for group in groups:
        members = set(group.get("pieces") or [])
        if not members:
            continue
        anchors = _invasion_anchors(pieces, blocks, members, links)
        by_key = {anchor["key"]: anchor for anchor in anchors}
        for anchor in anchors:
            index, leg = anchor["exit"]
            routes = []
            for exit_key, inside in _inside_routes(
                pieces, links, members, index, leg, set()
            ):
                other = by_key.get(exit_key)
                points = list(inside)
                if other is not None and other is not anchor:
                    tail = _outside_polyline(
                        pieces,
                        links,
                        members,
                        other["exit"][0],
                        other["exit"][1],
                        other["target"],
                    )
                    if points and tail and _dist(points[-1], tail[0]) < 1.5:
                        tail = tail[1:]
                    points.extend(tail)
                    points = _trim_route_to_target(points, other["target"])
                if points:
                    routes.append(points)
            _attach_invasion(anchor["block"], anchor["end_index"], routes)


def _retreat_block_end(block, end_index, distance):

    # The joint itself stays on ``portal`` so the feeler and the outer
    # signal still meet the dark track. Nodes start at the new end, so the
    # span back to the joint has none. A block shorter than the span keeps
    # a 16-unit stub and still has two nodes.
    segments = list(block.get("segments") or [])
    poly = (
        _segments_polyline(segments) if segments else list(block.get("polyline") or [])
    )
    end = block["ends"][end_index]
    if len(poly) < 2:
        end["portal"] = tuple(poly[0]) if poly else tuple(end["pos"])
        return end["portal"]
    joint = tuple(poly[-1] if end_index == 1 else poly[0])
    end["portal"] = joint
    room = max(0.0, _polyline_length(poly) - 16.0)
    cut = min(float(distance), room)
    if cut < 1:
        return joint
    source = segments if segments else [(poly, 0)]
    trimmed = _trim_segments(source, cut, end_index == 1)
    if not trimmed:
        return joint
    new_poly = _segments_polyline(trimmed)
    if len(new_poly) < 2:
        return joint
    into = block["ends"][0].get("into") or (1.0, 0.0)
    nodes = _chain_nodes(trimmed, into)
    if len(nodes) < 2:
        return joint
    block["segments"] = trimmed
    block["polyline"] = new_poly
    block["nodes"] = nodes
    block["ends"][0]["pos"] = nodes[0]
    block["ends"][1]["pos"] = nodes[-1]
    if end_index == 1:
        a, b = new_poly[-2], new_poly[-1]
        direction = _unit((a[0] - b[0], a[1] - b[1]))
    else:
        a, b = new_poly[0], new_poly[1]
        direction = _unit((b[0] - a[0], b[1] - a[1]))
    if direction != (0.0, 0.0):
        block["ends"][end_index]["into"] = direction
    return joint


def _plain_joint_heads(pieces, block, end_index, feelers):

    # A plain joint is a zero-length interlocking. One signal stands on the
    # dark approach and one on the block. Each starts the plain-joint
    # distance from the joint and faces its approaching train.
    end = block["ends"][end_index]
    inner = _exit_guide(block, end_index)
    joint = tuple(inner[0]) if inner else tuple(end["pos"])
    into_block = _unit(end.get("into") or (1.0, 0.0)) or (1.0, 0.0)
    if len(inner) >= 2:
        step = (inner[1][0] - inner[0][0], inner[1][1] - inner[0][1])
        if _unit(step) != (0.0, 0.0):
            into_block = _unit(step)
    if len(inner) < 2:
        inner = [
            joint,
            _point_from(joint, into_block, plain_joint_distance() + search_budget()),
        ]
    toward_dark = _neg(into_block)
    outer = _portal_guide(pieces, end["key"], joint, toward_dark)
    feeler = _feeler_from_end(pieces, {"pos": joint, "key": end["key"]}, feelers)
    # (leaving, guide, face, approach block, approach end, approach feeler)
    specs = (
        (False, outer, toward_dark, None, None, feeler),
        (True, inner, into_block, block, end_index, None),
    )
    heads = []
    for leaving, guide, face, approach_block, approach_end, approach_feeler in specs:
        path = {
            "speed": SPEED_RESTRICTED if leaving else SPEED_FULL,
            "divergence": False,
            "switchlist": {},
        }
        if leaving:
            if feeler is not None:
                path["feeler"] = feeler
        else:
            path["block"] = block["name"]
        which = "out" if leaving else "in"
        pos = guide[0] if guide else joint
        rail_z = float(pos[2])
        heads.append(
            {
                "kind": "master",
                "interlocking": True,
                "ordinal": 2 if leaving else 1,
                "entrance": ("jn", block["id"], end_index, 1 if leaving else 0),
                "dest": (
                    ("dark", block["id"], end_index)
                    if leaving
                    else ("block", block["id"])
                ),
                "slot": 0,
                "head_offset": (float(HEAD_AHEAD), 0.0),
                "rung": 0.0,
                "face": face,
                "guide": guide,
                "exit_pos": pos,
                "rail_z": rail_z,
                "mast_key": (720000 + block["id"], end_index, 1 if leaving else 0),
                "mast": (pos[0], pos[1], rail_z),
                "pos": (pos[0], pos[1], rail_z),
                "bracket": (pos[0], pos[1], rail_z),
                "yaw": 0.0,
                "cs_pos": _rail_cs(pos),
                "path": path,
                "stand": (block["id"], end_index),
                "approach_block": approach_block,
                "approach_end": approach_end,
                "approach_feeler": approach_feeler,
                "enter_end": None if leaving else end_index,
                "diverging": False,
                "name": "sig_bd_%s_%s" % (block["number"], which),
            }
        )
    return heads


def _depart(pieces, links, group, index, leg):

    # A diamond would be another piece kind here. Switches stay three legs
    # and plain pieces stay two ends until that exists.
    if _port_leads_out(pieces, links, group, index, leg):
        return [("exit", (index, leg), 0.0)]
    travel = _travel_out(pieces[index], leg)
    steps = []
    for ni, nleg in links.get(pieces[index]["ends"][leg], []):
        if (ni, nleg) == (index, leg):
            continue
        if ni not in group:
            steps.append(("exit", (index, leg), 0.0))
            continue
        other = pieces[ni]
        if other["switch"]:
            into = _neg(_outward_port(other, nleg))
            if _dot(travel, into) <= 0.2:
                continue
            steps.append(("enter", (ni, nleg), 0.0))
            continue
        into = _unit(other["outward"][nleg])
        if _dot(travel, into) <= 0.2:
            continue
        steps.append(("enter", (ni, nleg), 0.0))
    if not steps:
        steps.append(("exit", (index, leg), 0.0))
    return steps


def _port_span(piece, entered, leave):

    if not piece["switch"]:
        return _polyline_length(_centerline(piece))
    leg = leave or entered
    if not leg:
        return 0.0
    return _polyline_length(_leg_polyline(piece, leg)[0])


def _routes_from(pieces, links, group, start):

    found = {}

    def walk(index, entered, used, length, switches):
        piece = pieces[index]
        if piece["switch"]:
            leaves = (1, 2) if entered == 0 else (0,)
        else:
            leaves = (1 - entered,)
        for leg in leaves:
            span = _port_span(piece, entered, leg)
            taken = dict(switches)
            if piece["switch"] and piece.get("lever"):
                # Geometric main is false and diverging is true. A switch
                # placed as _mn uses those as lever states. A switch placed
                # as _dv has the opposite rest position; that swap happens
                # after speeds are chosen from this route.
                # Points-side entry leaves on leg 1 (main) or 2 (diverging).
                # Legs-side entry is diverging only when the train arrived on leg 2.
                taken[piece["lever"]] = bool(entered == 2 or leg == 2)
            for kind, payload, extra in _depart(pieces, links, group, index, leg):
                if kind == "exit":
                    if payload == start:
                        continue
                    total = length + span + extra
                    item = found.get(payload)
                    if item is None or total < item["length"]:
                        found[payload] = {
                            "dest": payload,
                            "length": total,
                            "switches": taken,
                        }
                    continue
                nxt, nleg = payload
                if nxt in used:
                    continue
                walk(nxt, nleg, used | {nxt}, length + span + extra, taken)

    walk(start[0], start[1], {start[0]}, 0.0, {})
    return list(found.values())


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


def _ground_z(rail_z):

    offset = GROUND_BELOW_TRACK
    try:
        from railmancer import terrain

        offset = float(terrain.get().get("height_track_to_terrain", offset))
    except Exception:
        offset = GROUND_BELOW_TRACK
    return float(rail_z) + offset


def _point_xyz(point):

    zed = float(point[2]) if len(point) > 2 else 0.0
    return (float(point[0]), float(point[1]), zed)


def _station_z(station):

    if station is not None and len(station) > 2:
        return float(station[2])
    return 0.0


def _clearance_points(segments):

    # Fallback samples when the shared track tree is missing. Keep Z so a
    # stacked rail is not treated as rail beside the spot. Tests that pass
    # a segment list without encoding still get those segment points.
    points = []
    seen = set()

    def add(point):
        xyz = _point_xyz(point)
        key = (round(xyz[0], 3), round(xyz[1], 3), round(xyz[2], 3))
        if key in seen:
            return
        seen.add(key)
        points.append(xyz)

    for segment in segments or []:
        for point in segment:
            add(point)
    if not segments:
        for point in lines.sampled_points or []:
            if point and abs(float(point[0])) < 99999:
                add(point)
    return points


def _spot_clear(xy, radius, station, points=None):

    # Invalid when a same-level track point, or an earlier signal, lies
    # within the lateral offset minus the margin. Track far above or below
    # the station does not count. The shared XY tree supplies nearby samples
    # with Z; a missing tree falls back to the point list.
    limit = float(radius) - clearance_margin()
    station_z = _station_z(station)
    height = clearance_height()
    best = None

    def consider(dist):
        nonlocal best
        best = dist if best is None else min(best, dist)
        return dist < limit - 1e-6

    tree = lines.track_tree()
    if tree is not None:
        nearby = lines.track_points_near(xy, limit)
    else:
        nearby = points or []
    for point in nearby:
        xyz = _point_xyz(point)
        if abs(xyz[2] - station_z) > height + 1e-6:
            continue
        dist = math.hypot(float(xy[0]) - xyz[0], float(xy[1]) - xyz[1])
        if consider(dist):
            return False, dist
    for point in _PLACED_SIGNAL_POINTS:
        dist = math.hypot(
            float(xy[0]) - float(point[0]), float(xy[1]) - float(point[1])
        )
        if consider(dist):
            return False, dist
    return True, 0.0 if best is None else best


def _oriented_leg(piece, leg):

    samples = list(_leg_polyline(piece, leg)[0])
    switch_points = piece["positions"][0]
    if samples and _dist(samples[0], switch_points) > _dist(samples[-1], switch_points):
        samples = list(reversed(samples))
    return samples


def _switch_leg_length(piece, leg):

    return _polyline_length(_oriented_leg(piece, leg))


def _longest_switch_leg(piece):

    # Longer of the two switch-leg centerlines, measured from the points.
    return max(_switch_leg_length(piece, 1), _switch_leg_length(piece, 2))


def _legs_side_start(piece):

    # Both legs start at the same distance from the points.
    return _longest_switch_leg(piece) + legs_side_distance()


def _portal_reach(piece, leg):

    # How far the approach guide must run from this portal for the mast
    # search and the cab-signal point.
    if piece.get("switch") and leg in (1, 2):
        along = max(0.0, _legs_side_start(piece) - _switch_leg_length(piece, leg))
    elif piece.get("switch") and leg == 0:
        along = points_side_distance()
    else:
        along = max(points_side_distance(), legs_side_distance())
    return along + search_budget() + cab_distance()


def _join_poly(left, right):

    out = list(left or [])
    extra = list(right or [])
    if out and extra and _dist(out[-1], extra[0]) < 1.5:
        extra = extra[1:]
    out.extend(extra)
    return out


def _approach_spline(pieces, head):

    # One centerline, measured from the points or the plain joint, walking
    # away from the interlocking along the approach. A legs-side entrance
    # uses the switch that owns that outer port, and starts at that switch's
    # longest leg plus the legs-side extra.
    entrance = head.get("entrance")
    guide = list(head.get("guide") or [])
    if isinstance(entrance, tuple) and entrance and entrance[0] == "jn":
        return guide, plain_joint_distance(), 0.0
    if (
        isinstance(entrance, tuple)
        and len(entrance) >= 2
        and isinstance(entrance[0], int)
    ):
        index, leg = entrance[0], entrance[1]
        piece = pieces[index]
        if piece.get("switch") and leg in (1, 2):
            spline = _join_poly(_oriented_leg(piece, leg), guide)
            lead = _switch_leg_length(piece, leg)
            return spline, _legs_side_start(piece), lead
        if piece.get("switch") and leg == 0:
            return guide, points_side_distance(), 0.0
    return guide, plain_joint_distance(), 0.0


def _station_pose(spline, distance, face):

    if spline and len(spline) >= 2:
        pose = _pose_at(spline, min(float(distance), _polyline_length(spline)))
        if pose is not None:
            return pose
        last = spline[-1]
        prev = spline[-2]
        tangent = _unit((last[0] - prev[0], last[1] - prev[1])) or (
            _unit(face) or (1.0, 0.0)
        )
        return last, tangent
    origin = spline[0] if spline else (0.0, 0.0, 0.0)
    return _point_from(origin, face, distance), (_unit(face) or (1.0, 0.0))


def _search_distances(start, spline):

    length = _polyline_length(spline) if spline and len(spline) >= 2 else start
    limit = min(float(start) + search_budget(), max(length, float(start)))
    distance = float(start)
    step = search_step()
    seen = set()
    while distance <= limit + 1e-6:
        key = round(distance, 3)
        if key not in seen:
            seen.add(key)
            yield distance
        distance += step
    if length + 1e-6 < start:
        yield min(float(start), length)


def _try_side(spline, face, distance, side, lateral, points, segments=None):

    del segments
    station, tangent = _station_pose(spline, distance, face)
    aim, normal = _aim_normal(tangent, face, side)
    raw = (
        station[0] + normal[0] * lateral,
        station[1] + normal[1] * lateral,
    )
    snapped = (_snap_component(raw[0]), _snap_component(raw[1]))
    ok, clearance = _spot_clear(snapped, lateral, station, points)
    return ok, snapped, aim, station, clearance


def _record_signal_attempt(kind, xy, station):

    _SIGNAL_ATTEMPTS.append(
        {
            "kind": kind,
            "xy": (float(xy[0]), float(xy[1])),
            "station": station,
        }
    )


def _attempt_origin(attempt):

    # Same origin a mast or dwarf would have used at this candidate.
    station = attempt.get("station")
    rail_z = float(station[2]) if station is not None and len(station) > 2 else 0.0
    ground = _ground_z(rail_z)
    if attempt.get("kind") == "mast":
        zed = ground + mast_vertical_offset()
    else:
        zed = ground + dwarf_vertical()
    xy = attempt["xy"]
    return (xy[0], xy[1], zed)


def _place_signal_attempt_frogs():

    if not place_signal_attempt_frogs():
        return 0
    started = time.perf_counter()
    seen = set()
    count = 0
    for attempt in _SIGNAL_ATTEMPTS:
        origin = _attempt_origin(attempt)
        key = (
            round(origin[0], 3),
            round(origin[1], 3),
            round(origin[2], 3),
            attempt.get("kind"),
        )
        if key in seen:
            continue
        seen.add(key)
        vmfpy.frog(origin, visgroup=vmfpy.VISGROUP_SIGNAL_ATTEMPTS)
        count += 1
    elapsed = time.perf_counter() - started
    tools.note(f"Signal Attempts: {count} frogs ({tools.display_time(elapsed)})")
    return count


def _choose_signal_spot(spline, face, start, points, segments=None):

    # Masts on the engineer's right, then left, then dwarfs right, then left.
    order = (
        ("mast", -1.0, mast_lateral()),
        ("mast", 1.0, mast_lateral()),
        ("dwarf", -1.0, dwarf_lateral()),
        ("dwarf", 1.0, dwarf_lateral()),
    )
    best_miss = None
    for kind, side, lateral in order:
        for distance in _search_distances(start, spline):
            ok, snapped, aim, station, clearance = _try_side(
                spline, face, distance, side, lateral, points, segments
            )
            _record_signal_attempt(kind, snapped, station)
            if ok:
                return {
                    "kind": kind,
                    "xy": snapped,
                    "aim": aim,
                    "dist": distance,
                    "station": station,
                    "side": side,
                }
            if best_miss is None or clearance > best_miss:
                best_miss = clearance
    station, tangent = _station_pose(spline, start, face)
    aim, normal = _aim_normal(tangent, face, -1.0)
    raw = (
        station[0] + normal[0] * dwarf_lateral(),
        station[1] + normal[1] * dwarf_lateral(),
    )
    snapped = (_snap_component(raw[0]), _snap_component(raw[1]))
    _record_signal_attempt("dwarf", snapped, station)
    return {
        "kind": "dwarf",
        "xy": snapped,
        "aim": aim,
        "dist": float(start),
        "station": station,
        "side": -1.0,
        "error": True,
        "clearance": 0.0 if best_miss is None else best_miss,
    }


def _remember_signal_point(xy, rail_z):

    point = (float(xy[0]), float(xy[1]), float(rail_z))
    _PLACED_SIGNAL_POINTS.append((point[0], point[1]))
    lines.stage_points([point])


def _cab_on_spline(spline, signal_dist, face):

    # The cab point sits on the approach, toward the approaching train.
    target = float(signal_dist) + cab_distance()
    pose = _station_pose(spline, target, face)
    return _rail_cs(pose[0])


def _split_long_blocks(blocks):

    limit = tools.inches(split_block_miles())
    if limit <= 1:
        return blocks
    out = []
    for block in blocks:
        out.extend(_split_one_block(block, limit))
    return out


def _heading_change(points, distance):

    before = _pose_at(points, max(0.0, distance - 16.0))
    after = _pose_at(points, min(_polyline_length(points), distance + 16.0))
    if before is None or after is None:
        return 0.0
    left = before[1]
    right = after[1]
    dot = max(-1.0, min(1.0, left[0] * right[0] + left[1] * right[1]))
    return math.degrees(math.acos(dot))


def _best_cut(points, even, window):

    length = _polyline_length(points)
    lo = max(16.0, even - window)
    hi = min(length - 16.0, even + window)
    if hi < lo:
        return min(max(even, 16.0), max(length - 16.0, 16.0))
    best = even
    best_change = None
    distance = lo
    while distance <= hi + 1e-6:
        change = _heading_change(points, distance)
        if best_change is None or change < best_change - 1e-9:
            best_change = change
            best = distance
        elif abs(change - best_change) <= 1e-9 and abs(distance - even) < abs(
            best - even
        ):
            best = distance
        distance += 16.0
    return best


def _slice_polyline(points, start, finish):

    length = _polyline_length(points)
    start = min(max(start, 0.0), length)
    finish = min(max(finish, start), length)
    trimmed, _used = (
        _drop_prefix(points, start) if start > 1e-6 else (list(points), 0.0)
    )
    if finish < length - 1e-6:
        keep = finish - start
        trimmed, _used = _prefix(trimmed, keep)
    if len(trimmed) < 2:
        return list(points)
    return trimmed


def _block_from_polyline(source, points, start_end, finish_end):

    nodes = _chain_nodes([(points, 0)], start_end.get("into") or (1.0, 0.0))
    block = {
        "nodes": nodes,
        "polyline": list(points),
        "segments": [(list(points), 0)],
        "ends": [dict(start_end), dict(finish_end)],
        "pieces": list(source.get("pieces") or []),
        "split_from": source.get("split_from") or id(source),
    }
    block["ends"][0]["pos"] = nodes[0]
    block["ends"][1]["pos"] = nodes[-1]
    return block


def _split_one_block(block, limit):

    points = list(block.get("polyline") or [])
    length = _polyline_length(points)
    if length <= limit + 1e-6 or len(points) < 2:
        return [block]
    pieces = int(math.ceil(length / limit - 1e-9))
    pieces = max(pieces, 2)
    window = tools.inches(split_search_miles())
    cuts = [0.0]
    for index in range(1, pieces):
        even = length * index / float(pieces)
        cuts.append(_best_cut(points, even, window))
    cuts.append(length)
    cuts = sorted(cuts)
    out = []
    for index in range(len(cuts) - 1):
        chunk = _slice_polyline(points, cuts[index], cuts[index + 1])
        if index == 0:
            start_end = dict(block["ends"][0])
        else:
            start_end = {
                "pos": chunk[0],
                "into": (1.0, 0.0),
                "switch": None,
                "layout": False,
                "owner": None,
                "key": ("split", id(block), index),
                "split": True,
            }
        if index == len(cuts) - 2:
            finish_end = dict(block["ends"][1])
        else:
            finish_end = {
                "pos": chunk[-1],
                "into": (1.0, 0.0),
                "switch": None,
                "layout": False,
                "owner": None,
                "key": ("split", id(block), index + 1),
                "split": True,
            }
        out.append(_block_from_polyline(block, chunk, start_end, finish_end))
    return out


def _block_across_split(blocks, block, end_index):

    # The split key is shared by the two pieces that meet at the cut.
    key = block["ends"][end_index].get("key")
    if key is None:
        return None, None
    for candidate in blocks:
        if candidate is block:
            continue
        for other_index, end in enumerate(candidate.get("ends") or []):
            if end.get("key") == key:
                return candidate, other_index
    return None, None


def _split_heads(blocks):

    heads = []
    ordinal = 0
    for block in blocks:
        for end_index, end in enumerate(block["ends"]):
            if not end.get("split"):
                continue
            guide = _exit_guide(block, end_index)
            face = _neg(end.get("into") or (1.0, 0.0))
            if guide and len(guide) >= 2:
                step = (guide[0][0] - guide[1][0], guide[0][1] - guide[1][1])
                if _unit(step) != (0.0, 0.0):
                    face = _unit(step)
            pos = guide[0] if guide else end["pos"]
            rail_z = float(pos[2])
            # Placement walks the listed block, so the mast stands on that
            # side of the cut and faces the train still on it. That listed
            # block is the approach. The train is entering the piece across
            # the split, which is the block this path occupies and whose
            # far signal is next.
            ahead, ahead_end = _block_across_split(blocks, block, end_index)
            wired = ahead if ahead is not None else block
            wired_end = ahead_end if ahead is not None else end_index
            ordinal += 1
            heads.append(
                {
                    "kind": "master",
                    "interlocking": False,
                    "intermediate": True,
                    "ordinal": ordinal,
                    "entrance": ("sp", block["id"], end_index),
                    "dest": ("block", wired["id"]),
                    "slot": 0,
                    "head_offset": (float(HEAD_AHEAD), 0.0),
                    "face": face,
                    "guide": guide,
                    "exit_pos": pos,
                    "rail_z": rail_z,
                    "mast_key": (730000 + block["id"], end_index, 0),
                    "mast": (pos[0], pos[1], rail_z),
                    "pos": (pos[0], pos[1], rail_z),
                    "yaw": 0.0,
                    "cs_pos": _rail_cs(pos),
                    "path": {
                        "speed": SPEED_FULL,
                        "divergence": False,
                        "switchlist": {},
                        "block": wired["name"],
                    },
                    "stand": (block["id"], end_index),
                    "approach_block": block,
                    "approach_end": end_index,
                    "enter_end": wired_end,
                    "diverging": False,
                    "name": "sig_sp_%s_%s" % (block["number"], end_index),
                    "head_count": 1,
                }
            )
    return heads


def _assign_head_counts(blocks, heads):

    # Next to an interlocking: 3. One signal away: 2. Further: 1.
    by_block_end = {}
    for head in heads:
        stand = head.get("stand")
        if isinstance(stand, tuple) and len(stand) == 2 and isinstance(stand[0], int):
            by_block_end.setdefault(stand, []).append(head)
        if head.get("interlocking") or _plain_joint(head):
            head["head_count"] = 3
        elif not head.get("intermediate"):
            head["head_count"] = 3
    named = {block["id"]: block for block in blocks if "id" in block}
    for head in heads:
        if not head.get("intermediate"):
            continue
        block = named.get(head["stand"][0])
        if block is None:
            head["head_count"] = 1
            continue
        # Count signals to the interlocking this train is approaching.
        away = _signals_from_interlocking(block, head["stand"][1], named, by_block_end)
        if away <= 0:
            head["head_count"] = 3
        elif away == 1:
            head["head_count"] = 2
        else:
            head["head_count"] = 1


def _signals_from_interlocking(block, end_index, named, by_block_end):

    # The intermediate stands on a split and faces the approaching train, so
    # the block it is listed on lies behind that train. Cross the split and
    # walk the blocks ahead until an interlocking or joint home.
    key = block["ends"][end_index].get("key")
    current = None
    current_end = None
    for candidate in named.values():
        if candidate is block:
            continue
        for ei, end in enumerate(candidate["ends"]):
            if end.get("key") == key:
                current = candidate
                current_end = ei
                break
        if current is not None:
            break
    if current is None:
        return 2
    seen = set()
    away = 0
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        other = 1 - current_end
        homes = [
            head
            for head in by_block_end.get((current["id"], other), [])
            if head.get("interlocking") or _plain_joint(head)
        ]
        if homes or not current["ends"][other].get("split"):
            return away + 1
        away += 1
        nxt = None
        key = current["ends"][other].get("key")
        for candidate in named.values():
            if candidate is current:
                continue
            for ei, end in enumerate(candidate["ends"]):
                if end.get("key") == key:
                    nxt = (candidate, ei)
                    break
            if nxt:
                break
        if nxt is None:
            return away
        current, current_end = nxt
    return away


def _mast_stations(guide, face):

    # Stations follow the exit track. The first one is MAST_OUT along it
    # (64, so the mast sits just inside the approach). The search does not
    # invent a station past the last rail point. The third value is the
    # distance from the portal, which the block retreat uses.
    start = float(MAST_OUT)
    length = _polyline_length(guide) if guide and len(guide) >= 2 else 0.0
    if length < 1:
        origin = guide[0] if guide else (0.0, 0.0, 0.0)
        point = origin if start <= 0 else _point_from(origin, face, start)
        yield point, (_unit(face) or (1.0, 0.0)), start
        return
    distance = start
    limit = min(float(MAST_SCAN), length)
    while distance <= limit + 1e-6:
        pose = _pose_at(guide, distance)
        if pose is None:
            break
        yield pose[0], pose[1], distance
        distance += MAST_STEP


def _polyline_hit(point, poly):

    best = 1e9
    for left, right in zip(poly, poly[1:]):
        best = min(best, _xy_seg_dist(point, left, right))
    return best


def _is_own_rail(segment, guide):

    # The exit polyline and the centerline sample of that same rail.
    # A parallel track's far vertex does not sit on the guide.
    if not guide or len(guide) < 2 or not segment or len(segment) < 2:
        return False
    return all(_polyline_hit(point, guide) <= 2.0 for point in segment)


def _line_lateral(point, station, normal):

    return (float(point[0]) - float(station[0])) * normal[0] + (
        float(point[1]) - float(station[1])
    ) * normal[1]


def _nearest_other(point, segments, guide, owners=None, limit=None):

    best = None
    for segment in _segments_near(point, segments, owners, limit):
        if _is_own_rail(segment, guide):
            continue
        for left, right in zip(segment, segment[1:]):
            dist = _xy_seg_dist(point, left, right)
            best = dist if best is None else min(best, dist)
    return best


def _clearance_of(point, segments, guide, station, normal, minimum, owners=None):

    # Own rail: perpendicular distance to the local tangent. Neighboring
    # chords of that same polyline can read a unit short of the offset
    # (sagitta, or 128 minus one ulp) without the mast actually fouling.
    lateral = _line_lateral(point, station, normal)
    other = _nearest_other(point, segments, guide, owners, minimum)
    clearance = lateral if other is None else min(lateral, other)
    ok = lateral >= minimum - CLEAR_EPS and (
        other is None or other >= minimum - CLEAR_EPS
    )
    return ok, clearance


def _note_miss(miss, station, clearance, candidate=None):

    # The best miss is the largest clearance. candidate is the mast or
    # dwarf spot that produced it, so a later plant can use that spot.
    if miss is None or station is None:
        return
    if clearance > miss.get("clearance", -1.0):
        miss["clearance"] = float(clearance)
        miss["station"] = (float(station[0]), float(station[1]))
        miss["candidate"] = candidate


def _aim_normal(tangent, face, side):

    # side -1 is the train's right. aim points back at the train, and
    # (aim.y, -aim.x) is that train's left.
    aim = tangent
    if aim == (0.0, 0.0):
        aim = _unit(face) or (1.0, 0.0)
    normal = (aim[1] * side, -aim[0] * side)
    return aim, normal


def _choose_mast_spot(guide, face, segments, miss=None, placed=None, owners=None):

    del miss, placed, owners
    _PLACED_SIGNAL_POINTS.clear()
    points = None if lines.track_tree() is not None else _clearance_points(segments)
    spot = _choose_signal_spot(guide, face, plain_joint_distance(), points, segments)
    if spot.get("kind") != "mast":
        return None
    return spot["xy"], spot["aim"], spot["dist"]


def _choose_mast_spot_legacy(
    guide, face, segments, miss=None, placed=None, owners=None
):

    # Right side (side -1), near to far, before any left-side station.
    # A pushed-back right spot therefore beats a nearer left spot.
    # The offset stays 128. The 16-grid is what gets tested: on a diagonal
    # the first station snaps inside the rail and a later one snaps clear.
    stations = list(_mast_stations(guide, face))
    for side in (-1.0, 1.0):
        for point, tangent, distance in stations:
            aim, normal = _aim_normal(tangent, face, side)
            raw = (
                point[0] + normal[0] * MAST_CLEAR,
                point[1] + normal[1] * MAST_CLEAR,
            )
            snapped = (_snap_component(raw[0]), _snap_component(raw[1]))
            ok, clearance = _clearance_of(
                snapped, segments, guide, point, normal, MAST_CLEAR, owners
            )
            if not ok:
                _note_miss(
                    miss,
                    point,
                    clearance,
                    {"kind": "mast", "xy": snapped, "aim": aim, "dist": distance},
                )
                continue
            if placed is not None:
                placed["station"] = point
                placed["normal"] = normal
            return snapped, aim, distance
    return None


def _centered_laterals(count):

    # 1 head at 0, 2 at -8/+8, 3 at -16/0/+16. Spacing is one head.
    count = max(int(count), 1)
    mid = (count - 1) / 2.0
    return [(index - mid) * float(HEAD_AHEAD) for index in range(count)]


def _dwarf_half(count):

    # 8 past the outer head center. One head is 16 across, not a fixed 48.
    laterals = _centered_laterals(count)
    return max(abs(value) for value in laterals) + 8.0


def _dwarf_head_xys(origin, aim, count):

    yaw = _angle(_yaw_facing(aim))
    points = []
    for dy in _centered_laterals(count):
        world = _rotate_xy(0.0, dy, yaw)
        points.append((float(origin[0]) + world[0], float(origin[1]) + world[1]))
    return points


def _choose_dwarf_spot(
    guide, face, segments, head_count=1, miss=None, placed=None, owners=None
):

    del head_count, miss, placed, owners
    _PLACED_SIGNAL_POINTS.clear()
    points = None if lines.track_tree() is not None else _clearance_points(segments)
    spot = _choose_signal_spot(guide, face, plain_joint_distance(), points, segments)
    if spot.get("kind") != "dwarf" or spot.get("error"):
        return None
    return spot["xy"], spot["aim"], spot["dist"]


def _choose_dwarf_spot_legacy(
    guide, face, segments, head_count=1, miss=None, placed=None, owners=None
):

    # Right side (side -1) from the exit out to 512, then the left. At each
    # station try the tie edge and step inward to fit a nook before walking
    # on. Every head, not the group center, has to clear 64.
    stations = list(_mast_stations(guide, face))
    count = max(int(head_count), 1)
    for side in (-1.0, 1.0):
        for point, tangent, distance in stations:
            aim, normal = _aim_normal(tangent, face, side)
            for offset in (96.0, 80.0, 64.0):
                spot = (
                    point[0] + normal[0] * offset,
                    point[1] + normal[1] * offset,
                )
                worst = None
                failed = False
                for xy in _dwarf_head_xys(spot, aim, count):
                    ok, clearance = _clearance_of(
                        xy, segments, guide, point, normal, DWARF_CLEAR, owners
                    )
                    worst = clearance if worst is None else min(worst, clearance)
                    if not ok:
                        failed = True
                if failed:
                    _note_miss(
                        miss,
                        point,
                        -1.0 if worst is None else worst,
                        {"kind": "dwarf", "xy": spot, "aim": aim, "dist": distance},
                    )
                    continue
                if placed is not None:
                    placed["station"] = point
                    placed["normal"] = normal
                return spot, aim, distance
    return None


def _dwarf_bounds(origin, face, rail_z, half_lat):

    # vmfpy.brush only emits an axis-aligned solid, so this is the AABB of
    # the oriented rectangle. On the axes that is the rectangle. On a
    # diagonal it is the tightest box around the same footprint.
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

    aim = _unit(face) or (1.0, 0.0)
    yaw = _angle(_yaw_facing(aim))
    ox = _snap_component(origin[0])
    oy = _snap_component(origin[1])
    ground = _ground_z(rail_z)
    dwarf_z = ground + dwarf_vertical()
    model = SNAGROAR_DWARF_MODEL if _is_snagroar() else DWARF_MODEL
    for head in group:
        head["dwarf"] = True
        head["mdl"] = model
        head["head_offset"] = (0.0, 0.0)
        head["mast"] = (ox, oy, dwarf_z)
        head["yaw"] = yaw
        head["face"] = aim
        head["pos"] = (ox, oy, dwarf_z)
        head["bracket"] = None
        _seat_head(head)


def _fail_clearance(entrance, station, clearance, heads, placed=False):

    # The run keeps the head. apply() prints this from result["warnings"].
    sx = float(station[0]) if station is not None else 0.0
    sy = float(station[1]) if station is not None else 0.0
    if placed:
        reason = "placed signal fouls"
    else:
        reason = "no mast (>= %.0f) or dwarf (>= %.0f) within %.0f" % (
            MAST_CLEAR,
            DWARF_CLEAR,
            MAST_SCAN,
        )
    return (
        "Interlocking entrance %s: %s at station %s, "
        "nearest clearance %.2f, heads %d"
        % (
            entrance,
            reason,
            tools.format_vector((sx, sy)),
            float(clearance),
            int(heads),
        )
    )


def _apply_mast(group, mast_xy, aim, dist, rail_z, guide):

    yaw = _angle(_yaw_facing(aim))
    mx = _snap_component(mast_xy[0])
    my = _snap_component(mast_xy[1])
    ground = _ground_z(rail_z)
    mast_z = ground + mast_vertical_offset()
    signal_dist = None
    for head in group:
        if signal_dist is None:
            signal_dist = float(head.get("spline_dist") or dist)
        head["mast_dist"] = dist
        head["dwarf"] = False
        head["yaw"] = yaw
        head["face"] = aim
        head["mast"] = (mx, my, mast_z)
        head["pos"] = (mx, my, mast_z)
        head["bracket"] = (mx, my, mast_z)
        head["bracket_yaw"] = yaw
        _seat_head(head)
        spline_dist = float(head.get("spline_dist") or dist)
        head["cs_pos"] = _cab_on_spline(guide, spline_dist, aim)
    return mx, my


def _place_interlocking_group(group, segments, owners=None, warnings=None, pieces=None):

    del owners
    if warnings is None:
        warnings = []
    sample = group[0]
    face = sample.get("face") or (1.0, 0.0)
    rail_z = float(sample.get("rail_z") or 0.0)
    entrance = sample.get("entrance")
    if pieces is not None:
        spline, start, lead = _approach_spline(pieces, sample)
    else:
        spline = list(sample.get("guide") or [sample.get("exit_pos") or sample["mast"]])
        start = plain_joint_distance()
        lead = 0.0
    sample["guide"] = spline
    for head in group:
        head["guide"] = spline
    points = None if lines.track_tree() is not None else _clearance_points(segments)
    spot = _choose_signal_spot(spline, face, start, points, segments)
    station = spot.get("station")
    if station is not None and len(station) > 2:
        rail_z = float(station[2])
    portal_dist = max(0.0, float(spot["dist"]) - float(lead))
    for head in group:
        head["spline_dist"] = float(spot["dist"])
        head["rail_z"] = rail_z
    if spot["kind"] == "mast":
        _apply_mast(group, spot["xy"], spot["aim"], portal_dist, rail_z, spline)
    else:
        _apply_dwarf(group, spot["xy"], spot["aim"], rail_z)
        for head in group:
            head["mast_dist"] = portal_dist
            head["cs_pos"] = _cab_on_spline(spline, spot["dist"], spot["aim"])
    _remember_signal_point(spot["xy"], rail_z)
    if spot.get("error"):
        warnings.append(
            "Interlocking entrance %s: no clear mast or dwarf; "
            "placed a dwarf on the engineer's right at the start distance, "
            "station %s, heads %d"
            % (
                entrance,
                tools.format_vector(
                    (float(spot["station"][0]), float(spot["station"][1]))
                ),
                len(group),
            )
        )


def _plant_best_clearance(group, sample, face, guide, rail_z, miss):

    # The noted candidate is the largest clearance. A tie keeps the mast,
    # which is tried first. No candidate at all keeps the exit mast.
    candidate = miss.get("candidate")
    if candidate is not None and candidate["kind"] == "mast":
        _apply_mast(
            group, candidate["xy"], candidate["aim"], candidate["dist"], rail_z, guide
        )
        return
    if candidate is not None:
        _apply_dwarf(group, candidate["xy"], candidate["aim"], rail_z)
        for head in group:
            head["mast_dist"] = candidate["dist"]
        return
    origin = sample.get("exit_pos") or sample.get("mast") or (0.0, 0.0)
    aim = _unit(face)
    if aim == (0.0, 0.0):
        aim = (1.0, 0.0)
    _apply_mast(group, (origin[0], origin[1]), aim, 0.0, rail_z, guide)


def _append_interlocking_entities(entities, brushes, group, group_key, system=None):

    sample = group[0]
    if sample.get("dwarf"):
        ordered = sorted(group, key=lambda head: head.get("ordinal", 0))
        model = SNAGROAR_DWARF_MODEL if _is_snagroar(system) else DWARF_MODEL
        for head in ordered:
            head["group_key"] = group_key
            head["mdl"] = head.get("mdl") or model
            entities.append(_head_entity(head))
        return
    if sample.get("stack"):
        mast_count = _head_count_of(sample)
    else:
        mast_count = max(len(group), 1)
    entities.append(
        {
            "classname": "prop_static",
            "mdl": sample.get("mast_model") or _mast_model(mast_count),
            "pos": sample["mast"],
            "ang": (0, _angle(sample["yaw"]), 0),
            "skin": 0,
            "visgroup": vmfpy.VISGROUP_SIGNALS,
            "group_key": group_key,
        }
    )
    if sample.get("stack"):
        if sample.get("bracket"):
            entities.append(
                {
                    "classname": "prop_static",
                    "mdl": sample.get("bracket_model") or BRACKET_TRIPLE,
                    "pos": sample["bracket"],
                    "ang": (0, _angle(sample.get("bracket_yaw", sample["yaw"])), 0),
                    "skin": 0,
                    "visgroup": vmfpy.VISGROUP_SIGNALS,
                    "group_key": group_key,
                }
            )
        sample["group_key"] = group_key
        entities.append(_head_entity(sample))
        for slave in sample.get("slaves") or []:
            entities.append(_slave_entity(slave, group_key))
        return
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


def _cs_along(guide, origin, aim):

    # The cab point is on the approach, ahead of the signal.
    if not guide or len(guide) < 2:
        return _point_from(origin, aim, cab_distance())
    pose = _pose_at(guide, min(float(cab_distance()), _polyline_length(guide)))
    if pose is None:
        return _point_from(origin, aim, cab_distance())
    return pose[0]


def _nudge_masts(pieces, heads):

    # Every mast walks its approach, right side first, and stays parallel
    # to the local tangent. A miss becomes a dwarf. If that misses too,
    # the best spot found is planted and listed as a warning.
    segments, owners = _track_segments(pieces)
    grouped = {}
    warnings = []
    for head in heads:
        grouped.setdefault(head["mast_key"], []).append(head)
    for group in grouped.values():
        _place_interlocking_group(group, segments, owners, warnings, pieces)
    return warnings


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

    # XY stays on the hammer grid. Z is the railhead. The RSG mesh puts
    # that railhead RAILHEAD_BELOW_ORIGIN below the prop origin; snapping
    # Z onto the 16-grid lifted graded nodes.
    return (
        _snap_component(point[0]),
        _snap_component(point[1]),
        int(round(float(point[2]) - RAILHEAD_BELOW_ORIGIN)),
    )


def _rail_cs(point):

    # Cab signal sits on the railhead between the rails. The XY is the
    # track point; its z is that point's grade, then the same railhead drop
    # the nodes use. It is not the signal head's height.
    return (
        _snap_component(point[0]),
        _snap_component(point[1]),
        int(round(float(point[2]) - RAILHEAD_BELOW_ORIGIN)),
    )


def _fmt(pos):

    return f"[{int(round(pos[0]))} {int(round(pos[1]))} {int(round(pos[2]))}]"


def _dump(path, payload):

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent="\t")
        handle.write("\n")
