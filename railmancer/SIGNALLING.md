# Signalling specification

Railmancer's signalling rules. Distances are Hammer units. `signal_system` picks the ruleset; CROR (`"snagroar"`) is the system in use. `abs_signalling_enabled` turns the stage on.

Updated Dec 26, 2026 for the CROR placement distances and for pathconfig lever states on switches placed as `_dv`.

## Words

**Approach.** The direction a train travels toward the signal it reads.

**Engineer's right.** The right side of the track as that approaching train sees it.

**Points.** The single-track end of a switch. The other end has two **legs**.

**Entrance.** A place where a train enters an interlocking: an end of a signaled switch, or a plain joint between signaled and dark track.

**Interlocking.** Connected signaled switches are one interlocking. A plain signaled/unsignaled joint on its own is a zero-length interlocking. Nothing is placed inside.

**Signal block.** A `tp3_signal_block` occupancy volume. A feeler is a signal block on dark track.

**Node.** A railhead point on a signal-block path, stored in lua.

## Signaled track

Generated mainline track is signaled and goes in the `signaled` visgroup. Handmade track is signaled when it is in `signaled` or `interlocking`. Each connected set in `interlocking` is one interlocking.

`route_builder` takes `"signaling": (left, right)`, the number of tracks out from the core that get signals. Left out, every track in the run is signaled.

Cascadia: long passing sidings are signaled. Third tracks, stubs, and spurs are dark, but their turnout stays signaled. A switch between two dark stubs stays unsignaled. Stock switch direction stays as laid.

## Signal blocks and interlockings

Signals protect every place a switch forks. Signaled track between sites is one signal block until a switch, a signaled/unsignaled joint, or a long-block split cuts it.

Every entrance gets a signal. A plain end with no track beyond it gets no signal. A plain joint gets two signals, one each way, each facing its approaching train.

Each route leaving signaled track gets a feeler of `signal_feeler_length_onto_dark_track_beyond_mast` (2000) past the signal, one per reachable path.

## One track spline

Everything placed beside or along the track uses one base spline: the track centerline, measured by distance along the rail. It gives a point and tangent at a distance, and a point offset perpendicular to that tangent on a chosen side. Signal spots, cab-signal positions, and nodes all use it.

## Where signals stand

Signals stand outside the interlocking, on the approach.

**Start distance, measured along the spline:**

- Entrance on the legs side of a switch: the longest leg of that switch plus `cror_signal_distance_past_the_longest_switch_leg_when_placed_on_the_legs_side` (512), measured from the points. Both legs of the same switch start at that same distance from the points, so the two signals sit approximately next to each other even when the legs differ in length. The longest leg is the longer of the two switch-leg centerlines. A legs-side entrance of a merged interlocking uses the switch that owns that outer port.
- Entrance on the points side of a switch: `cror_signal_distance_from_switch_points_when_placed_on_the_points_side` (512) from the points.
- Plain joint: 64 from the joint, on each side.

**Search, the same for masts and dwarfs:**

1. Start at the start distance. Step sideways from the centerline, perpendicular to the local tangent, onto the engineer's right. The mast offset is 192; the dwarf offset is 96.
2. The spot is valid when no track point from the scan-in or from trackhammer lies within the lateral offset minus `cror_signal_clearance_margin_of_error` (15) of it: 177 for a mast, 81 for a dwarf. A track point counts only when its height is within `cror_signal_clearance_maximum_height_difference_from_the_station_track` (256) of the station the signal belongs to. The check uses the shared track KD-tree and the sampled points, not the rail between those points.
3. If the spot is invalid, move 64 further away from the interlocking along the spline and try again.
4. Keep going until a valid spot is found or the distance reaches the start distance plus `cror_signal_search_distance_forward_along_track_before_giving_up` (512). A points-side signal therefore ends at most 1024 from the points. A legs-side signal ends at most 1024 beyond the longest leg.

**Order:**

1. Masts on the engineer's right.
2. Masts on the engineer's left.
3. Dwarfs on the engineer's right.
4. Dwarfs on the engineer's left.
5. If none is valid, place a dwarf on the engineer's right at the start distance and log an error.

A full-size mast on the left beats a dwarf on the right. XY snaps to the 16 grid.

**Keeping signals apart.** Each placed mast or dwarf adds a track-style point at its spot. That point counts as a track point for the validity check above, on plan distance, so a later signal never lands on an earlier one. The same point feeds the terrain, which brings the ground up to support the signal where it stands away from the track.

## Models

From Metaladon's VMF, with Z 0 as the ground. The mast origin sits at Z 16; `cror_mast_vertical_offset_from_ground` (16) sets it for the whole mast, so it can be sunk into the ground.

