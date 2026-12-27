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
    # Stage details are held until the operation line is written, so the
    # timed line comes first and a progress rewrite cannot erase it.

    def __init__(self, frame):
        self._frame = frame

    def write(self, text):
        if not text:
            return 0
        with _print_lock:
            self._frame["body"].append(text)
            self._frame["printed"] = True
        return len(text)

    def flush(self):
        return None

    def isatty(self):
        return False

    def __getattr__(self, name):
        raise AttributeError(name)


def _add_stage_note(frame, blurb, sec):
    # Two clicks that measured the same interval share one timestamp.
    for entry in frame["notes"]:
        if abs(entry["sec"] - sec) <= 0.15:
            entry["blurbs"].append(blurb)
            return
    frame["notes"].append({"blurbs": [blurb], "sec": sec})


# Present-participle phrase for the one timed line each operation prints.
_STAGE_ACTION = {
    "Contours": "Cutting Contours",
    "Virgin terrain": "Building virgin terrain",
    "ABS signalling": "Signalling ABS",
}


def _action_phrase(label):

    return _STAGE_ACTION.get(label, label)


def _operation_line(label, elapsed, done=None, total=None):

    phrase = _action_phrase(label)
    stamp = display_time(elapsed)
    if total:
        return f"{phrase} [{done}/{total}] ({stamp})"
    return f"{phrase} ({stamp})"


# Detail blocks the owner asked to leave for a later case-by-case pass.
_KEEP_STARTS = (
    "Capped ",
    "Track library:",
    "Imported ",
    "ABS signalling:",
    "Signal Attempts:",
    "Basin seeds:",
    "Basin round ",
    "Wall clearance",
    "Imported mileposts",
    "Corkscrew breaks",
    "Dwarf fallbacks",
    "Trackhammer",
    "TRACK LIBRARY",
    "!!!",
    "WARNING",
    "No track-processing support",
    "Virgin terrain skipped",
    "Contours skipped",
    "Relax skipped",
)


def _keep_detail_lines(body):

    text = "".join(body)
    kept = []
    keeping = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if keeping:
                kept.append(line)
            continue
        if any(
            stripped.startswith(prefix) or line.startswith(prefix)
            for prefix in _KEEP_STARTS
        ):
            keeping = True
            kept.append(line)
            continue
        if keeping:
            kept.append(line)
            continue
        keeping = False
    return kept


_live_width = 0


def _console_stream():

    if _stages:
        return _stages[0]["console"]
    return sys.stdout


def _write_live(text, final=False):

    global _live_width
    console = _console_stream()
    with _print_lock:
        if _console_is_tty(console):
            pad = max(_live_width - len(text), 0)
            console.write("\r" + text + (" " * pad))
            if final:
                console.write("\n")
                _live_width = 0
            else:
                _live_width = len(text)
            console.flush()
        elif final:
            console.write(text + "\n")
            console.flush()


# Closing phrase when a stage has no stopwatch blurb of its own.
_STAGE_COMPLETE = {
    "Reading config": "Config ready",
    "Building the track library": "Track library ready",
    "Importing the VMF": "Import complete",
    "Preparing trackhammer": "Trackhammer ready",
    "Generating the mainline": "Mainline ready",
    "Consolidating straights": "Straights consolidated",
    "Capping open track ends": "Open track ends capped",
    "Encoding lines": "Lines encoded",
    "Placing imported mileposts": "Imported mileposts placed",
    "Placing switch stands": "Switch stands placed",
    "ABS signalling": "ABS signalling complete",
    "Inserting staged points": "Staged points inserted",
    "Fitting sectors": "Sectors fitted",
    "Filling scenery sectors": "Scenery sectors filled",
    "Linking sectors": "Sectors linked",
    "Measuring wall clearance": "Wall clearance measured",
    "Assigning points to sectors": "Points assigned",
    "Generating heightmaps": "Heightmaps ready",
    "Merging edges": "Edges merged",
    "Spreading floor and ceiling": "Floor and ceiling spread",
    "Virgin terrain": "Surface ready",
    "Contours": "Carve complete",
    "Relaxing the heightmap": "Heightmap relaxed",
    "Compiling sectors": "Sectors compiled",
    "Scattering props": "Props scattered",
    "Adding the light": "Light added",
    "Building sheds": "Sheds built",
    "Writing the VMF": "VMF written",
    "Assembling the VMF": "VMF assembled",
    "Allocating ids": "Ids allocated",
    "Formatting": "Formatting complete",
    "Splicing": "Splice complete",
    "Writing the file": "File written",
}


def _stage_complete_phrase(label):

    if label in _STAGE_COMPLETE:
        return _STAGE_COMPLETE[label]
    return f"{label} complete"


def _stage_closing(label, notes, elapsed):
    # Every stage closes with what finished and the stage time. A stopwatch
    # blurb already names the result. Otherwise the stage's own complete
    # phrase is used, so the close is never a bare Done.
    stamp = display_time(elapsed)
    blurbs = []
    for entry in notes:
        blurbs.extend(entry["blurbs"])
    blurb = " and ".join(blurbs)
    if blurb:
        return f"{blurb} ({stamp})"
    return f"{_stage_complete_phrase(label)} ({stamp})"


