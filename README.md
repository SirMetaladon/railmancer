# Railmancer

Railmancer builds a Garry's Mod railroad map. It reads a track VMF, lays a mainline that fits a list of runs, fits sectors around the rails, shapes the ground, and writes a Hammer VMF.

`railmancer.py` is the run. Each stage is one plain call. Comment a line out, move it, or change a start point in the editor. There is no command-line interface.

The usual order is: load the track library and the input map, search for the mainline, sample the curves, fit and link sectors, build a height surface, compile brushes, and write the file. Signals, sheds, and prop scattering can stay off. The note above each stage says what it needs and what a later stage loses if you skip it.

Machine paths live in `railmancer/settings.py`. Map numbers live in `railmancer/config.json`. What each number does is in [`railmancer/CONFIG.md`](railmancer/CONFIG.md). Signalling rules are in [`railmancer/SIGNALLING.md`](railmancer/SIGNALLING.md).

Setup, the path lookup, and the rest of the toolbox are in `WALKTHROUGH.md`.