| Signal | Parts, bottom to top |
| --- | --- |
| 3 heads | `mast_type2_18ft` Z 16, `bracket_1_triple` Z 248, master `searchlight` Z 256 (`cl_high_l3`), `slave_1` Z 200, `slave_2` Z 144 |
| 2 heads | `mast_type2_12ft` Z 16, `bracket_1_double` Z 176, master Z 184, `slave_1` Z 128 |
| 1 head | `mast_type2_12ft` Z 16, `bracket_1_single` Z 176, master Z 184 |
| Dwarf | `searchlight/dwarf_searchlight_2x` Z 8, a `tp3_signal_master` |

All models are under `models/trakpak3_us/signals/`. Heads sit 16 forward of the mast. Heads are 56 apart. Searchlight bodygroup 1 is the lamp, and the two-lamp dwarf uses bodygroups 1 and 2. Mast heads and slaves are written with bodygroups `"0"`, and `dwarf_searchlight_2x` with `"0 0"`. Those are the dark defaults. An empty bodygroups string makes the installed TrakPak call `SetBodygroup` with nil. The old colorlight `"0 1"` value also set a Vader-guard bodygroup that the searchlight does not have.

## Cab-signal positions

Each head has a cab-signal position on the railhead, `cror_cab_signal_distance_along_approach` (1024) along the approach on the spline.

## Splitting long blocks

The number of pieces is chosen first: the fewest pieces that keeps each piece at or under `cror_longest_single_block_before_splitting_miles` (0.6). 0.6 is a guide, not a limit. A 1.4 mile block becomes 3 pieces of about 0.467 mile.

Each cut starts at its even split point and may move up to `cror_split_signal_search_distance_either_side_of_even_split_miles` (0.1) either way along the track. Within that range it goes to the spot with the least change in heading, and the block is cut there. Each cut gets a pair of signals, one for each direction.

Each split signal stands on the approach side of the cut and faces the approaching train. The path occupies the block the train is entering, across the cut, and `nextsignal` is the signal at the far end of that block.

Head counts, counting signals from the interlockings at the ends of the original block:

- Next to an interlocking: 3 heads.
- One signal away: 2 heads.
- Two or more signals away: 1 head.

## Nodes

Nodes sit on the centerline at railhead, 8 below the track origin, and follow grade. XY snaps to 16.

A node is kept when the straight chord would leave the rail by more than `signal_node_maximum_chord_deviation_from_rail` (32). Every chain has at least two nodes. On the approach, nodes still stop at the signal.

Beside a signaled switch or a merged interlocking, each adjacent block keeps those approach nodes and then continues through the plant. The invasion follows every route through the switches, including a feeler on a dark leg, and stops within 16 units of the node at the far entrance. A skip edge joins a second route back to the entrance node so the two legs do not share a detection chord across the throat. A train on a route inside the interlocking is therefore on the chains of the blocks at both ends of that route, and those blocks drop. The unused leg is not on the other legs-side chain.

Block display brushes stay hidden.

## Output

Lua files are named for the output VMF:

- `lua/trakpak3/nodes/<map>.lua`
- `lua/trakpak3/pathconfig/<map>.lua`
- `lua/trakpak3/signalsystems/<map>/<sysname>.lua`

TrakPak loads those files with `game.GetMap()`, the compiled BSP name without the extension. `signals.py` asks for that name and writes the lua under it. The blank VMF it writes holds only the signal entities, so they can be copied into the map that will be compiled under that name.

Signal entities go in the Signals visgroup. The next import drops that group, so a rerun replaces them.

Every master is written with `ctc_state "2"`, `automatic "1"`, `interlock "0"`.

## CROR

Writes `snagroar.lua`, 16 rules from `278 Clear` to `292 Stop`.

A multi-head mast has a top `tp3_signal_master` connected to its slaves. Each slave copies its aspect from the master. The dwarf is one `tp3_signal_master`.

Paths carry switch lists and speeds: full 5 on the main, medium 3 on a diverging route, restricted 1 into dark track, where lunar shows on the bottom head.

TrakPak starts every switch lever at state false and leaves the model as placed. A switch placed as `_mn` uses false for the main leg and true for the diverging leg. A switch placed as `_dv` starts the other way: false is the diverging leg, because throwing it swaps the model to `_mn`. The pathconfig switchlist uses those lever states, so a `_dv` switch gets the swapped booleans. Speeds and divergence flags still come from the route. The placed model is the prop already loaded for signalling, including track hidden in Hammer when `signals.py` reads it.

CROR signals connect to the next signal along the route and read the switch alignment beyond it, so a signal can show the route lined at the next signal, such as a diverging route into a yard.

Plain-joint intermediates are tagged `abs` (Stop and Proceed). Interlocking homes are untagged (absolute Stop).

CTC in the ruleset: `CTC == 2` is Force, `CTC == 0` is Hold.
