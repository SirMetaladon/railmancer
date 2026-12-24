"""Write a blank VMF of signals for an existing track map.

Point this at a VMF. It reads the track and switches, including track
hidden in Hammer, plans the signals, and writes a new blank VMF that
holds only the signal entities. The input file is not modified. Nothing
from the input is copied into the blank file.

    python3 signals.py
    python3 signals.py path/to/map.vmf gm_cascadia

The second name is the compiled map name. TrakPak loads
``lua/trakpak3/nodes/<name>.lua``, ``pathconfig/<name>.lua``, and
``signalsystems/<name>/`` with ``game.GetMap()``, which is the BSP name
without the extension. Garry's Mod usually reports that name in
lowercase.

The blank VMF is written to ``vmf_output_dir`` as ``<name>_signals.vmf``.
The lua files go to ``abs_data_dir``, or beside the blank VMF when that
path is empty. Open the blank VMF and copy the entities into the map
that will be compiled under that name.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, parser, settings, signalling, tools, track, vmfpy
from railmancer.consolidate_straights import rebuild_track_lines


def _ask(prompt, given):

    if given:
        return given.strip()
    return input(prompt).strip()


def _map_name(raw):

    name = raw.strip().strip('"')
    lower = name.lower()
    for suffix in (".bsp", ".vmf"):
        if lower.endswith(suffix):
            name = name[: -len(suffix)]
            break
    if not name or os.path.sep in name or (os.path.altsep and os.path.altsep in name):
        return ""
    return name


def _load_track(path):
    """Read track into memory. Hidden pieces are included. Nothing is written."""

    with open(path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    # Empty consumed spans: signalling reads the visgroup names from this
    # text, and the later blank write drops the document instead of splicing.
    vmfpy.set_base_map(text, [])
    raw_ents = parser.track_entities_to_rebuild(text, include_hidden=True)
    hidden = sum(1 for raw in raw_ents if raw.get("hidden"))
    missing_lever = 0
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
        if "switches" in raw["model"]:
            lever = raw.get("lever")
            if lever:
                entity["lever"] = str(lever)
            else:
                missing_lever += 1
                entity["lever"] = parser.get_lever()
            entity["classname"] = "tp3_switch"
        vmfpy.add_entity(entity)
    return len(raw_ents), hidden, missing_lever


def main(argv=None):

    argv = list(sys.argv[1:] if argv is None else argv)
    tools.reset_shared_state()
    cfg.initialize("railmancer/config.json")

    given_input = argv[0] if len(argv) >= 1 else ""
    given_name = argv[1] if len(argv) >= 2 else ""
    input_path = _ask("Input VMF path: ", given_input)
    if not input_path or not os.path.isfile(input_path):
        print(f"INPUT VMF NOT FOUND: {input_path}")
        return 1

    map_name = _map_name(
        _ask(
            "Compiled map name (game.GetMap(), the BSP name without extension, "
            "usually lowercase, for example gm_cascadia): ",
            given_name,
        )
    )
    if not map_name:
        print("The compiled map name is empty or is a path. Type the BSP name only.")
        return 1

    track.build_track_library(settings.get("track_library"), ".mdl")
    print(f"Track library: {track.library_source}")

    count, hidden, missing_lever = _load_track(input_path)
    print(
        f"Read {count} track pieces from {input_path}, "
        f"{hidden} of them hidden in Hammer."
    )
    if missing_lever:
        print(
            f"{missing_lever} switches have no lever name. "
            "Those paths cannot name the stand already on the map."
        )
    if count == 0:
        print("No track pieces were read, so there is nothing to signal.")
        return 1

    # Import draws curves with no owner. Signalling looks each piece up
    # by owner, so the lines are rebuilt from the props that were read.
    rebuild_track_lines()
    lines.encode_lines()
    signalling.apply(map_name)

    output_name = f"{map_name}_signals.vmf"
    output_dir = settings.get("vmf_output_dir")
    output_path = os.path.join(output_dir, output_name)
    if os.path.abspath(output_path) == os.path.abspath(input_path):
        print("The blank VMF path is the input file. Choose another map name.")
        return 1

    vmfpy.prepare_blank_signal_vmf()
    wrote = vmfpy.write_to_vmf(output_name)
    lua_root = signalling.data_directory()
    print(f"Blank signals VMF: {output_path}")
    print(
        "Lua files: "
        f"{os.path.join(lua_root, 'lua', 'trakpak3', 'nodes', map_name + '.lua')}"
    )
    print(
        "Copy the entities from the blank VMF into the map compiled as "
        f"{map_name}. The input VMF was not modified."
    )
    return 0 if wrote else 1


if __name__ == "__main__":
    raise SystemExit(main())
