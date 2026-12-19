# Signalling specification

This is Railmancer's signalling specification. Distances are Hammer units (Source inches). Live numbers below are the values in `railmancer/signalling.py` and `railmancer/config.json`. What each config key does, including clamps, is in [`CONFIG.md`](CONFIG.md).

Rules compiled from Metaladon's confirmations, Dec 14–19, 2026. Topology, blocks, interlockings, feelers, placement, nodes, and lua writing are shared. `signal_system` chooses the heads, paths, and ruleset.

`abs_signalling_enabled` turns the stage on. The map run leaves that call commented out until it is wanted. Off: no signals, blocks, or lua.

## Live constants

| Name | Value | Where |
| --- | --- | --- |
| `feeler_length` | 2000 | `config.json`. Walk onto dark track after the mast standoff. 0 skips the feeler block. |
| `block_backoff` | 256 | `config.json`. Floor of the detection standoff at each block or feeler end. |
| `min_block_length` | 1024 | `config.json`. Detection track a remaining block must keep after both backoffs. |
| Merge span | 1536 | `min_block_length + 2 * block_backoff` = 1024 + 256 + 256. A shorter signaled stretch between two sites is one interlocking. |
| `node_chord_deviation` | 32 | `config.json`. Chord may leave the rail by this much. Clamped 1 to 4096. |
| `MAST_CLEAR` | 128 | Mast offset from the local tangent, including diagonals. |
| `MAST_SCAN` | 512 | How far the mast and dwarf search walks the approach. |
| `MAST_STEP` | 16 | Station step along that walk. |
| `MAST_OUT` | 64 | First station, just inside the approach. |
| `DWARF_CLEAR` | 64 | Every dwarf head, not the group center, must clear this. |
| Dwarf offsets | 96, then 80, then 64 | Tried at each station, right side first, stepping inward before walking on. |
| `HULL_HALF_WIDTH` | 48 | Half of `hull_lw` 96. `node_chord_deviation` 32 sits inside this. |
| `HULL_CLEAR` | 64 | `HULL_HALF_WIDTH + 16`. Nodes stop this far short of a mast. |
| Exit standoff | `max(block_backoff, mast_dist + 64)` | Unfouled mast at 64 keeps the 256 backoff. A mast pushed past 192 pulls nodes with it. |
| `CS_DISTANCE` | 1024 | Cab-signal point along the approach, at railhead. |
| `RAILHEAD_BELOW_ORIGIN` | 8 | Node z and cab z are prop origin minus 8. |
| `HEAD_TOP_Z` | 152 | Top head above railhead. |
| `RUNG_DROP` | 56 | Next lower head. |
| `HEAD_AHEAD` | 16 | Head offset from the mast. Also the dwarf head spacing. |
| `MAST_DROP` | 16 | Mast prop sits this far below railhead. |
| `ALIGN_DEG` | 2 | A route within this of straight is the main. |
| `DWARF_TOP` / `DWARF_HEIGHT` / `DWARF_ALONG` | 16 / 24 / 16 | Plinth top below railhead, plinth height, along-track size. |
| XY snap | 16 | Nodes and mast XY. Node Z follows grade. |

## Signaled track

Auto-generated mainline track is signaled by default. Handmade track is signaled when it sits in a Hammer visgroup named `signaled`. A visgroup named `interlocking` is signaled too, and each connected set of those pieces is one interlocking. Railmancer does not create either group. Hidden track is already left out of the import.

`route_builder` and the run list take `"signaling": (left, right)`: how many tracks out from the core get signals. `(1, 0)` on a `(2, 0)` run signals the core and the first left track. `(-1, 1)` signals only the first track to the right. Leave the key out and every track in the run is signaled. A generated parallel can stay in New Track and still be marked unsignaled.

Cascadia rule:

- Long passing sidings beside the main line are signaled.
- Third tracks, stubs, and spurs are dark. The turnout itself stays signaled.
- A switch between two side-by-side dark stubs stays unsignaled.

A switch is signaled when its prop is signaled. Two or more signaled legs still get the full mast set when one leg leaves the network. The lever starts thrown when the main leg is the dark one and the toe and diverging leg are signaled.

## Blocks

Blocks protect every separable area: anything a switch forks. Signaled plain track between sites is one block until a switch or a signaled/unsignaled joint cuts it.

