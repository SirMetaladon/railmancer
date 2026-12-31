# Config reference

Every value in `railmancer/config.json`, in the same order. Distances are Hammer units (Source inches). One mile is 63360 units. Degrees, fractions, and counts are named when a key is not a distance.

`cfg.py` clamps the top-level numbers when a run starts. Biome numbers are not clamped there. The basin clamps its own numbers when it runs. Nothing in this file changes the generator; it only describes the current file.

The map always uses the biome `hl2_white_forest`. `terrain.get()` and `terrain.biome()` return that biome by name (`terrain.py:9`). The other three biomes are loaded, and `cfg.py:201` walks every biome to stamp a random seed and a derived model count, but no stage reads them.

`max_mapsize` is not in the file. `cfg.py:53` sets it to 32768. That is the width of the Hammer grid, and several clamps below use it as their ceiling.

## Terrain: cuts, benches, and sub-track floodplains

Shipped `virgin_terrain` is `"basin"`. Ground height near the track is set in three steps.

1. Cells within `basin_seed_radius` of a track point are marked wet, and they remember that point's height (`basin.py:585`). Each round, a dry cell with at least three wet neighbors can become wet if its flow number is below the nearby seed average. The number of births in a round is `basin_birth_fraction` times the seed count. `basin_rounds` is how many rounds run (`basin.py:247`, `basin.py:733`, `basin.py:774`). With `basin_max_distance` at 0, a cell further than `basin_rounds` times the height-grid spacing cannot become wet. That spacing is `sector_real_size / (noise_grid_per_sector - 1)`, which is 136 units on this file, so the cap is 816 units. `basin_cell_size` is not the spacing that walk uses. See that key.

2. A wet cell sits on the water line: the blurred rail height, plus `basin_water_offset`, plus the valley noise. A fully dry cell starts as that water line plus a shore fade times (`rise_from_shore` plus the flow number times `basin_flow_height`). The fade is 0 on the shore and climbs toward 1, so the bank beside the water is no longer forced into an immediate climb. `basin_shore_blend_spread` lengthens that fade on gentle ground and shortens it on steep ground, so the low apron is not one width. At a distance of the local blend the fade is about two thirds of the way there. Where the flow number is low, `basin_low_flow_flat` and `basin_low_flow_hill` pull that extra height down toward `basin_plain_height`, and leave extra already at or below the plain alone. `basin_floodplain_depth` drops only the lowest-flow water, at or below `basin_floodplain_below_flow`, and the drop is gone by `basin_low_flow_flat`, so ordinary low country can sit near the rail while creek beds still fall below it. The drop also fades out inside `basin_floodplain_wall_clearance` of an unlinked wall. In a short sector, `basin_headroom_reference_height` scales the hillside to the headroom before the rim is added. Then `basin_rim_height` adds a linear lift from each unlinked wall, full on the wall and gone at `basin_rim_fade`. Then `basin_ceiling_knee` eases extra that would otherwise slam into the sector headroom, without scaling extra that already fits under the knee. Across the blurred wet mask the same extra height is scaled by how dry the cell is, so the shore is not a step. `basin_mask_blur` is that mask blur. `basin_shore_blend` is the fade distance. They are different knobs.

3. Cut-and-fill then pulls every node into a window around each nearby rail (`heightmap.py:503`, `heightmap.py:564`). Inside `cut_basewidth` the window is exactly the rail height plus `height_track_to_terrain` (the bed). Past that, the window opens along the old power curve only until the wall's steepness reaches `ramp_near_slope`, and then the wall is a straight slope at that rise/run. Ground above the window is cut down. Ground below it is filled up.

The bed is 35 units under the rail sample. `basin_water_offset` is still -16, so a high-flow bank starts near the rail and the carve cuts it. Only the lowest-flow pockets drop by `basin_floodplain_depth`, and that drop stays off the scene edge, so a fill is a local creek bed rather than the usual strip beside the rail. The scene rim is the later lift, so the outer walls still sit above the rail. The edge-flow fade and the rim fade are both shorter than a sector, so a wall no longer lifts the ground beside the track.

**Wider valley floor, same distant hills.** Two knobs do this on the current chain.

- `basin_shore_blend`. A larger value delays both `rise_from_shore` and `flow * basin_flow_height`. Far from the shore the fade is already 1, so those terms still reach the same height. The low ground beside the wet cells extends further.
- `cut_basewidth`. A larger value widens the strip pinned flat to the bed, and the wall slope starts further out. A hill far enough that the window is already above it does not move. Ground in the newly widened strip is cut down to the bed. That is a wider floor, not a shorter skyline.

These move the distant ground, so they are the wrong knobs for that goal.

- `basin_seed_radius`, `basin_rounds`, and `basin_birth_fraction` push the shoreline out. Cells that were hillside become wet and drop to the water line, and every remaining dry cell is closer to shore, so both the shore slope and the fade are smaller at the same spot.
- `basin_flow_height` multiplies the hill term. Lowering it lowers the distant hills. It does not move the shore.
- `basin_slope_min_deg` gentles the start of `rise_from_shore`. The same formula then subtracts a bounded amount from the rise at every distance, including far from the track.

These look like valley and hill knobs and do nothing while `virgin_terrain` is `"basin"`. The ramp in `height_at_node` (`heightmap.py:658`) runs only when `virgin_terrain` is `"ramp"`, or when the basin stage did not write a surface (`heightmap.py:987`): `height_terrain_flat_in_radius_around_track`, `flat_horizon_fraction`, `mountain_horizon_fraction`, `mountain_coverage`, `mountain_gain`, `terrace_distance`, `detail_amplitude`, `ramp_flank_slope`, `ramp_near_run`. The `mountain` and `terrace` noise fields are sampled only from that ramp. `ramp_near_slope` is the exception. The carve uses it as the wall-slope cap in basin mode too.

## Top-level keys

### `line_maximum_poll_point_distance`

80 Hammer units.

Each Bezier is sampled so the straight span from end to end is split into steps of about this length, with at least two points (`lines.py:152`). Wall clearance re-samples the same way (`sectors.py:458`). Signalling uses the step when it looks up track near a point (`signalling.py:1889`). Filling a hidden brush uses twice this (`parser.py:297`).

`cfg.py:60` clamps it to an integer from 1 to 1000. The default if the key is missing is 25, not 80.

Up: coarser rails. Sector fitting, the ground near a curve, and signal paths all see fewer points, and a corkscrew link can be cut under a rail that crossed a wall between samples. `cfg.py:101` warns when 1.5 times this value is greater than `sector_corkscrew_track_clearance`. Down: denser points and heavier later stages. The worst gap between samples is just under twice this value.

### `sector_real_size`

3264 Hammer units.

The width and depth of one sector column (`sectors.py:111`, `sectors.py:766`). The height grid, the basin cell, displacement brushes, prop groups, and sheds are all divided out of this. After the integer clamp, `cfg.py:157` rounds it down to a multiple of 16. `cfg.py:219` sets `sectors_per_map` to `32768 / sector_real_size`, which is 10. `cfg.py:225` sets the height-grid spacing to this size divided by `noise_grid_per_sector - 1`, which is 136 units.

`cfg.py:57` clamps it to an integer from 16 to 32768, then the multiple-of-16 snap. The default if missing is 4080, not 3264.

Up: bigger columns, fewer walls, a coarser grid if `noise_grid_per_sector` stays put, and larger sheds. Down: smaller columns and a finer grid. A size that is not a multiple of 16 is silently shortened.

### `noise_grid_per_sector`

25. Count of height nodes along one side of a sector, including both edges.

The height grid is this many nodes on a side (`heightmap.py:197`). There are 24 gaps, so the node spacing is 136 units. Floor and ceiling limits spread one gap at a time (`sectors.py:1312`). The basin overwrites its cell size with that same spacing (`basin.py:883`).

`cfg.py:59` clamps it to an integer from 1 to 1000. Default if missing: 25.

Up: more nodes, a shorter step, terrain that can turn in a shorter distance, and a shorter basin walk when `basin_max_distance` is 0 because the cap is rounds times this spacing. Down: blockier ground and a longer basin step. At 1 the spacing math uses a single gap so it does not divide by zero (`cfg.py:225`).

### `displacement_target_size`

1088 Hammer units.

How wide one displacement brush should be. The count along a sector is `sector_real_size / this`, rounded, and then nudged to a divisor of the sector's 16-unit cells so the edges stay on the grid (`compile.py:432`). 3264 / 1088 rounds to 3, and 3264 / 16 is 204, which 3 divides, so the map gets 3 by 3 brushes of 1088. Each brush is still a 9 by 9 displacement. This number does not change that.

`cfg.py:61` clamps it to an integer from 16 to 65536. Default if missing: 1088.

Up: fewer, larger brushes, until the count hits 1. Down: more, smaller brushes, until one brush per 16-unit cell. The ground shape does not change except where the brush edges sit.

### `sector_snap_grid`

16 Hammer units.

Sector floors and ceilings are snapped down to a multiple of this before the sector is stored (`sectors.py:768`, `sectors.py:816`). Stored floor and ceiling are those units divided by 16 (`sectors.py:151`).

`cfg.py:62` clamps it to an integer from 1 to 128. Default if missing: 16.

Up: floors and ceilings land on a coarser grid, so a rail's clearance jumps in bigger steps. Down: finer vertical snapping. 16 matches the brush grid. A value that is not a multiple of 16 can put a floor off the brush grid.

### `sector_minimum_height`

1200 Hammer units.

The shortest sector box. The fitter starts each sector at this height (`sectors.py:772`). Two sectors share a wall only when their vertical overlap is at least this (`sectors.py:58`). A new sector shorter than this is dropped (`sectors.py:160`). The hammer's old block thickness is this times 1.05 (`trackhammer.py:800`). That thickness is the debug brush, not the gap the search enforces. The search gap is `trackhammer_height_clearance`.

`cfg.py:63` clamps it to an integer from 0 to 32768. Default if missing: 1824, not 1200.

Up: taller minimum rooms, fewer stacked sectors, and neighbors that need more shared height before they link. Down: shorter rooms and more stacks. The displacement still has to fit between `height_terrain_minimum_to_floor` and `height_terrain_minimum_to_ceiling` inside this box.

### `sector_maximum_height`

4000 Hammer units.

When a column needs another sector, the lower sector's ceiling is capped at its floor plus this (`sectors.py:813`). The top sector in a column is also this tall above its own minimum (`sectors.py:837`).

`cfg.py:64` clamps it to an integer from 0 to 32768. Default if missing: 4000.

Up: taller sectors and fewer stacks, until the map ceiling. Down: sectors split sooner, more stacks, more walls between layers. It does not change the grade of the rail.

### `sector_minimum_track_depth`

300 Hammer units.

The fitter places a sector floor this far below the rail point that opened it (`sectors.py:769`). The next rail has to clear the current ceiling by this much before a new sector starts (`sectors.py:800`), and the gap between two rails is measured against this (`sectors.py:809`).

`cfg.py:65` clamps it to an integer from 0 to 32768. Default if missing: 128, not 300.

Up: more air under the rail, and a bigger gap required before two rails get separate sectors. Down: the floor sits closer to the rail, and stacked sectors appear on smaller vertical gaps. The visible cut around the rail is the terrain carve, not this floor. This is the brush room under the track.

### `sector_corkscrew_track_clearance`

250 Hammer units.

A corkscrew is four linked sectors that return to the same column on another floor. The breaker drops the link whose rails are at least this far from the shared wall (`sectors.py:266`, `sectors.py:324`). A corner where every link is closer than this stays pinched and is printed as an error.

`cfg.py:66` clamps it to an integer from 0 to 32768. Default if missing: 250. `cfg.py:101` warns if this is below 1.5 times `line_maximum_poll_point_distance` (120 on the current 80). 250 is above that, so the warning stays quiet.

Up: only a roomier wall is cut, so more corkscrews stay pinched. Down: tighter walls are eligible to be cut, so more stacked corners open. It does not move the rail.

### `sector_corkscrew_prefer_height`

1. A switch, 0 or 1.

When several corkscrew links are clear enough, 1 picks the link with the larger floor gap. 0 picks the link with more clearance to the rail (`sectors.py:333`).

`cfg.py:67` clamps it to an integer from 0 to 1. Default if missing: 0, not 1. Any other value becomes 0 or 1.

Up is not a scale. 1 prefers breaking the tall step. 0 prefers breaking the wall the rails are furthest from. The corner that gets the sky wall changes. The rail does not.

### `sector_connection_maximum_cliff`

2000 Hammer units.

Two neighboring sectors share a wall only when their floors differ by at most this (`sectors.py:61`). The ceilings do not matter. A bigger floor step stays two separate walls.

`cfg.py:69` clamps it to an integer from 0 to 32768. Default if missing: 1000, not 2000.

Up: steeper floor steps still link, so the ground can slope across what would have been a wall. Down: modest floor steps stay unlinked, which reads as more cliffs and more map-edge walls. Unlinked walls are also where trees get the edge-density boost and where the basin adds its rim.

### `sector_minimum_track_to_edge_distance`

700 Hammer units.

Before sectors are fit, every track point is copied four times, each copy shifted by this distance in both X and Y (`sectors.py:720`, `sectors.py:852`). A copy that lands in the next column makes that column grow a sector at the rail's height. That is how a rail near a sector edge keeps a neighboring column instead of ending on a wall. Copies that fall outside the map grid are skipped. The original point is not removed.

No clamp in `cfg.py`. A missing key is an error on the fitter, not a default.

Up: a rail further from the boundary still pulls in the next column, so more empty columns appear beside the track. Down: only a rail very close to the boundary pulls the next column, and the rail can sit closer to an outer wall. This does not move the rail. The wall-clearance report is separate.

### `loading_gauge_height_above_the_rail_for_sector_wall_brushes`

200 Hammer units.

Headroom of the loading-gauge box checked against sector wall brushes after sectors are linked (`sectors.py`). The rest of that box reuses values already in this file: the box reaches `sector_minimum_track_to_edge_distance` from the rail in both X and Y, the same axis-aligned expansion the sector fitter uses, and `sector_minimum_track_depth` below the rail, the same floor margin that keeps a sector under the track. This key is only the missing height above the rail.