def _progress_label(label):

    # Keep the owner's Doing line, and name a sub-step so it reads as part
    # of the stage without repeating a shortened copy of the stage name.
    if not _stages:
        return label
    stage = _stages[-1]["label"]
    label_key = label.casefold()
    stage_key = stage.casefold()
    if label_key == stage_key:
        return label
    stage_first = stage_key.split()[0] if stage_key else ""
    stem = label_key[:-1] if label_key.endswith("e") else label_key
    if " " not in label_key and (
        stage_first.startswith(label_key) or stage_first.startswith(stem)
    ):
        return stage
    if stage_key.startswith(label_key) or label_key in stage_key:
        return stage
    label_head = label_key.split()[0] if label_key else ""
    if label_head and label_head == stage_first:
        detail = label.split(None, 1)[1] if " " in label else label
        detail = detail[:1].lower() + detail[1:]
        return f"{stage}, {detail}"
    detail = label[:1].lower() + label[1:] if label else label
    return f"{stage}, {detail}"


def _heartbeat_tick(frame):

    # Innermost stage only. The live line itself is the heartbeat.
    # A redirected log stays quiet until the final timed line.
    if not _stages or _stages[-1] is not frame:
        return
    if not _console_is_tty(frame["console"]):
        return
    after, interval = _heartbeat_settings()
    elapsed = time.perf_counter() - frame["started"]
    if elapsed < after:
        return
    last = frame.get("heartbeat_at", 0.0)
    if last and (time.perf_counter() - last) < interval:
        return
    frame["heartbeat_at"] = time.perf_counter()
    done = frame.get("progress_done")
    total = frame.get("progress_total")
    _write_live(_operation_line(frame["label"], elapsed, done, total))


def _heartbeat_loop(frame, stop):

    _after, interval = _heartbeat_settings()
    while not stop.wait(interval):
        try:
            _heartbeat_tick(frame)
        except Exception:
            return


@contextmanager
def stage(label):

    # One operation is one timed line. On a terminal that line updates in
    # place while the step runs. A redirected log gets only the final line.
    # Detail blocks and warnings held during the step print after it.
    started = time.perf_counter()
    console = _stages[0]["console"] if _stages else sys.stdout
    frame = {
        "notes": [],
        "body": [],
        "label": label,
        "started": started,
        "progress_live": False,
        "progress_done": None,
        "progress_total": None,
        "heartbeat_at": 0.0,
        "printed": False,
        "console": console,
    }
    _stages.append(frame)
    stop = threading.Event()
    beat = threading.Thread(
        target=_heartbeat_loop, args=(frame, stop), daemon=True
    )
    previous = sys.stdout
    try:
        if _console_is_tty(console):
            _write_live(_operation_line(label, 0.0))
        sys.stdout = _StageStdout(frame)
        beat.start()
        yield
    finally:
        stop.set()
        beat.join(timeout=1.0)
        sys.stdout = previous
        elapsed = time.perf_counter() - started
        # One counter belongs on the operation line. Two bars in one stage
        # would leave only the last total, so that line stays uncounted.
        counted = frame.get("progress_bars", 0) == 1
        line = _operation_line(
            label,
            elapsed,
            frame.get("progress_done") if counted else None,
            frame.get("progress_total") if counted else None,
        )
        if _stages and _stages[-1] is frame:
            _stages.pop()
        # Write through the console captured when the stage started. A nested
        # stage must not drop its line into the parent buffer.
        global _live_width
        with _print_lock:
            if _console_is_tty(console):
                pad = max(_live_width - len(line), 0)
                console.write("\r" + line + (" " * pad) + "\n")
                _live_width = 0
            else:
                console.write(line + "\n")
            for detail in _keep_detail_lines(frame["body"]):
                console.write(detail + "\n")
            console.flush()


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
        if _stages:
            frame = _stages[-1]
            frame["progress_done"] = done
            frame["progress_total"] = self.total
            frame["progress_bars"] = frame.get("progress_bars", 0) + (
                0 if frame.get("progress_owner") is self else 1
            )
            frame["progress_owner"] = self
            elapsed = now - frame["started"]
            label = frame["label"]
        else:
            elapsed = now - self._started
            label = self.label
        # A terminal rewrites the operation line. A redirected log waits
        # for the final count, so the saved file has no repeated lines.
        console = _console_stream()
        if not _console_is_tty(console):
            self._shown = True
            self._last_done = done
            return
        interval = 0.2
        if self._shown and done < self.total and (now - self._stamp) < interval:
            return
        self._shown = True
        self._stamp = now
        self._last_done = done
        _write_live(_operation_line(label, elapsed, done, self.total))

    def finish(self):

        global _progress_live
        if self._finished:
            return
        self._finished = True
        if self._armed:
            _progress_live = max(_progress_live - 1, 0)
            if _stages and _progress_live == 0:
                _stages[-1]["progress_live"] = False
        # Inside a stage, the stage writes the one final line.
        if _stages or not self._shown:
            return
        elapsed = time.perf_counter() - self._started
        done = getattr(self, "_last_done", self.total)
        _write_live(
            _operation_line(self.label, elapsed, done, self.total),
            final=True,
        )


def _console_is_tty(stream=None):

    # A redirected run has no carriage-return line to rewrite.
    if stream is None:
        stream = _console_stream()
    isatty = getattr(stream, "isatty", None)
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
    parser.reserved_lever_names.clear()
    switches._CATALOG = None
    switches._PARSED = None
    straight_catalog.reset_catalog()
    basin.last_debug = None
    profile.profiler = None
    last_click.clear()
    _stages.clear()
    global _progress_live
    _progress_live = 0
