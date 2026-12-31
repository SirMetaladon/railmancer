"""Cap open track ends with a matching angled end piece and car stop.

An open end is a joint-census endpoint that only one track piece lands on.
The joint keys are the same position-and-heading keys ``joincheck`` uses.
A track end piece already on that stub is left alone. A bumper with no
track end does not count as capped.

The end piece matches the last piece's direction at that open end.
The origin sits on the open end, at the last piece's Z. Yaw continues the
rail: the same yaw when the open end is the piece's far end, and that yaw
plus 180 when the open end is the piece origin. The car stop uses the same
yaw and Z. Its offset is in the track end's own yaw frame.

Some direction labels are an existing piece turned in place. 8lt and 8rt
are 0fw turned 90 degrees, and 4rt is 4lt turned 90 degrees, the same
rule ``convert_length_to_mdl`` and ``straight_prop_yaw`` already use.
6 and 7 are the 2lt and 1lt pieces turned 90 degrees. Those ends get the
real model, with the extra yaw that puts its heading on the rail.
"""

from railmancer import cfg, joincheck, lines, tools, track, vmfpy
from railmancer.switches import geometry_from_model

# Bumper origin minus track-end origin, in the track end's yaw frame
# (along, side). Only the models that actually exist are listed. A rotated
# label uses the real model's offset after the extra yaw is applied.
_BUMPER_OFFSET = {
    "0fw": (-64, 0),
    "1lt": (-64, -16),
    "1rt": (-64, 16),
    "2lt": (-64, -32),
    "2rt": (-64, 32),
    "4lt": (-48, -48),
}

# Direction label -> (model token, extra yaw). Extra yaw is the turn that
# takes the model's heading onto that label's heading.
# 8rt: 0fw (-4, 0) turned -90 is (0, 4). 8lt turned +90 is (0, -4).
# 4rt: 4lt turned -90, same as straight_prop_yaw.
# 6lt/6rt: 2lt turned +90 / -90. 7lt/7rt: 1lt turned +90 / -90.
_ROTATED_END = {
    "8lt": ("0fw", 90),
    "8rt": ("0fw", -90),
    "4rt": ("4lt", -90),
    "6lt": ("2lt", 90),
    "6rt": ("2lt", -90),
    "7lt": ("1lt", 90),
    "7rt": ("1lt", -90),
}

_TRACK_END_SKIN = 0
_BUMPER_SKIN = 3
# Handmade stubs sometimes sit one grid step off the rail end. A track end
# origin inside this distance already caps that stub.
_ALREADY_CAPPED_DISTANCE = 16


def enabled():

    if not isinstance(cfg.CFG, dict) or not cfg.CFG:
        return True
    return bool(cfg.CFG.get("cap_open_track_ends_enabled", True))


def cap_open_ends(entities=None):
    """Place a track end and bumper on every uncapped open end.

    Returns the list of placement dicts. Each placement is also printed.
    """

    if not enabled():
        tools.note("open track ends: capping is off")
        return []

    if entities is None:
        entities = vmfpy.Entities

    props = _track_props(entities)
    ends = []
    for prop in props:
        ends.extend(_piece_ends(prop))

    counts = {}
    owners = {}
    for end in ends:
        counts[end["key"]] = counts.get(end["key"], 0) + 1
        owners.setdefault(end["key"], []).append(end)

    capped_origins = [
        end["pos"] for end in ends if end["track_end"] and end["which"] == "start"
    ]

    placements = []
    skipped = 0
    open_keys = [key for key, count in counts.items() if count == 1]
    capping = tools.progress("Capping", len(open_keys))
    for cap_index, key in enumerate(open_keys, 1):
        end = owners[key][0]
        if end["track_end"] or _already_capped(end["pos"], capped_origins):
            skipped += 1
            capping(cap_index)
            continue
        placed = _place_cap(end)
        if placed is None:
            tools.warning(
                "open track end at "
                f"{_fmt_pos(end['pos'])} heading {end['direction']} "
                "has no matching end_ang piece"
            )
            capping(cap_index)
            continue
        placements.append(placed)
        capping(cap_index)
    capping.finish()

    tools.note(
        f"Capped {len(placements)} open track ends"
        + (f"; {skipped} already had a track end piece" if skipped else "")
        + "."
    )
    _print_placements(placements)
    return placements