The check sweeps that box along each sampled track piece and tests it against the actual wall brushes compile would write: a 16-unit-thick full wall on every unlinked side, and the lower and upper partial walls on a linked side whose neighbor floor or ceiling does not match. A partial-wall hole that still fits the box is not a hit. A brush that intersects the box stops the compile before the VMF is written, unless `stop_compile_when_sector_wall_brush_intersects_track_loading_gauge` is false. Distances that do not intersect stay with the wall-clearance report.

`cfg.py` clamps the new height key with the other sector integers. Default if missing: 200.

Up: a taller train box, so a lower partial-wall ceiling is more likely to stop the compile. Down: less headroom, and a shorter hole can still pass. 0 checks only the rail plane and the floor depth.

### `stop_compile_when_sector_wall_brush_intersects_track_loading_gauge`

true.

When this is true, a sector wall brush that intersects the loading-gauge box stops the run before the VMF is written and prints one error list: the blocking `(x y z)`, both sectors with their floors and ceilings, the likely cause, and a suggested fix. When this is false that stage prints `off` and the compile continues. Near misses stay with the wall-clearance report either way.

Same flag reading as `build_sheds_enabled` (`cfg.py`). A missing key stays on.

On: a wall that would not let a train pass stops the compile. Off: the cut is left for the wall-clearance report and for Hammer.

### `sector_fit_include_each_track_piece_bounding_box_eight_corners`

true.

When this is true, `sectors.build_fit` also adds points from each placed track piece's world bounding box to the points that grow sectors. The local box is the studio hull and view box already read by `model_bounds.py`. The piece is scaled, rotated by its Hammer angles, and wrapped in a world axis-aligned box. The eight corners of that box are appended after the centerline samples and their `sector_minimum_track_to_edge_distance` copies. A box wider than one sector also gets one point in every sector column it overlaps, because the corners land only in the corner columns and miss the middle of a large curve. A point that lands in a column the centerline never entered grows a sector at that point's height. A model that cannot be opened adds nothing for that piece, and the fit stays on the centerline. The run prints how many pieces had a box.

Same flag reading as `build_sheds_enabled` (`cfg.py`). A missing key stays on.

On: a large curve whose model reaches into a neighboring column gets a sector there, even when every centerline sample stayed in the columns the arc itself crossed. Off: the fit uses only the sampled centerline and the 700-unit copies, which is the old behavior.

### `sector_scenery_manhattan`

1. A count of orthogonal grid steps, not Hammer units.

After sectors are fitted and before they are linked, free vertical space inside the sector grid is filled with trackless scenery sectors when its Manhattan distance to the nearest already fitted sector at that same height is at most this value (`sectors.py` `fill_scenery`). Distance 1 is the four orthogonal neighbors. Diagonals count as 2. The check runs at each elevation band, so a column that already holds a sector can still receive another sector above, below, or between the ones it has. Occupancy is the originally fitted sectors only, in one pass, so a newly filled sector does not pull in the next ring. A filled band copies its floor from the fitted neighbors at that height, stays on the 16-unit grid, and uses the same split and cap as `build_fit` so the new sector can link to those neighbors. Existing sectors are not moved or overlapped. The spawn room blocks only its own height range. After linking, a scenery sector that linked to nothing is dropped.

`cfg.py` clamps it to an integer from 0 to 32. Default if missing: 1. 0 turns this knob off. The other knob can still fill a column.

Up: scenery reaches further from the track, and the sealed scene walls sit further out. Down toward 1: only free bands that touch a fitted sector at that height. 0 leaves this test off.

### `sector_scenery_neighbors`

3. A count of the four orthogonal neighbors.

The same fill also takes a free band when at least this many of its four orthogonal neighbors already have a fitted sector at that height. A hole such as a column surrounded by track qualifies here even if the Manhattan knob is off. Either knob is enough. Occupancy is still the originally fitted sectors at that level, counted once.

`cfg.py` clamps it to an integer from 0 to 4. Default if missing: 3. 0 turns this knob off. With both scenery knobs at 0 the sector map matches a run with no fill.

Up toward 4: only free bands boxed in on every side at that height. Down toward 1: any free band that touches a fitted sector at that height, which is the same set Manhattan 1 already fills. 0 leaves this test off.

### `noise_floor_ceiling_spillover_slope`

2. Rise over run, not degrees.

After the floor and ceiling grids are filled, each node may rise or drop by this times the node spacing, which is 2 times 136 = 272 units per step (`sectors.py:1576`). The spread runs until that slope has settled, so a tall neighbor raises the floor, or lowers the ceiling, across the border instead of leaving a cliff. Diagonal steps use the same rise/run.

`cfg.py:73` clamps it to an integer from 0 to 100. Default if missing: 2. The carve uses this only when a biome has no `ramp_near_slope` (`heightmap.py:494`). Every biome in this file has `ramp_near_slope`, so the carve does not read this number.

Up: floor and ceiling limits climb faster away from a step, so the displacement has more vertical room beside a tall neighbor. Down: the limit stays closer to a cliff. 0 freezes each sector's own floor and ceiling. The ground inside the limits is still the basin plus the carve.

### `trackhammer_minimum_allowed_distance_from_edge_of_map`

1000 Hammer units.

`cfg.py:213` sets `trackhammer_border` to `16384 - this`, which is 15384. A hammer sample is rejected when its X or Y is outside that square (`trackhammer.py:663`). The whole mainline stays this far inside the Hammer edge.

`cfg.py:72` clamps it to an integer from 0 to 32768. Default if missing: 1000.

Up: a smaller square, so the search runs out of room sooner and the mainline stays further inside the map. Down: the search may lay rail closer to the Hammer boundary. This is not `sector_minimum_track_to_edge_distance`. One insets the search. The other expands sector columns.

### `trackhammer_attempt_limit`

1000000000000. A count of rejected tries, not a distance.

The search stops when the rejection counter reaches this, and it keeps the longest partial route (`trackhammer.py:843`, `trackhammer.py:1272`, `trackhammer.py:1310`). The counter goes up once per rejected candidate (`trackhammer.py:1142`). A piece that is placed does not count. At this value the cap does not stop a normal search. The search ends when the run list is filled or the start-of-line redraws run out.

`cfg.py:79` clamps it to an integer from 1 to 10000000000000000. Default if missing: 250000, which would stop a long failing search much sooner.

Up: a stuck search runs longer before it saves the partial mainline. Down: it gives up sooner, and a hard corridor can come back as a short mainline. It does not change a search that already finishes.

### `trackhammer_fit_run_length`

1. A switch, 0 or 1.

1 makes each plain run land inside `run_length_tolerance` of the length in the run list, and then a ladder is inserted where the track count changes (`trackhammer.py:621`, `trackhammer.py:1035`, `trackhammer.py:1243`). 0 ignores that window, places pieces until the total length is used up, and does not build ladders (`trackhammer.py:1208`).

`cfg.py:80` clamps it to an integer from 0 to 1. Default if missing: 1.

1 is the fitted mainline. 0 is one continuous path with no yard ladders, and the run lengths are only a total. There is no scale in between.

### `run_length_tolerance`

1000 Hammer units.

With `trackhammer_fit_run_length` at 1, a plain run may finish this far short or long of the requested length (`trackhammer.py:1035`). A piece that would pass the long side is rejected. Once the run reaches the short side, the search tries to place the ladder or advance to the next run.

`cfg.py:82` clamps it to an integer from 0 to 32768. Default if missing: 1000.

Up: runs may miss their milepost length by more, and the search accepts a piece it would have rejected. Down: runs match the list more tightly, and more candidates die, so a tight tolerance can make the search fail a corridor. It does nothing while `trackhammer_fit_run_length` is 0.

### `marker_interval_miles`

0.2 miles. That is 12672 Hammer units along the plain mainline.

An `info_null` named for the mile is placed at each multiple of this distance (`markers.py:237`). The point is the nearest track piece, lifted by `marker_z_offset`. These are centerline markers, not the milepost props.

`cfg.py:147` keeps it as a float from 0.01 to 100. The integer clamp is skipped on purpose. Default if missing: 0.2.

Up: fewer markers, further apart. Down: more markers. It does not move the mileposts. Those use `milepost_interval_miles`.

### `marker_z_offset`

64 Hammer units.

Added to the track-piece origin on the `info_null` markers only (`markers.py:238`). Milepost props use a hardcoded lift of 36 (`markers.py:136`), not this number.

`cfg.py:84` clamps it to an integer from 0 to 4096. Default if missing: 64.

Up: markers float higher above the rail. Down: they sit closer to the rail origin. 0 puts them on the origin. It does not move mileposts or warps.

### `milepost_interval_miles`

1.0 mile. 63360 Hammer units along the plain mainline.

A milepost prop is placed on both sides of the rail at each multiple of this (`markers.py:259`). The side distance is `side_offset`. The model is `milepost_model`.

`cfg.py:148` keeps it as a float from 0.01 to 100. Default if missing: 1.0.

Up: fewer mileposts. Down: more. The `info_null` markers stay on `marker_interval_miles`.

### `start_milepost`

0 miles.

Added to the mile printed on markers and mileposts (`markers.py:243`, `markers.py:265`). Warp entries in the run file are miles from this start: a warp at mile 5 with start 0 is 5 miles down the rail, and the same warp with start 10 is behind the start and is skipped (`markers.py:276`).

`cfg.py:149` keeps it as a float from -1000 to 10000. Default if missing: 0.

Up: every printed mile is higher, and warps whose mile is less than the start disappear. Down: lower mile numbers, and warps shift the other way. It does not change where the rail is.

### `side_offset`

100 Hammer units.

Mileposts and warps are placed this far to the left and the right of the rail (`markers.py:260`, `markers.py:275`). The markers on the centerline do not use it.

`cfg.py:86` clamps it to an integer from 1 to 4096. Default if missing: 100.

Up: posts and warp destinations sit further off the rail. Down: they sit closer, and can end up in the ballast. It does not change which mile they mark.

### `milepost_model`

`models/trakpak3_us/signage/milepost/milestone1.mdl`

The prop used for every milepost (`markers.py:213`). The track manifest does not have to list it.

`cfg.py:152` replaces a missing, blank, or non-text value with this same path. There is no numeric range.

A different path swaps the prop on every post. An empty string comes back as this default. A path Hammer cannot find shows up as an error prop. There is no up or down.

### `milepost_path_stub_miles`

0.2 miles. 12672 Hammer units along an imported milepost path.

Imported track in the Hammer visgroup `milepost path` is joined into a graph. Both legs of every switch stay in that graph. A dead-end branch shorter than this is a switch stub and is dropped before mileposts are placed (`milepost_path.py`). The prune repeats, so a stub of a stub goes too. A siding that rejoins the line is a loop, not a dead end, and stays. The open ends of the imported path itself are not stubs. A dead end that includes a track-end piece is a capped terminus of that path, so it stays even when the walk from that end to the next junction is shorter than this.

`cfg.py` keeps it as a float from 0 to 100. Default if missing: 0.2.

Up: longer spurs are treated as stubs and get no mileposts. Down: shorter stubs survive and can pick up mileposts. 0 keeps every dead end.

### `trackhammer_block_size_horizontal`

2500 Hammer units.

The search reserves a horizontal grid of cells this wide. Each rail sample occupies the 2 by 2 cells nearest its plan position (`trackhammer.py:271`, `trackhammer.py:799`). A later piece that lands in an occupied cell has to clear `trackhammer_height_clearance`. While a wall is open, rewind grows by one of these cells for every 1000 rejections against that wall (`trackhammer.py:60`). The first failure of a wall still drops only the failed step.

`cfg.py:78` clamps it to an integer from 100 to 6000. Default if missing: 2000, not 2500.

Up: a coarser reservation, so the mainline treats a wider area as occupied and will not pass near older rail. Each rewind block is also longer. Down: a tighter reservation, so two lines can pass closer in plan, and each rewind block is shorter. The vertical gap is the clearance key, not this one.

### `trackhammer_height_direction`

`up`

`"up"` stores the highest rail in each cell and requires the next rail to pass at least `trackhammer_height_clearance` above it. `"down"` stores the lowest rail and requires the next rail to pass that far below (`trackhammer.py:260`, `trackhammer.py:348`). Anything else is rewritten to `"up"` (`cfg.py:117`).

No numeric clamp. The only stored values are `up` and `down`. Default if missing: `up`.

`up` stacks later track above earlier track. `down` stacks it underneath. It does not change the horizontal cell size.

### `trackhammer_height_clearance`

1200 Hammer units.

The exact vertical gap the height test uses (`trackhammer.py:265`, `trackhammer.py:350`). In `"up"` mode a new rail in an occupied cell must be at least this far above the stored rail. In `"down"` mode it must be at least this far below.

`cfg.py:129` clamps it to an integer from 0 to 32768. Default if missing: `sector_minimum_height` after that key has been clamped. On this file that default would also be 1200.

Up: crossings and near-misses need more vertical separation, so the search rejects a line that would have passed close above or below. Down: lines may cross with less air between them. 0 allows a second rail at the same height in an occupied cell. This replaced an older gap of two block layers. The debug brush thickness is still `sector_minimum_height * 1.05` and is not this number.

### `trackhammer_block_standoff_distance`

3500 Hammer units.

Track within this distance behind the moving end of the search is not reserved yet (`trackhammer.py:749`, `trackhammer.py:801`). Older track is written into the height cells. The recent tail can fold back toward itself. Once a piece is further back than this, its cells block.

`cfg.py:77` clamps it to an integer from 1 to 99999. Default if missing: 3000, not 3500.

Up: a longer tail stays unreserved, so the mainline can loop closer to track it just laid. Down: cells lock in sooner, and the line is pushed away from itself earlier. The cell size is `trackhammer_block_size_horizontal`. The gap is `trackhammer_height_clearance`.

### `trackhammer_rollback_backstop_distance_behind_farthest_miles`

2 miles. Route length along the track, not straight-line distance.

Once the farthest point reached is past this distance from the start, rollback may not rewind more than this far behind that farthest point (`trackhammer.py` `backtrack`). The earliest step whose length is at least `farthest - this` becomes the backstop. If that distance falls between two joints, the later joint is kept, so the rewind stays inside the limit. When the backstop's pieces run out, it is redrawn with the same root refill the start uses, and the search does not walk back past it. While the farthest point is still within this distance of the start, the backstop is inactive and the start behaves as it did before.

