# Getting started

## Setup

```bash
python3 -m pip install -r requirements.txt
python3 -m pip install pytest
```

Tests: `pytest -q`, or one file such as `pytest -q tests/test_settings.py`. The same suite is `python3 -W error::DeprecationWarning -m unittest discover -s tests`.

## Where paths go

Lookup for each machine path, in order:

1. The environment variable, when it is set and not empty.
2. The same key in `railmancer/settings.local.json` (gitignored).
3. The default in `railmancer/settings.py`.

Copy `railmancer/settings.example.json` to `settings.local.json` to point the scripts somewhere else. With neither a local file nor variables, the defaults are the paths already used on Metaladon's machine.

| Key | Variable | What it is |
| --- | --- | --- |
| `track_library` | `RAILMANCER_TRACK_LIBRARY` | TrakPak3 `.mdl` folder for the map run |
| `vmf_input` | `RAILMANCER_VMF_INPUT` | Track VMF to import. Empty string starts a bare map |
| `vmf_output_dir` | `RAILMANCER_VMF_OUTPUT_DIR` | Folder the written VMF goes in |
| `switchstands_track_library` | `RAILMANCER_SWITCHSTANDS_TRACK_LIBRARY` | Model folder for `switchstands.py` |
| `switchstands_vmf_input` | `RAILMANCER_SWITCHSTANDS_VMF_INPUT` | Input VMF for `switchstands.py` |
| `abs_data_dir` | `RAILMANCER_ABS_DATA_DIR` | Folder for the three ABS lua trees |

