import os
import random
from railmancer import (
    profile,
    heightmap,
    lines,
    compile,
    tools,
    vmfpy,
    parser,
    sectors,
    terrain,
    track,
    trackhammer,
    cfg,
    consolidate_straights,
    settings,
    build_sheds,
    signalling,
)

# This is where it all comes together. Each step of the process accomplishes a major part of the overall product. Mostly for clarity of flow.


def main():

    # Needs nothing. Leaves lines, sectors, entities, and track caches empty.
    tools.reset_shared_state()

    # Track library and the input VMF. settings.local.json or the
    # RAILMANCER_* variables override these; otherwise Metaladon's paths.
    trackpack_directory = settings.get("track_library")
    vmf_input_path = settings.get("vmf_input")
    output_dir = settings.get("vmf_output_dir")
    print(f"input: {vmf_input_path}")
    print(f"output dir: {output_dir}")

    # Starts a few stopwatches for showing time progression.
    tools.stopwatch_click("total", "Start!")
    tools.stopwatch_click("submodule", "Start!")

    # Needs config.json. Leaves the cfg values every later stage reads.
    with tools.stage("Reading config"):
        cfg.initialize("railmancer/config.json")

    # Needs the .mdl folder or the built-in manifest. Leaves the track library.
    with tools.stage("Building the track library"):
        track.build_track_library(trackpack_directory, ".mdl")
    print(f"track library: {track.library_source}")

    # Needs the input VMF. Leaves imported props and the base map. Empty path starts bare.
    with tools.stage("Importing the VMF"):
        parser.import_track(vmf_input_path)

    # Needs the imported curves. Leaves the block table so new track stays off existing track.
    with tools.stage("Preparing trackhammer"):
        trackhammer.initialize()
        trackhammer.exclude_existing()

    Vancouver_Start = [(7568, 3552, -14040), "0fw", -90, False]
    Squamish_Start = [(-15448, 2760, -7044), "0fw", -90, False]  #
    Lillooet_SB_Start = [(-9760, 14560, 12780), "0fw", 180, False]
    # Each run is (tracks left, tracks right), miles, parameters.
    # "signaling": (left, right) is how many tracks out from the core get
    # ABS. (1, 0) on a (2, 0) run signals the core and the first left
    # track. (-1, 1) signals only the first track to the right. Leave it
    # out and every track in the run is signaled.
    # "join" says how this run attaches to the previous one. Leave it out
    # and both sides get switches. "stub" ends or starts that side with no
    # switch. A dict sets the sides separately, for example
    # {"left": "stub", "right": "switch"}.
    # "straight_only" (or "force_straight") keeps that run on straight pieces.
    # "flat" is min_grade 0 and max_grade 0 for that run.

    """# Needs the track library and the block table. Leaves mainline props, curves, and uncollapsed mileposts.
    with tools.stage("Generating the mainline"):
        trackhammer.generate_mainline(
            Vancouver_Start,
            [
                [  # MP3 to MP8: Ambleside + MP8 to MP11: Horseshoe Bay
                    (0, 0),
                    0.494949,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP11: Horseshoe Bay Tunnel (kept from the hand profile)
                    (0, 0),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "straight_only": True,
                    },
                ],
                [  # MP11.6 to MP18.9: Brunswick approach (video starts MP13.8)
                    (0, 0),
                    0.451641,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP18.9 to MP20.3: Brunswick Siding, left
                    (1, 0),
                    0.4,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP20.3 to MP20.4: Brunswick Tunnel, straight (0.1 fixed per Metaladon)
                    (0, 0),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "straight_only": True,
                    },
                ],
                [  # MP20.4 to MP25.6: Brunswick to Porteau
                    (0, 0),
                    0.321717,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP25.6 to MP26.1: Porteau siding, right
                    (0, 1),
                    0.25,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP26.1 to MP26.4: Porteau 2nd track right + station platform MP26.3 (both end MP26.4); 2nd track dark
                    (0, 2),
                    0.15,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 1),
                    },
                ],
                [  # MP26.4 to MP28.0: Porteau to Furry Creek
                    (0, 0),
                    0.09899,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP28.0: FURRY CREEK BRIDGE (truss). Straight; Metaladon builds the bridge by hand. Warp placed by hand.
                    (0, 0),
                    0.05,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "straight_only": True,
                    },
                ],
                [  # MP28.0 to MP28.6: Furry Creek to tunnel
                    (0, 0),
                    0.05,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP28.6 to MP29.0: straight tunnel (doc says straight)
                    (0, 0),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "straight_only": True,
                    },
                ],
                [  # MP29.0 to MP39.3: Britannia Beach to Squamish
                    (0, 0),
                    0.637247,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
            ],
            [],  # Warps (unimplemented)
            [0],  # Rollback (why is this zero?)
            [12],  # Candidate Count
        )"""

    # Needs the track library and the block table. Leaves mainline props, curves, and uncollapsed mileposts.
    with tools.stage("Generating the mainline"):
        trackhammer.generate_mainline(
            Squamish_Start,
            [
                [  # Squamish yard exit to MP49.1: to Cheakamus (truss bridge MP41.8)
                    (0, 0),
                    0.391971,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP49.1 to MP50.1: Cheakamus / Paradise Valley siding, right
                    (0, 1),
                    0.15,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP50.1: tanker spur(s) on the far right: two extra tracks, right, 0.1 long, stub ends south, / merge back into the siding track at the north (per Metaladon; placement within the siding is a guess); the two stubs dark
                    (0, 3),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                        "signaling": (0, 1),
                    },
                ],
                [  # MP50.1 to MP50.7: Cheakamus / Paradise Valley siding, right
                    (0, 1),
                    0.15,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP50.7 to MP59.0: Cheakamus canyon
                    (0, 0),
                    0.428073,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP59.0 to MP59.4: Garibaldi siding, LEFT per doc (confirmed by Metaladon)
                    (1, 0),
                    0.12,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP59.4 to MP59.8: Garibaldi middle track, left (dark)
                    (2, 0),
                    0.13,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (1, 0),
                    },
                ],
                [  # MP59.8 to MP60.3: Garibaldi siding, left
                    (1, 0),
                    0.15,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP60.3 to MP66.7: Garibaldi to Whistler
                    (0, 0),
                    0.330081,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP66.7 to MP67.8: Whistler siding, right
                    (0, 1),
                    0.3,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP67.8 to MP68.0: Whistler 3rd track, right (dark)
                    (0, 2),
                    0.05,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 1),
                    },
                ],
                [  # MP68.0 to MP68.1: Whistler siding back to double track briefly before the siding ends (kept per Metaladon)
                    (0, 1),
                    0.05,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP68.1 to MP74.5: Whistler to Alta Lake (no video MP71.8-72.6)
                    (0, 0),
                    0.330081,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP74.5 to MP74.8: Alta Lake MOW stub, RIGHT per doc (confirmed by Metaladon); stub end north (dark)
                    (0, 1),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 0),
                    },
                ],
                [  # MP74.8 to MP76.7: Alta Lake to Mons
                    (0, 0),
                    0.097993,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                    },
                ],
                [  # MP76.7 to MP77.6: Mons siding, right
                    (0, 1),
                    0.3,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP77.6 to MP78.1: Mons tanker (77.6-77.7) + MOW stub (77.9-78.0), right, as the hand Mainline does it; tanker and MOW tracks dark
                    (0, 3),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 1),
                    },
                ],
                [  # MP78.0 to MP78.1: Mons siding rejoins; the tanker and MOW tracks stub out here (the hand Mainline's end piece)
                    (0, 1),
                    0.02,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                    },
                ],
                [  # MP78.1 to MP82.3: Mons to MP82
                    (0, 0),
                    0.216615,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP82.3 to MP82.4: MOW stub, right; stub end north (the end the doc calls 'stub'); dark
                    (0, 1),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 0),
                    },
                ],
                [  # MP82.4 to MP83.9: to the destroyed siding
                    (0, 0),
                    0.283663,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                    },
                ],
                [  # MP83.9 to MP84.2: destroyed siding, right: disconnected siding with stub ends both ends (per Metaladon; length 0.1 assumed); dark
                    (0, 1),
                    0.1,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                        "signaling": (0, 0),
                    },
                ],
                [  # MP84.2 to MP89.7: to Tisdall
                    (0, 0),
                    0.077363,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "join": {"left": "switch", "right": "stub"},
                    },
                ],
                [  # MP89.7 to MP90.5: Tisdall siding, right
                    (0, 1),
                    0.22,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP90.5 to MP90.7: Tisdall MOW tie track, right (dark)
                    (0, 2),
                    0.07,
                    {
                        "min_radius": 2,
                        "min_grade": 1,
                        "max_grade": 2,
                        "signaling": (0, 1),
                    },
                ],
                [  # MP90.7 to MP91.1: Tisdall siding, right
                    (0, 1),
                    0.11,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MP91.1 to MP94.8: Tisdall to Pemberton
                    (0, 0),
                    0.190828,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
            ],
            [],  # Warps (unimplemented)
            [0],  # Rollback (why is this zero?)
            [12],  # Candidate Count
        )

    # 2nd number is distance in miles, will keep going until it's over this value
    # 3rd number is minumum radius, 1 = 3072
    # 4th number is minimum grade level, in this case 0 is level
    # 5th number is maximum grade level, in this case 2.5%

    # Needs the props. Leaves longer straights and rebuilt curves. Safe to skip.
    # Merge collinear straights before anything samples the rail. Smooth grade
    # rewrites rises; consolidate_inplace rebuilds lines.Beziers from the props
    # so switch stands, heightmaps, and sectors see the regraded profile.
    with tools.stage("Consolidating straights"):
        consolidate_straights.consolidate_inplace(smooth_grade=True)

    # Needs the curves. Leaves sampled_points. Sectors, stands, and the height field read it.
    # Generate KDTree for distance to this line; speeds up later processes compared to doing it manually
    with tools.stage("Encoding lines"):
        lines.encode_lines()
    # these values are stored as global variables in the lines module.

    # Needs the track sample. Leaves one stand, milepost, or warp where a pair was. Skipping drops those pairs at write.
    # Scan all entities for switch stands, determine which side of them is less blocked, place accordingly.
    # Before staged ground hints are inserted: the stand pass measures track only.
    # with tools.stage("Placing switch stands"):
    #    sectors.collapse_quantum_switchstands()

    # The lua files are named for this VMF, which is the map Trakpak3 loads.
    # abs_data_dir can send them somewhere else; empty keeps them beside it.
    output_vmf = f"railmancer_{random.randint(500, 599)}.vmf"
    # Needs the props and the track library. Leaves signal entities and the lua files. Safe to comment out.
    # Blocks, signals, and the three Trakpak3 lua files. Off when
    # abs_signalling_enabled is false.
    with tools.stage("ABS signalling"):
        map_name = output_vmf[:-4]
        signalling.apply(map_name)

    # Needs staged ground hints. Leaves them on the track sample. Safe to skip.
    # takes staged building foundation points and makes them ignore sector creation while still being a part of sectors
    with tools.stage("Inserting staged points"):
        lines.insert_staged_points()

    # Needs the track sample. Leaves the sector map. Later terrain stages need these sectors.
    # Build a sector-map from the blocklist. Dict instead of a list; tells you where the walls are. Also contains a map for "what block is next to this one"
    with tools.stage("Fitting sectors"):
        sectors.build_fit()
    # Needs the fitted sectors. Leaves a neighbor on each side. Safe to skip; walls stay solid and edges are not merged.
    with tools.stage("Linking sectors"):
        sectors.link()

    # Needs the sectors and the track sample. Leaves a printed report only. Safe to skip.
    # Centerline distance to the nearest unlinked sector side. Handmade
    # samples on the map edge are left out. Printed so a cliff or a
    # sector-size change can be compared on the next run.
    with tools.stage("Measuring wall clearance"):
        sectors.report_wall_clearance()

    # Needs sectors and the track sample. Leaves a point tree on each sector. The carve uses it.
    # Takes points and puts them in buckets for sector processing.
    with tools.stage("Assigning points to sectors"):
        sectors.assign_points_to_sectors()

    # Needs the sectors. Leaves floor, ceiling, and a blank height grid. Contours and the relax need that grid.
    # Floor/ceiling limits on each node. The virgin surface is written next,
    # after these limits have spread across sector borders.
    with tools.stage("Generating heightmaps"):
        heightmap.generate_sector_heightmaps()

    # Needs the height grids. Leaves one vertex list on each shared edge. Safe to skip; seams can gap.
    # Share edge vertices, including the diagonal corner, so displacements meet.
    with tools.stage("Merging edges"):
        sectors.merge_edges()
    # Needs the floor and ceiling grids. Leaves them spread across borders. Safe to skip; the seam stays a cliff.
    # Spread those limits across sector borders at noise_floor_ceiling_spillover_slope
    # until the slope has settled, instead of stopping after a fixed 5 passes.
    with tools.stage("Spreading floor and ceiling"):
        sectors.blur_min_max_grids()

    # Needs the height grids. Leaves the basin surface, or nothing when virgin_terrain is ramp. Safe to skip.
    # River basin, or the older ramp when virgin_terrain is "ramp".
    # Cut-and-fill below still cuts channels and fills embankments.
    with tools.stage("Virgin terrain"):
        heightmap.generate_virgin_terrain()

    # Needs the height grids. Leaves the carved surface. Safe to skip; compile then builds shells only.
    with tools.stage("Contours"):
        heightmap.cut_and_fill_sector_heightmaps()

    # Needs the height grids. Leaves a blurred grid inside the same envelope. Safe to skip.
    # Blur and re-clamp to the envelope and the carve, once per pass, so the
    # average cannot lift ground over a rail or out through the floor/ceiling.
    with tools.stage("Relaxing the heightmap"):
        heightmap.relax_heightmaps()

    # profile.start()
    # Needs the sectors. Leaves brushes, and displacements only if contours ran.
    # Turn the raw sector and heightmap data into brushes and displacements.
    with tools.stage("Compiling sectors"):
        compile.compile_sectors_to_brushes()
    # profile.end()

    # Needs the sectors and the height grids. Leaves props. Safe to leave commented out.
    # For each sector, apply the scattering algorithm that places trees, rocks, bushes, etc.
    with tools.stage("Scattering props"):
        compile.scatter_placables()

    with tools.stage("Adding the light"):
        vmfpy.add_light_environment()

    # Needs the fitted sectors. Leaves shed brushes. Safe to comment out.
    # Sheds sit in columns the fitted sectors left open, including stacked
    # ones. Their track is visgrouped so the next import does not adopt it.
    if cfg.get("build_sheds_enabled"):
        with tools.stage("Building sheds"):
            build_sheds.apply()

    # Needs the brushes and entities left above. Leaves the VMF file.
    # Compile brush, entity, and brushentity data into a VMF text file and save.
    output_path = os.path.join(output_dir, output_vmf)
    with tools.stage("Writing the VMF"):
        wrote = vmfpy.write_to_vmf(output_vmf)

    tools.stopwatch_click("total", "Railmancer Finished")
    print(
        f"summary: {'wrote' if wrote else 'did not write'} {output_path}; "
        f"{track.library_source or 'no track library'}"
    )


if __name__ == "__main__":
    print("RAILMANCER ACTIVATED")
    main()
