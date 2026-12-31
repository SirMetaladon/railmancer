"""Switch ladders between parallel runs.

A ladder is inserted wherever the track count changes. The offset table,
step-over, and straight shims are unchanged. This module only adds the
level tangent zone those pieces already know how to leave and enter.

Switch geometry comes from TrackPack 3 parallel-siding filenames, plus
the gm_cascadia sidings in data/cascadia_models.json. The condensed
models (diverging leg longer than the main leg) are the ones used.
Extended models, where both legs are the same length, are ignored.
"""

import json
import os
import re

import numpy as np

from railmancer import tools, track, vmfpy, lines, cfg, joincheck

_CATALOG = None
_PARSED = None


class SwitchGeometryError(LookupError):
    """No condensed siding in this direction lands on the parallel grid."""


def _catalog_path():

    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "data", "trakpak3_models.json")


def _cascadia_models():

    # Not in the TrakPak3 manifest. scan_trakpak3.py --refresh rewrites
    # that file from the TP3 repo and would drop these.
    path = os.path.join(os.path.dirname(_catalog_path()), "cascadia_models.json")
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return [name.replace("\\", "/") for name in payload["models"]]


def catalog_models():

    global _CATALOG
    if _CATALOG is None:
        # The committed manifest is the full pack. Sidings are one family
        # inside it. An older catalog was a bare list of the same paths.
        from railmancer.trakpak_manifest import load_manifest

        models = load_manifest(_catalog_path())["models"]
        if isinstance(models, dict):
            names = [
                name
                for name, entry in models.items()
                if entry.get("family") == "sidings" or "/switches/sidings/" in name
            ]
        else:
            names = list(models)
        seen = set(names)
        for name in _cascadia_models():
            if name not in seen:
                names.append(name)
                seen.add(name)
        _CATALOG = names
    return list(_CATALOG)


def _token_pair(token):

    # "+0768x-0192" or "+0768x00000"
    left, right = token.split("x")
    return int(left), int(right)


def _solve_leg(change_x, change_y, direction):
    """Station and track index whose step is this filename displacement.

    Filenames store hammer offsets. Railmancer's model space mirrors X,
    which is the same convention as every other piece: Move = [-ChangeX,
    ChangeY, 0]. The along-track length is the station s where that Move
    equals move_in_trackspace(s, direction, t). For a 0fw piece that s is
    the larger component. On a slope the larger component is not s, because
    the parallel step is diagonal, so s is solved rather than assumed.
    """

    target = (-change_x, change_y)
    for tracks in range(-4, 5):
        for station in range(0, 8192 + 16, 16):
            step = track.move_in_trackspace(station, direction, tracks)
            if (
                abs(float(step[0]) - target[0]) < 1e-6
                and abs(float(step[1]) - target[1]) < 1e-6
            ):
                return station, tracks
    return 0, 0


def geometry_from_model(model_path):
    """Both legs of one siding, inferred from its filename."""

    name = model_path.replace("\\", "/").rsplit("/", 1)[-1]
    if name.endswith("_mn.mdl"):
        name = name[: -len("_mn.mdl")] + "_dv.mdl"
    stem = name[: -len(".mdl")] if name.endswith(".mdl") else name
    if stem.endswith("_dv"):
        stem = stem[: -len("_dv")]
    parts = stem.split("_")
    # p0fw_left_minr2048_+0768x00000_+1536x-0192
    direction = parts[0][1:]
    hand = parts[1]
    radius = int(parts[2].replace("minr", ""))
    main_x, main_y = _token_pair(parts[3])
    div_x, div_y = _token_pair(parts[4])
    main = _solve_leg(main_x, main_y, direction)
    diverging = _solve_leg(div_x, div_y, direction)
    exact = (
        main is not None
        and diverging is not None
        and main[1] == 0
        and abs(diverging[1]) == 1
    )
    short = main[0]
    long = diverging[0]
    track_delta = diverging[1]
    dv = model_path.replace("\\", "/")
    if dv.endswith("_mn.mdl"):
        dv = dv[: -len("_mn.mdl")] + "_dv.mdl"
    mn = dv[: -len("_dv.mdl")] + "_mn.mdl"
    record = {
        "kind": "switch",
        "Direction": direction,
        "StartDirection": direction,
        "EndDirection": direction,
        "hand": hand,
        "radius": radius,
        "short": short,
        "long": long,
        "track_delta": track_delta,
        "exact": exact,
        "condensed": exact and long > short,
        "dv": dv,
        "mn": mn,
        "model": dv,
        # valid_next_tracks reads these off every library entry. A switch
        # record without them raises KeyError the second time a mainline
        # is generated in one process.
        "GradeLevel": 0,
        "Radius": 0,
        "Length": 0,
    }
    if exact:
        record["MainMove"] = track.move_in_trackspace(short, direction, 0)
        record["DivMove"] = track.move_in_trackspace(long, direction, track_delta)
        record["Move"] = record["MainMove"]
    return record


