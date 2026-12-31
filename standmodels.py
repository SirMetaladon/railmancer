"""Swap kept switch-stand models to match the side of the turnout.

    python3 standmodels.py path/to/map.vmf

Writes ``<stem>_standmodels.vmf`` beside the input, or in ``vmf_output_dir``.
The input file is not modified.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import settings, switches


def main(argv=None):

    argv = list(sys.argv[1:] if argv is None else argv)
    input_path = (argv[0] if argv else input("Input VMF path: ")).strip().strip("\"'")
    if not input_path or not os.path.isfile(input_path):
        print(f"INPUT VMF NOT FOUND: {input_path}")
        return 1

    stem = os.path.splitext(os.path.basename(input_path))[0]
    output_dir = settings.get("vmf_output_dir") or os.path.dirname(input_path) or "."
    output_path = os.path.join(output_dir, f"{stem}_standmodels.vmf")
    if os.path.abspath(output_path) == os.path.abspath(input_path):
        print("The output VMF path is the input file. Choose another folder.")
        return 1

    with open(input_path, "r", encoding="utf-8", newline="") as handle:
        text = handle.read()
    text, swaps = switches.correct_switch_stand_models(text)
    os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    for swap in swaps:
        print(f"{swap['lever']} at {swap['origin']}: {swap['old']} -> {swap['new']}")
    print(f"Swapped {len(swaps)} switch stand models.")
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
