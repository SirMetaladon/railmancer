# Agents

Railmancer builds a Garry's Mod railroad map from a track VMF. Metaladon reviews and merges pull requests himself. Open the PR and stop.

## Setup

```bash
python3 -m pip install -r requirements.txt
python3 -m pip install pytest
```

Machine paths are not in git. Copy `railmancer/settings.example.json` to `railmancer/settings.local.json`, or set `RAILMANCER_TRACK_LIBRARY`, `RAILMANCER_VMF_INPUT`, and `RAILMANCER_VMF_OUTPUT_DIR`. `python3 railmancer.py` is the full map. Do not run that, or any other full-map pipeline, unless Metaladon asks.

## Tests

Quiet full suite:

```bash
pytest -q
```

One module:

```bash
pytest -q tests/test_displacement_count.py
```

Run the tests for the modules you touched, then this full suite once. Pipe a long run to a file and read the summary or the tail, not the whole log. The same tests are `python3 -W error::DeprecationWarning -m unittest discover -s tests`.

## Modules

- `railmancer.py` — pipeline entry.
- `cfg.py` — loads and clamps `config.json`.
- `settings.py` — paths for the track library, the input VMF, and the output directory.
- `parser.py` — reads track props out of a VMF.
- `track.py` — TrakPak piece library and geometry.
- `trackhammer.py` — searches for a mainline that fits the run list.
- `lines.py` — samples curves into the point set later stages use.
- `sectors.py` — fits, links, and groups sectors around the track.
- `heightmap.py` — floor/ceiling envelope, then the height surface from cut-and-fill.
- `compile.py` — sector shells, and displacement brushes once a height surface exists.
- `vmfpy.py` — assembles brushes and entities and writes the VMF.
- `tools.py` — stage, stopwatch, and progress output.
- `consolidate_straights.py` — merges collinear straight props.
- `build_sheds.py` — places sheds in open sector columns.
- `markers.py` — mileposts, markers, and warps.

## Cost

Keep the change as small as the task. Do not refactor unrelated code. On an investigation, stop and report in the PR instead of exploring.

No multi-seed sweeps. No full-map pipeline runs unless Metaladon asks. For a quick look at output, use the small cutout map Metaladon uploads for that run. It is not stored in the repo. `python3 check_wall_clearance.py path/to/cutout.vmf` fits and links that file and does not lay a mainline.

Never commit a private VMF. That includes cutouts, uploads, generated maps, and anything under `vmf inputs/`.

## Pull requests

One branch, one PR, unless the task says otherwise. Metaladon reviews and merges. Do not merge.