def _parsed_catalog():

    global _PARSED
    if _PARSED is None:
        _PARSED = [geometry_from_model(model) for model in catalog_models()]
    return _PARSED


def _routes_for(record, previous):

    # build_track_library stores both legs as a list. Prefer that list.
    # Otherwise read the filename the same way a parsed switch does.
    if isinstance(previous, list) and len(previous) >= 2:
        return previous
    parsed = track.process_file(record["dv"])
    if len(parsed) >= 2:
        return parsed
    direction = record["StartDirection"]

    def one(move):
        move = list(move)
        if len(move) < 3:
            move.append(0)
        return {
            "Length": 0,
            "Radius": 0,
            "StartDirection": direction,
            "EndDirection": direction,
            "GradeLevel": 0,
            "Move": move,
            "ApproxGrade": 0,
            "RealGrade": 0,
        }

    if "MainMove" not in record:
        return parsed
    return [one(record["MainMove"]), one(record["DivMove"])]


def register_switch_library(library=None):
    """Make every catalog model resolvable as a three-ended switch.

    The geometry record replaces whatever build_track_library stored under
    the model name. The two route dicts have to ride along on the record,
    or the point pass later only has the main-leg Move.
    """

    target = track.track_model_library if library is None else library
    for record in _parsed_catalog():
        previous = target.get(record["dv"])
        if not isinstance(previous, list):
            previous = target.get(record["mn"])
        stored = dict(record)
        stored["routes"] = _routes_for(record, previous)
        target[record["dv"]] = stored
        target[record["mn"]] = stored
    return target


def select_switch(direction, hand):
    """Smallest condensed siding of this direction and hand.

    Hand is the side the diverging leg leaves toward ('left' or 'right'),
    decided by the track-count change, not by whichever file happens to
    be first in the catalog.
    """

    matches = [
        record
        for record in _parsed_catalog()
        if record["condensed"]
        and record["Direction"] == direction
        and record["hand"] == hand
        and record["track_delta"] == (-1 if hand == "left" else 1)
    ]
    if not matches:
        raise SwitchGeometryError(
            f"no condensed parallel siding for {direction} {hand} lands on the parallel grid"
        )
    # Smallest radius first, then the shortest diverging leg. That is the
    # condensed parallel siding, not the extended equal-leg model.
    matches.sort(key=lambda record: (record["radius"], record["long"], record["dv"]))
    return matches[0]


def normalize_join(spec):

    """How a run boundary attaches the side tracks.

    Missing or "switch" means every side gets a ladder, which is what the
    generator did before this key existed. "stub" leaves that side's new or
    ending tracks unpaired. A dict sets the two sides independently. A stub
    in the middle of one side is not supported: each switch's diverging end
    is the next switch's point, so a gap in the ladder is not a ladder.
    """

    def one(value):
        if value in ("switch", "stub"):
            return value
        return "switch"

    if spec is None or spec == "switch":
        return {"left": "switch", "right": "switch"}
    if spec == "stub":
        return {"left": "stub", "right": "stub"}
    if isinstance(spec, dict):
        return {"left": one(spec.get("left", "switch")), "right": one(spec.get("right", "switch"))}
    return {"left": "switch", "right": "switch"}


def switched_counts(before, after, join):

    """Counts the ladders actually build. A stub side keeps its old count."""

    join = normalize_join(join)
    before = (int(before[0]), int(before[1]))
    after = (int(after[0]), int(after[1]))
    return (
        before,
        (
            after[0] if join["left"] == "switch" else before[0],
            after[1] if join["right"] == "switch" else before[1],
        ),
    )