A signaled stretch stays its own block only when it keeps at least `min_block_length` (1024) of detection track after `block_backoff` at each end. The merge span is 1536. A shorter stretch merges into one interlocking. Nodes do not sit on the absorbed join.

Each block is a `tp3_signal_block` named `block_sq_N`, hull 96 wide and 192 tall, `scaninterval` 100, `blockmode` 0. Feelers use the same entity and continue the numbering.

## Interlockings and entrances

Every junction gets signals guarding all entrances:

- signaled switches
- feeler / signal-territory boundaries (plain signaled/unsignaled joints)
- connected signaled switches, which form one plant

A port is an entrance when track outside the plant connects there, or when nothing connects there. Heads, nodes, and feelers stay outside the plant. There is no special-case turnout exception. The crossover-tail exception was removed in PR #49.

A plain joint that stands alone is a zero-length interlocking. It gets two signals, one each way, using the shared standoff. Each starts `MAST_OUT` (64) from the joint on its own side. Unfouled, the pair stands 128 apart and faces away from the joint, each toward its approaching train.

A short dark stretch between two signaled blocks keeps the current behavior (confirmed Dec 19): the two joint signals on the dark track face each other across that dark.

A plain end of track with no dark track beyond has no signal.

## Feelers

Each route leaving the signaled network gets a 2000-unit feeler block, one per reachable path. The 2000 is track beyond the mast standoff, not from the switch points. The walk stays out of signaled switches. Unsignaled switches still take nodes: arriving on a leg follows the tail; arriving at the toe opens both legs, with skip edges between the branches. Lunar (boss) or Restricted / lunar on the bottom head (snagroar) is the aspect into a feeler.

## Placement and clearances

Signals stand on the near side of the switch, facing the approaching train.

Always prefer the engineer's right side. The search walks the entire right side, near to far, out to 512, before it considers the left. A pushed-back right spot beats a nearer left spot. This fully supersedes the older Dec 3–4 "outside of the diverge" rule (confirmed Dec 19).

Masts stand 128 from the track centerline. Distance is perpendicular to the local tangent, including diagonals. XY snaps to the 16-unit grid; a station is kept only when the snapped mast still clears 128. Own-rail clearance is that tangent offset, so a chord's sagitta cannot reject the mast. Other centerlines use the same 128.

If no mast spot clears 128, the search tries a dwarf. At each station it tries offsets 96, then 80, then 64. Every dwarf head must clear 64. Dwarf heads sit side by side, spaced 16, on a concrete plinth.

