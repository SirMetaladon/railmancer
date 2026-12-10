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
    Squamish_Start = [(-15456, 2736, -2204), "0fw", -90, False]  #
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
    # Warps are not run entries. Each one is a milepost and a targetname.
    Warps = [
        # {"mile": 1.4, "name": "warp_squamish"},
    ]
    # Variation loop. [0] and [12] is the normal search. Add numbers to try
    # those combinations again; each pair runs, and the last one is written.
    # Rollback is the old rewind distance. The search grows its own rewind.
    HammerRollbacks = [0]
    HammerCandidates = [12]
    # Needs the track library and the block table. Leaves mainline props, curves, and uncollapsed mileposts.
    with tools.stage("Generating the mainline"):
        """trackhammer.generate_mainline(
            Vancouver_Start,

        )"""

        trackhammer.generate_mainline(
            Vancouver_Start,
            [
                [
                    (0, 0),
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Paradise Valley Siding
                    (0, 1),
                    0.4,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Garibaldi Siding
                    (0, 1),
                    0.3,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Garibaldi Siding
                    (0, 2),
                    0.1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Garibaldi Siding
                    (0, 1),
                    0.3,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Mons Siding
                    (0, 1),
                    0.4,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # MOW and Tanker siding
                    (0, 3),
                    0.1,
                    {"min_radius": 2, "min_grade": 0, "max_grade": 0},
                ],
                [  # end siding
                    (0, 1),
                    0.005,
                    {
                        "min_radius": 2,
                        "min_grade": 0,
                        "max_grade": 0,
                        "join": {"right": "stub"},
                    },
                ],
                [
                    (0, 0),
                    2.125,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (1, 0),  # Alta Lake MOW Stub
                    0.1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2, "join": "stub"},
                ],
                [  # Pemberton Siding
                    (0, 1),
                    0.4,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # Pemberton Siding
                    (0, 3),
                    0.2,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    0.005,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (1, 0),  # Mt. Currie Pole Guy
                    0.1,
                    {"min_radius": 2, "min_grade": 0, "max_grade": 0},
                ],
                [
                    (0, 0),
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2, "join": "stub"},
                ],
                [  # Creekside
                    (0, 1),
                    0.4,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 2),
                    0.07,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    2,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [  # D'Arcy
                    (0, 1),
                    0.6,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 2),
                    0.07,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),
                    2,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2, "join": "stub"},
                ],
                [
                    (0, 1),  # McGillivray Siding
                    0.1,
                    {"min_radius": 0, "min_grade": 0, "max_grade": 0},
                ],
                [
                    (0, 0),  # to Seton
                    0.5,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (1, 0),  # Seton Portage siding
                    0.6,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),  # Seton Portage tunnel
                    0.3,
                    {"min_radius": 0, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 0),  # main
                    0.1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2},
                ],
                [
                    (0, 1),  # BC Hydro spur
                    0.1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2, "join": "stub"},
                ],
                [
                    (0, 0),  # spur onward
                    1,
                    {"min_radius": 2, "min_grade": 1, "max_grade": 2, "join": "stub"},
                ],
            ],
            Warps,
            HammerRollbacks,
            HammerCandidates,
        )

        """

            #Retakit Siding
            0.4 mi 2 tracks
            0.2 mi Additional short track
            0.3 mi Additional long track
            0.2 mi Car storage track

            #Retakit to Lillooet
            1.25 mi 1 track

            #Lillooet
            Terminal / local yard"""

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
    with tools.stage("Placing switch stands"):
        sectors.collapse_quantum_switchstands()

    # The lua files are named for this VMF, which is the map Trakpak3 loads.
    # abs_data_dir can send them somewhere else; empty keeps them beside it.
    output_vmf = f"railmancer_{random.randint(500, 599)}.vmf"
    # Needs the props and the track library. Leaves signal entities and the lua files. Safe to comment out.
    # Blocks, signals, and the three Trakpak3 lua files. Off when
    # abs_signalling_enabled is false.
    if cfg.get("abs_signalling_enabled"):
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
    # with tools.stage("Scattering props"):
    # compile.scatter_placables()

    """points = lines.get_all_track_points()
    for entry in points:
        vmfpy.frog(entry)

    # Places Frogs at all track-points around the map, for debugging purposes.
    tools.stopwatch_click("submodule", "Frogging the Track, done")"""

    # with tools.stage("Adding the light"):
    # vmfpy.add_light_environment()

    # Needs the fitted sectors. Leaves shed brushes. Safe to comment out.
    # Sheds sit in columns the fitted sectors left open, including stacked
    # ones. Their track is visgrouped so the next import does not adopt it.
    if cfg.get("build_sheds_enabled"):
        with tools.stage("Building sheds"):
            build_sheds.apply()

    # Needs a hammer search. Prints nothing if that stage was commented out.
    # A dead or capped search still writes the longest stub. Say so in the
    # same breath as the file, after the sector log has scrolled past the
    # first warning.
    trackhammer.announce_incomplete()
    trackhammer.print_travel_summary()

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