`cfg.py` keeps it as a float from 0.01 to 1000. Default if missing: 2.

Up: a stuck search may rewind further behind its best progress before the backstop stops it. Down: the search stays closer to the farthest point, and a trap just behind that point is retried sooner. The redraw budget is `trackhammer_root_and_backstop_redraw_limit`. Fresh redraws come from `trackhammer_backstop_redraw_reset_every_miles_of_new_farthest_progress`.

### `trackhammer_backstop_redraw_reset_every_miles_of_new_farthest_progress`

1 mile. Route length along the track.

Checkpoints sit at fixed multiples of this distance from the start. Each time the farthest point passes a new checkpoint, the backstop redraw count goes back to 0 (`trackhammer.py` `_note_farthest_checkpoint`). Each checkpoint can fire only once. Farthest only moves forward, so rewinding and passing the same mile again does nothing. If the search stays inside the backstop window it eventually uses up its redraws. If it pushes the farthest point past new checkpoints it earns fresh redraws.

`cfg.py` keeps it as a float from 0.01 to 1000. Default if missing: 1, half the default backstop distance.

Up: new progress has to cover more ground before the backstop gets its redraws back. Down: smaller gains refill the backstop sooner. It does not change how far rollback may rewind. That is `trackhammer_rollback_backstop_distance_behind_farthest_miles`.

### `trackhammer_root_and_backstop_redraw_limit`

3. A count of redraws.

The start pool may be shuffled again this many times after it runs out, then the search dies (`trackhammer.py` `_refill_root`). The backstop uses the same number. If the backstop uses up that many redraws without passing a new checkpoint, the run stops and keeps the longest route found, the same way the attempt limit keeps the longest partial route.

`cfg.py` clamps it to an integer from 0 to 1000000. Default if missing: 3, the old `ROOT_REFILL_LIMIT`.

Up: a dead start or a stuck backstop is redrawn more times before the search gives up. Down: it gives up sooner. 0 means the first empty start or empty backstop stops immediately. The start still dies. The backstop still keeps the longest stub.

### `prop_group_subdivisions`

2. A count.

Scattered props that carry a `grouping` are bucketed into this many slices on X and on Y inside their sector, and each occupied bucket becomes one Hammer group (`vmfpy.py:1104`). 2 means a 2 by 2 grid. Props with no grouping stay loose. Mileposts, sheds, and signals use their own group keys and do not use this.

`cfg.py:58` clamps it to an integer from 1 to 64. Default if missing: 4, not 2.

Up: smaller groups, more of them. Down: larger groups. 1 is one group per grouping per sector. It does not change where a prop is placed. That is the scatter.

### `build_sheds_enabled`

true.

When this is true the run builds sheds in sector columns the track left empty (`railmancer.py:382`, `build_sheds.py:654`). When it is false that stage is skipped. A direct call that passes its own target list still builds.

`cfg.py:161` treats true, a non-zero number, or the text `1`, `true`, `yes`, or `on` as on. Anything else in those types is off. A missing key stays on.

On: the open columns get shed rooms, a straight of track, and a door. Off: no sheds are added. The rest of the map is unchanged.

### `abs_signalling_enabled`

true.

When this is true the run writes ABS signals and the three lua files (`railmancer.py:303`, `signalling.py:200`). When it is false that stage is skipped and the map is left without them.

Same flag reading as `build_sheds_enabled` (`cfg.py:163`). A missing key stays on.

On: signals, blocks, and lua. Off: none of those. Track, sectors, and terrain do not change.

### `cap_open_track_ends_enabled`

true.

When this is true the run places a matching `end_ang*` track end and its `carstop_ang*` bumper on every open track end that does not already have a track end piece (`railmancer.py`, `trackends.py`). Handmade and generated track are both capped. An existing bumper with no track end does not stop the placement. When this is false that stage is skipped and open ends stay open.

Same flag reading as `build_sheds_enabled` (`cfg.py`). A missing key stays on.

On: each uncapped open end gets the angled end piece for the last rail direction, plus the matching car stop, and the compile log names each placement. An 8lt or 8rt end uses `end_ang0fw` turned 90 degrees. A 4rt end uses `end_ang4lt` turned 90 degrees. Off: no track ends or bumpers are added. Joints that already meet stay unchanged either way.

### `link_switch_stands_of_directly_connected_diverging_legs`

true.

When this is true the stand pass writes `linked_stand` on one `tp3_switch_lever_anim` of each pair whose diverging legs connect directly (`switches.py`, after `sectors.collapse_quantum_switchstands`). The value is the other stand's `targetname`. TrakPak3 copies the link onto the partner, so the second stand is left without the key. Two switches link when each diverging end lands on the other switch, whichever of that switch's joints it meets. That includes diverging ends that meet, and the xover layout where each diverging end sits on the other switch's points. A one-way contact, where one diverging end touches the other switch and the reverse is not true, is a ladder and is left unlinked. Plain track between the switches is not followed. A switch with more than one such partner is left unlinked. When this is false no stand gets `linked_stand`.

Same flag reading as `build_sheds_enabled` (`cfg.py`). A missing key stays on.

On: those pairs share a lever throw. Off: every stand keeps its own lever, and placement is unchanged either way.

### `console_log_progress_heartbeat_after_seconds`

5 seconds.

On a terminal, the current step updates its own timed line in place once it has been running this long. A countable step shows `[done/total]` on that line. Nested steps keep their own indented lines. A redirected log prints only the final timed lines. 0 starts the live update immediately.

`cfg.py` clamps it to a float from 0 to 3600. Default if missing: 5.

Up: a long silent stage stays quiet longer. Down: the log says sooner that the stage is still running. It does not change what the stage builds.

### `console_log_progress_heartbeat_interval_seconds`

5 seconds.

How often a terminal rewrites the live operation line after the first update. A redirected log does not print those intermediate updates.

`cfg.py` clamps it to a float from 0.1 to 3600. Default if missing: 5.

Up: fewer heartbeat lines. Down: more frequent proof that a long stage is still running. It does not change what the stage builds.

### `console_log_save_final_lines_beside_output_vmf`

true.

When this is true, Railmancer writes the final console lines to a `.log` file beside the output VMF, using the same base name. Live in-place rewrites are not saved. The file is flushed as each final line is printed. A missing key stays on.

Same flag reading as `build_sheds_enabled` (`cfg.py`). Off: the run still prints to the console and does not write that log.

On: `railmancer_512.vmf` also leaves `railmancer_512.log` in the output folder. Off: no log file.

### `signal_system`

`boss`

Which ruleset the signalling stage writes. `"boss"` is the homebrew Block Occupancy Signaling System and stays the default when the key is omitted. `"abs"` is accepted as an alias and is stored as `"boss"`. `"snagroar"` writes TrakPak3's CROR-style speed signalling. `"cror"` is accepted as an alias and is stored as `"snagroar"`. Any other text becomes `"boss"` (`cfg.py`).

`cfg.py` lowercases the value. `signalling.py` reads the same key, so a missing key is still `"boss"`.

`"boss"` keeps one `tp3_signal_master` per head, empty path switchlists, left/right head stagger, lunar into dark track, and `signalsystems/<map>/boss.lua`. That signalling behavior is unchanged.

`"snagroar"` writes `signalsystems/<map>/snagroar.lua`. Each mast keeps one master. Head count follows distance from the interlocking: three heads next to it (`cl_high_l3`, `bracket_1_triple`, `slave_1` and `slave_2`), two heads one signal away (`cl_high_l2`, `bracket_1_double`, `slave_1`), and one head further out (`cl_high_l1`, `bracket_1_single`). Heads sit 16 units forward of the mast. Paths carry the switches the route needs: `false` is main (`tp3_switch_lever_anim` `self.state` false), `true` is diverging (`self.state` true). Speed is 5 on a straight signaled route, 3 when the route diverges, and 1 into dark track. Plain-joint intermediates and long-block split signals are tagged `abs`. Interlocking homes stay untagged. A dwarf fallback is one `dwarf_searchlight_2x` master, sigtype `sl_dwarf_2x`.

The generated ruleset tests the CTC value `tp3_signal_master` actually passes into the logic function. Hammer `ctc_state` is `0` Hold, `1` Once, `2` Allow, `3` Force. The master remaps Allow to `1` and Force to `2` before that call. Railmancer still writes `ctc_state "2"` (Allow). The ruleset therefore uses `CTC == 2` for Force (`290a Restricting`) and `CTC == 0` for Hold (`292 Stop`). A raw `CTC == 3` check would never match.

This key does nothing while `abs_signalling_enabled` is false.

### `signal_feeler_length_onto_dark_track_beyond_mast`

2000 Hammer units.

Past a signaled switch, or past the joint where signaled track meets dark track, the signal path walks this far onto the unsignaled track. That stretch is the feeler. Restricted speed is the aspect into it. The walk starts at the mast, so the 2000 is track beyond the mast. 0 skips the feeler.

`cfg.py` keeps it as a float and clamps the bottom at 0. There is no upper clamp. Default if missing: 2000.

Up: restricted territory reaches further down the dark track, and the detection nodes go with it. Down: a shorter feeler. 0 leaves the restricted path with no extra block. It does nothing while `abs_signalling_enabled` is false.

### `signaled_stretch_shorter_than_this_is_one_interlocking`

1024 Hammer units.

A signaled stretch shorter than this between two sites becomes one interlocking instead of a block between them. Nodes stay off that absorbed join.

`cfg.py` clamps the bottom at 0. No upper clamp. Default if missing: 1024.

Up: only longer gaps stay as separate blocks, so nearby switches merge into one interlocking. Down: shorter gaps still get their own block. It does nothing while signalling is off.

### `signal_node_maximum_chord_deviation_from_rail`

32 Hammer units.

Signal-path nodes are spaced so the straight chord stays within this distance of the real curve. 32 sits inside the 96-wide block hull, so the scan still covers the middle of a curve.

`cfg.py` clamps it as a float from 1 to 4096. Default if missing: 32.

Up: fewer nodes and a coarser path. Down: more nodes, tighter to the curve. It does not move the signal masts. It does nothing while signalling is off.

### `cror_signal_distance_past_the_longest_switch_leg_when_placed_on_the_legs_side`

512 Hammer units.

A signal protecting a legs-side entrance starts at the longest leg of that switch plus this distance, measured from the points along the rail. Both legs of the same switch therefore start at the same distance from the points. The longest leg is the longer of the two switch-leg centerlines. In a merged interlocking the entrance uses the switch that owns that outer port. Default if missing: 512.

The previous legs-side key stored one fixed start distance from the switch. That fixed distance is gone.

### `cror_signal_distance_from_switch_points_when_placed_on_the_points_side`

512 Hammer units.

A signal protecting a points-side entrance starts this far from the switch points, measured along the rail. Default if missing: 512.

The previous points-side key used a different name for the same switch end.

### `cror_signal_distance_from_plain_joint`

64 Hammer units.

Each signal at a plain signaled/unsignaled joint starts this far from the joint. Default if missing: 64.

### `cror_signal_lateral_distance_from_track_centerline`

192 Hammer units.

Mast offset from the track centerline, perpendicular to the local tangent. Default if missing: 192.

### `cror_dwarf_lateral_distance_from_track_centerline`

96 Hammer units.

Dwarf offset from the track centerline. Default if missing: 96.

### `cror_dwarf_vertical_offset_from_track_centerline`

12 Hammer units.

Dwarf offset from the track centerline vertically. Default if missing: 10.

### `cror_signal_clearance_margin_of_error`

15 Hammer units.

A mast or dwarf spot is invalid when a track point close in height to the station, or an earlier signal point, lies within the lateral offset minus this margin. Default if missing: 15.

### `cror_signal_clearance_maximum_height_difference_from_the_station_track`

256 Hammer units.

A nearby track point rejects a mast or dwarf spot only when its height is within this many units of the candidate's station, the rail the signal belongs to. Track stacked far above or below that station does not count. Earlier placed signals still reject on plan distance alone. Default if missing: 256.

Same-level blockers sit within a few tens of units of the station. Stacked rails on a multi-level map sit more than a thousand units apart, and `trackhammer_height_clearance` is 1350. 256 is inside that gap: large enough for grade along the search, and small enough that a rail on another level does not foul the spot.

### `cror_signal_search_step_along_track`

64 Hammer units.

When a spot is invalid, the search moves this far further from the interlocking and tries again. Default if missing: 64.

### `cror_signal_search_distance_forward_along_track_before_giving_up`

512 Hammer units.

The search may walk this far past the start distance. After masts and dwarfs on both sides fail, the run places a dwarf on the engineer's right at the start distance and logs an error. Default if missing: 512.

### `cror_longest_single_block_before_splitting_miles`

0.6 mile.

Guide length for one signal block. The split chooses the fewest pieces that keeps each piece at or under this length. Default if missing: 0.6.

### `cror_split_signal_search_distance_either_side_of_even_split_miles`

0.1 mile.

Each split starts at the even division and may move this far either way to the spot with the least change in heading. Default if missing: 0.1.

### `cror_cab_signal_distance_along_approach`

1024 Hammer units.

Cab-signal position on the railhead, this far along the approach spline from the signal. Default if missing: 1024.

### `cror_mast_vertical_offset_from_ground`

16 Hammer units.

Mast origin above the ground. The bracket and heads move with it, so a smaller value sinks the whole mast. Default if missing: 16.

### `place_frog_markers_at_every_signal_placement_attempt`

true.

When this is true the signalling stage places one `models/props_2fort/frog.mdl` at every candidate the signal search evaluated, in 3D, at the same origin a mast or dwarf would have used there (`signalling.py`). That includes spots that failed clearance, the spot that was accepted, and the fallback dwarf on the engineer's right at the start distance. Interlocking entrance signals and long-block split signals both search, so both leave frogs. The frogs go in the Hammer visgroup `Signal Attempts` so they can be hidden. The compile log prints one line with the frog count and a timer. When this is false no frogs are placed and that log line is omitted.

