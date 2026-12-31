"""Swap a switch stand to the model that matches the side it sits on.

Point this at a VMF. It finds every ``tp3_switch_lever_anim`` whose model
is the wrong hand for the side of its turnout, matched by lever name, and
writes a new VMF with only those model values changed. Position, angles,
name, and every other key stay. The input file is not modified.

    python3 standmodels.py
    python3 standmodels.py path/to/map.vmf

The new VMF is written to ``vmf_output_dir`` as
``<input-stem>_standmodels.vmf``.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, settings, switches, tools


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


def main(argv=None):

    argv = list(sys.argv[1:] if argv is None else argv)
    tools.reset_shared_state()

    given_input = argv[0] if len(argv) >= 1 else ""
    input_path = _input_path(_ask("Input VMF path: ", given_input))
    if not input_path or not os.path.isfile(input_path):
        print(f"INPUT VMF NOT FOUND: {input_path}")
        return 1

    stem = os.path.splitext(os.path.basename(input_path))[0]
    output_dir = settings.get("vmf_output_dir")
    output_name = f"{stem}_standmodels.vmf"
    output_path = os.path.join(output_dir, output_name)
    if os.path.abspath(output_path) == os.path.abspath(input_path):
        print("The output VMF path is the input file. Choose another folder.")
        return 1

    tools.start_run(output_path)
    wrote = False
    failed = False
    try:
        with tools.stage("Reading config"):
            cfg.initialize("railmancer/config.json")
            tools.configure_log()
        tools.note(f"input: {input_path}")

        with tools.stage("Reading the VMF"):
            with open(input_path, "r", encoding="utf-8", newline="") as handle:
                text = handle.read()

        with tools.stage("Correcting switch stand models"):
            text, swaps = switches.correct_switch_stand_models(text)
            for swap in swaps:
                tools.note(
                    f"{swap['lever']} at {swap['origin']}: "
                    f"{swap['old']} -> {swap['new']}"
                )
            tools.note(f"Swapped {len(swaps)} switch stand models.")

        with tools.stage("Writing the file"):
            os.makedirs(output_dir, exist_ok=True)
            with open(output_path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
            wrote = True
            tools.note(f"File saved successfully: {output_path}")
            tools.note("The input VMF was not modified.")
    except KeyboardInterrupt:
        failed = True
        raise
    except Exception:
        failed = True
        raise
    finally:
        tools.end_run(wrote=bool(wrote) and not failed, path=output_path, failed=failed)
    return 0 if wrote else 1


if __name__ == "__main__":
    raise SystemExit(main())