def _opposite(hand):

    return "right" if hand == "left" else "left"


def _increase_layout(before, after, direction):
    """One forward ladder, station 0 at the switch points.

    `before` is the smaller count. Both deltas are zero or positive.
    """

    sample = None
    for hand in ("left", "right"):
        try:
            sample = select_switch(direction, hand)
            break
        except SwitchGeometryError:
            continue
    if sample is None:
        raise SwitchGeometryError(
            f"no condensed parallel siding for {direction} lands on the parallel grid"
        )
    short = sample["short"]
    long = sample["long"]
    add_left = after[0] - before[0]
    add_right = after[1] - before[1]
    if add_left < 0 or add_right < 0:
        raise ValueError(f"increase layout got a decrease: {before} -> {after}")

    shared_root = before == (0, 0) and add_left > 0 and add_right > 0
    if add_left >= add_right:
        first, second = "left", "right"
        first_count, second_count = add_left, add_right
    else:
        first, second = "right", "left"
        first_count, second_count = add_right, add_left
    shift_second = shared_root and second_count > 0
    if first_count == 0:
        total = 0
    elif shift_second and first_count == second_count:
        # Both sides leave the same point. The second ladder starts at the
        # end of the first switch's main leg, so the zone grows by `short`.
        total = first_count * long + short
    else:
        total = first_count * long

    switches = []

    def add_side(side, count, shift):
        if count <= 0:
            return
        sign = -1 if side == "left" else 1
        root = -before[0] if side == "left" else before[1]
        for index in range(count):
            origin_s = (short if shift else 0) + index * long
            switches.append(
                {
                    "side": side,
                    "track": root + sign * index,
                    "origin_s": origin_s,
                    "main_s": origin_s + short,
                    "div_track": root + sign * (index + 1),
                    "div_s": origin_s + long,
                }
            )

    add_side(first, first_count, False)
    add_side(second, second_count, shift_second)
    return {
        "before": before,
        "after": after,
        "short": short,
        "long": long,
        "total": total,
        "switches": switches,
    }


def _overlapped(before, after, direction):

    """One zone that holds every ladder, instead of a merge zone then a split zone.

    Tracks that appear are a forward ladder rooted on the count at the start.
    Tracks that disappear are that same kind of ladder built on the count at
    the end, then run backwards. The zone is as long as the longer ladder,
    so the two sides share the mainline instead of sitting end to end.
    """

    before = (int(before[0]), int(before[1]))
    after = (int(after[0]), int(after[1]))
    peak = (max(before[0], after[0]), max(before[1], after[1]))
    grow = _increase_layout(before, peak, direction) if peak != before else None
    shrink = _increase_layout(after, peak, direction) if peak != after else None
    total = max(grow["total"] if grow else 0, shrink["total"] if shrink else 0)
    if grow and shrink and _mains_overlap(grow, shrink, total):
        # The reversed ladder is flipped around the zone end. Stock condensed
        # sidings are 2:1, so the main legs already abut. A shorter diverging
        # leg (the gm_cascadia 2-slope pieces are 704/1280) makes those spans
        # cross; extending the zone to both main legs puts the joint between them.
        total = max(total, grow["short"] + shrink["short"])
    return grow, shrink, total


def _mains_overlap(grow, shrink, total):

    def spans(layout, reverse):
        found = {}
        for switch in layout["switches"]:
            origin = _travel(switch["origin_s"], total, reverse)
            main = _travel(switch["main_s"], total, reverse)
            lo, hi = sorted((int(origin), int(main)))
            found.setdefault(switch["track"], []).append((lo, hi))
        return found

    backward = spans(shrink, True)
    for track, forward in spans(grow, False).items():
        for lo, hi in forward:
            for blo, bhi in backward.get(track, ()):
                if lo < bhi and blo < hi:
                    return True
    return False


def zone_length(before, after, direction, join=None):

    if tuple(before) == tuple(after):
        return 0
    _before, switched_after = switched_counts(before, after, join)
    return _overlapped(before, switched_after, direction)[2]


def _travel(station, total, reverse):

    return total - station if reverse else station


def _indices(mode):

    return range(-int(mode[0]), int(mode[1]) + 1)


def _station(origin, direction, heading, station, track_index):

    return track.updated_position(
        origin,
        track.move_in_trackspace(station, direction, track_index),
        heading,
    )


