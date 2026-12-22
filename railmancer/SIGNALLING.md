# Signalling specification

This is Railmancer's signalling specification. Distances are Hammer units (Source inches). Live numbers below are the values in `railmancer/signalling.py` and `railmancer/config.json`. What each config key does, including clamps, is in [`CONFIG.md`](CONFIG.md).

Rules compiled from Metaladon's confirmations, Dec 14–20, 2026. Topology, signal blocks, interlockings, feelers, placement, nodes, and lua writing are shared. `signal_system` chooses the heads, paths, and ruleset.

`abs_signalling_enabled` turns the stage on. The map run leaves that call commented out until it is wanted. Off: no signals, signal blocks, or lua.

## Terminology

**Approach side.** The side of a signal from which an approaching train can read it.

**Trailing side** (also **past** the signal). The side beyond the signal that a train enters after passing it.

**Toe.** The single-track end of a switch. The other end has two legs: the main leg and the diverging leg.

**Entrance.** A place where a train can enter an interlocking or a signal block. Signals guard entrances.

**Interlocking.** A junction area whose entrances are all signaled, with no heads, nodes, or feelers inside. Connected signaled switches form one interlocking. A plain signaled/unsignaled joint that stands alone is a zero-length interlocking.

**Signal block.** A TrakPak3 occupancy-detection volume: a `tp3_signal_block` entity and its hull. Feelers are signal blocks on dark track. In this document, an unqualified "block" in a signalling sentence means a signal block. Config keys such as `min_block_length` and `block_backoff` keep their names.

**Trackhammer block.** A route-search track chunk and rollback unit used while the mainline is laid. Trackhammer blocks are not occupancy hulls. Signalling does not read them.

**Node.** A railhead sample on a signal-block path. Lua stores the node list and the chains that join those nodes.

Entity links use **is connected to** or **copies from**. A BOSS master is connected to its signal block and to the next signal. A CROR master is connected to `slave_1` and `slave_2`. A slave copies its aspect from the master.

## Live constants

| Name | Value | Where |
| --- | --- | --- |
| `feeler_length` | 2000 | `config.json`. Walk onto dark track after the mast standoff. 0 skips the feeler signal block. |
| `block_backoff` | 256 | `config.json`. Floor of the detection standoff at each signal-block or feeler end. |
| `min_block_length` | 1024 | `config.json`. Detection track a remaining signal block must keep after both backoffs. |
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
| `CS_DISTANCE` | 1024 | Cab-signal location along the approach, at railhead. |
| `RAILHEAD_BELOW_ORIGIN` | 8 | Node z and cab z are prop origin minus 8. |
| `HEAD_TOP_Z` | 152 | Top head above railhead. |
| `RUNG_DROP` | 56 | Next lower head. |
| `HEAD_AHEAD` | 16 | Head offset from the mast. Also the dwarf head spacing. |
| `MAST_DROP` | 16 | Mast prop sits this far below railhead. |
| `ALIGN_DEG` | 2 | A route within this of straight is the main. |
| `DWARF_TOP` / `DWARF_HEIGHT` / `DWARF_ALONG` | 16 / 24 / 16 | Plinth top below railhead, plinth height, along-track size. |
| XY snap | 16 | Nodes and mast XY. Node Z follows grade. |

## Signaled track

Auto-generated track is signaled by default. Trackhammer writes those props into a Hammer visgroup named `signaled`, and creates that group when the input map does not already have one. A generated parallel marked unsignaled stays in New Track and stays out of `signaled`. Handmade track is signaled when it sits in `signaled`. A visgroup named `interlocking` is signaled too, and each connected set of those pieces is one interlocking. Railmancer does not create `interlocking`. Hidden track is already left out of the import.

`route_builder` and the run list take `"signaling": (left, right)`: how many tracks out from the core get signals. `(1, 0)` on a `(2, 0)` run signals the core and the first left track. `(-1, 1)` signals only the first track to the right. Leave the key out and every track in the run is signaled. A generated parallel can stay in New Track and still be marked unsignaled, and that mark keeps it out of the `signaled` visgroup.

Cascadia rule:

- Long passing sidings beside the main line are signaled.
- Third tracks, stubs, and spurs are dark. The turnout itself stays signaled.
- A switch between two side-by-side dark stubs stays unsignaled.