Same flag reading as `build_sheds_enabled` (`cfg.py`). A missing key stays on.

On: frogs mark every tried signal spot. Off: the map has the signals only. It does nothing while `abs_signalling_enabled` is false.

### `build_shed_height`

1856 Hammer units.

The interior height of a shed room (`build_sheds.py:664`, `build_sheds.py:350`). Slots stack by this plus a 64-unit gap. The door itself stays the hardcoded door size. This is the shell.

`cfg.py:197` snaps it down to a multiple of 16, then clamps it from 160 to 32768. Default if missing: 1856.

Up: taller rooms, and fewer of them fit in one column. Down: shorter rooms, more stacks, until 160. It does nothing while `build_sheds_enabled` is false.

### `build_shed_return_target`

`spawn`

The door's `trigger_teleport` sends the player to the entity with this targetname (`build_sheds.py:558`, `build_sheds.py:666`). The destination inside the shed is named for the shed, not this string. `spawn` is the spawn-room destination the door returns to.

`cfg.py:199` stores the text, and a blank value becomes `spawn`. No numeric clamp.

A different name sends the door to that entity. A name that does not exist teleports nowhere useful. It does not move the shed or the track inside it. It does nothing while sheds are off.

### `build_shed_track_margin`

80 Hammer units.

The shed track is packed into the interior width minus the walls minus this margin on each side (`build_sheds.py:358`). A larger margin leaves a shorter straight. The walls are 16 units, so the usable run is `sector_real_size - 32 - 2 * margin`, snapped down to 16.

`cfg.py:198` snaps it down to a multiple of 16 and clamps it from 0 to 32768. Default if missing: 80.

Up: a shorter straight and more empty floor at the ends. Down: the straight runs closer to the walls. It does not change the room size. It does nothing while sheds are off.

## Biomes

`Biomes` holds four named blocks. Only `hl2_white_forest` is read. See the note at the top. `cfg.py:201` still gives every biome a random `seed` from 0 to 100, overwriting nothing in the file because `seed` is not stored there, and it computes `maximum_models_per_sector` from `maximum_models_per_1kx1k`. That derived count is never read. The scatter uses `maximum_models_per_1kx1k` directly.

Model and terrain keys below are the live ones first. The other biomes follow, each key marked not read.

### `hl2_white_forest`

The live biome. Models are the scatter library. Terrain is the ground.

#### Models

Scatter draws one model per kept point, weighted by `weight` (`compile.py:302`). A weight of 0 is never drawn. The three rock models below are in that state. The live weights are 15, 15, 15, and 10, so the first three pines are each 15/55 of the draws and the large pine is 10/55.

`base_radius` does two jobs. It is the radius of the slope sample (`compile.py:254`), and it is the radius that keeps two props apart (`compile.py:324`). Two props stay apart by the larger of their two `base_radius` values.

`clearance_from_track` is subtracted from the distance to the rail before `tree_hard_distance` and `tree_fade_distance` (`compile.py:241`). It does not change the gap between two props, and it does not change the wall check.

`clearance_from_full_sector_walls` is how far the prop must sit from a full sky wall unless the model has its own `bounds` (`compile.py:158`). None of these models have bounds, so this key is the wall clearance. The check adds the 16-unit sky-wall thickness and only looks at sides with no linked neighbor. Partial walls are not checked. The terrain-level `wall_clearance` is not used. This key does not change spacing or the track check.

`steepness` is the steepest rise/run the prop will accept. `min_steep`, when set, is the gentlest. A slope outside that range rejects the prop (`compile.py:259`).

`height_offset` is added to the lowest ground sample under the prop (`compile.py:342`). A missing offset is 0.

`grouping`, when set, puts the prop in a Hammer group with the other props of that same string in the same subsector cell (`compile.py:355`, `vmfpy.py:1089`). The cell count is `prop_group_subdivisions`.

No model key is clamped in `cfg.py`.

##### `models/props_foliage/tree_pine06.mdl`

`weight` 15. Share of the draw, as above. Up: more of this pine, fewer of the others. Down: the reverse. 0 removes it.

`clearance_from_full_sector_walls` 350 Hammer units. The origin must sit at least 350 plus the 16-unit wall thickness inside a full sky wall. Up: further from map walls. Down: closer to a full wall. A full sky wall keeps this origin at least 366 units inside the sector edge.

`clearance_from_track` 350 Hammer units. The prop must be more than `tree_hard_distance` past this radius from the rail. Up: further from the rail. Down: closer. With `tree_hard_distance` at 128 the clear distance from the centerline is 478.

`base_radius` 40 Hammer units. Slope is measured across this stump, and no other prop may sit inside 40. Up: a wider slope test, so a small bump counts as steeper, and a wider gap between props. Down: a tighter test and a denser stand.

`steepness` 2. Rise/run. About 63 degrees. Steeper ground rejects the pine. Up: pines on steeper banks. Down: pines only on flatter ground.

`grouping` `tree`. Shares a Hammer group with other `tree` props in the same subsector cell. A different string splits the group. Removing it leaves the prop ungrouped. It does not change the model.

##### `models/props_foliage/tree_pine04.mdl`

Same keys, read in the same places.

`weight` 15. Same share as the first pine. Up and down move that share.

`clearance_from_full_sector_walls` 450 Hammer units. 100 more than the first pine, so this model stands further from a full sky wall.

`clearance_from_track` 450 Hammer units. 100 more than the first pine, so this model stands further off the rail.

`base_radius` 50 Hammer units. A wider stump than the first pine, and a wider gap to neighboring props.

`steepness` 2. Same cutoff as the first pine.

`grouping` `tree`. Same groups as the first pine.

##### `models/props_foliage/tree_pine05.mdl`

Same keys.

`weight` 15. Same share as the first two pines.

`clearance_from_full_sector_walls` 500 Hammer units. 50 more than the second pine.

`clearance_from_track` 500 Hammer units. 50 more than the second pine.

`base_radius` 60 Hammer units. A wider stump than the second pine, and a wider gap to neighboring props.

`steepness` 2. Same cutoff.

`grouping` `tree`. Same groups.

##### `models/props_foliage/tree_pine_large.mdl`

Same keys.

`weight` 10. The less common pine, 10 of the live 55. Up: more of the large pine. Down: rarer. 0 removes it.

`clearance_from_full_sector_walls` 650 Hammer units. The widest wall clearance of the four pines. A full sky wall keeps this origin at least 666 units inside the sector edge.

`clearance_from_track` 650 Hammer units. The widest track clearance of the four pines. With `tree_hard_distance` at 128 the clear distance from the centerline is 778.

`base_radius` 70 Hammer units. The widest stump, and the widest gap to neighboring props.

`steepness` 2. Same cutoff.

`grouping` `tree`. Same groups.

##### `models/props_wasteland/rockcliff_cluster01b.mdl`

`weight` 0. The picker never draws this model (`compile.py:305`). The rest of its keys are unused while the weight stays 0. Up: it enters the draw at that weight against the pines. The other rocks are also 0, so any positive weight is the whole rock share until those change too.

`clearance_from_full_sector_walls` 500 Hammer units. Would keep the rock far from a full sky wall. Does nothing at weight 0.

`clearance_from_track` 500 Hammer units. Would keep the rock far from the rail. Does nothing at weight 0.

`base_radius` 400 Hammer units. Would be a wide slope sample and a wide gap to neighboring props. Does nothing at weight 0.

`min_steep` 0.6. Rise/run. Ground flatter than this would reject the rock, so it would only sit on banks. Does nothing at weight 0. No clamp.

`steepness` 2. Rise/run. The steepest bank that would still take the rock. Does nothing at weight 0.

`height_offset` 270 Hammer units. Would sink or lift the model against the lowest ground sample. 270 lifts it. Does nothing at weight 0. A missing offset is 0.

`grouping` `rock`. Would group with other `rock` props, separate from `tree`. Does nothing at weight 0.

##### `models/props_wasteland/rockcliff_cluster02a.mdl`

Same keys and the same reads as the cluster above. All of them do nothing while `weight` is 0.

`weight` 0. Same as the cluster above.

`clearance_from_full_sector_walls` 300 Hammer units.

`clearance_from_track` 300 Hammer units.

`base_radius` 300 Hammer units.

`min_steep` 0.6.

`steepness` 2.

`height_offset` 270 Hammer units.

`grouping` `rock`.

##### `models/props_wasteland/rockcliff_cluster02b.mdl`

Same as `rockcliff_cluster02a`. `weight` 0, `clearance_from_full_sector_walls` 300, `clearance_from_track` 300, `base_radius` 300, `min_steep` 0.6, `steepness` 2, `height_offset` 270, `grouping` `rock`. None of it is drawn.

#### Terrain

##### `texture_ground`

`nature/blenddirtgrass005a`

The material on the displacement top (`compile.py:520`). It is a blend material. The blend alpha is computed later by the `alpha_*` and `ballast_alpha_*` keys. A missing name becomes `dev/dev_blendmeasure`.

No clamp. A different material swaps the ground texture. An unknown name shows as the engine's missing material. There is no up or down.

##### `alpha_from_noise_multiplier`

200. Alpha units, on a 0 to 255 blend.

After the ballast and steepness alphas are combined, a random value from -0.5 to 0.5 is multiplied by this and added (`heightmap.py:1109`). 200 means the blend jitters by up to 100 alpha. The result is clamped to 0–255.

No clamp in `cfg.py`. Default if missing: 50, not 200.

Up: a noisier mix between the two layers of `texture_ground`, including speckle inside the ballast band. Down: a cleaner edge. 0 removes the speckle. It does not move the ground.

##### `height_terrain_flat_in_radius_around_track`

150 Hammer units.

On the ramp path only, the hillside does not start until the distance to the rail exceeds this (`heightmap.py:681`). Inside it the ramp rise is zero, so the ground stays on the bed until the carve.

Not read while `virgin_terrain` is `"basin"`. The basin floor width is `basin_seed_radius`, the wet growth, and `cut_basewidth`. No clamp in `cfg.py`. Default if missing, on the ramp path: 0.

On the current map, up or down changes nothing. On a ramp map, up widens the flat pad around the rail and down narrows it. The distant ramp target does not change.

##### `cut_power`

4. An exponent, no unit.

Past `cut_basewidth`, the carve's allowed rise follows `(run / cut_scale) ^ cut_power`, times `cut_scale` times `cut_slump`, and only while that curve is gentler than `ramp_near_slope`. After the curve reaches that slope, the wall is straight (`heightmap.py:503`). A power of 1 or less skips the kink test and just takes the lower of the curve and the straight slope.

No clamp in `cfg.py`. The basin does not read it. The carve does, in both basin and ramp mode.

Up: the shoulder stays flatter longer, then turns up to the slope cap more sharply. Down toward 1: the shoulder climbs earlier and more evenly. Below 1 the curve is steepest at the bed and the code uses the straight cap instead. It does not change hill height far from the rail, where the window is already above the basin.

##### `cut_scale`

150 Hammer units.

The length in the power curve above. A larger scale stretches that curve, so the shoulder takes longer to reach `ramp_near_slope` (`heightmap.py:514`). Scale 0, or a negative scale, makes the allowed rise 0 everywhere, which pins the whole map to the bed.

No clamp in `cfg.py`.

Up: a longer, gentler shoulder before the straight wall. Down: the wall reaches the slope cap sooner. Far hills that the window already clears do not move.

##### `cut_basewidth`

150 Hammer units.

Horizontal distance from a rail across which the carve allows zero rise. The bed there is the rail height plus `height_track_to_terrain`, nothing else (`heightmap.py:513`). This is the flat floor of the cut. See the terrain section at the top.

No clamp in `cfg.py`.

Up: a wider flat floor, and the sloped wall starts further from the rail. Distant hills stay. Down: a narrower floor, and the wall starts closer to the rail. 0 means the slope starts at the centerline.

##### `cut_slump`

0.9. A fraction of the power curve.

Multiplies the curved part of the carve (`heightmap.py:519`). The straight wall after the curve hits `ramp_near_slope` is not multiplied. 0.9 is a slightly slumped shoulder. 0 makes the whole curve 0, so the window never opens and the ground is pinned to the bed everywhere the carve runs.

No clamp in `cfg.py`.

Up toward 1 and beyond: a taller shoulder, which hits the slope cap sooner. Down: a lower shoulder. Far hills already inside a wide window do not move. 0 flattens the carve's whole reach to the bed, which cuts distant hills down.

##### `ramp_near_slope`

2. Rise over run, not degrees.

The steepest wall the carve will cut (`heightmap.py:494`, `heightmap.py:528`). 2 is two units up for one unit out. On the ramp path this is also the slope the hillside starts at (`heightmap.py:465`). On the basin path only the carve reads it.

No clamp in `cfg.py`. If the key is missing, the carve uses `noise_floor_ceiling_spillover_slope` instead. It is not missing here.

Up: the cut wall may stand steeper, so the basin hills are left alone closer to the rail. Down: a gentler cap, so the carve keeps cutting further out and can lower ground that used to stand. 0 disables the cap and the raw power curve runs with no straight wall (`heightmap.py:521`).

##### `ramp_flank_slope`

1. Rise over run, not degrees.

On the ramp path, the hillside eases from `ramp_near_slope` down toward this gentler slope as it climbs toward the horizon (`heightmap.py:465`, `heightmap.py:688`). The code will not let it exceed `ramp_near_slope`.

Not read while `virgin_terrain` is `"basin"`. No clamp in `cfg.py`. Default on the ramp path if missing: 1.

On the current map, up or down changes nothing. On a ramp map, up makes the far hillside steeper, up to the near slope. Down makes the far hillside gentler. 0 lets the hill go flat as it approaches the horizon target.

##### `ramp_near_run`

512 Hammer units.

On the ramp path, the distance over which the slope eases from `ramp_near_slope` toward `ramp_flank_slope` (`heightmap.py:487`). A short run means the flank slope takes over quickly.

Not read on the basin path. No clamp in `cfg.py`. The ramp math uses at least 1 if the value is smaller. Default if missing: 512.

On the current map, up or down changes nothing. On a ramp map, up keeps the steep shoulder going further from the rail. Down pulls the gentler flank in closer.

##### `flat_horizon_fraction`