def place_transition(
    origin, direction, heading, before, after, join=None, signaling=None
):
    """Write the overlapped ladders and return the end node position.

    ``signaling`` is ``(incoming, outgoing)``. Each side is a ``(left, right)``
    count from the core, or None when that run signals every track.
    """

    if tuple(before) == tuple(after):
        return origin
    register_switch_library()
    _before, switched_after = switched_counts(before, after, join)
    grow, shrink, total = _overlapped(before, switched_after, direction)
    if total <= 0:
        return origin
    _place_overlapped(
        origin,
        direction,
        heading,
        grow,
        shrink,
        total,
        before,
        after,
        signaling,
    )
    return _station(origin, direction, heading, total, 0)


def corridor_segments(origin, direction, heading, mode, distance):
    """Start/end positions of every parallel track across a straight stretch."""

    segments = []
    if distance <= 0:
        return segments
    for index in range(-int(mode[0]), int(mode[1]) + 1):
        segments.append(
            (
                _station(origin, direction, heading, 0, index),
                _station(origin, direction, heading, distance, index),
            )
        )
    return segments


def _index_on(index, mode, bounds):

    if not (-int(mode[0]) <= int(index) <= int(mode[1])):
        return False
    if bounds is None:
        return True
    return -int(bounds[0]) <= int(index) <= int(bounds[1])


def _ladder_signaled(index, incoming, outgoing, signaling):

    # A ladder track is signaled when a run that actually has it says so.
    # None means that run did not narrow the range.
    sig_in, sig_out = (None, None) if not signaling else signaling
    return _index_on(index, incoming, sig_in) or _index_on(index, outgoing, sig_out)


def _place_overlapped(
    origin, direction, heading, grow, shrink, total, incoming, outgoing, signaling=None
):

    _place_layout(
        origin,
        direction,
        heading,
        [pair for pair in ((grow, False), (shrink, True)) if pair[0]],
        total,
        incoming,
        outgoing,
        signaling,
    )


def _place_layout(
    origin, direction, heading, layouts, total, incoming, outgoing, signaling=None
):

    points = {}
    occupied = {}

    def mark(track_index, station):
        points.setdefault(track_index, set()).add(int(station))

    for layout, reverse in layouts:
        _mark_switches(
            origin,
            direction,
            heading,
            layout,
            reverse,
            total,
            mark,
            occupied,
            incoming,
            outgoing,
            signaling,
        )

    for track_index in _indices(incoming):
        mark(track_index, 0)
    for track_index in _indices(outgoing):
        mark(track_index, total)

    for track_index, stations in points.items():
        ordered = sorted(stations)
        blocked = occupied.get(track_index, [])
        for start, end in zip(ordered, ordered[1:]):
            if any(lo == start and hi == end for lo, hi in blocked):
                continue
            gap = end - start
            if gap < 0:
                raise ValueError(f"negative switch fill {gap} on track {track_index}")
            if gap == 0:
                continue
            track.create_straight(
                _station(origin, direction, heading, start, track_index),
                gap,
                direction,
                heading,
                _ladder_signaled(track_index, incoming, outgoing, signaling),
                int(track_index) == 0,
            )


# Defaults match the two Bethlehem models. Config can name another pair.
_STAND_MODEL_DIVERGING = (
    "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl"
)
_STAND_MODEL_STRAIGHT = (
    "models/trakpak3_us/switchstands/bethlehem_51a_left.mdl"
)
_STAND_MODEL_DIVERGING_KEY = (
    "switch_stand_model_for_the_candidate_on_the_diverging_side"
)
_STAND_MODEL_STRAIGHT_KEY = (
    "switch_stand_model_for_the_candidate_on_the_straight_side"
)
_KEPT_STAND_CORRECTION_KEY = (
    "correct_kept_switch_stand_model_hand_to_match_the_side_of_the_turnout"
)
_MODEL_KEY = re.compile(r'("model"\s+")([^"]*)(")')


def _config_model(key, default):

    if not cfg.CFG:
        return default
    value = cfg.CFG.get(key, default)
    if not isinstance(value, str) or not value.strip():
        return default
    return value.strip()


def stand_model_on_diverging_side():

    return _config_model(_STAND_MODEL_DIVERGING_KEY, _STAND_MODEL_DIVERGING)


