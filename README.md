# railmancer
Python script for procedurally generating railroad route VMF's for use in Garry's Mod

Machine paths are not in the scripts. Copy `railmancer/settings.example.json` to `railmancer/settings.local.json` (gitignored) or set `RAILMANCER_TRACK_LIBRARY`, `RAILMANCER_VMF_INPUT`, `RAILMANCER_VMF_OUTPUT_DIR`, `RAILMANCER_SWITCHSTANDS_TRACK_LIBRARY`, and `RAILMANCER_SWITCHSTANDS_VMF_INPUT`. With neither, the scripts use the paths on Metaladon's machine.

ABS writes `lua/trakpak3/nodes`, `pathconfig`, and `signalsystems/<map>` named for the output VMF. `abs_data_dir` in `config.json` is the folder those trees go under. Leave it empty and they sit next to the output VMF. Point it at a GMod addon if that is where the map loads from, for example `C:\Program Files (x86)\Steam\steamapps\common\GarrysMod\garrysmod\addons\gm_cascadia`.

`python3 railmancer.py` is the map. `python3 switchstands.py` is the switch-stand pass. `python3 check_wall_clearance.py path/to/map.vmf` fits and links sectors for that file and prints centerline distance to the nearest wall. Handmade samples whose nearest wall is the sector-grid edge are omitted, and that count is printed. Tests: `python3 -W error::DeprecationWarning -m unittest discover -s tests`.