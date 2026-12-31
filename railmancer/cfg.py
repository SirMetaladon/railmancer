from railmancer import settings, tools
import os
import random, math

# This file handles all interactions between Railmancer and the Configuration file, sets defaults, and interpets information.
CFG: dict = {}


def resolve_config_path(path):

    # An absolute path is used as given. A relative path that exists from
    # the working directory still works. Otherwise the file beside this
    # module is the config, so the IDE can launch from another folder.
    if path and os.path.isabs(path):
        return path
    here = os.path.dirname(os.path.abspath(__file__))
    beside = os.path.join(here, "config.json")
    if path and os.path.isfile(path):
        return path
    if os.path.isfile(beside):
        return beside
    return path or beside


def _loud(title, detail):

    tools.warning(f"{title}: {detail}")


def initialize(path: str):

    global CFG

    path = resolve_config_path(path)
    if not os.path.isfile(path):
        _loud(
            "CONFIG NOT FOUND",
            f"{path}\nExpected railmancer/config.json next to the railmancer package.",
        )
        raise SystemExit(1)

    CFG = tools.import_json(path)

    if not isinstance(CFG, dict) or not isinstance(CFG.get("Biomes"), dict):
        _loud(
            "CONFIG UNUSABLE",
            f"{path}\nBiomes is missing, so the file did not load as a Railmancer config.",
        )
        raise SystemExit(1)

    # hardcoded source limit
    CFG["max_mapsize"] = 32768

    # this is the default CFG data, format label, default, min, max
    Expecting = [
        ["sector_real_size", 4080, 16, CFG["max_mapsize"]],
        ["prop_group_subdivisions", 4, 1, 64],
        ["noise_grid_per_sector", 25, 1, 1000],
        ["line_maximum_poll_point_distance", 25, 1, 1000],
        ["displacement_target_size", 1088, 16, 65536],
        ["sector_snap_grid", 16, 1, 128],
        ["sector_minimum_height", 1824, 0, CFG["max_mapsize"]],
        ["sector_maximum_height", 4000, 0, CFG["max_mapsize"]],
        ["sector_minimum_track_depth", 128, 0, CFG["max_mapsize"]],
        ["sector_corkscrew_track_clearance", 250, 0, CFG["max_mapsize"]],
        ["sector_corkscrew_prefer_height", 0, 0, 1],
        # Real-unit floor gap past which two sectors do not share a wall.
        ["sector_connection_maximum_cliff", 1000, 0, CFG["max_mapsize"]],
        # Free bands near fitted sectors at the same height. 0 turns that knob off.
        ["sector_scenery_manhattan", 1, 0, 32],
        ["sector_scenery_neighbors", 3, 0, 4],
        ["noise_floor_ceiling_spillover_slope", 2, 0, 100],
        [
            "trackhammer_minimum_allowed_distance_from_edge_of_map",
            1000,
            0,
            CFG["max_mapsize"],
        ],
        ["trackhammer_block_standoff_distance", 3000, 1, 99999],
        ["trackhammer_block_size_horizontal", 2000, 100, 6000],
        ["trackhammer_attempt_limit", 250000, 1, 10000000000000000],
        ["trackhammer_fit_run_length", 1, 0, 1],
        # Same redraw budget the start pool and the rollback backstop share.
        ["trackhammer_root_and_backstop_redraw_limit", 3, 0, 1000000],
        # Plain track between ladders may finish this far short or long.
        ["run_length_tolerance", 1000, 0, CFG["max_mapsize"]],
        # info_null markers sit this far above the track-piece origin.
        ["marker_z_offset", 64, 0, 4096],
        # Lateral offset for mileposts and warps, same scale as a switch stand.
        ["side_offset", 100, 1, 4096],
    ]

    # Integers and floats are clamped separately so a 1.5 does not get truncated.
    TrackLimits = []

    # need a mechanism in here for double checking the following:
    # Is sector size a multiple of snap size?
    # Is wall height a multiple of snap size?
    # Is Displacements per Sector an integer?

    for Entry in Expecting:

        CFG[Entry[0]] = int(min(max(CFG.get(Entry[0], Entry[1]), Entry[2]), Entry[3]))

    # convert_bezier_to_points uses np.linspace(0, 1, int(chord/d)+1), so the
    # worst sample gap is just under 2*d. A track can cross a wall midway
    # between samples; warn when 1.5 * (worst_gap/2) exceeds clearance.
    poll_distance = CFG["line_maximum_poll_point_distance"]
    worst_gap = 2 * poll_distance
    if (worst_gap / 2) * 1.5 > CFG["sector_corkscrew_track_clearance"]:
        tools.warning(
            "WARNING: sector_corkscrew_track_clearance "
            f"({CFG['sector_corkscrew_track_clearance']}) is below 1.5 * half the "
            "worst track-sample gap. line_maximum_poll_point_distance is "
            f"{poll_distance} (worst gap {worst_gap}). A rail crossing a sector "
            "wall can be missed, and a corkscrew link may be cut under it."
        )

    # "down" keeps the lowest rail in the cell and requires the next track
    # to pass at least trackhammer_height_clearance underneath it.
    height_direction = (
        str(CFG.get("trackhammer_height_direction", "up")).strip().lower()
    )
    CFG["trackhammer_height_direction"] = (
        height_direction if height_direction in ("up", "down") else "up"
    )

    # Exact vertical gap for height mode, in map units. Defaults to one
    # sector_minimum_height (1200 in the shipped config). That is the same
    # floor-to-ceiling the terrain sectors already use, and it replaces the
    # layers-mode gap of two block layers (2 * sector_minimum_height * 1.05,
    # about 2520) with a distance the next rail can clear exactly.
    try:
        clearance = float(
            CFG.get("trackhammer_height_clearance", CFG["sector_minimum_height"])
        )
    except (TypeError, ValueError):
        clearance = float(CFG["sector_minimum_height"])
    CFG["trackhammer_height_clearance"] = int(
        min(max(clearance, 0), CFG["max_mapsize"])
    )

    # Miles stay floats. The integer clamp above would turn 0.2 into 0.
    def take_float(key, default, low, high):
        try:
            value = float(CFG.get(key, default))
        except (TypeError, ValueError):
            value = float(default)
        CFG[key] = min(max(value, float(low)), float(high))

    take_float("marker_interval_miles", 0.2, 0.01, 100)
    take_float("milepost_interval_miles", 1.0, 0.01, 100)
    take_float("start_milepost", 0, -1000, 10000)
    # Dead-end stubs shorter than this are dropped from an imported
    # milepost path. 0.2 mile sits in the approved 0.1 to 0.25 band.
    take_float("milepost_path_stub_miles", 0.2, 0.0, 100)
    # Miles stay floats so a 2-mile backstop is not truncated to 2 units.
    take_float(
        "trackhammer_rollback_backstop_distance_behind_farthest_miles",
        2.0,
        0.01,
        1000,
    )
    take_float(
        "trackhammer_backstop_redraw_reset_every_miles_of_new_farthest_progress",
        1.0,
        0.01,
        1000,
    )
    # A silent stage prints a heartbeat after this many seconds, then again
    # every interval. 5 and 5 keep a long wait visible without flooding.
    take_float("console_log_progress_heartbeat_after_seconds", 5.0, 0.0, 3600)
    take_float("console_log_progress_heartbeat_interval_seconds", 5.0, 0.1, 3600)
    # Final console lines saved beside the output VMF. Missing stays on.
    CFG["console_log_save_final_lines_beside_output_vmf"] = _flag(
        CFG.get("console_log_save_final_lines_beside_output_vmf", True), True
    )

    # Milepost prop. The track manifest does not list it.
    model = CFG.get("milepost_model", "")
    if not isinstance(model, str) or not model.strip():
        model = "models/trakpak3_us/signage/milepost/milestone1.mdl"
    CFG["milepost_model"] = model.strip()

    CFG["sector_real_size"] = int(math.floor(CFG["sector_real_size"] / 16) * 16)

    # Build sheds. Height and the track margin stay on the 16-unit grid.
    # The door is 112 tall on a 32-unit floor, under a 16-unit ceiling.
    CFG["build_sheds_enabled"] = _flag(CFG.get("build_sheds_enabled", True), True)
    # ABS files and signal entities. False leaves the map as it was.
    CFG["abs_signalling_enabled"] = _flag(CFG.get("abs_signalling_enabled", True), True)
    # Frogs at every signal-placement candidate. False leaves the map without them.
    CFG["place_frog_markers_at_every_signal_placement_attempt"] = _flag(
        CFG.get("place_frog_markers_at_every_signal_placement_attempt", True), True
    )
    # Track ends and car stops on open rail. False leaves those ends open.
    CFG["cap_open_track_ends_enabled"] = _flag(
        CFG.get("cap_open_track_ends_enabled", True), True
    )
    # linked_stand on one stand of a pair where each diverging end lands
    # on the other switch. False writes none.
    CFG["link_switch_stands_of_directly_connected_diverging_legs"] = _flag(
        CFG.get("link_switch_stands_of_directly_connected_diverging_legs", True),
        True,
    )
    diverging_stand = CFG.get(
        "switch_stand_model_for_the_candidate_on_the_diverging_side", ""
    )
    if not isinstance(diverging_stand, str) or not diverging_stand.strip():
        diverging_stand = (
            "models/trakpak3_us/switchstands/bethlehem_51a_right.mdl"
        )
    CFG["switch_stand_model_for_the_candidate_on_the_diverging_side"] = (
        diverging_stand.strip()
    )
    straight_stand = CFG.get(
        "switch_stand_model_for_the_candidate_on_the_straight_side", ""
    )
    if not isinstance(straight_stand, str) or not straight_stand.strip():
        straight_stand = (
            "models/trakpak3_us/switchstands/bethlehem_51a_left.mdl"
        )
    CFG["switch_stand_model_for_the_candidate_on_the_straight_side"] = (
        straight_stand.strip()
    )
    CFG["correct_kept_switch_stand_model_hand_to_match_the_side_of_the_turnout"] = (
        _flag(
            CFG.get(
                "correct_kept_switch_stand_model_hand_to_match_the_side_of_the_turnout",
                True,
            ),
            True,
        )
    )
    # Each placed track piece adds its world-box corners, and a point in
    # every sector column that box overlaps, to the sector fit. False
    # leaves the fit on the sampled centerline only.
    CFG["sector_fit_include_each_track_piece_bounding_box_eight_corners"] = _flag(
        CFG.get(
            "sector_fit_include_each_track_piece_bounding_box_eight_corners", True
        ),
        True,
    )
    # "boss" is the homebrew Block Occupancy Signaling System. "abs" is
    # accepted as an alias for "boss". "snagroar" is TrakPak3 CROR speed
    # signalling. "cror" is accepted as an alias for "snagroar".
    system = str(CFG.get("signal_system", "boss") or "boss").strip().lower()
    if system == "abs":
        system = "boss"
    if system == "cror":
        system = "snagroar"
    CFG["signal_system"] = system if system in ("boss", "snagroar") else "boss"
    # A path in config.json still wins. Empty or omitted uses settings
    # (env, then settings.local.json, then the addon folder on this machine).
    # An empty settings value writes the lua trees next to the output VMF.
    data_dir = CFG.get("abs_data_dir", "")
    if isinstance(data_dir, str) and data_dir.strip():
        CFG["abs_data_dir"] = data_dir.strip()
    else:
        configured = settings.get("abs_data_dir")
        CFG["abs_data_dir"] = configured.strip() if isinstance(configured, str) else ""

    # How far a feeler follows unsignaled track past the mast. 0 keeps the
    # lunar-only path with no extra block. A signaled stretch shorter than
    # the merge length is one interlocking.
    for key, default in (
        ("signal_feeler_length_onto_dark_track_beyond_mast", 2000),
        ("signaled_stretch_shorter_than_this_is_one_interlocking", 1024),
        (
            "cror_signal_distance_past_the_longest_switch_leg_when_placed_on_the_legs_side",
            512,
        ),
        (
            "cror_signal_distance_from_switch_points_when_placed_on_the_points_side",
            512,
        ),
        ("cror_signal_distance_from_plain_joint", 64),
        ("cror_signal_lateral_distance_from_track_centerline", 192),
        ("cror_dwarf_lateral_distance_from_track_centerline", 96),
        ("cror_dwarf_vertical_offset_from_track_centerline", 12),
        ("cror_signal_clearance_margin_of_error", 15),
        (
            "cror_signal_clearance_maximum_height_difference_from_the_station_track",
            256,
        ),
        ("cror_signal_search_step_along_track", 64),
        ("cror_signal_search_distance_forward_along_track_before_giving_up", 512),
        ("cror_cab_signal_distance_along_approach", 1024),
        ("cror_mast_vertical_offset_from_ground", 16),
    ):
        try:
            amount = float(CFG.get(key, default))
        except (TypeError, ValueError):
            amount = float(default)
        CFG[key] = max(0.0, amount)
    for key, default in (
        ("cror_longest_single_block_before_splitting_miles", 0.6),
        ("cror_split_signal_search_distance_either_side_of_even_split_miles", 0.1),
    ):
        try:
            amount = float(CFG.get(key, default))
        except (TypeError, ValueError):
            amount = float(default)
        CFG[key] = max(0.0, amount)
    # Signal-path nodes are spaced so the chord stays within this many units
    # of the real curve. 32 is inside the 96-wide block hull (48 a side), so
    # the scan still covers the middle of the curve.
    try:
        chord = float(CFG.get("signal_node_maximum_chord_deviation_from_rail", 32))
    except (TypeError, ValueError):
        chord = 32.0
    CFG["signal_node_maximum_chord_deviation_from_rail"] = min(max(chord, 1.0), 4096.0)
    CFG["build_shed_height"] = max(_grid_int(CFG, "build_shed_height", 1856), 160)
    CFG["build_shed_track_margin"] = _grid_int(CFG, "build_shed_track_margin", 80)
    return_target = str(CFG.get("build_shed_return_target", "spawn")).strip()
    CFG["build_shed_return_target"] = return_target or "spawn"
    for Biome in CFG["Biomes"].values():
        Biome["terrain"]["seed"] = random.randint(0, 100)

        Biome["terrain"]["maximum_models_per_sector"] = int(
            (Biome["terrain"]["maximum_models_per_1kx1k"] / (1000 * 1000))
            * (CFG["sector_real_size"] * CFG["sector_real_size"])
        )

        Biome["terrain"]["model_minimum_distance"] = Biome["terrain"].get(
            "model_minimum_distance", 110
        )

    CFG["trackhammer_border"] = (
        CFG["max_mapsize"] / 2
        - CFG["trackhammer_minimum_allowed_distance_from_edge_of_map"]
    )  # to make calculations easier

    # this must be an even number for alignment to work
    CFG["sectors_per_map"] = int(CFG["max_mapsize"] / CFG["sector_real_size"])

    # The height grid runs from one sector edge to the opposite edge, so a
    # sector is (n - 1) gaps wide, not n. Spillover slope is rise/run. One
    # envelope step moves a floor or ceiling by exactly that slope between
    # orthogonal nodes. Diagonal steps use the same rise/run (see sectors).
    gaps = max(CFG["noise_grid_per_sector"] - 1, 1)
    CFG["noise_grid_node_spacing"] = CFG["sector_real_size"] / gaps
    CFG["noise_grid_max_deviation_adjustment"] = (
        CFG["noise_floor_ceiling_spillover_slope"] * CFG["noise_grid_node_spacing"]
    )

    tools.configure_log()

    return CFG


def _flag(value, default):

    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def _grid_int(config, key, default):

    try:
        value = int(config.get(key, default))
    except (TypeError, ValueError):
        value = default
    value = int(math.floor(value / 16) * 16)
    return int(min(max(value, 0), config["max_mapsize"]))


def get(path):

    return CFG[path]
