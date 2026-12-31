# Agents

Railmancer builds a Garry's Mod railroad map from a track VMF. Metaladon reviews and merges pull requests himself. Open the PR and stop.

`railmancer.py` is edited and run from the IDE. Stages are plain calls. Do not add a command-line interface. `WALKTHROUGH.md` is the getting-started guide. `README.md` is the short outline.

## Setup

```bash
python3 -m pip install -r requirements.txt
python3 -m pip install pytest
```

Machine paths are not in git. Copy `railmancer/settings.example.json` to `railmancer/settings.local.json`, or set `RAILMANCER_TRACK_LIBRARY`, `RAILMANCER_VMF_INPUT`, `RAILMANCER_VMF_OUTPUT_DIR`, `RAILMANCER_SWITCHSTANDS_TRACK_LIBRARY`, `RAILMANCER_SWITCHSTANDS_VMF_INPUT`, and `RAILMANCER_ABS_DATA_DIR`. `python3 railmancer.py` is the full map. Do not run that, or any other full-map pipeline, unless Metaladon asks.

## Tests

Tests exist only for deliberately chosen temperamental systems: things that break silently and are tedious to check by eye. Do not add a test with every change. Verification otherwise comes from the remaining targeted tests and short real runs.

Quiet full suite:

```bash
pytest -q
```

One module:

```bash
pytest -q tests/test_vmf_write.py
```

When a change touches a kept temperamental system, run that module, then this full suite once. Pipe a long run to a file and read the summary or the tail, not the whole log. The same tests are `python3 -W error::DeprecationWarning -m unittest discover -s tests`.

## Modules

- `railmancer.py` — pipeline entry. One plain call per stage.
- `cfg.py` — loads and clamps `config.json`.
- `settings.py` — machine paths. Env, then `settings.local.json`, then defaults.
- `parser.py` — reads track props out of a VMF.
- `vmfparse.py` — keeps the input VMF so the write can add to it.
- `track.py` — TrakPak piece library and geometry. Falls back to the manifest when the folder is missing or empty.
- `trakpak_manifest.py` — loads `data/trakpak3_models.json`.
- `trackhammer.py` — searches for a mainline that fits the run list. `HammerRollbacks` and `HammerCandidates` in `railmancer.py` are the variation loop. Defaults stay `[0]` and `[12]`.
- `route_builder.py` — notepad routes in `routes/` into a run list to paste.
- `switches.py` — ladders where the track count changes.
- `straight_catalog.py` — stock straight lengths.
- `consolidate_straights.py` — merges collinear straight props.
- `lines.py` — samples curves into the point set later stages use.
- `markers.py` — mileposts, markers, and warps.
- `milepost_path.py` — mileposts on an imported mainline in the `milepost path` visgroup.
- `sectors.py` — fits, links, fills nearby scenery columns, and groups sectors around the track.
- `heightmap.py` — floor/ceiling envelope, then the height surface from cut-and-fill.
- `basin.py` — river-basin virgin terrain. `ramp` keeps the older surface.
- `terrain.py`, `noisefield.py`, `perlin.py` — biome settings and noise.
- `compile.py` — sector shells, and displacement brushes once a height surface exists.
- `build_sheds.py` — sheds in open sector columns.
- `signalling.py` — ABS blocks, signals, and lua files.
- `vmfpy.py` — assembles brushes and entities and writes the VMF.
- `tools.py` — stage, stopwatch, progress, and `reset_shared_state()`.
- `joincheck.py` — track-end census behind `check_track_vmf.py`.
- `trackends.py` — caps open track ends with a matching end piece and bumper.
- `profile.py` — optional profiler. Leave the calls in `railmancer.py` commented out.

Standalone: `switchstands.py`, `signals.py`, `mileposts.py`, `check_track_vmf.py`, `check_wall_clearance.py`, `tools/render_terrain.py`, `tools/scan_trakpak3.py`, `tools/consolidate_vmf_straights.py`.

## Cost

Keep the change as small as the task. Do not refactor unrelated code. On an investigation, stop and report in the PR instead of exploring.

No multi-seed sweeps. No full-map pipeline runs unless Metaladon asks. For a quick look at output, use the small cutout map Metaladon uploads for that run. It is not stored in the repo. `python3 check_wall_clearance.py path/to/cutout.vmf` fits and links that file and does not lay a mainline.

Never commit a private VMF. That includes cutouts, uploads, generated maps, and anything under `vmf inputs/`. Never commit TrakPak3 reference Lua files.

## Pull requests

One branch, one PR, unless the task says otherwise. Metaladon reviews and merges. Do not merge.