0.3. A fraction of the free height in the sector.

On the ramp path, the hillside is aiming at a fraction of the room between the bed and the sector's upper limit. This is that fraction where the mountain mask is 0 (`heightmap.py:674`). The mountain mask blends it toward `mountain_horizon_fraction`.

Not read on the basin path. No clamp in `cfg.py`. Default if missing: 0.3.

On the current map, up or down changes nothing. On a ramp map, up raises the ground the flat country climbs toward. Down lowers it. It does not change the bed under the rail.

##### `mountain_horizon_fraction`

0.95. A fraction of the free height, same blend as `flat_horizon_fraction`.

The target where the mountain mask is 1 (`heightmap.py:676`).

Not read on the basin path. No clamp. Default if missing: 0.95.

On the current map, up or down changes nothing. On a ramp map, up raises the mountain tops toward the sector ceiling. Down lowers them toward the flat-country target. The ceiling gap `height_terrain_minimum_to_ceiling` still caps the displacement.

##### `mountain_coverage`

0.45. A fraction of the noise field, not a measured area.

The mountain mask shifts the `mountain` noise so that about this much of the field is mountainous, then smoothsteps it into 0 to 1 (`heightmap.py:625`). The comment in the code says the warp keeps it from being an exact area.

Not read on the basin path. The `mountain` noise field itself is also unread on that path. No clamp. Default if missing: 0.45.

On the current map, up or down changes nothing. On a ramp map, up turns more of the map into the tall target. Down leaves more of it on the flat target.

##### `mountain_gain`

1.35. A multiplier on the mountain noise before the mask.

Scales the noise inside the mask (`heightmap.py:634`). Higher gain makes the mask more yes-or-no. Lower gain leaves a wider blend between flat and mountain.

Not read on the basin path. No clamp. Default if missing: 1.35.

On the current map, up or down changes nothing. On a ramp map, up sharpens the mountain edges. Down softens them. It does not by itself raise the peak. That is `mountain_horizon_fraction`.

##### `terrace_distance`

200 Hammer units.

On the ramp path, the `terrace` noise shifts the distance at which the hillside is evaluated, by up to this many units (`heightmap.py:639`). Positive noise samples the ramp further ahead, which reads as a steeper pitch. Negative noise samples it behind, which reads as a bench. The shift fades in over the first amplitude of travel so the pad beside the rail is not thrown up the hill.

Not read on the basin path. No clamp. Default if missing: 0, which disables the warp.

On the current map, up or down changes nothing. On a ramp map, up makes stronger benches and pitches. Down flattens them. 0 is a smooth ramp. The wavelength is the `terrace` noise field.

##### `detail_amplitude`

72 Hammer units.

On the ramp path, the `detail` noise, roughly -1 to 1, is multiplied by this and added to the hillside (`heightmap.py:692`). That is small grit on the ramp.

Not read on the basin path. The basin's own grit is `basin_valley_noise_amplitude`, which samples the same `detail` field and ignores this number. No clamp. Default if missing: 0.

On the current map, up or down changes nothing. Turning this up does not roughen the basin. On a ramp map, up adds taller grit and down flattens it.

##### `height_blur_passes`

3. A count.

After the carve, the height grid is averaged with its neighbors this many times, and clamped back into the carve window after each pass (`heightmap.py:1024`, `sectors.py:1360`). One extra clamp runs after the last pass. The window is what keeps the blur from filling the cut back in.

No clamp in `cfg.py`. A negative value is treated as 0. Default if missing: 3.

Up: smoother shoulders and less speckle, with the cut held in place by the clamp. A high count rounds the ground toward the window and costs time. Down: the carved surface is left rougher. 0 is a single clamp and no blur.

##### `virgin_terrain`

`basin`

`"basin"` builds the river-basin surface and the carve cuts that surface (`heightmap.py:779`, `heightmap.py:995`). `"ramp"` or `"legacy"` skips the basin and builds the slope-limited ramp instead, which is the path that reads the mountain, terrace, flat-horizon, and flank keys. Any other text is treated as basin.

No clamp in `cfg.py`. Default if the key is missing: `basin`. The other three biomes omit the key, so they would also take the basin path if they were ever selected, and they would use `basin.py`'s defaults for every `basin_*` knob they do not set.

`basin` is the current map: wet valley, hills from the flow field, then the carve. `ramp` is the older hillside that climbs from the rail toward the mountain mask, with no river basin. Switching to `ramp` turns the basin knobs off and turns the ramp knobs on.

##### `basin_cell_size`

128 Hammer units. Not used.

`basin.py:125` reads it and clamps it from 32 to 4096. `basin.py:883` then replaces that cell size with the height-grid spacing, 136 units on this file, before any cell is walked. With `basin_max_distance` at 0, the walk cap computed from 128 is also replaced by rounds times the real spacing (`basin.py:882`). Nothing in the map reads the 128.

Up or down changes nothing. The live cell size is `sector_real_size / (noise_grid_per_sector - 1)`. Change those to change the cell.

##### `basin_seed_radius`

150 Hammer units.

Track points stamp every height node inside this radius as wet, and store the rail height (`basin.py:566`). Wet cells are the valley floor before the hills start. The radius is a plain distance, so on a 136-unit grid it covers the node under the rail and sometimes one neighbor.

`basin.py:136` clamps it from 0 to 8192. Default if missing: 150.

Up: a wider wet strip, so more ground sits on the water line. Ground that used to be dry becomes shore, and the hills beyond it start further out, which lowers them. Down: a narrower wet strip, and the hills start closer to the rail. 0 stamps a node only when a track point sits exactly on it. A point between nodes stamps nothing, so that sector grows no valley from the rail. See the terrain section. This is not the flat floor the carve pins. That is `cut_basewidth`.

##### `basin_rounds`

6. A count.

How many birth-and-death rounds the wet cells grow for (`basin.py:126`, `basin.py:747`). With `basin_max_distance` at 0, a cell further than this times the grid spacing cannot be wet. On this file that is 6 times 136 = 816 units.

`basin.py:126` clamps it to an integer from 0 to 32. Default if missing: 6.

Up: the valley can walk further, and more births happen, so the wet floor widens and the hills beyond move out and drop. Down: a shorter walk. 0 leaves only the seed stamp. It does not change the height of a hill that is already many shore-lengths from the water. It changes which cells are still wet.

##### `basin_gain`

1.3. A multiplier on deaths. Idle on this file.

Births are `deaths * gain` only when `basin_birth_fraction` is 0 (`basin.py:267`). At 0.05 the round uses the fraction instead, and this number is passed in and ignored.

`basin.py:138` clamps it from 0 to 8. Default if missing: 1.3.

On the current file, up or down changes nothing. Set `basin_birth_fraction` to 0 first. Then up grows the wet area faster than cells die, and down grows it slower. 0 stops births once the fraction is also 0.

##### `basin_birth_fraction`

0.05. A fraction of the seed count, per round, per sector.

Each round may birth this fraction of the original seed count (`basin.py:706`). The count is at least 1 when there is any seed, so a narrow river can still cross a sector wall. Births are the lowest-flow legal cells when `basin_birth_prefer` is `"flow"`. Above 0, deaths do not pay for births, which is why `basin_gain` is idle.

`basin.py:141` clamps it from 0 to 2. Default if missing: 0.05.

Up: more new wet cells per round, a wider valley, and hills pushed out. Past 1 the round may birth more cells than the original seed count. Down: slower growth. 0 switches the budget over to `basin_gain` times the deaths.

##### `basin_birth_prefer`

`flow`

`"flow"` births the lowest-flow legal cells first, so the valley walks into the low ground. `"neighbors"` births the cells with the most wet neighbors first, so bays fill in (`basin.py:175`, `basin.py:276`). Any other text becomes `"flow"`.

No numeric clamp.

`flow` makes a valley that follows the low noise. `neighbors` makes a fatter, rounder wet area and spends the birth budget on thickness instead of reach. The distant hill formula does not change. Which cells stay dry does.

##### `basin_death_tolerance`

0.1. In flow-field units, not Hammer units.

A wet cell dries if its flow number is more than this far above the blurred seed flow, or if it has one or fewer wet neighbors, or if it is past the distance cap (`basin.py:264`). The flow field only spans about 0 to `basin_noise_amplitude` plus the edge term, so 0.1 is a small hump, not a hill.

`basin.py:148` clamps it from 0 to 8. Default if missing: 0.1.

Up: wet cells survive on higher ground, so the valley holds onto bumps and can walk further uphill. Down: cells dry as soon as they sit slightly above the seed flow, so the valley stays in the lowest ground. It does not scale the hill height. That is `basin_flow_height`.

##### `basin_max_distance`

0 Hammer units. 0 means "no extra cap".

A positive value is the furthest a cell may sit from the original seed and still be wet (`basin.py:127`, `basin.py:263`). 0 is replaced by `basin_rounds` times the real grid spacing, 816 units here (`basin.py:882`). The 0 does not mean the basin cannot grow.

`basin.py:127` clamps it from 0 to 10000000. Default if missing: 0.

A positive number caps the wet area at that radius even if more rounds remain. Up on an already positive cap lets the valley walk further. Down tightens it. Setting 0 goes back to rounds times spacing. It does not change hill height past the shore.

##### `basin_source_blur`

6. A gaussian sigma in grid cells, not Hammer units.

The "source" a cell is compared with is the seed cells' flow, blurred by this sigma (`basin.py:297`, `basin.py:696`). One cell is 136 units, and a sector is 24 gaps wide, so 6 is a wide blur. It decides which wet cells die and which dry cells may be born. It is not a height blur.

`basin.py:150` clamps it from 0 to 64. Default if missing: 6.

Up: births and deaths compare against a smoother regional flow, so the valley follows broad lows. Down: the comparison is local and the valley reacts to smaller bumps. 0 uses each cell's own flow, which makes "below the source" false off the seeds, so the basin does not walk.

##### `basin_water_offset`

-16 Hammer units.

Added to the blurred rail height to make the water line (`basin.py:873`). Low-flow cells then drop further by `basin_floodplain_depth` (`basin.py:874`). The wet floor is this line plus the valley noise. Dry cells add their hillside on top of the same line.

`basin.py:151` clamps it from -4096 to 4096. Default if missing: -16.

Up: the whole basin, wet floor and hills, rises together. Down: the whole basin drops. The carve then cuts the inner `cut_basewidth` back to `height_track_to_terrain` regardless, so the ditch at the rail stays put and the ground beside it moves. A large positive offset makes a deeper cut. A large negative offset can put the basin below the carve's fill line, and the carve builds an embankment instead. On this file the sub-track drop is `basin_floodplain_depth`, which leaves high-flow ridges on this water line.

##### `basin_valley_noise_amplitude`

72 Hammer units.

The `detail` noise, clamped to about -1 to 1, is multiplied by this and added on every cell after the water and the hillside (`basin.py:829`, `basin.py:858`). Wet beds and dry hills both get it. This is the basin's grit. `detail_amplitude` is the ramp's grit and is not this number. The wavelength is `noise_fields.detail`.

`basin.py:153` clamps it from 0 to 65536. Default if missing: 72.

Up: rougher beds and rougher hills, in the same places. Down: smoother. 0 is a smooth basin. The carve flattens whatever falls outside the rail window, so the inner `cut_basewidth` stays on the bed even when this is large.

##### `basin_water_blur`

1.5. Not a sigma.

The water line is the seed rail height, then averaged with its neighbors. The pass count is the ceiling of this number (`basin.py:802`, `basin.py:901`). 1.5 ceilings to 2 passes. 1.0 would be one pass. The fraction does not scale the blur. Each pass is a light neighbor average, with the cell itself counted twice.

`basin.py:156` clamps it from 0 to 32. Default if missing: 1.5.

Up across a whole number: the water line follows the rail with more smoothing, so a grade change spreads further along the valley. Down: the water line tracks the rail height more tightly. 0 skips the blur. 1.2 and 1.9 are the same two passes.

##### `basin_shore_blend`

960 Hammer units.

How fast the dry hillside fades in with distance from the shore. The fade is `1 - e^(-distance / blend)`. The same fade multiplies `rise_from_shore` and the flow hill. At the local blend both terms are about two thirds on. See the terrain section. This is the knob that widens the low apron without lowering the distant hills. `basin_shore_blend_spread` then varies that blend from place to place.

`basin.py` clamps it from 1 to 8192. Default if missing: 320.

Up: the climb and the hill stay small further from the water, so the valley floor reads wider, and far away the hills still reach the same height. Down: hills climb sooner beside the shore. It does not move the wet cells.

##### `basin_shore_blend_spread`

0.45. A fraction of `basin_shore_blend`. Default if missing: 0.

How far the local shore blend may stretch or shrink with the slope field. Gentle ground uses `blend * (1 + spread)`, steep ground uses `blend * (1 - spread)`, and mid slope keeps the shipped blend. 0 keeps one blend everywhere.

`basin.py` clamps it from 0 to 0.9.

Up: widenings and narrow banks differ more along the line. Down toward 0: every shore fades at the same rate. It does not move the wet cells.

##### `basin_slope_min_deg`

2 degrees.

The shore slope starts at this angle (`basin.py:335`). The tangent of the angle is the rise/run at the water. 2 degrees is a gentle start, about 0.03 up per 1 out. The shore fade then delays that climb further.

`basin.py:130` clamps it from 0 to 80 degrees. If it is above `basin_slope_max_deg` the two are swapped. Default if missing: 5.

Up: the ground leaves the shore more steeply, and the rise at every distance increases by a bounded amount. Down: a gentler shore, and a slightly lower rise even far away, because the formula keeps a term of `(far slope - near slope) * basin_slope_run`. 0 starts flat. This is not a "same distant hills" knob.

##### `basin_slope_max_deg`

45 degrees.

The shore slope steepens from `basin_slope_min_deg` toward a noise-chosen angle between the two (`basin.py:343`). The `slope` noise field picks where it is closer to 45 and where it stays nearer 5. 45 degrees is a rise/run of 1.

`basin.py:131` clamps it from 0 to 80, and swaps it with the minimum if it is smaller. Default if missing: 45.

Up: dry ground can climb faster, so hills stand up sooner and the far rise is steeper. Down: the far slope is gentler and distant ground is lower. It does not change the wet floor.