def stand_model_on_straight_side():

    return _config_model(_STAND_MODEL_STRAIGHT_KEY, _STAND_MODEL_STRAIGHT)


def kept_stand_correction_enabled():

    # Missing config, or a run that has not loaded it, keeps the default on.
    if not cfg.CFG:
        return True
    return cfg._flag(cfg.CFG.get(_KEPT_STAND_CORRECTION_KEY, True), True)


def turnout_hand(model):
    """'left' or 'right' when the switch filename names one diverging side.

    A wye names both legs and no single diverging side, so it returns None.
    """

    path = str(model or "").replace("\\", "/").lower()
    if "/switches/wyes/" in path:
        return None
    name = path.rsplit("/", 1)[-1]
    stem = name[:-4] if name.endswith(".mdl") else name
    tokens = stem.split("_")
    left = "left" in tokens
    right = "right" in tokens
    if left and not right:
        return "left"
    if right and not left:
        return "right"
    return None


def stand_candidate_models(model):
    """Models for the two collapse candidates, first then second.

    The first candidate sits on local -Y of the stand frame, the second on
    local +Y. At heading 0 the rail runs toward -X, so -Y is the left of
    travel and +Y is the right. A left-hand turnout diverges toward -Y, a
    right-hand turnout toward +Y. The candidate on the diverging side uses
    the right-hand stand, which points at that diverging rail. The candidate
    on the straight side uses the left-hand stand, which points across at
    the same diverging rail. A model with no clear hand keeps the right-hand
    stand on both candidates.
    """

    diverging = stand_model_on_diverging_side()
    straight = stand_model_on_straight_side()
    hand = turnout_hand(model)
    if hand == "left":
        return diverging, straight
    if hand == "right":
        return straight, diverging
    return diverging, diverging


def stand_model_hand(model):
    """'left' or 'right' when the stand filename ends in that hand."""

    name = str(model or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name.endswith("_left.mdl"):
        return "left"
    if name.endswith("_right.mdl"):
        return "right"
    return None


def model_with_stand_hand(model, hand):
    """Same stand path with the trailing left/right hand swapped."""

    text = str(model or "")
    lower = text.lower()
    if lower.endswith("_left.mdl"):
        return text[: -len("_left.mdl")] + f"_{hand}.mdl"
    if lower.endswith("_right.mdl"):
        return text[: -len("_right.mdl")] + f"_{hand}.mdl"
    return None


def stand_local_y(stand_pos, switch_pos, yaw, start_direction):
    """Stand offset on the local Y of the stand frame. Negative is candidate 1."""

    angle = float(yaw) + track.direction_to_angle(start_direction)
    delta = np.asarray(stand_pos, dtype=float) - np.asarray(switch_pos, dtype=float)
    local = tools.rot3(delta, -angle)
    return float(local[1])


def expected_stand_model_hand(turnout, local_y):
    """Stand-model hand for a stand on this side of the turnout.

    local_y < 0 is the first candidate side, local_y > 0 the second.
    """

    if turnout not in ("left", "right") or abs(float(local_y)) < 1e-6:
        return None
    on_diverging = (turnout == "left" and local_y < 0) or (
        turnout == "right" and local_y > 0
    )
    return "right" if on_diverging else "left"


def _parse_xyz(text):

    parts = str(text or "").split()
    if len(parts) < 3:
        return None
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError:
        return None


def _replace_entity_model(block, new_model):

    replaced, count = _MODEL_KEY.subn(
        lambda match: match.group(1) + new_model + match.group(3),
        block,
        count=1,
    )
    if count != 1:
        return block
    return replaced


def correct_switch_stand_models(text):
    """Swap a kept stand's model when it is the wrong hand for its side.

    A stand is matched to a turnout by lever name, the same rule the keep
    path uses: the switch ``lever`` and the stand ``targetname``. Only the
    model value changes. Position, angles, name, and every other key stay.
    A wye, a stand with no matching turnout, or a model that is not a
    left/right stand is left alone.

    Returns ``(new_text, swaps)``. Each swap is a dict with the lever,
    origin, old model, and new model.
    """

    from railmancer import vmfparse

    if not text:
        return text, []

    blocks = vmfparse.parse_blocks(text)
    switches_by_lever = {}
    stands = []
    for block in blocks:
        if block.name != "entity" or block.close_brace < 0:
            continue
        start = vmfparse.line_start(text, block.start)
        end = block.close_brace + 1
        body = text[start:end]
        keys = vmfparse.read_keys(body)
        classname = keys.get("classname")
        model = keys.get("model") or ""
        if classname == "tp3_switch_lever_anim":
            stands.append((start, end, keys))
            continue
        if "switches" not in model.replace("\\", "/"):
            continue
        lever = keys.get("lever")
        if not lever or str(lever) in switches_by_lever:
            continue
        origin = _parse_xyz(keys.get("origin"))
        angles = _parse_xyz(keys.get("angles"))
        if origin is None or angles is None:
            continue
        data = track.process_file(model, announce=False)
        if not data:
            continue
        switches_by_lever[str(lever)] = {
            "model": model,
            "origin": origin,
            "yaw": float(angles[1]),
            "start": data[0]["StartDirection"],
            "hand": turnout_hand(model),
        }

    swaps = []
    replacements = []
    for start, end, keys in stands:
        lever = keys.get("targetname")
        switch = switches_by_lever.get(str(lever) if lever else "")
        if switch is None or switch["hand"] is None:
            continue
        stand_pos = _parse_xyz(keys.get("origin"))
        if stand_pos is None:
            continue
        current = keys.get("model") or ""
        current_hand = stand_model_hand(current)
        if current_hand is None:
            continue
        local_y = stand_local_y(
            stand_pos, switch["origin"], switch["yaw"], switch["start"]
        )
        wanted = expected_stand_model_hand(switch["hand"], local_y)
        if wanted is None or wanted == current_hand:
            continue
        new_model = model_with_stand_hand(current, wanted)
        if not new_model or new_model == current:
            continue
        replacements.append((start, end, _replace_entity_model(text[start:end], new_model)))
        swaps.append(
            {
                "lever": str(lever),
                "origin": keys.get("origin"),
                "old": current,
                "new": new_model,
            }
        )

    if not replacements:
        return text, []
    replacements.sort(key=lambda item: item[0])
    pieces = []
    cursor = 0
    for start, end, body in replacements:
        pieces.append(text[cursor:start])
        pieces.append(body)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), swaps


