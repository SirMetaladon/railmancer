"""Distance from the track centerline to the nearest sector wall.

Fits and links sectors for one VMF, then prints clearance, a histogram,
the closest points, unlinked cardinal crossings, and corkscrew breaks.
The sample is the centerline. The rails sit about half a gauge closer.
Handmade points whose nearest wall is the sector-grid edge are left out
of the totals, and the count is printed. Samples in no sector are counted
on their own, not as a clearance of 0. This checker does not lay
trackhammer track, so every curve it samples is handmade.

Ground hints in the groundhints visgroup are inserted before the fit,
the same way the map run does, so a hint that merges sectors is visible
here. After the clearance report, the same loading-gauge wall check as
the map run stops the checker when a wall brush cuts the gauge.

Usage:
    python3 check_wall_clearance.py path/to/map.vmf
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from railmancer import cfg, lines, parser, sectors, tools


def main(argv):

    if len(argv) != 2:
        print("usage: python3 check_wall_clearance.py path/to/map.vmf")
        return 2

    cfg.initialize(os.path.join(ROOT, "railmancer", "config.json"))
    tools.reset_shared_state()

    parser.import_track(argv[1])
    lines.encode_lines()
    # The map run inserts staged ground hints before the sector fit.
    # Leaving them out hid hint-merged sectors from this checker.
    with tools.stage("Inserting staged points"):
        lines.insert_staged_points()
    with tools.stage("Fitting sectors"):
        sectors.build_fit()
    with tools.stage("Filling scenery sectors"):
        sectors.fill_scenery()
    with tools.stage("Linking sectors"):
        sectors.link()
        sectors.drop_unlinked_scenery()
    with tools.stage("Measuring wall clearance"):
        sectors.report_wall_clearance()
    with tools.stage("Checking the loading gauge"):
        try:
            sectors.stop_if_wall_cuts_loading_gauge()
        except SystemExit:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