def _print_placements(placements):

    # One heading per model and yaw. Each end still names its origin,
    # bumper model, and bumper origin, so the grouped list loses nothing.
    groups = []
    index = {}
    for placed in placements:
        key = (
            placed["end_model"],
            placed["bumper_model"],
            _fmt_yaw(placed["yaw"]),
        )
        if key not in index:
            index[key] = len(groups)
            groups.append((key, []))
        groups[index[key]][1].append(placed)
    for (end_model, bumper_model, yaw), items in groups:
        tools.note(f"  {end_model} / {bumper_model}, yaw {yaw} ({len(items)}):")
        for placed in items:
            tools.note(
                f"    {_fmt_pos(placed['end_pos'])} "
                f"bumper {_fmt_pos(placed['bumper_pos'])}"
            )


def bumper_offset(direction):
    """Along/side bumper offset for one real end_ang token, or None."""

    return _BUMPER_OFFSET.get(direction)


def end_piece_for(direction, place_yaw):
    """Model token and yaw for an open end, or None if no piece fits.

    ``place_yaw`` is the yaw that continues the rail for ``direction``.
    A rotated label keeps that heading by turning the real model.
    """

    model_dir, extra = _ROTATED_END.get(direction, (direction, 0))
    if model_dir not in _BUMPER_OFFSET:
        return None
    return model_dir, _norm_yaw(float(place_yaw) + extra)


def _norm_yaw(yaw):

    value = float(yaw) % 360.0
    if abs(value) < 1e-6 or abs(value - 360.0) < 1e-6:
        return 0.0
    return value


def _track_props(entities):

    props = []
    for ent in entities:
        if not isinstance(ent, dict) or "mdl" not in ent or "pos" not in ent:
            continue
        model = str(ent.get("mdl") or "").replace("\\", "/")
        if "trakpak" not in model.lower():
            continue
        if "/bumpers/" in model.lower():
            continue
        if _geometry(model) is None:
            continue
        props.append(ent)
    return props


def _geometry(model):

    model = str(model).replace("\\", "/")
    data = track.track_model_library.get(model)
    if data is None:
        # Import stores the path Hammer wrote. The library keys use "/".
        for key, value in track.track_model_library.items():
            if key.replace("\\", "/") == model:
                data = value
                break
    routes = _routes_of(data)
    plain = None if routes else _plain_of(data)
    if routes or plain:
        return data
    if "/switches/sidings/" in model:
        record = geometry_from_model(model)
        if record.get("MainMove") is not None:
            return record
    try:
        parsed = track.process_file(model, announce=False)
    except (IndexError, ValueError, ZeroDivisionError):
        parsed = []
    return parsed or None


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


def _yaw(prop):

    ang = prop.get("ang", (0, 0, 0))
    if isinstance(ang, (int, float)):
        return float(ang)
    return float(ang[1])


def _shift(origin, move, yaw):

    move = list(move) + [0] * (3 - len(list(move)))
    rotated = tools.rot_orth(move, yaw)
    return [
        float(origin[0]) + float(rotated[0]),
        float(origin[1]) + float(rotated[1]),
        float(origin[2]) + float(rotated[2]),
    ]


def _heading(direction, yaw):

    return tools.rot_orth(track.get_heading(direction), yaw)


def _piece_ends(prop):

    model = str(prop.get("mdl") or "").replace("\\", "/")
    data = _geometry(model)
    if data is None:
        return []
    origin = [float(v) for v in list(prop["pos"])[:3]]
    yaw = _yaw(prop)
    track_end = "/trackends/" in model.lower()
    routes = _routes_of(data)
    ends = []
    if routes:
        start_dir = routes[0].get("StartDirection") or "0fw"
        if track.get_heading(start_dir) is None:
            return []
        ends.append(
            _end_record(
                origin,
                start_dir,
                yaw + 180,
                yaw,
                "start",
                track_end,
                prop,
            )
        )
        for index, route in enumerate(routes):
            end_dir = route.get("EndDirection") or start_dir
            if track.get_heading(end_dir) is None:
                continue
            far = _shift(origin, route.get("Move") or (0, 0, 0), yaw)
            ends.append(
                _end_record(
                    far,
                    end_dir,
                    yaw,
                    yaw,
                    f"leg{index}",
                    track_end,
                    prop,
                )
            )
        return ends

    plain = _plain_of(data)
    if plain is None:
        return []
    start_dir = plain.get("StartDirection") or "0fw"
    end_dir = plain.get("EndDirection") or start_dir
    if track.get_heading(start_dir) is None or track.get_heading(end_dir) is None:
        return []
    far = _shift(origin, plain.get("Move") or (0, 0, 0), yaw)
    ends.append(
        _end_record(origin, start_dir, yaw + 180, yaw, "start", track_end, prop)
    )
    ends.append(_end_record(far, end_dir, yaw, yaw, "end", track_end, prop))
    return ends