def add_switch_stand(position, yaw, start_direction, lever_id, model=None):

    # Two-option stand and gravel. Collapse keeps the side farther from the rails.
    # Same offsets the importer has always used, including siding and hammer switches.

    StandAngle = yaw + track.direction_to_angle(start_direction)

    StandPos1 = np.add(
        position,
        tools.rot3(np.array([-110, -100, -17.5]), StandAngle),
    )

    StandPos2 = np.add(position, tools.rot3(np.array([-110, 100, -17.5]), StandAngle))

    GravelPos1 = np.add(position, tools.rot3(np.array([-110, 0, 0]), StandAngle))
    GravelPos2 = np.add(position, tools.rot3(np.array([-110, 0, 0]), StandAngle))
    # models/trakpak3_us/switchstands/bethlehem_51a_right.mdl
    # models/trakpak3_us/switchstands/bethlehem_51a_left.mdl
    # models/trakpak3_us/switchstands/racor_112e_right.mdl
    # models/trakpak3_common/ballast/ballast_pile_switch.mdl
    StandMdl1, StandMdl2 = stand_candidate_models(model)

    vmfpy.add_entity(
        [
            ["collapse", StandPos1, StandPos2],
            {
                "pos": StandPos1,
                "mdl": StandMdl1,
                "ang": (0, StandAngle, 0),
                "lever": lever_id,
                "classname": "tp3_switch_lever_anim",
                "visgroup": vmfpy.VISGROUP_SWITCH_STANDS,
            },
            {
                "pos": StandPos2,
                "mdl": StandMdl2,
                "ang": (0, 180 + StandAngle, 0),
                "lever": lever_id,
                "classname": "tp3_switch_lever_anim",
                "visgroup": vmfpy.VISGROUP_SWITCH_STANDS,
            },
        ]
    )

    vmfpy.add_entity(
        [
            ["collapse", StandPos1, StandPos2],
            {
                "pos": GravelPos1,
                "mdl": "models/trakpak3_common/ballast/ballast_pile_switch.mdl",
                "ang": (0, 180 + StandAngle, 0),
                "classname": "prop_static",
                "visgroup": vmfpy.VISGROUP_SWITCH_STANDS,
            },
            {
                "pos": GravelPos2,
                "mdl": "models/trakpak3_common/ballast/ballast_pile_switch.mdl",
                "ang": (0, StandAngle, 0),
                "classname": "prop_static",
                "visgroup": vmfpy.VISGROUP_SWITCH_STANDS,
            },
        ]
    )