##### `basin_slope_run`

1280 Hammer units.

The distance over which the shore slope eases from the minimum angle toward the noise-chosen far angle (`basin.py:347`). Past this, the slope has mostly arrived at the far angle.

`basin.py:160` clamps it from 1 to 65536. Default if missing: 1280.

Up: the gentle shore angle persists further, so the hillside stays milder for longer, and the bounded difference between the two angles is spread over a longer run. Down: the steep angle takes over closer to the water. The wet floor does not move.

##### `basin_noise_amplitude`

1.7. A multiplier on the flow noise.

The `flow` noise is remapped from about -1..1 into 0..1 and multiplied by this (`basin.py:322`). That is the land part of the flow number. Births prefer low values. The hill term is this number, plus the edge term, times the shore fade, times `basin_flow_height`. So this scales both where the valley walks and how tall the hills are.

`basin.py:161` clamps it from 0 to 8. Default if missing: 1.7.

Up: taller hills where the noise is high, lower relative valleys where it is low, and a pickier walk. Down: flatter hills and a smaller difference between low and high ground. 0 removes the land variation. The edge term can still lift the rims. Distant hills do change with this knob.

##### `basin_edge_amplitude`

1.15. Added to the flow number, same units as `basin_noise_amplitude`.

Near an unlinked sector wall, this much is added to the flow number, fading out over `basin_edge_fade` (`basin.py:323`). It lifts the ground toward those walls, because flow is multiplied by `basin_flow_height`, and it makes those cells less attractive to the wet walk.

`basin.py:162` clamps it from 0 to 8. Default if missing: 1.15.

Up: higher rims on unlinked walls, and the valley is less willing to reach them. Down: lower rims. 0 removes the rim lift. Linked walls are not rims. A fully interior map sees little of this.

##### `basin_edge_fade`

1600 Hammer units.

The rim term is full on the unlinked wall and falls to 0 at this distance. 0 disables the rim. The old 4096 reached past the middle of a sector, so a wall lifted the flow beside the track and the low-country mask treated that ground as a hill.

`basin.py` clamps it from 0 to 65536. Default if missing: 4096.

Up: the rim lift reaches further in from the wall, so more of the map is raised and avoided by the valley. Down: the lift hugs the wall. 0 turns the rim off. It does not change the shore beside the rail except where a wall is within this distance.

##### `basin_flow_height`

640 Hammer units.

The dry-cell extra height includes fade times flow times this (`basin.py:401`). Flow is on the order of 0 to `basin_noise_amplitude` plus `basin_edge_amplitude`, about 0 to 2.85 here, so the hill term can be on the order of 1800 units before the low-country mask, the ceiling knee, and the sector ceiling clamp it. This is the height of the distant hills. See the terrain section. It does not widen the valley by itself.

`basin.py:164` clamps it from 0 to 65536. Default if missing: 640.

Up: higher hills everywhere the fade is on, including far from the rail. Down: lower hills. 0 leaves dry cells with only `rise_from_shore` above the water line. The carve still pins the inner `cut_basewidth` to the bed.

##### `basin_mask_blur`

0.85. Not a sigma.

The wet mask is copied and then neighbor-averaged. The pass count is the ceiling of this number (`basin.py:802`, `basin.py:903`). 0.85 ceilings to 1 pass. 1.1 would be 2. The fraction does not scale a gaussian. The blurred mask is how dry a cell is, and the hillside is multiplied by that (`basin.py:412`). This is the soft step at the shore. `basin_shore_blend` is the longer fade of the climb and the hill term.

`basin.py:165` clamps it from 0 to 8. Default if missing: 0.85.

Up across a whole number: a wider soft band where the ground is part water and part hillside. Down: a sharper shore. 0 leaves a hard wet/dry step. 0.2 and 0.9 are both one pass.

##### `basin_low_flow_flat`

1.20. In flow-field units, not Hammer units. Default if missing: 0.

The lower threshold of the low-country mask. Where the flow number is at or below this, and the dry extra height is already above `basin_plain_height`, that extra is pulled all the way down to the plain. When `basin_floodplain_below_flow` is set, this same flow is also where the floodplain drop has already faded to 0. The mask runs only when `basin_low_flow_hill` is greater than this and greater than 0. Both keys at the default 0 leave the hillside as `rise_from_shore` plus the faded flow hill, and they also leave the floodplain drop off.

`basin.py:167` clamps it from 0 to 8.

Up: more of the low-flow ground counts as a full flat pool, so the benches spread, and the floodplain blend reaches a little higher flow. Down: only the lowest flow still flattens completely, and more of the blend band stays partly hilly. It does not lift a bank that is already at or below `basin_plain_height`.

##### `basin_low_flow_hill`

1.70. In flow-field units, not Hammer units. Default if missing: 0.

The upper threshold of the flat-pool mask. Where the flow number is at or above this, the dry extra height is left 100% unchanged, so ridges and unlinked walls stay tall. Between `basin_low_flow_flat` and this value the extra blends smoothly from the plain toward the original hill. The floodplain drop now ends at `basin_low_flow_flat` when `basin_floodplain_below_flow` is set, so this hill threshold no longer decides the drop. The mask is off unless this is greater than `basin_low_flow_flat` and greater than 0.

`basin.py:168` clamps it from 0 to 8.

Up: the blend band reaches higher flow, so more of the hillside is partly flattened and partly dropped, and only the highest ridges stay untouched. Down toward `basin_low_flow_flat`: the blend band narrows, and hills come back sooner as flow rises. At or below `basin_low_flow_flat`, or at 0, the mask stays off.

##### `basin_plain_height`

24 Hammer units. Default if missing: 32.

The extra height, above the water line, that a fully flattened low-flow cell sits at (`basin.py:375`). A dry cell with flow at or below `basin_low_flow_flat` and extra already above this is pulled to this height. A bank already at or below this is not lifted. Wet cells stay on the water line because extra is scaled by how dry the cell is. After `basin_floodplain_depth` drops that water line, this plain still sits `basin_plain_height` above the dropped water, so a shipped depth of 96 puts a fully dropped dry bed about 88 units below the rail before valley noise. Ordinary low country no longer takes that drop.

`basin.py:169` clamps it from 0 to 65536.

Up: the flat pools sit higher above the water, and fewer banks are tall enough to be pulled down. Down: lower benches. 0 flattens those pools onto the water line. It does not change hills whose flow is at or above `basin_low_flow_hill`.

##### `basin_ceiling_knee`

0.6. A fraction of the headroom above the water line. Default if missing: 0.

Soft cap on dry extra height. Headroom is the sector ceiling limit minus the water line after the floodplain drop. Extra at or below `basin_ceiling_knee` times that headroom is left 100% unchanged, so a tall sector never inflates or squashes a hill that already fits. Extra above the knee is eased toward the headroom with `knee_h + rem * (1 - e^(-(extra - knee_h) / rem))`, where `rem` is the remaining fraction of headroom. The result stays strictly below the headroom. The final clamp to the floor and ceiling still runs after the valley noise. The knee is off unless this is strictly between 0 and 1. `basin_headroom_reference_height` now scales a short sector's hillside first, so the knee is a safety ease rather than the shape of most of the ground.

`basin.py` clamps it from 0 to 1.

Up toward 1: more of the headroom is left linear, and only the last stretch is eased, so fewer hills are compressed. Down toward 0: the ease starts sooner, and low-ceiling sectors stop slamming into the hard clamp as flat mesas. 0, or 1, turns the knee off.

##### `basin_headroom_reference_height`

2000 Hammer units. Default if missing: 0.

When a sector's headroom is shorter than this, the hillside extra is multiplied by `headroom / this` before the rim is added. A tall sector, whose headroom already meets this height, is left unchanged. The rim still climbs after the scale, so the scene edge can sit near the top of a short sector. 0 turns the scale off.

`basin.py` clamps it from 0 to 65536.

Up: short sectors keep more of the tall-sector hill height, and the ceiling knee does more of the work. Down: short sectors flatten sooner. 0 leaves every sector on the old world-unit hills.

##### `basin_floodplain_depth`

96 Hammer units. Default if missing: 0.

How far a fully lowest-flow cell drops below the rail-following water line. With `basin_floodplain_below_flow` set, the drop is full at or below that flow, none at or above `basin_low_flow_flat`, and a straight blend between them. Ordinary low country can then stay a plain near the rail. `basin_floodplain_wall_clearance` fades the drop out toward an unlinked wall. `basin_water` itself stays the blurred rail height. The drop is applied when the height grid is written, after `basin_water_offset`. High-flow ridges keep the old water line, so their hills still start near the rail and climb. A dropped creek bed falls below the rail, and cut-and-fill then builds the embankment. The knee reads headroom from the dropped water. `basin_rim_height` is a separate lift on the dry extra, so a wall can still rise at the scene edge.

`basin.py` clamps it from 0 to 4096.

Up: deeper creek beds, more fill, and a taller embankment. Past the sector floor the clamp stops the drop. Down: shallower floodplains, closer to the old near-track water. 0 turns the drop off, which is the default when the key is missing. The drop also stays off while the two flow thresholds leave the low-country mask off.

##### `basin_floodplain_below_flow`

0.70. In flow-field units, not Hammer units. Default if missing: 0.

Flow at or below this takes the full `basin_floodplain_depth`. Between this and `basin_low_flow_flat` the drop blends to 0. 0 keeps the older rule, where the drop uses the same weight as the flat-pool mask and ordinary low country also falls below the rail.

`basin.py` clamps it from 0 to 8.

Up: more of the low ground drops, so fills appear beside more of the line. Down: only the lowest pockets drop. It does nothing while `basin_floodplain_depth` is 0.

##### `basin_floodplain_wall_clearance`

1400 Hammer units. Default if missing: 0.

Distance from an unlinked wall over which the floodplain drop climbs from 0 on the wall to the full drop. A low valley therefore cannot run out to the scene edge. 0 leaves the drop on every cell the flow weight selects.

`basin.py` clamps it from 0 to 65536.

Up: the drop stays further inland, and a wall-side bank keeps the rail-following water. Down: the drop can reach closer to the wall. 0 turns the clearance off.

##### `basin_rim_height`

220 Hammer units. Default if missing: 0.

Lift added on dry extra after the low-country mask and the headroom fit, and before the ceiling knee. The lift is full on an unlinked wall and falls linearly to 0 at `basin_rim_fade`. It is not multiplied by the shore fade, so a wall that sits close to the wet basin still rises. Low-flow ground inland stays on the plain; the rim is what keeps the scene edge above the rail. Wet cells pick up the lift only in proportion to how dry they are, because extra is scaled by dryness. The knee still eases a rim that would otherwise slam into a short ceiling. The headroom fit does not scale the rim, so a short sector can still close the scene.

`basin.py:181` clamps it from 0 to 65536.

Up: higher walls at the edge of the scene. Down: a lower rim. 0 turns the rim off. Linked sector borders are not rims.

##### `basin_rim_fade`

1400 Hammer units. Default if missing: 0.

Distance from an unlinked wall over which `basin_rim_height` falls to 0. 0, or a missing key, turns the rim off even if the height is set. The old 2800 reached the track in a one-sector scene and lifted the banks beside the rail.

`basin.py` clamps it from 0 to 65536.

Up: the rim reaches further inland, so more of the map is lifted toward the walls. Down: the lift hugs the wall. It does not change the wet walk. `basin_edge_amplitude` is a separate flow-field rim that still runs.

##### `track_blend_ratio`

4. A multiplier on distance, no unit.

When the ground samples the rails, the search radius is at least the nearest rail times this, and at least the nearest rail plus `track_smooth_length` (`heightmap.py:431`). A second rail inside that radius can join the blend. The carve then has to clear every rail the blend kept.

No clamp in `cfg.py`. The code uses at least 1. Default if missing: 4.

Up: a wider search, so a far siding is more likely to pull the blended height and the carve. Down: only the nearest rails count, and a second track can pop in late. It does not move a single isolated rail.

##### `track_field_scan_cap`

96. A count of track samples.

The track search asks the tree for at most this many samples inside the radius (`heightmap.py:441`). 0 means no cap. The cap is a safety stop. The radius is what decides which rails are in range.

No clamp in `cfg.py`. Default if missing: 96.

Up: a dense yard is less likely to have its further rails dropped by the cap. Down: a crowded area may ignore rails past the cap, so the carve can bury one. On an open mainline 96 is more than the search needs. It does not change the shape beside one rail.

##### `track_smooth_length`

240 Hammer units.

Two rail distances are blended with a smooth minimum. Outside this gap the result is the plain nearer rail. Inside it, the crease is rounded, and when the two distances match the result is shorter than either by a quarter of this length (`heightmap.py:306`, `heightmap.py:431`). That rounded distance is what the carve and, on the ramp path, the hillside use. It is also added into the search radius.

No clamp in `cfg.py`. The code uses at least 1. Default if missing: 240.

Up: a wider, softer saddle between two tracks, and the carve treats the midpoint as closer to both rails. Down: a sharper V between tracks. A single rail is unchanged except that the search radius shrinks with it.

##### `track_z_power`

2. An exponent.

The blended rail height weights each rail by `1 / distance ^ this` (`heightmap.py:334`). On the midline two equal distances average. A rail under the sample owns the answer. A sample sitting on a rail (distance of 1 or less) is averaged with any other rail that close.

No clamp in `cfg.py`. The code uses at least 0.01. Default if missing: 2.

Up: the nearer rail owns the height sooner, so the ground snaps to one track or the other. Down: a wider average, and the ground between two grades sits nearer the mean. It matters most where two tracks at different heights share a cut.

##### `track_cluster_distance`

200 Hammer units.

Samples are chained into one rail when they are within this plan distance and within `track_cluster_height` in Z (`heightmap.py:376`, `heightmap.py:446`). The chain is what stops one tangent being counted as two rails.

No clamp in `cfg.py`. Default if missing: 200.

Up: samples further apart still count as one rail, which can merge two real tracks that pass within 200 and hide one from the carve. Down: one curve can split into several "rails" once the chain exceeds the distance, and the blend gets extra creases. The sample spacing is `line_maximum_poll_point_distance`, 80, so 200 covers a few samples of one piece.