If neither a mast (>= 128) nor a dwarf (>= 64) clears, the run warns with the entrance, station, and nearest clearance, plants the best spot found, and keeps the head (PR #51). A tie keeps the mast, which is tried first.

Boss heads on one mast: top head is the mainline; lower heads drop 56 and stagger left or right for diverging routes. A route within 2 degrees of straight is the main.

## Nodes and standoff

Nodes sit on the centerline at railhead (`origin_z - 8`) and follow grade. XY snaps to 16. Z is the grade, rounded, not the 16-grid.

Spacing is chord deviation: keep a node when the straight chord would leave the rail by more than `node_chord_deviation` (32). A nearly collinear node closer than 128 to both neighbors can drop when the chord across it still stays inside 32. A straight keeps its ends. Every chain has at least two nodes.

Nodes never go inside interlockings. Nodes never pass a mast. Pushing a mast back pushes its block or feeler back by `mast_dist + 64` when that is longer than `block_backoff`.

The cab-signal positioner sits at railhead, 1024 units from the block end, along the approach.

Block display brushes stay hidden by default. The written map carries the `tp3_signal_block` entity and its hull keys. This stage does not add a visible hull solid. Dwarf plinths are the brushes it does add, in the Signals visgroup.

## Data output

The lua files are named for the output VMF stem. TrakPak3 loads `lua/trakpak3/.../<map>` for the compiled map. `abs_data_dir` can send them somewhere else; empty keeps them beside the VMF.

| File | Path |
| --- | --- |
| Nodes | `lua/trakpak3/nodes/<map>.lua` |
| Paths | `lua/trakpak3/pathconfig/<map>.lua` |
| Ruleset | `lua/trakpak3/signalsystems/<map>/<sysname>.lua` |

The nodes file uses tab indentation. Generated signal entities sit in the Signals visgroup. The next import drops that group so a second run replaces them.

Every master is written with `ctc_state "2"` (Allow), `automatic "1"`, `interlock "0"`.

## Signal systems

`signal_system` in `config.json` (PR #56) picks the ruleset. Track graph, blocks, feelers, placement, masts, and lua writing stay shared.

| Value | Aliases | Ruleset file |
| --- | --- | --- |
| `"boss"` (default) | `"abs"` | `boss.lua` |
| `"snagroar"` | `"cror"` | `snagroar.lua` |

A missing or unknown value is `"boss"`. PR #56 writes `boss.lua` and `snagroar.lua`. Until that lands, `main` still writes `abs.lua` with sysname `abs`, which is the same occupancy ruleset as `"boss"`.

### `"boss"` — Block Occupancy Signaling System

Metaladon's homebrew occupancy-first system. Default.

- Every head is its own `tp3_signal_master`. No slaves.
- One head per route on the mast (confirmed Dec 19). Top head is the mainline. Lower heads stagger left or right for diverging routes.
- Empty `switchlist`. Switch positions are ignored. Every head on the mast stays lit for its own block or feeler.
- Next signal is the one head at the far end of that block that faces back into it.
- Mast model `rx.mdl`, sigtype `rx`. Dwarfs use `dwarf_rx.mdl`, sigtype `dwarf_rx`, and must light for every aspect. `dwarf_rx` splits color across two lenses so yellow, flashing yellow, green, and lunar light the second lens.

Aspects, in order:

| Aspect | When |
| --- | --- |
| Red | Block ahead is occupied |
| Lunar | Route leads off the signaled network. The head stays. |
| Yellow | Next block is red or lunar |
| Flashing yellow | Block after next is red or lunar (next aspect is yellow) |
| Green | Clear |

The lever is not an input.

### `"snagroar"` — TrakPak3 CROR-style speed signalling

Emits `snagroar.lua` with 16 rules, `278 Clear` through `292 Stop`:

`278 Clear`, `279 Advance Approach`, `280 Approach Limited`, `281 Approach Medium`, `282 Approach Slow`, `283 Approach`, `284 Limited Clear`, `285 Limited Approach`, `286 Medium Clear`, `287 Medium Approach`, `288 Slow Clear`, `289 Slow Approach`, `290a Restricting`, `290b Grade Signal`, `291 Stop And Proceed`, `292 Stop`.

Every mast always stacks 3 centered heads: top `tp3_signal_master` sigtype `cl_high_l3`, then `slave_1` and `slave_2` as `tp3_signal_slave`. Zero side stagger. Three centered `bracket_1_single` props.

Paths carry switchlists (`false` main, `true` diverging) and speeds:

| Speed | Value | Route |
| --- | --- | --- |
| Full | 5 | Main |
| Medium | 3 | Diverging |
| Restricted | 1 | Into dark track. Lunar shows on the bottom head. |

Plain-joint intermediates are tagged `abs` (permissive Stop and Proceed). Interlocking homes stay untagged (absolute Stop).

Dwarf fallback is a single `dwarf_rygl` master, sigtype `cl_dwarf_l`, tagged `slow`.

CTC: `tp3_signal_master` remaps Hammer CTC before the ruleset runs. Hold `0` stays `0`. Allow `2` becomes `1`. Force `3` becomes `2`. Railmancer writes `ctc_state "2"` (Allow). The generated ruleset therefore uses `CTC == 2` for Force (`290a Restricting`) and `CTC == 0` for Hold (`292 Stop`).

## Removed or rejected

Do not re-introduce these.

| Date | Item |
| --- | --- |
| Dec 14 | Yard look-ahead / distant signals |
| Dec 14 | Crossover-tail exception |
| Dec 11 / Dec 14 | Separate 128-unit plain-joint gap / `joint_gap` |
| Dec 14 | `reverse_face` / `mast_inset` |
| Dec 7 | Leaving connected switches unsignaled |
| Dec 4 | Radius/3 node spacing |
| Nov 23 | Old block/layers mode |
| Dec 14 | Slaves in `"boss"` mode |

## Known open items

As of Dec 19:

- Possible mainline cantilever fallback under `"snagroar"` if mainline tracks fall back to dwarfs. A snagroar dwarf is one `dwarf_rygl` and cannot show the three-lamp speed aspects.
- Absorbed short plain joints: after a short signaled stretch merges, check the remaining lone lunar into the dark.
- Extra dwarf check on older maps, for heads planted before the PR #51 warn-and-keep rule.