def _mark_switches(
    origin,
    direction,
    heading,
    layout,
    reverse,
    total,
    mark,
    occupied,
    incoming=(0, 0),
    outgoing=(0, 0),
    signaling=None,
):

    from railmancer import parser

    for switch in layout["switches"]:
        hand = _opposite(switch["side"]) if reverse else switch["side"]
        spec = select_switch(direction, hand)
        origin_s = _travel(switch["origin_s"], total, reverse)
        main_s = _travel(switch["main_s"], total, reverse)
        div_s = _travel(switch["div_s"], total, reverse)
        yaw = heading + 180 if reverse else heading
        position = _station(origin, direction, heading, origin_s, switch["track"])
        lever_id = parser.get_lever()
        signaled = _ladder_signaled(
            switch["track"], incoming, outgoing, signaling
        )
        switch_ent = {
            "classname": "tp3_switch",
            "pos": position,
            "ang": (0, yaw, 0),
            "mdl": spec["mn"],
            "visgroup": "23",
            "lever": lever_id,
            "signaled": signaled,
            "extra_visgroups": track.extra_track_visgroups(
                signaled, int(switch["track"]) == 0
            ),
        }
        vmfpy.add_entity(switch_ent)
        # Both legs. The record's "routes" list is what a parsed switch of
        # this model would have been walked as, one Bezier chain per leg.
        track.add_lines_from_track(
            position,
            track.track_model_library[spec["mn"]],
            yaw,
            lines.SOURCE_TRACKHAMMER,
            owner=id(switch_ent),
        )
        add_switch_stand(
            position, yaw, spec["StartDirection"], lever_id, spec["mn"]
        )
        mark(switch["track"], origin_s)
        mark(switch["track"], main_s)
        mark(switch["div_track"], div_s)
        lo, hi = sorted((int(origin_s), int(main_s)))
        occupied.setdefault(switch["track"], []).append((lo, hi))


def _linking_enabled():

    # Missing config, or a run that has not loaded it, keeps the default on.
    if not cfg.CFG:
        return True
    value = cfg.CFG.get(
        "link_switch_stands_of_directly_connected_diverging_legs", True
    )
    return cfg._flag(value, True)


def _model_routes(model):

    name = str(model or "").replace("\\", "/")
    data = track.track_model_library.get(name)
    if data is None:
        data = track.track_model_library.get(model)
    if isinstance(data, dict) and data.get("kind") == "switch":
        routes = data.get("routes")
        if isinstance(routes, list) and len(routes) >= 2:
            return routes
        if "MainMove" in data and "DivMove" in data:
            direction = data.get("StartDirection") or "0fw"
            return [
                {"Move": data["MainMove"], "StartDirection": direction},
                {"Move": data["DivMove"], "StartDirection": direction},
            ]
    if isinstance(data, list) and len(data) >= 2:
        return data
    try:
        parsed = track.process_file(name, announce=False)
    except (IndexError, ValueError, ZeroDivisionError, KeyError, TypeError):
        return []
    if isinstance(parsed, list) and len(parsed) >= 2:
        return parsed
    return []


def _shift_move(origin, move, yaw):

    rotated = tools.rot_orth(list(move)[:3], yaw)
    return [
        float(origin[0]) + float(rotated[0]),
        float(origin[1]) + float(rotated[1]),
        float(origin[2]) + float(rotated[2]),
    ]


def _switch_ends(entity):

    model = str(entity.get("mdl") or "").replace("\\", "/")
    # A wye has two diverging legs. Linking those is a later build.
    if "/wyes/" in model:
        return None
    routes = _model_routes(model)
    if len(routes) < 2:
        return None
    origin = entity.get("pos")
    if origin is None:
        return None
    yaw = entity.get("ang", (0, 0, 0))
    if not isinstance(yaw, (int, float)):
        yaw = yaw[1]
    return {
        "points": joincheck.position_key(origin),
        "main": joincheck.position_key(
            _shift_move(origin, routes[0].get("Move") or (0, 0, 0), yaw)
        ),
        "div": joincheck.position_key(
            _shift_move(origin, routes[1].get("Move") or (0, 0, 0), yaw)
        ),
        "lever": str(entity.get("lever") or ""),
        "model": model,
        "xover": "/xovers/" in model,
    }