##### `track_cluster_height`

64 Hammer units.

The vertical half of the same chain test (`heightmap.py:397`). Samples more than this far apart in Z start a new rail even when they are close in plan.

No clamp in `cfg.py`. Default if missing: 64.

Up: a grade change, or two stacked tracks, is more likely to be treated as one rail. Down: a kink in Z splits the chain, and stacked tracks separate sooner, which is what lets the carve keep the upper rail in the air. See `track_carve_count`.

##### `track_carve_count`

3. A count of distinct rails.

The carve keeps at most this many distinct rails from the sample, and stops early once it has that many and the next sample is past the smooth blend (`heightmap.py:408`, `heightmap.py:450`). Every kept rail contributes a window. The ground has to sit in all of them. If the windows miss, the upper edge wins, so a lower rail is left buried rather than the upper one (`heightmap.py:564`).

No clamp in `cfg.py`. Default if missing: 3.

Up: a third or fourth nearby rail can still open a window, which matters in a yard. Down: extra rails are ignored, and the carve can fill over them. 1 considers only the nearest rail.

##### `alpha_steepness_cutoff`

0.5. Rise/run across a 40-unit sample.

The blend alpha samples the ground in a ring of radius 20 and takes `(highest - lowest) / 40` (`heightmap.py:1095`). This is the slope where the steepness term is halfway. Flatter ground scores higher alpha. Steeper ground scores lower. Alpha 0 is the first layer of the blend material and 255 is the second. The code does not name which layer is dirt and which is grass. That is the material.

No clamp in `cfg.py`. Default if missing: 0.75, not 0.5.

Up: steeper banks still count as the high-alpha layer. Down: only flatter ground gets the high alpha, and more of the map takes the low-alpha layer. It does not move vertices.

##### `alpha_steepness_transition`

0.2. Rise/run, the width of the blend between the two layers.

The steepness score falls from high to low across this much slope centered on the cutoff (`heightmap.py:1097`). 0 is a hard switch: full high-alpha below the cutoff, full low-alpha at or above it.

No clamp in `cfg.py`. Default if missing: 0.75, not 0.2.

Up: a wider, softer mix on banks. Down: a sharper switch. It does not move vertices. The ballast keys can still force the alpha to 0 beside the rail.

##### `ballast_alpha_distance`

200 Hammer units.

Within this distance of the rail the distance term of the blend alpha is 0, so the alpha stays 0 no matter the slope (`heightmap.py:1104`). Past it, the alpha climbs according to `ballast_alpha_slope`.

No clamp in `cfg.py`. Default if missing: 96, not 200.

Up: a wider band of the near-rail layer. Down: that band shrinks. It does not change the ground shape. The carve is what shapes the ballast shoulder.

##### `ballast_alpha_slope`

50 Hammer units.

Past `ballast_alpha_distance`, the distance term gains a full 255 alpha over this many further units (`heightmap.py:1104`). 50 is a short ramp, so the blend switches quickly once you leave the 200-unit band. The alpha used is the lower of this distance term and the steepness term.

No clamp in `cfg.py`. Default if missing: 200, not 50. The other biomes omit this key.

Up: the switch from the rail layer to the far layer is more gradual. Down: a sharper switch. 0 divides by zero. Do not set it to 0. It does not move vertices.

##### `height_track_to_terrain`

-35 Hammer units.

Added to the sampled rail height to make the carve bed (`heightmap.py:547`). Negative puts the bed below the rail sample. Inside `cut_basewidth` the ground is pinned to this bed. On the ramp path the hillside also starts from this bed (`heightmap.py:669`).

No clamp in `cfg.py`.

Up, toward zero or positive: the floor of the cut rises. Past the rail height the carve fills an embankment and can bury the rail if the number is large. Down: a deeper cut, and the fill reaches further where the basin sat below the new bed. The basin water line is a different knob, `basin_water_offset`. The carve wins inside the base width.

##### `maximum_models_per_1kx1k`

5. A count per 1,000,000 square units.

The scatter's base rate (`compile.py:297`). A sector of 3264 by 3264 is about 10.65 million square units, so the open interior expects about 53 candidates before the edge boost and before rejections. The edge boost multiplies the candidate count by the local density peak. Rejected points are not retried.

`cfg.py:204` also computes `maximum_models_per_sector` from this and never reads it. No clamp on the rate itself. A missing rate makes that startup division fail.

Up: more trees in the open, and more candidates near the outer walls. Down: a sparser forest. 0 places nothing. The rocks stay absent while their weights are 0, so this number only scales the four pines.

##### `noise_fields`

Five named noise fields. Each key is read by `noisefield.py:46` when something samples that field. The raw value is about -1 to 1. The terrain `seed` is a random integer from 0 to 100 chosen at startup (`cfg.py:202`), and `seed_offset` is added to it so the fields do not repeat (`noisefield.py:122`).

On this basin map the live fields are `flow`, `slope`, and `detail`. `flow` is where the valley walks and the hill-height number (`basin.py:313`). `slope` picks the shore angle between the min and max degrees. `detail` is the valley grit under `basin_valley_noise_amplitude`. `mountain` and `terrace` are sampled only by the ramp (`heightmap.py:627`, `heightmap.py:649`). Their numbers do nothing until `virgin_terrain` is `"ramp"`.

`scale` in Hammer units is accepted and wins over `scale_sectors` (`noisefield.py:107`). None of these fields set `scale`.

No noise key is clamped in `cfg.py`. `anisotropy` is forced to at least 0.05. `octaves` is forced to at least 1. A wavelength is forced to at least 1 unit.

###### `noise_fields.mountain`

Unread on the basin path. The ramp uses it for the mountain mask.

`scale_sectors` 2. The long-axis wavelength, in sectors. 2 times 3264 = 6528 units. Up: broader mountain regions. Down: smaller mountains. Does nothing on the current map.

`anisotropy` 0.25. Short axis over long axis. 0.25 is a ridge about four times longer than it is wide. Up toward 1: rounder blobs. Down: longer, thinner ridges. Does nothing on the current map.

`octaves` 2. How many extra frequencies are added. Up: more small detail inside the mask. Down to 1: a single smooth wave. Does nothing on the current map.

`persistence` 0.55. How strong each finer octave is relative to the last. Up: the fine octaves shout more. Down: they fade, and the field looks like the first octave. Default if missing: 0.5. Does nothing on the current map.

`lacunarity` 2. How much finer each next octave is. Up: the detail octave is smaller. Down toward 1: the octaves pile up at similar sizes. Default if missing: 2. Does nothing on the current map.

`warp` 0.35. Domain warp as a fraction of the long wavelength. Up: ridges bend and pinch more. Down: straighter ridges. 0 is no warp. Does nothing on the current map.

`rotation_sectors` 4. Wavelength, in sectors, of the angle field that turns the long axis. 0 keeps the long axis on world X. Up: the heading changes more slowly across the map. Down: it changes faster. Does nothing on the current map.

`seed_offset` 11. Added to the random terrain seed. A different integer moves this field relative to the others. It does not scale a feature. Does nothing on the current map because the field is not sampled.

###### `noise_fields.terrace`

Unread on the basin path. The ramp uses it to shove the hillside distance by `terrace_distance`.

`scale_sectors` 0.5. Wavelength about 1632 units. Up: wider benches. Down: tighter benches. Does nothing now.

`anisotropy` 0.55. Mildly stretched benches. Up: rounder. Down: longer benches. Does nothing now.

`octaves` 2. Same role as the mountain field. Does nothing now.

`persistence` 0.5. Same role. Does nothing now.

`lacunarity` 2. Same role. Does nothing now.

`warp` 0.2. Same role, milder than the mountain warp. Does nothing now.

`rotation_sectors` 2. Heading changes twice as fast as the mountain field's 4. Does nothing now.

`seed_offset` 29. Separates this field from the others. Does nothing now.

###### `noise_fields.detail`

Sampled by the basin as the valley grit (`basin.py:830`). Also sampled by the ramp as `detail_amplitude`, which is off on this map. Turning these knobs changes the size and shape of the basin's bumps. The height of the bumps is `basin_valley_noise_amplitude`, not these.

`scale_sectors` 0.15. Wavelength about 490 units. Up: broader swells on the bed and the hills. Down: tighter speckle.

`anisotropy` 1. Round in plan. Up past 1 stretches the other way only if you go above 1, which makes the short axis longer than the long one. Down: elongated ripples.

`octaves` 3. Three frequencies of grit. Up: finer speckle on top. Down: smoother swells.

`persistence` 0.45. The fine octaves are a bit quieter than a 0.5 default. Up: harsher fine grit. Down: closer to one smooth wave.

`lacunarity` 2.2. Each finer octave is 2.2 times smaller. Up: a bigger jump in feature size. Down: octaves closer together.

`warp` 0.15. Mild bending of the grit. Up: more crooked patches. Down: straighter.

`rotation_sectors` 0. The long axis stays on world X. Any positive value lets the ripples change heading. 0 does not rotate.

`seed_offset` 47. Moves the grit relative to the flow and the slope. The bumps change place. Their size does not.

###### `noise_fields.flow`

The land number the basin walks on and the number multiplied by `basin_flow_height` (`basin.py:313`). This field is the shape of the valley and the hills.

`scale_sectors` 0.5. Wavelength about 1632 units. Up: broader highs and lows, so longer hills and wider valley reaches. Down: the valley turns more often.

`anisotropy` 0.65. Slightly stretched. Up toward 1: rounder basins. Down: longer corridors of low ground for the wet cells to follow.

`octaves` 3. Up: smaller lumps inside a hill, which also give the death test more local humps. Down: smoother hills.

`persistence` 0.55. Up: those smaller lumps are stronger, so height and the walk both get busier. Down: smoother.

`lacunarity` 2. Up: a wider gap between hill size and lump size. Down: lumps closer to the hill size.

`warp` 0.45. Strong bending. Up: more crooked valleys. Down: straighter low corridors. This is the highest warp in the file.

`rotation_sectors` 3. The long axis turns over about 3 sectors. Up: headings stay put for longer. Down: the valley's long axis twists faster. 0 would lock it to world X.

`seed_offset` 71. Moves the whole valley and hill pattern. It does not scale it.

###### `noise_fields.slope`

Picks the shore angle between `basin_slope_min_deg` and `basin_slope_max_deg` (`basin.py:328`). It does not set a height by itself. The height comes from `rise_from_shore`.

`scale_sectors` 1.5. Wavelength about 4896 units. Up: large regions of steep or gentle shore. Down: the shore angle changes in a shorter walk.

`anisotropy` 0.8. Nearly round. Up: rounder patches of steep shore. Down: longer bands of one angle.

`octaves` 2. Up: the angle field gets finer variation. Down: broader, smoother angle changes.

`persistence` 0.5. The default. Up: finer angle changes are stronger. Down: closer to the first octave.

`lacunarity` 2. The default. Same role as the other fields.

`warp` 0.15. Mild. Up: the steep patches bend more. Down: straighter bands.

`rotation_sectors` 2. Heading of the long axis turns over about 2 sectors. Up: slower heading change. Down: faster. 0 locks it to world X.

`seed_offset` 83. Moves where the shore is steep. It does not change the 5-degree and 45-degree limits.

##### `height_terrain_minimum_to_ceiling`

480 Hammer units.

The displacement must stay this far below the sector ceiling brush (`heightmap.py:145`). The basin and the ramp both clamp to that. If the floor gap and this gap eat the whole sector, the limits collapse to one height.

No clamp in `cfg.py`. A missing key is an error when the height grid is built, not a default.

Up: less room for hills, so distant ground is cut off lower and you see more sky under the ceiling brush. Down: hills may reach closer to the ceiling. 0 lets the displacement meet the ceiling brush, which is what the inset is there to avoid. The sector box itself is `sector_minimum_height` and `sector_maximum_height`.

##### `height_terrain_minimum_to_floor`

15 Hammer units.

The displacement must stay this far above the sector floor brush (`heightmap.py:144`). A valley cannot cut through the floor.

No clamp in `cfg.py`. A missing key is an error, not a default.

Up: the deepest cut is shallower, because the floor limit rises. Down: the ground may sit closer to the floor brush. 0 lets it meet the brush. Inside `cut_basewidth` the carve still wants the bed at the rail plus `height_track_to_terrain`. If that bed is below this limit, the limit wins and the bed sits on the raised floor.

##### `model_minimum_distance`

150 Hammer units. Not used.

`cfg.py:209` copies it onto the terrain block, and fills 110 if the key is missing. No other file reads `model_minimum_distance`. Prop spacing is each model's `base_radius`.

Up or down changes nothing. Change `base_radius` to move props apart.

##### `tree_fade_distance`

128 Hammer units.

After `clearance_from_track` is subtracted from the distance to the rail, a prop is always rejected at or inside `tree_hard_distance`. Between the hard distance and this distance, placement is a coin flip that gets easier as the prop gets further out (`compile.py:241`). Here the two distances are equal, so the coin-flip band has no width. The fade does nothing until it is larger than the hard distance.

No clamp in `cfg.py`. Default if missing: 128.

Up above `tree_hard_distance`: a band of thinning trees outside the hard clear distance. Down to the hard distance or below: the band stays shut, and only the hard distance rejects. It does not stack on top of a model that is already inside the hard radius.

##### `tree_hard_distance`

128 Hammer units.

A prop is rejected when `distance_to_rail - clearance_from_track` is at or inside this (`compile.py:241`). With the pine track clearances 350, 450, and 500, the clear distances from the centerline are 478, 578, and 628.

No clamp in `cfg.py`. Default if missing: 128.

Up: every model moves further off the rail by the same added amount. Down: models may sit closer, down to their own `clearance_from_track` when this is 0. It does not change the gap between two props. That is `base_radius`.

##### `density_edge_multiplier`

6. Added to the scatter density, no unit.

Beside a full unlinked wall, the density climbs by up to this much (`compile.py:36`, `compile.py:42`). The peak is just outside `density_edge_cutoff`, and it falls to 0 at `density_edge_width`. The extra density adds candidates. It does not raise the keep chance in the open interior. A linked wall gets no boost.

No clamp in `cfg.py`. Default if missing: 6.

