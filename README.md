# railmancer
Python script for procedurally generating railroad route VMF's for use in Garry's Mod

Machine paths are not in the scripts. Copy `railmancer/settings.example.json` to `railmancer/settings.local.json` (gitignored) or set `RAILMANCER_TRACK_LIBRARY`, `RAILMANCER_VMF_INPUT`, `RAILMANCER_VMF_OUTPUT_DIR`, `RAILMANCER_SWITCHSTANDS_TRACK_LIBRARY`, and `RAILMANCER_SWITCHSTANDS_VMF_INPUT`. With neither, the scripts use the paths on Metaladon's machine.

ABS writes `lua/trakpak3/nodes`, `pathconfig`, and `signalsystems/<map>` named for the output VMF. `abs_data_dir` in `config.json` is the folder those trees go under. Leave it empty and they sit next to the output VMF. Point it at a GMod addon if that is where the map loads from, for example `C:\Program Files (x86)\Steam\steamapps\common\GarrysMod\garrysmod\addons\gm_cascadia`. `feeler_length` (default 2000, 0 disables) is how far a feeler block follows unsignaled track past a switch. `block_backoff` (default 256) pulls each block end back from a switch so a train on the points does not light both sides.

`node_chord_deviation` (default 32) is how far a signal-path chord may leave the real curve. The block hull is 96 wide, so 32 still covers the middle of the rail. `signaling` on a run, for example `"signaling": (1, 0)`, is how many tracks left and right of the core get blocks and signals. Negative counts skip the core: `(-1, 1)` signals only the first track to the right. Leave it out and every track in the run is signaled.

Sheds sit at least 64 units inside the map boundary (±16384), floor included, so the shell does not land on the world floor. Each shed is one Hammer group in the Sheds visgroup. Each signal mast, with its bracket and heads, is one Hammer group in the Signals visgroup.

`python3 railmancer.py` is the map. `python3 switchstands.py` is the switch-stand pass. `python3 check_wall_clearance.py path/to/map.vmf` fits and links sectors for that file and prints centerline distance to the nearest wall. Handmade samples whose nearest wall is the sector-grid edge are omitted, and that count is printed. Tests: `python3 -W error::DeprecationWarning -m unittest discover -s tests`.