A switch is signaled when its prop is signaled. Two or more signaled legs still get the full mast set when one leg leaves the network. Stock switch direction stays as laid. Metaladon chooses that direction, for example by choosing the switch model.

## Signal blocks

Signal blocks protect every separable area: anything a switch forks. Signaled plain track between sites is one signal block until a switch or a signaled/unsignaled joint cuts it.

A signaled stretch stays its own signal block only when it keeps at least `min_block_length` (1024) of detection track after `block_backoff` at each end. The merge span is 1536. A shorter stretch merges into one interlocking. Nodes stay off the absorbed join.

Each signal block is a `tp3_signal_block` named `block_sq_N`, hull 96 wide and 192 tall, `scaninterval` 100, `blockmode` 0. Feelers use the same entity and continue the numbering.

Trackhammer blocks are a separate search structure. They do not become signal blocks.

## Interlockings and entrances

Every junction gets signals guarding all entrances:

- signaled switches
- feeler / signal-territory boundaries (plain signaled/unsignaled joints)
- connected signaled switches, which form one interlocking

An entrance is a switch or joint end where track outside the interlocking connects, or where nothing connects. Heads, nodes, and feelers stay outside the interlocking. There is no special-case turnout exception. The crossover exception that treated a switch toe as an entrance when that toe only met another switch's diverging leg was removed in PR #49.

A plain joint that stands alone is a zero-length interlocking. It gets two signals, one each way, using the shared standoff. Each starts `MAST_OUT` (64) from the joint on its own side. Unfouled, the pair stands 128 apart. Each signal faces its approaching train, so the approach side of each signal looks back along that train's path.

A short dark stretch between two signaled signal blocks keeps the current behavior (confirmed Dec 19): the two joint signals on the dark track face each other across that dark.

A plain end of track with no dark track beyond has no signal.

## Feelers

Each route leaving the signaled network gets a 2000-unit feeler signal block, one per reachable path. The 2000 is track beyond the mast standoff. The walk stays out of signaled switches. Unsignaled switches still take nodes: arriving on a leg continues out through the toe; arriving at the toe opens both legs, with skip edges between the branches. Lunar (BOSS) or Restricted / lunar on the bottom head (CROR / `snagroar`) is the aspect into a feeler.

## Placement and clearances

Signals stand on the near side of the switch, on the approach side of the train that will read them.

Always prefer the engineer's right side. The search walks the entire right side, near to far, out to 512, before it considers the left. A pushed-back right spot beats a nearer left spot. This fully supersedes the older Dec 3–4 "outside of the diverge" rule (confirmed Dec 19).

Masts stand 128 from the track centerline. Distance is perpendicular to the local tangent, including diagonals. XY snaps to the 16-unit grid; a station is kept only when the snapped mast still clears 128. Own-rail clearance is that tangent offset, so a chord's sagitta cannot reject the mast. Other centerlines use the same 128.

If no mast spot clears 128, the search tries a dwarf. At each station it tries offsets 96, then 80, then 64. Every dwarf head must clear 64. Dwarf heads sit side by side, spaced 16, on a concrete plinth.

