"""Write a blank VMF of mileposts for an existing track map.

Point this at a VMF that has a ``milepost path`` visgroup. It reads the
track, including track hidden in Hammer, places the mileposts, keeps one
side of each pair, and writes a new blank VMF that holds only the
finished mileposts. The input file is not modified. Nothing from the
input is copied into the blank file.

    python3 mileposts.py
    python3 mileposts.py path/to/map.vmf

Mileposts do not produce lua files, so there is no compiled map name.
The blank VMF is written to ``vmf_output_dir`` as
``<input-stem>_mileposts.vmf``. Open the blank VMF and copy the entities
into the main map.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import (
    cfg,
    lines,
    milepost_path,
    parser,
    sectors,
    settings,
    tools,
    track,
    vmfparse,
    vmfpy,
)
from railmancer.consolidate_straights import rebuild_track_lines


def _ask(prompt, given):

    if given:
        return given.strip()
    return input(prompt).strip()


def _input_path(raw):
    """Accept a pasted path, including Windows Copy as path quotes."""

    path = (raw or "").strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1].strip()
    return path


def _output_stem(input_path, given):

    if given:
        name = given.strip().strip('"').strip("'")
        lower = name.lower()
        if lower.endswith(".vmf"):
            name = name[:-4]
        if name.lower().endswith("_mileposts"):
            name = name[: -len("_mileposts")]
        if not name or os.path.sep in name or (os.path.altsep and os.path.altsep in name):
            return ""
        return name
    stem = os.path.splitext(os.path.basename(input_path))[0]
    return stem


def _load_track(path):
    """Read track into memory. Hidden pieces are included. Nothing is written."""

    with open(path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    # Empty consumed spans: place() reads the visgroup names from this
    # text, and the later blank write drops the document instead of splicing.
    vmfpy.set_base_map(text, [])
    raw_ents = parser.track_entities_to_rebuild(text, include_hidden=True)
    hidden = sum(1 for raw in raw_ents if raw.get("hidden"))
    for raw in raw_ents:
        entity = {
            "pos": tuple(map(float, raw["origin"].split())),
            "mdl": raw["model"],
            "skin": raw.get("skin"),
            "ang": tuple(map(float, raw["angles"].split())),
        }
        visgroupids = list(raw.get("visgroupids") or [])
        if visgroupids:
            entity["visgroups"] = visgroupids
            entity["visgroup"] = visgroupids[0]
        vmfpy.add_entity(entity)
    return text, len(raw_ents), hidden


def main(argv=None):

    argv = list(sys.argv[1:] if argv is None else argv)
    tools.reset_shared_state()
    cfg.initialize("railmancer/config.json")

    given_input = argv[0] if len(argv) >= 1 else ""
    given_name = argv[1] if len(argv) >= 2 else ""
    input_path = _input_path(_ask("Input VMF path: ", given_input))
    if not input_path or not os.path.isfile(input_path):
        print(f"INPUT VMF NOT FOUND: {input_path}")
        return 1

    stem = _output_stem(input_path, given_name)
    if not stem:
        print("The output name is empty or is a path. Type a file name only.")
        return 1

    track.build_track_library(settings.get("track_library"), ".mdl")
    print(f"Track library: {track.library_source}")

    text, count, hidden = _load_track(input_path)
    print(
        f"Read {count} track pieces from {input_path}, "
        f"{hidden} of them hidden in Hammer."
    )
    if count == 0:
        print("No track pieces were read, so there is nothing to milepost.")
        return 1

    path_ids = vmfparse.visgroup_ids_named(text, vmfpy.MILEPOST_PATH_VISGROUP_NAME)
    if not path_ids:
        print('The input VMF has no "milepost path" visgroup.')
        return 1

    # Import draws curves with no owner. The stand collapse looks each
    # piece up by the sampled rail, so the lines are rebuilt from the
    # props that were read.
    rebuild_track_lines()
    lines.encode_lines()
    # The input may already have mileposts from an earlier paste. This
    # tool writes a separate blank file, so those posts stay in the input
    # and a new set is placed for the blank VMF.
    placed = milepost_path.place(skip_if_already_marked=False)
    if placed is None:
        # No path props or no joined pieces. The map run is silent here.
        print("No blank mileposts VMF was written. The input VMF was not modified.")
        return 1

    # Mileposts are two-option pairs until this pass. Skipping it drops
    # those pairs when the VMF is written.
    sectors.collapse_quantum_switchstands()

    output_name = f"{stem}_mileposts.vmf"
    output_dir = settings.get("vmf_output_dir")
    output_path = os.path.join(output_dir, output_name)
    if os.path.abspath(output_path) == os.path.abspath(input_path):
        print("The blank VMF path is the input file. Choose another name.")
        return 1

    vmfpy.prepare_blank_milepost_vmf()
    wrote = vmfpy.write_to_vmf(output_name)
    print(f"Blank mileposts VMF: {output_path}")
    print(
        "Copy the entities from the blank VMF into the main map. "
        "The input VMF was not modified."
    )
    return 0 if wrote else 1


if __name__ == "__main__":
    raise SystemExit(main())