def _switch_joints(switch):

    # Points stay the prop origin, the same joint the rest of the map uses.
    return {switch["points"], switch["main"], switch["div"]}


def _pair_kind(first, second):

    # Each diverging end has to land on the other switch. Which of that
    # switch's three joints it lands on does not matter. A one-way contact
    # is a ladder and stays unlinked.
    if first["div"] not in _switch_joints(second):
        return None
    if second["div"] not in _switch_joints(first):
        return None
    if first["div"] == second["div"]:
        return "diverging-ends"
    if first["div"] == second["points"] and second["div"] == first["points"]:
        return "mutual-points"
    return "mutual-touch"


def _stand_entities(entities):

    found = {}
    for ent in entities:
        options = []
        if isinstance(ent, dict):
            options = [ent]
        elif isinstance(ent, list):
            options = [item for item in ent[1:] if isinstance(item, dict)]
        for option in options:
            if option.get("classname") != "tp3_switch_lever_anim":
                continue
            lever = str(option.get("lever") or "")
            if lever:
                found.setdefault(lever, []).append(option)
    return found


def link_directly_connected_diverging_stands():
    """Write linked_stand on one stand of each directly connected pair.

    A pair is two switches where each diverging end lands on the other
    switch. That includes diverging ends that meet, and the xover layout
    where each diverging end sits on the other switch's points. A one-way
    contact is a ladder and is skipped. Plain track between switches is
    not followed. A switch with more than one partner is left unlinked.
    """

    if not _linking_enabled():
        return []

    entities = vmfpy.get_entities()
    switches = []
    for ent in entities:
        if not isinstance(ent, dict) or ent.get("classname") != "tp3_switch":
            continue
        ends = _switch_ends(ent)
        if ends and ends["lever"]:
            switches.append(ends)

    partners = {index: [] for index in range(len(switches))}
    kinds = {}
    for i, first in enumerate(switches):
        for j in range(i + 1, len(switches)):
            kind = _pair_kind(first, switches[j])
            if not kind:
                continue
            partners[i].append(j)
            partners[j].append(i)
            kinds[(i, j)] = kind

    stands = _stand_entities(entities)
    linked = []
    ambiguous = []
    for i, first in enumerate(switches):
        matches = partners[i]
        if len(matches) > 1:
            names = [switches[j]["lever"] for j in matches]
            ambiguous.append((first["lever"], names))
            continue
        if len(matches) != 1:
            continue
        j = matches[0]
        if j < i or len(partners[j]) != 1:
            continue
        second = switches[j]
        writers = stands.get(first["lever"]) or []
        if not writers or not (stands.get(second["lever"]) or []):
            continue
        for stand in writers:
            stand["linked_stand"] = second["lever"]
        linked.append(
            {
                "from": first["lever"],
                "to": second["lever"],
                "kind": kinds[(i, j)],
                "xover": first["xover"] or second["xover"],
            }
        )

    if linked:
        tools.note(
            "Linked "
            f"{len(linked)} switch-stand pair"
            f"{'' if len(linked) == 1 else 's'} "
            "whose diverging legs connect directly."
        )
    for lever, names in ambiguous:
        tools.warning(
            f"Left {lever} unlinked: diverging legs connect to more than one "
            f"switch ({', '.join(names)})."
        )
    xover_linked = [pair for pair in linked if pair["xover"]]
    xover_unlinked = [
        item["lever"]
        for item in switches
        if item["xover"]
        and not any(
            item["lever"] in (pair["from"], pair["to"]) for pair in linked
        )
    ]
    if xover_linked or xover_unlinked:
        if xover_linked:
            shown = ", ".join(
                f"{pair['from']}->{pair['to']}" for pair in xover_linked
            )
            tools.note(f"Xover stands linked: {shown}.")
        if xover_unlinked:
            tools.note("Xover stands not linked: " + ", ".join(xover_unlinked) + ".")
    return linked