`config.json` holds map numbers (sector size, grades, the hammer's block standoff, and so on). It does not hold machine paths. A non-empty `abs_data_dir` there still overrides settings. The settings default is the GarrysMod addon folder, which is where the lua files go when nothing overrides it. An empty string does not count as an override in the path lookup, same as the other keys. Point `abs_data_dir` at the output folder when the files should sit beside the VMF.

`config.json` is the file beside the `railmancer` package. A working directory that does not contain `railmancer/config.json` still finds it.

If the TrakPak folder is missing or has no pieces, the run uses `data/trakpak3_models.json` and says so. A missing input VMF is reported and skipped. A failed VMF save is reported and does not raise; the rest of the run already finished.

## Running from the IDE

Open `railmancer.py` and run it. The file prints the input path, the output folder, which track library it used, and a one-line summary at the end.

While Trackhammer is searching, press **F8** or use the Halt (F8) button on the Trackhammer window. That stops further tries the same way the attempt cap does, then the run keeps going and writes the partial VMF. F8 does nothing when Trackhammer is not running.

`tools.reset_shared_state()` at the top clears lines, sectors, entities, and track caches so a second run in the same session does not reuse the first. Leave that call in.

Starts, the run list, and `Warps` are plain Python next to `generate_mainline`. `HammerRollbacks` and `HammerCandidates` are the old search variations. `[0]` and `[12]` is the normal search. Add numbers to try more pairs; each pair runs, and the last result is the one written. The 3500-unit block standoff stays in `config.json`.

`switchstands.py` is the same kind of script for the stand pass only. `standmodels.py` swaps a kept stand to the left or right model that matches the side of its turnout and writes a new VMF. `signals.py` is the signals pass on its own: it prompts for a VMF and a compiled map name, then writes a blank VMF of the signals. `mileposts.py` is the imported-milepost pass on its own: it prompts for a VMF with a `milepost path` visgroup, then writes a blank VMF of the finished mileposts.

## Switching stages on and off

Each stage is one call inside `main`. Comment the call to skip it. The line above the call says what it needs and what it leaves. These are safe to leave off:

- consolidating straights
- capping open track ends
- placing imported mileposts (needs a `milepost path` visgroup on the input)
- switch stands (uncollapsed mileposts and stands are dropped when the VMF is written)
- ABS signalling
- staged ground hints
- linking sectors (walls stay solid, shared edges are not merged)
- the wall-clearance report
- merging edges, spreading the floor and ceiling, relaxing the heightmap
- virgin terrain (the carve then uses the older ramp instead of filling from a blank grid)
- contours (shells still compile, without displacements)
- scattering
- sheds

Skipping the track library, the hammer prepare step, encoding lines, or fitting sectors changes what the later stages can see. The prepare step is what keeps new track off track already in the VMF. Encoding lines is what sectors and the height field sample. The hammer's own prepare also samples the imported curves; the later encode is the one that includes the new mainline.

## Toolbox

### The map run

- `railmancer.py` — the IDE run. Edit this, do not add a command-line parser.
- `cfg.py` — loads and clamps `config.json`.
- `settings.py` — machine paths.
- `parser.py` — reads track props and ground hints out of a VMF.
- `track.py` — piece library and geometry. Scans a `.mdl` folder, or the built-in manifest when that folder is empty.
- `trakpak_manifest.py` — loads `data/trakpak3_models.json` into the library.
- `trackhammer.py` — searches for a mainline that fits the run list.
- `route_builder.py` — turns a notepad route in `routes/` into a run list to paste into `railmancer.py`. `python3 -m railmancer.route_builder routes/example_vancouver_squamish.txt`
- `switches.py` — switch ladders where the track count changes.
- `consolidate_straights.py` — merges collinear straight props. The map run calls it before anything samples the rail.
- `lines.py` — samples curves into the point set later stages use.
- `markers.py` — mileposts, markers, and warps.
- `milepost_path.py` — mileposts on imported track in the `milepost path` visgroup. Comment the generate-mainline call and leave this stage on when the input already has that path.
- `sectors.py` — fits, links, and groups sectors, and picks a side for switch stands.
- `heightmap.py` — floor and ceiling, then the height surface.
- `basin.py` — the river-basin virgin terrain. The older ramp is still selected with `virgin_terrain` set to `ramp`.
- `terrain.py`, `noisefield.py`, `perlin.py` — biome settings and the noise the ground uses.
- `compile.py` — sector shells, displacements once a height surface exists, and scattering when that call is uncommented.
- `build_sheds.py` — sheds in open sector columns. Also runnable on its own.
- `signalling.py` — ABS blocks, signals, and the three lua files. Off when `abs_signalling_enabled` is false.
- `vmfpy.py` — brushes, entities, and the VMF write.
- `vmfparse.py` — reads an existing VMF so the write can keep it and add to it.
- `tools.py` — stage lines, the stopwatch, and progress counts.
- `profile.py` — optional `cProfile` around a stage. The calls in `railmancer.py` are commented out.
- `joincheck.py` — checks that track ends meet. Used by `check_track_vmf.py` and the geometry tests.
- `trackends.py` — places a matching track end and car stop on each open rail end. Off when `cap_open_track_ends_enabled` is false.
- `straight_catalog.py` — stock straight lengths for the consolidator.

### Standalone tools

- `switchstands.py` — import a VMF, place switch stands, write `switchstands_output.vmf`. Use this when you only want stands.
- `standmodels.py` — read an existing VMF and write a new VMF with each wrong-hand switch stand model swapped. `python3 standmodels.py` prompts for the input path. Only the model changes. The input file is not modified.
- `signals.py` — read an existing VMF and write a blank VMF of the signals only. `python3 signals.py` prompts for the input path and the compiled map name. Track hidden in Hammer is read. The input file is not modified.
- `mileposts.py` — read an existing VMF and write a blank VMF of the finished mileposts only. `python3 mileposts.py` prompts for the input path. The input needs a `milepost path` visgroup. Track hidden in Hammer is read. The input file is not modified. An input that already has mileposts still gets a new blank set; those existing posts stay in the input and are not copied.
- `check_track_vmf.py path/to/map.vmf` — every track end should meet another end. Use it after a hand edit or a consolidate.
- `check_wall_clearance.py path/to/map.vmf` — fit and link that file and print centerline distance to the nearest wall. It does not lay a mainline.
- `tools/render_terrain.py` — pictures of a finished VMF's ground. Use it to look at a map without opening Hammer. `python3 tools/render_terrain.py map.vmf --out renders/`
- `tools/scan_trakpak3.py` — refresh or check `data/trakpak3_models.json`. `--refresh` reads filenames from GitHub. `--local PATH` scans a folder. `--check` prints the current manifest. See `tools/README.md`.
- `tools/consolidate_vmf_straights.py` — the same straight merge on a VMF that is not this run. `python3 tools/consolidate_vmf_straights.py map.vmf --smooth-grade -o map_merged.vmf`
- `routes/` — notepad routes for `route_builder`. They are not loaded by the map run until you paste the printed list into `railmancer.py`.
