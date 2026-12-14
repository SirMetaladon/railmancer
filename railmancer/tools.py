import sys, time, math
from contextlib import contextmanager
import numpy as np
from typing import Dict

# Pile of generic functions that have no dependencies.
last_click: Dict[str, float] = {}
# Open stages, innermost last. A stopwatch click inside one is held for
# that stage's closing line so the same interval is not printed twice.
_stages = []


def display_time(sec):
    sec = float(sec)
    if sec < 60:
        return f"{sec:.3f}s"
    hours = int(sec // 3600)
    mins = int(sec // 60) % 60
    rem = sec - (hours * 3600 + mins * 60)
    if hours:
        return f"{hours}:{mins:02d}:{rem:06.3f}"
    return f"{mins}:{rem:06.3f}"


class _StageStdout:
    # The stage label stays on the current line until something else prints.
    # That first print ends the label line, so a progress rewrite cannot
    # erase it.

    def __init__(self, underlying, frame):
        self._underlying = underlying
        self._frame = frame

    def write(self, text):
        if not text:
            return 0
        if not self._frame["body"]:
            self._underlying.write("\n")
            self._frame["body"] = True
            self._underlying.flush()
        written = self._underlying.write(text)
        return len(text) if written is None else written

    def flush(self):
        self._underlying.flush()

    def __getattr__(self, name):
        return getattr(self._underlying, name)


def _add_stage_note(frame, blurb, sec):
    # Two clicks that measured the same interval share one timestamp.
    for entry in frame["notes"]:
        if abs(entry["sec"] - sec) <= 0.15:
            entry["blurbs"].append(blurb)
            return
    frame["notes"].append({"blurbs": [blurb], "sec": sec})


def _stage_closing(notes, elapsed):
    pieces = [
        f"{' and '.join(entry['blurbs'])} ({display_time(entry['sec'])})"
        for entry in notes
    ]
    if notes:
        accounted = sum(entry["sec"] for entry in notes)
        same = abs(accounted - elapsed) <= 0.15 or any(
            abs(entry["sec"] - elapsed) <= 0.15 for entry in notes
        )
        if not same and elapsed >= 0.5:
            pieces.append(f"stage {display_time(elapsed)}")
    elif elapsed >= 0.5:
        pieces.append(display_time(elapsed))
    return "; ".join(pieces)


@contextmanager
def stage(label):

    # The label is up immediately so a long step is visible while it runs.
    # Duration and stopwatch blurbs are one closing clause, on this same
    # line when the step itself printed nothing. Under half a second with
    # nothing else to say, the label line is the whole record.
    frame = {"notes": [], "body": False}
    _stages.append(frame)
    started = time.perf_counter()
    previous = sys.stdout
    try:
        print(f"{label}...", end="", flush=True)
        sys.stdout = _StageStdout(previous, frame)
        yield
    finally:
        sys.stdout = previous
        if _stages and _stages[-1] is frame:
            _stages.pop()
        closing = _stage_closing(frame["notes"], time.perf_counter() - started)
        if frame["body"]:
            if closing:
                print(closing, flush=True)
        else:
            print(f" {closing}" if closing else "", flush=True)


class _Progress:

    # In-place counter for a long loop. Printing every item would cost more
    # than the work, so the line moves at most a few times a second.
    def __init__(self, label, total):

        self.label = label
        self.total = total
        self._stamp = 0.0
        self._shown = False

    def __call__(self, done):

        if self.total <= 0:
            return
        now = time.perf_counter()
        # A file gets a line about once a second, plus the final count.
        # A terminal still rewrites one line a few times a second.
        interval = 0.2 if _console_is_tty() else 1.0
        if self._shown and done < self.total and (now - self._stamp) < interval:
            return
        self._shown = True
        self._stamp = now
        line = f"{self.label} {done}/{self.total}"
        if _console_is_tty():
            print(f"\r{line}", end="", flush=True)
        else:
            print(line, flush=True)

    def finish(self):

        if self._shown and _console_is_tty():
            print(flush=True)


def _console_is_tty():

    # A redirected run has no carriage-return line to rewrite. The counter
    # then prints a full line so the log shows how far the stage got.
    isatty = getattr(sys.stdout, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except Exception:
        return False


def progress(label, total):

    return _Progress(label, total)


def stopwatch_click(name: str, blurb: str = "") -> float:

    now = time.time()
    global last_click

    if name not in last_click:
        last_click[name] = now
        return 0.0

    sec = now - last_click[name]
    last_click[name] = now

    if blurb:
        if _stages:
            _add_stage_note(_stages[-1], blurb, sec)
        else:
            print(f"{blurb} ({display_time(sec)})", flush=True)

    return sec


def rot2(v, angle):
    """
    BUILT BY CHATGPT 5-24-26
    Rotate a 2D vector by any angle in degrees.

    Parameters
    ----------
    v : array-like
        [x, y]
    angle : float
        Rotation angle in degrees.

    Returns
    -------
    np.ndarray
        Rotated vector.
    """

    r = np.deg2rad(angle)

    c = np.cos(r)
    s = np.sin(r)

    x, y = v

    return np.array([c * x - s * y, s * x + c * y])


def rot3(v, angle):
    """
    BUILT BY CHATGPT 5-24-26
    Rotate a 3D vector around the Z axis by any angle in degrees.

    Parameters
    ----------
    v : array-like
        [x, y, z]
    angle : float
        Rotation angle in degrees.

    Returns
    -------
    np.ndarray
        Rotated vector.
    """

    r = np.deg2rad(angle)

    c = np.cos(r)
    s = np.sin(r)

    x, y, z = v

    return np.array([c * x - s * y, s * x + c * y, z])


def rot_orth(v, turns):
    """Rotate ``v`` about Z in 90-degree steps.

    ``turns`` is a yaw in degrees, the same number Hammer stores on a prop
    and every caller passes in. The rotation itself only has four positions.
    A yaw within 0.001 degrees of a multiple of 90 is snapped to that
    multiple before the step is chosen, so Hammer's ``-89.9999`` is a -90
    degree turn and not 0. Any other angle truncates toward zero onto the
    previous step: 45 and 89 both stay on 0, and -45 stays on 0.

    Positive yaw rotates counterclockwise when viewed from above. 90 degrees
    takes ``(x, y)`` to ``(-y, x)``.
    """

    x, y, z = v

    degrees = float(turns)
    quotient = degrees / 90.0
    if quotient >= 0:
        nearest = math.floor(quotient + 0.5)
    else:
        nearest = math.ceil(quotient - 0.5)
    if abs(degrees - nearest * 90.0) <= 0.001:
        turns = int(nearest) % 4
    else:
        turns = int(degrees / 90.0) % 4

    if turns == 0:
        return np.array([x, y, z])

    elif turns == 1:
        return np.array([-y, x, z])

    elif turns == 2:
        return np.array([-x, -y, z])

    else:  # turns == 3
        return np.array([y, -x, z])


def is_same(v1, v2):
    for entry in range(len(v1)):
        try:
            if round(v1[entry]) != round(v2[entry]):
                return False
        except:
            return False

    return True


def extract(Dict, ToInvestigate, LookingFor, Default):

    Output = []
    for Entry in ToInvestigate:
        Output += [Dict[Entry].get(LookingFor, Default)]

    return Output


def import_json(path: str) -> dict:

    import json

    try:
        with open(path, "r", encoding="utf-8-sig") as JSONIn:

            content = JSONIn.read().strip()
            Dict = json.loads(content)

            print("Successfully read " + path)

            return Dict

    except UnicodeDecodeError as e:
        print(f"Encoding error: " + str(e))
    except json.JSONDecodeError as e:
        print(f"JSON parsing error: " + str(e))
    except Exception as e:
        print(e)
        print('Read failed on "' + str(path) + '".')

    return {}


def linterp(a, b, x):

    x = max(0, min(1, x))

    return a * (1 - x) + b * x


def blind_add(Dict, Key, Payload):

    Object = Dict.get(Key, [])
    Object += [Payload]
    Dict[Key] = Object


def clamped(val, limit, limit2):

    Top = max(limit, limit2)
    Bot = min(limit, limit2)

    return max(min(val, Top), Bot)


def scale(val, scale, max):
    return (val * scale) + ((max / 2) * (1 - scale))


def nudge(point, direction):

    return (
        point[0] + direction[0],
        point[1] + direction[1],
    )


def quadnudge(point, length):

    return [
        nudge(point, [length, 0]),
        nudge(point, [-length, 0]),
        nudge(point, [0, length]),
        nudge(point, [0, -length]),
    ]


def merge_grids(center, left, right, up, down, fill_value=True):
    N = len(center)  # Each sub-grid is N x N
    merged_size = 3 * N  # Final grid will be 3N x 3N

    # Initialize the full grid with the fill_value
    merged = [[fill_value] * merged_size for _ in range(merged_size)]

    # Helper function to insert a grid into a position
    def insert_grid(target, source, x_offset, y_offset):
        for i in range(N):
            for j in range(N):
                target[x_offset + i][y_offset + j] = source[i][j]

    # Place the 5 known grids into the merged grid
    insert_grid(merged, center, N, N)
    insert_grid(merged, left, 0, N)
    insert_grid(merged, right, 2 * N, N)
    insert_grid(merged, down, N, 0)
    insert_grid(merged, up, N, 2 * N)

    return merged  # The fully merged grid


def heuristic_inserter(stack, to_add):

    heuristic = to_add[1]
    for index, (_, h) in enumerate(stack):
        if heuristic > h:
            stack.insert(index, to_add)
            return
    stack.append(to_add)


def round_to_multiple(value, snapto, mode):

    if mode == "floor":
        return math.floor(value / snapto) * snapto
    else:
        return round(value / snapto) * snapto


def within2d(tuple2d, range):
    return abs(tuple2d[0]) < range and abs(tuple2d[1]) < range


def blank_list_grid(dimensions, length, contains=None):

    size = range(length)

    if dimensions == 2:
        return [[[contains] for _ in size] for _ in size]

    if dimensions == 3:
        return [[[[contains] for _ in size] for _ in size] for _ in size]

    return []


def downtomult(number, modulus):

    return int(math.floor(number / modulus) * modulus)


def inches(miles):

    return miles * 63360


def miles(inches):

    return inches / 63360


def add(v1, v2):

    return tuple(map(sum, zip(v1, v2)))


# From a list, pick random entries and transfer them to a second list until you either hit count or run out.
def sprinkle_selector(list, count):

    import random

    output = []
    working = list[:]
    if not working or count <= 0:
        return output
    for _ in range(count):
        choice = random.choice(working)
        working.remove(choice)
        output += [choice]
        if count == len(output) or len(working) == 0:
            break

    return output


def tuple_to_range_list(bounds: tuple[int, int], IsReversed: bool) -> list[int]:

    start, stop = bounds
    begin, end = (stop, start) if IsReversed else (start, stop)

    return list(range(-begin, end + 1))


def split_into_parts(number, n_parts):
    return np.linspace(0, number, n_parts + 1)[1:]


def reset_shared_state():

    # One clear for a second run in the same process. Imports stay inside
    # the function so this module does not depend on the rest of the pipeline.
    from railmancer import (
        basin,
        heightmap,
        lines,
        parser,
        profile,
        sectors,
        straight_catalog,
        switches,
        track,
        trackhammer,
        vmfpy,
    )

    lines.Beziers.clear()
    lines.sampled_points.clear()
    lines.staged_points.clear()
    lines.reset_track_index()
    sectors.Sectors.clear()
    sectors.sector_lookup_grid.clear()
    sectors.corkscrew_breaks = 0
    sectors.corkscrew_errors = 0
    vmfpy.Brushes.clear()
    vmfpy.Brush_Group_Keys.clear()
    vmfpy.Sector_Group_IDs.clear()
    vmfpy.Brush_Entites.clear()
    vmfpy.Entities.clear()
    vmfpy.clear_base_map()
    track.track_model_library.clear()
    track.valid_tracks_cache.clear()
    track.track_straight_cache.clear()
    track.straight_decomposition_cache.clear()
    track.library_source = ""
    trackhammer.reset_session()
    heightmap.reset_session()
    parser.lever_id_incrementor = 0
    switches._CATALOG = None
    switches._PARSED = None
    straight_catalog.reset_catalog()
    basin.last_debug = None
    profile.profiler = None
    last_click.clear()
    _stages.clear()