def _end_record(pos, direction, place_yaw, piece_yaw, which, track_end, prop):

    tangent = _heading(direction, piece_yaw)
    return {
        "key": joincheck.endpoint_key(pos, tangent),
        "pos": [float(pos[0]), float(pos[1]), float(pos[2])],
        "direction": direction,
        "place_yaw": _norm_yaw(place_yaw),
        "which": which,
        "track_end": track_end,
        "prop": prop,
    }


def _already_capped(pos, capped_origins):

    for origin in capped_origins:
        if joincheck.position_key(origin) == joincheck.position_key(pos):
            return True
        dx = float(origin[0]) - float(pos[0])
        dy = float(origin[1]) - float(pos[1])
        dz = float(origin[2]) - float(pos[2])
        if (dx * dx + dy * dy + dz * dz) ** 0.5 <= _ALREADY_CAPPED_DISTANCE:
            return True
    return False


def _pack_root(model):

    parts = str(model).replace("\\", "/").split("/")
    if len(parts) >= 2 and parts[0] == "models":
        return "/".join(parts[:2])
    return "models/trakpak3_rsg"


def _place_cap(end):

    direction = end["direction"]
    chosen = end_piece_for(direction, end["place_yaw"])
    if chosen is None:
        return None
    model_dir, yaw = chosen
    offset = bumper_offset(model_dir)

    last = end["prop"]
    root = _pack_root(last.get("mdl") or "")
    end_model = f"{root}/spl/trackends/end_ang{model_dir}.mdl"
    bumper_model = f"{root}/spl/bumpers/carstop_ang{model_dir}.mdl"
    origin = [
        int(round(end["pos"][0])),
        int(round(end["pos"][1])),
        int(round(end["pos"][2])),
    ]
    along, side = offset
    shifted = tools.rot_orth((along, side, 0), yaw)
    bumper_pos = [
        int(round(origin[0] + float(shifted[0]))),
        int(round(origin[1] + float(shifted[1]))),
        origin[2],
    ]

    end_ent = {
        "pos": tuple(origin),
        "mdl": end_model,
        "ang": (0, yaw, 0),
        "skin": _TRACK_END_SKIN,
    }
    bumper_ent = {
        "pos": tuple(bumper_pos),
        "mdl": bumper_model,
        "ang": (0, yaw, 0),
        "skin": _BUMPER_SKIN,
    }
    _copy_visgroups(last, end_ent)
    _copy_visgroups(last, bumper_ent)
    vmfpy.add_entity(end_ent)
    vmfpy.add_entity(bumper_ent)

    routes = track.process_file(end_model, announce=False)
    if routes:
        source = (
            lines.SOURCE_TRACKHAMMER
            if str(last.get("visgroup") or "") == vmfpy.VISGROUP_NEW_TRACK
            else lines.SOURCE_HANDMADE
        )
        track.add_lines_from_track(
            origin, routes, yaw, source, owner=id(end_ent)
        )

    return {
        "end_model": end_model.rsplit("/", 1)[-1],
        "bumper_model": bumper_model.rsplit("/", 1)[-1],
        "end_pos": origin,
        "bumper_pos": bumper_pos,
        "yaw": yaw,
        "direction": direction,
        "model_direction": model_dir,
    }


def _copy_visgroups(source, dest):

    if source.get("visgroups"):
        dest["visgroups"] = list(source["visgroups"])
        dest["visgroup"] = source.get("visgroup", source["visgroups"][0])
    elif source.get("visgroup") not in (None, ""):
        dest["visgroup"] = source["visgroup"]
    if source.get("extra_visgroups"):
        dest["extra_visgroups"] = list(source["extra_visgroups"])
    if "signaled" in source:
        dest["signaled"] = source["signaled"]


def _fmt_pos(pos):

    return tools.format_vector(list(pos)[:3])


def _fmt_yaw(yaw):

    value = float(yaw)
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:g}"
