import sys, time, math, threading
from contextlib import contextmanager
import numpy as np
from typing import Dict

# Pile of generic functions that have no dependencies.
last_click: Dict[str, float] = {}
# Open stages, innermost last. A stopwatch click inside one is held for
# that stage's closing line so the same interval is not printed twice.
_stages = []
# Heartbeat threads print from the side while a long stage runs. One lock
# keeps those lines from landing in the middle of a progress rewrite.
_print_lock = threading.RLock()
_progress_live = 0

# Used before config.json is loaded, and when a key is missing.
_DEFAULT_HEARTBEAT_AFTER = 5.0
_DEFAULT_HEARTBEAT_INTERVAL = 5.0


def format_vector(pos):
    """Console position: spaces, whole Hammer units. 2D stays 2D."""

    values = list(pos)
    return "(" + " ".join(str(int(round(float(v)))) for v in values) + ")"


def display_time(sec):
    sec = max(float(sec), 0.0)
    hours = int(sec // 3600)
    mins = int(sec // 60) % 60
    rem = sec - (hours * 3600 + mins * 60)
    return f"{hours:02d}:{mins:02d}:{rem:05.2f}"


def _heartbeat_settings():

    after = _DEFAULT_HEARTBEAT_AFTER
    interval = _DEFAULT_HEARTBEAT_INTERVAL
    try:
        from railmancer import cfg

        loaded = cfg.CFG if isinstance(cfg.CFG, dict) else {}
        if loaded:
            after = float(
                loaded.get(
                    "console_log_progress_heartbeat_after_seconds",
                    _DEFAULT_HEARTBEAT_AFTER,
                )
            )
            interval = float(
                loaded.get(
                    "console_log_progress_heartbeat_interval_seconds",
                    _DEFAULT_HEARTBEAT_INTERVAL,
                )
            )
    except (TypeError, ValueError, ImportError):
        after = _DEFAULT_HEARTBEAT_AFTER
        interval = _DEFAULT_HEARTBEAT_INTERVAL
    return max(after, 0.0), max(interval, 0.1)


def _emit(text, end="\n"):

    with _print_lock:
        print(text, end=end, flush=True)


class _StageStdout:
    # The stage label is already on its own line. Later prints are the
    # stage body, and a progress rewrite cannot erase the label.

    def __init__(self, underlying, frame):
        self._underlying = underlying
        self._frame = frame

    def write(self, text):
        if not text:
            return 0
        with _print_lock:
            self._frame["printed"] = True
            written = self._underlying.write(text)
            return len(text) if written is None else written

    def flush(self):
        with _print_lock:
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


def _stage_closing(notes, elapsed, had_body):
    # One closing style for every stage: a result line, then the stage time.
    # The stage name is already on the start line, so the close does not
    # repeat it. A bare duration is never left without that result word.
    stamp = display_time(elapsed)
    blurbs = []
    for entry in notes:
        blurbs.extend(entry["blurbs"])
    blurb = " and ".join(blurbs)
    if blurb:
        return f"{blurb} ({stamp})"
    if had_body or elapsed >= 0.5:
        return f"Done ({stamp})"
    return ""


def _progress_label(label):

    # A sub-step inside a stage reads as part of that stage, so a basin
    # merge does not look like the run went back to Merging edges.
    if not _stages:
        return label
    stage = _stages[-1]["label"]
    if label.casefold() == stage.casefold():
        return label
    if label.casefold().startswith(stage.casefold() + ":"):
        return label
    detail = label[:1].lower() + label[1:] if label else label
    return f"{stage}: {detail}"


def _heartbeat_tick(frame):

    # Innermost stage only. A progress bar already shows the stage is alive.
    if not _stages or _stages[-1] is not frame:
        return
    if frame.get("progress_live"):
        return
    after, _interval = _heartbeat_settings()
    elapsed = time.perf_counter() - frame["started"]
    if elapsed < after:
        return
    last = frame.get("heartbeat_at", 0.0)
    if last and (time.perf_counter() - last) < _interval:
        return
    frame["heartbeat_at"] = time.perf_counter()
    _emit(f"Doing {frame['label']}, {elapsed:.2f} seconds so far")


def _heartbeat_loop(frame, stop):

    _after, interval = _heartbeat_settings()
    while not stop.wait(interval):
        try:
            _heartbeat_tick(frame)
        except Exception:
            return


@contextmanager
def stage(label):

    # The label is up immediately so a long step is visible while it runs.
    # The close is always its own line: the stopwatch blurb and the stage
    # time, or Done and the time. Under half a second with nothing else to
    # say, the label line is the whole record.
    # A stage with no countable total still prints a heartbeat after the
    # configured wait, so a long silent step does not look hung.
    started = time.perf_counter()
    frame = {
        "notes": [],
        "body": False,
        "label": label,
        "started": started,
        "progress_live": False,
        "heartbeat_at": 0.0,
        "printed": False,
    }
    _stages.append(frame)
    stop = threading.Event()
    beat = threading.Thread(
        target=_heartbeat_loop, args=(frame, stop), daemon=True
    )
    previous = sys.stdout
    try:
        _emit(f"{label}...")
        sys.stdout = _StageStdout(previous, frame)
        beat.start()
        yield
    finally:
        stop.set()
        beat.join(timeout=1.0)
        sys.stdout = previous
        if _stages and _stages[-1] is frame:
            _stages.pop()
        closing = _stage_closing(
            frame["notes"],
            time.perf_counter() - started,
            frame["printed"],
        )
        if closing:
            _emit(closing)


class _Progress:

    # In-place counter for a long loop. Printing every item would cost more
    # than the work, so the line moves at most a few times a second.
    def __init__(self, label, total):

        self.label = _progress_label(label)
        self.total = total
        self._stamp = 0.0
        self._shown = False
        self._started = time.perf_counter()
        self._finished = False
        self._armed = False
        # Armed at birth so a long countable step does not also heartbeat
        # while the bar is still waiting out the first few seconds.
        self._arm()

    def _arm(self):

        if self._armed or self.total <= 0:
            return
        global _progress_live
        self._armed = True
        _progress_live += 1
        if _stages:
            _stages[-1]["progress_live"] = True

    def __call__(self, done):

        if self.total <= 0:
            return
        now = time.perf_counter()
        elapsed = now - self._started
        after, _interval = _heartbeat_settings()
        # Quick steps add no progress lines. The bar appears only after
        # the same wait the heartbeat uses, then keeps the owner's format.
        if not self._shown and elapsed < after:
            return
        # A file gets a line about once a second, plus the final count.
        # A terminal still rewrites one line a few times a second.
        interval = 0.2 if _console_is_tty() else 1.0
        if self._shown and done < self.total and (now - self._stamp) < interval:
            return
        self._shown = True
        self._stamp = now
        line = (
            f"Doing {self.label} [{done}/{self.total}], "
            f"{elapsed:.2f} seconds so far"
        )
        if _console_is_tty():
            _emit(f"\r{line}", end="")
        else:
            _emit(line)

    def finish(self):

        global _progress_live
        if self._finished:
            return
        self._finished = True
        if self._armed:
            _progress_live = max(_progress_live - 1, 0)
            if _stages and _progress_live == 0:
                _stages[-1]["progress_live"] = False
        if self._shown and _console_is_tty():
            _emit("")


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
            _emit(f"{blurb} ({display_time(sec)})")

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


def clamped(val, limit, limit2):

    Top = max(limit, limit2)
    Bot = min(limit, limit2)

    return max(min(val, Top), Bot)


def scale(val, scale, max):
    return (val * scale) + ((max / 2) * (1 - scale))


def heuristic_inserter(stack, to_add):

    heuristic = to_add[1]
    for index, (_, h) in enumerate(stack):
        if heuristic > h:
            stack.insert(index, to_add)
            return
    stack.append(to_add)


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
    sectors.scenery_sector_ids.clear()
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
    global _progress_live
    _progress_live = 0