Up: more trees packed near the outer walls. Down: the rim looks more like the interior. 0 removes the pack. The hard clear beside the rail is unchanged.

##### `density_edge_width`

1088 Hammer units.

The distance from a full unlinked wall over which the edge boost fades out (`compile.py:48`). Past this, the wall adds nothing. The shipped default if the key is missing is one third of 3264, about 1088, so this value matches that old ratio (`compile.py:23`).

No clamp in `cfg.py`. A negative width is treated as 0.

Up: the dense rim reaches further into the sector. Down: the pack hugs the wall. 0 disables the boost even if the multiplier is large.

##### `density_edge_cutoff`

102 Hammer units.

Inside this distance of a full unlinked wall, density is 0 and no prop is placed (`compile.py:46`). The boost starts just outside it. The shipped default if missing is 3264/32 = 102, so this value matches that ratio.

No clamp in `cfg.py`.

Up: a wider empty strip along outer walls, and the dense band starts further in. Down: props may sit closer to the wall, until `clearance_from_full_sector_walls` plus the 16-unit wall stops them. This is not `wall_clearance`.

##### `wall_clearance`

64 Hammer units. Not used with these models.

`compile.py:158` uses a model's bounds, then `clearance_from_full_sector_walls`, and only then this terrain value. Every model in this biome has `clearance_from_full_sector_walls`, so the 64 is never read.

Up or down changes nothing. The live wall clearance is each model's `clearance_from_full_sector_walls`. A model with no `clearance_from_full_sector_walls` would start using this number.

### `dev_null`

Not used. `terrain.py:9` always returns `hl2_white_forest`. Every key below is loaded and ignored. Turning any of them up or down does not change the map. No clamp in `cfg.py` applies to them beyond the walk that requires `maximum_models_per_1kx1k` to be a number.

If the two terrain functions were pointed at this biome, it would still take the basin path, because `virgin_terrain` is omitted and the default is basin. It sets no `basin_*` keys, so every basin knob would fall back to the defaults in `basin.py:120`. The ramp and mountain numbers would stay unread for the same reason they are unread on the live biome. The one cow model would be the only scatter model.

#### `models/props_2fort/cow001_reference.mdl`

`weight` 1. Not read.

`clearance_from_full_sector_walls` 250 Hammer units. Not read.

`clearance_from_track` 250 Hammer units. Not read.

`base_radius` 250 Hammer units. Not read.

`steepness` 0.1. Not read. If this biome were live, that is a very flat cutoff, rise/run 0.1, so the cow would only sit on nearly level ground.

`height_offset` 30 Hammer units. Not read. There is no `grouping`, so the cow would stay ungrouped.

#### Terrain

`texture_ground` `trakpak3_common/hammer/blendgrid_green_gray`. Not read.

`height_terrain_flat_in_radius_around_track` 96. Not read.

`cut_power` 2. Not read.

`cut_scale` 150. Not read.

`cut_basewidth` 250. Not read.

`cut_slump` 0.9. Not read.

`ramp_near_slope` 2. Not read. This is the one ramp key the carve would use if the biome were selected.

`ramp_flank_slope` 1. Not read.

`ramp_near_run` 512. Not read.

`flat_horizon_fraction` 0. Not read.

`mountain_horizon_fraction` 0. Not read.

`mountain_coverage` 0.5. Not read.

`mountain_gain` 1. Not read.

`terrace_distance` 0. Not read.

`detail_amplitude` 0. Not read.

`height_blur_passes` 1. Not read.

`track_blend_ratio` 4. Not read.

`track_field_scan_cap` 96. Not read.

`track_smooth_length` 240. Not read.

`track_z_power` 2. Not read.

`track_cluster_distance` 200. Not read.

`track_cluster_height` 64. Not read.

`track_carve_count` 3. Not read.

`ballast_alpha_distance` 400. Not read. There is no `ballast_alpha_slope`, no `alpha_steepness_cutoff`, no `alpha_steepness_transition`, and no `alpha_from_noise_multiplier`. If this biome were live those would use the defaults in `heightmap.py:1096`: slope 200, cutoff 0.75, transition 0.75, noise 50.

`height_track_to_terrain` -35. Not read.

`maximum_models_per_1kx1k` 5. Not read. The startup walk still divides it to build the unused per-sector count.

`noise_fields.mountain`: `scale_sectors` 2, `anisotropy` 1, `octaves` 1, `persistence` 0.5, `lacunarity` 2, `warp` 0, `rotation_sectors` 0, `seed_offset` 11. Not read. One round octave, no warp, axis locked to world X.

`noise_fields.terrace`: `scale_sectors` 0.5, `anisotropy` 1, `octaves` 1, `warp` 0, `rotation_sectors` 0, `seed_offset` 29. Not read. `persistence` and `lacunarity` are omitted. If the field were sampled they would default to 0.5 and 2 (`noisefield.py:53`).

`noise_fields.detail`: `scale_sectors` 0.15, `anisotropy` 1, `octaves` 1, `warp` 0, `rotation_sectors` 0, `seed_offset` 47. Not read. Same omitted `persistence` and `lacunarity`, same defaults. There is no `flow` or `slope` field. A basin run on this biome would use the built-in copies in `basin.py:75` and `basin.py:85`.

`height_terrain_minimum_to_ceiling` 0. Not read. If this biome were live, 0 would let the displacement meet the ceiling brush.

`height_terrain_minimum_to_floor` 0. Not read. Same for the floor brush.

### `tf2_desert_flat`

Not used. Same as `dev_null`: no stage reads it, and up or down changes nothing. It also omits `virgin_terrain`, so selecting it would still run the basin on `basin.py`'s defaults, not a desert ramp. The ramp numbers would stay unread except `ramp_near_slope`.

#### Models

##### `models/props_foliage/cactus01.mdl`

`weight` 1. Not read.

`clearance_from_full_sector_walls` 100. Not read.

`clearance_from_track` 100. Not read.

`base_radius` 15. Not read.

`steepness` 3. Not read.

`height_offset` 8. Not read. No `grouping`.

##### `models/props_foliage/shrub_03a.mdl`

`weight` 1, `clearance_from_full_sector_walls` 30, `clearance_from_track` 30, `base_radius` 15, `steepness` 3, `height_offset` -4. Not read. The negative offset would sink the shrub 4 units into the lowest ground sample.

##### `models/props_foliage/shrub_03b.mdl`

Same keys and numbers as `shrub_03a`. Not read.

##### `models/props_foliage/shrub_03c.mdl`

Same keys and numbers as `shrub_03a`. Not read.

#### Terrain

`texture_ground` `nature/blendgroundtograss004`. Not read.

`height_terrain_flat_in_radius_around_track` 96. Not read.

`cut_power` 1.5. Not read.

`cut_scale` 65. Not read.

`cut_basewidth` 220. Not read.

`cut_slump` 0.9. Not read.

`ramp_near_slope` 2. Not read.

`ramp_flank_slope` 0.45. Not read.

`ramp_near_run` 640. Not read.

`flat_horizon_fraction` 0.4. Not read.

`mountain_horizon_fraction` 0.62. Not read.

`mountain_coverage` 0.28. Not read.

`mountain_gain` 1.2. Not read.

`terrace_distance` 120. Not read.

`detail_amplitude` 36. Not read.

`height_blur_passes` 3. Not read.

`track_blend_ratio` 4. Not read.

`track_field_scan_cap` 96. Not read.

`track_smooth_length` 280. Not read.

`track_z_power` 2. Not read.

`track_cluster_distance` 200. Not read.

`track_cluster_height` 64. Not read.

`track_carve_count` 3. Not read.

`alpha_steepness_cutoff` 0.1. Not read. If this biome were live, banks would take the low-alpha layer at a much gentler slope than the white-forest 0.5.

`alpha_steepness_transition` 0.2. Not read.

`alpha_multiplier` 1. Not read.

The live biome does not set this key. `heightmap.py:1112` defaults it to 1, which leaves the blend alone. The formula is `alpha * multiplier + 127.5 * (1 - multiplier)`. 1 is a no-op. Above 1 pushes the blend toward 0 or 255. Below 1 pulls it toward middle gray. 0 forces every alpha to 127. It never moves vertices. On this file the value is 1 and the biome is unread, so it changes nothing either way.

`ballast_alpha_distance` 150. Not read. There is no `ballast_alpha_slope`, so the default 200 would be used if this biome were live. There is no `alpha_from_noise_multiplier`, so the noise default 50 would be used.

`height_track_to_terrain` -30. Not read.

`maximum_models_per_1kx1k` 50. Not read. Ten times the live forest rate. The startup walk still turns it into an unused per-sector count.

`noise_fields.mountain`: `scale_sectors` 3.5, `anisotropy` 0.5, `octaves` 2, `persistence` 0.5, `lacunarity` 2, `warp` 0.25, `rotation_sectors` 6, `seed_offset` 11. Not read.

`noise_fields.terrace`: `scale_sectors` 0.7, `anisotropy` 0.7, `octaves` 2, `persistence` 0.45, `lacunarity` 2, `warp` 0.15, `rotation_sectors` 3, `seed_offset` 29. Not read.

`noise_fields.detail`: `scale_sectors` 0.2, `anisotropy` 1, `octaves` 2, `persistence` 0.4, `lacunarity` 2.2, `warp` 0.1, `rotation_sectors` 0, `seed_offset` 47. Not read. No `flow` or `slope` field, so a basin run would use the built-in copies in `basin.py:75`.

`height_terrain_minimum_to_ceiling` 430. Not read.

`height_terrain_minimum_to_floor` 15. Not read.

### `tf2_alpine_snow`

Not used. Same as the other unused biomes. No `virgin_terrain`, so selecting it would run the basin on defaults, not the alpine ramp. Up or down changes nothing today.

#### Models

##### `models/props_foliage/tree_pine_extrasmall_snow.mdl`

`weight` 15, `clearance_from_full_sector_walls` 250, `clearance_from_track` 250, `base_radius` 55, `steepness` 0.8, `grouping` `tree`. Not read. No `height_offset`, so the offset would be 0 if this were live.

##### `models/props_foliage/tree_pine_small_snow.mdl`

`weight` 25, `clearance_from_full_sector_walls` 300, `clearance_from_track` 300, `base_radius` 55, `steepness` 0.8, `grouping` `tree`. Not read.

##### `models/props_foliage/tree_pine_huge_snow.mdl`

`weight` 35, `clearance_from_full_sector_walls` 350, `clearance_from_track` 350, `base_radius` 75, `steepness` 0.8, `grouping` `tree`. Not read.

##### `models/props_forest/rock001.mdl`

`weight` 5, `clearance_from_full_sector_walls` 350, `clearance_from_track` 350, `base_radius` 170, `steepness` 2, `min_steep` 0.4, `grouping` `rock`. Not read. Unlike the white-forest rocks, this weight is not 0, so these rocks would actually scatter if the biome were selected. No `height_offset`.

##### `models/props_forest/rock002.mdl`

`weight` 5, `clearance_from_full_sector_walls` 350, `clearance_from_track` 350, `base_radius` 120, `steepness` 2, `min_steep` 0.4, `grouping` `rock`. Not read.

##### `models/props_forest/rock003.mdl`

`weight` 5, `clearance_from_full_sector_walls` 350, `clearance_from_track` 350, `base_radius` 140, `steepness` 2, `min_steep` 0.4, `grouping` `rock`. Not read.

##### `models/props_forest/rock004.mdl`

`weight` 5, `clearance_from_full_sector_walls` 350, `clearance_from_track` 350, `base_radius` 120, `steepness` 3, `min_steep` 0.4, `grouping` `rock`. Not read. `steepness` 3 is looser than the other three rocks.

#### Terrain

`texture_ground` `nature/blendgroundtosnow001`. Not read.

`height_terrain_flat_in_radius_around_track` 150. Not read.

`cut_power` 3. Not read.

`cut_scale` 65. Not read.

`cut_basewidth` 220. Not read.

`cut_slump` 0.9. Not read.

`ramp_near_slope` 2. Not read.

`ramp_flank_slope` 1. Not read.

`ramp_near_run` 420. Not read.

`flat_horizon_fraction` 0.22. Not read.

`mountain_horizon_fraction` 0.97. Not read.

`mountain_coverage` 0.62. Not read.

`mountain_gain` 1.5. Not read.

`terrace_distance` 260. Not read.

`detail_amplitude` 96. Not read.

`height_blur_passes` 3. Not read.

`track_blend_ratio` 4. Not read.

`track_field_scan_cap` 96. Not read.

`track_smooth_length` 220. Not read.

`track_z_power` 2. Not read.

`track_cluster_distance` 200. Not read.

`track_cluster_height` 64. Not read.

`track_carve_count` 3. Not read.

`height_track_to_terrain` -24. Not read. Shallower than the live -35, if this biome were ever selected.

`noise_fields.mountain`: `scale_sectors` 1.7, `anisotropy` 0.22, `octaves` 3, `persistence` 0.55, `lacunarity` 2, `warp` 0.4, `rotation_sectors` 3.5, `seed_offset` 11. Not read.

`noise_fields.terrace`: `scale_sectors` 0.4, `anisotropy` 0.45, `octaves` 2, `persistence` 0.5, `lacunarity` 2, `warp` 0.25, `rotation_sectors` 1.5, `seed_offset` 29. Not read.

`noise_fields.detail`: `scale_sectors` 0.12, `anisotropy` 1, `octaves` 3, `persistence` 0.5, `lacunarity` 2.2, `warp` 0.15, `rotation_sectors` 0, `seed_offset` 47. Not read. No `flow` or `slope` field. A basin run would use the built-in copies.

`alpha_multiplier` 1. Not read. Same formula as on `tf2_desert_flat`. At 1 it would be a no-op even if the biome were selected. The live biome omits the key and gets the same default of 1.

`ballast_alpha_distance` 150. Not read. No steepness keys and no `ballast_alpha_slope`, so the defaults in `heightmap.py:1096` would apply: cutoff 0.75, transition 0.75, slope 200, noise multiplier 50.

`maximum_models_per_1kx1k` 50. Not read.

`height_terrain_minimum_to_ceiling` 430. Not read.

`height_terrain_minimum_to_floor` 15. Not read.