If neither a mast (>= 128) nor a dwarf (>= 64) clears, the run warns with the entrance, station, and nearest clearance, places the best spot found, and keeps the head (PR #51). A tie keeps the mast, which is tried first.

BOSS heads on one mast: top head is the mainline; lower heads drop 56 and stagger left or right for diverging routes. A route within 2 degrees of straight is the main.

## Nodes and standoff

Nodes sit on the centerline at railhead (`origin_z - 8`) and follow grade. XY snaps to 16. Z is the grade, rounded, not the 16-grid.

Spacing is chord deviation: keep a node when the straight chord would leave the rail by more than `node_chord_deviation` (32). A nearly collinear node closer than 128 to both neighbors can drop when the chord across it still stays inside 32. A straight keeps its ends. Every chain has at least two nodes.

Nodes never go inside interlockings. Nodes never pass a mast. Pushing a mast back pushes its signal block or feeler signal block back by `mast_dist + 64` when that is longer than `block_backoff`.

The cab-signal positioner sits at railhead, 1024 units from the signal-block end, along the approach.

Signal-block display brushes stay hidden by default. The written map carries the `tp3_signal_block` entity and its hull keys. This stage adds no visible hull solid. Dwarf plinths are the brushes it does add, in the Signals visgroup.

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

`signal_system` in `config.json` (PR #56) picks the ruleset. Track graph, signal blocks, feelers, placement, masts, and lua writing stay shared.

| Value | Aliases | Ruleset file |
| --- | --- | --- |
| `"boss"` (default) | `"abs"` | `boss.lua` |
| `"snagroar"` | `"cror"` | `snagroar.lua` |

A missing or unknown value is `"boss"`.

### BOSS (`"boss"`) — Block Occupancy Signaling System

Metaladon's homebrew occupancy-first system. Default.

- Every head is its own `tp3_signal_master`. No slaves.
- One head per route on the mast (confirmed Dec 19). Top head is the mainline. Lower heads stagger left or right for diverging routes.
- Empty `switchlist`. Switch positions are ignored. Every head on the mast stays lit for its own signal block or feeler.
- The next signal is the one head at the far end of that signal block that faces back into it. The master is connected to that head.
- Mast model `rx.mdl`, sigtype `rx`. Dwarfs use `dwarf_rx.mdl`, sigtype `dwarf_rx`, and must light for every aspect. `dwarf_rx` splits color across two lenses so yellow, flashing yellow, green, and lunar light the second lens.

Aspects, in order:

| Aspect | When |
| --- | --- |
| Red | Signal block ahead is occupied |
| Lunar | Route leads off the signaled network. The head stays. |
| Yellow | Next signal block is red or lunar |
| Flashing yellow | Signal block after next is red or lunar (next aspect is yellow) |
| Green | Clear |

The lever is not an input.

### CROR (`"snagroar"`) — TrakPak3 CROR-style speed signalling

Emits `snagroar.lua` with 16 rules, `278 Clear` through `292 Stop`:

`278 Clear`, `279 Advance Approach`, `280 Approach Limited`, `281 Approach Medium`, `282 Approach Slow`, `283 Approach`, `284 Limited Clear`, `285 Limited Approach`, `286 Medium Clear`, `287 Medium Approach`, `288 Slow Clear`, `289 Slow Approach`, `290a Restricting`, `290b Grade Signal`, `291 Stop And Proceed`, `292 Stop`.

Every mast always stacks 3 heads with zero side stagger: top `tp3_signal_master` sigtype `cl_high_l3`, then `slave_1` and `slave_2` as `tp3_signal_slave`. The master is connected to those two slaves. Each slave copies its aspect from the master. One `bracket_1_triple` prop sits on the mast center at `z_mast + 160`. Each head sits `HEAD_AHEAD` (16) forward along the facing vector `(cos(yaw), sin(yaw))`, at `z_mast + 168`, `z_mast + 112`, and `z_mast + 56`.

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
| Dec 20 | Auto-throw a switch whose main leg leads into unsignaled territory. Metaladon wants to control the stock switch direction directly, for example by choosing the switch model. Predictable beats clever. |
| Dec 14 | Yard look-ahead / distant signals |
| Dec 14 | Crossover exception that treated a switch toe as an entrance when that toe only met another switch's diverging leg |
| Dec 11 / Dec 14 | Separate 128-unit plain-joint gap / `joint_gap` |
| Dec 14 | `reverse_face` / `mast_inset` |
| Dec 7 | Leaving connected switches unsignaled |
| Dec 4 | Radius/3 node spacing |
| Nov 23 | Old Trackhammer block/layers mode |
| Dec 14 | Slaves in BOSS (`"boss"`) mode |

## Open items / Code differs

As of Dec 20:

- **Code differs.** Live `signalling.py` still auto-throws. `_layout_switches` marks the lever thrown when the signaled legs are the toe and the diverging leg, and `_throw_levers` writes `targetstate "1"`. Small follow-up: remove that auto-throw so stock switch direction stays as laid.
- Possible mainline cantilever fallback under `"snagroar"` if mainline tracks fall back to dwarfs. A CROR dwarf is one `dwarf_rygl` and cannot show the three-lamp speed aspects.
- Absorbed short plain joints: after a short signaled stretch merges, check the remaining lone lunar into the dark.
- Extra dwarf check on older maps, for heads placed before the PR #51 warn-and-keep rule.
