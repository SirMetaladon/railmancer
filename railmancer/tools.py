import os
import sys, time, math, threading
from contextlib import contextmanager
import numpy as np

# Pile of generic functions that have no dependencies.
# Open operations, innermost last. A stage and a counter are the same kind
# of line: name, optional count, timer. Nested work indents.
_stages = []
_print_lock = threading.RLock()
_live_width = 0
_run = None

# Used before config.json is loaded, and when a key is missing.
_DEFAULT_HEARTBEAT_AFTER = 5.0
_DEFAULT_HEARTBEAT_INTERVAL = 5.0
_SAVE_LOG_KEY = "console_log_save_final_lines_beside_output_vmf"


def format_vector(pos):
    """Console position: spaces, whole Hammer units. 2D stays 2D."""

    values = list(pos)
    return "(" + " ".join(str(int(round(float(v)))) for v in values) + ")"


def display_time(sec):
    sec = max(float(sec), 0.0)
    hundredths = int(round(sec * 100.0))
    hours, rem = divmod(hundredths, 360000)
    mins, rem = divmod(rem, 6000)
    secs, frac = divmod(rem, 100)
    return f"{hours:02d}:{mins:02d}:{secs:02d}.{frac:02d}"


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


def _save_log_enabled():

    try:
        from railmancer import cfg

        loaded = cfg.CFG if isinstance(cfg.CFG, dict) else {}
        if loaded and _SAVE_LOG_KEY in loaded:
            return bool(loaded.get(_SAVE_LOG_KEY))
    except (TypeError, ValueError, ImportError):
        pass
    return True


def _console_is_tty(stream=None):

    if stream is None:
        stream = sys.stdout
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except Exception:
        return False


def _elapsed_now():

    if _run and _run.get("started") is not None:
        return time.perf_counter() - _run["started"]
    if _stages:
        return time.perf_counter() - _stages[0]["started"]
    return 0.0


def _stamp_line(text):

    return f"{text} ({display_time(_elapsed_now())})"


def _operation_line(frame, failed=False):

    indent = "  " * int(frame.get("indent") or 0)
    elapsed = time.perf_counter() - frame["started"]
    stamp = display_time(elapsed)
    parts = [frame["label"]]
    total = frame.get("total")
    done = frame.get("done")
    if total:
        parts.append(f"[{0 if done is None else done}/{total}]")
    extra = frame.get("extra")
    if extra:
        parts.append(str(extra))
    if failed or frame.get("failed"):
        parts.append("FAILED")
    return f"{indent}{' '.join(parts)} ({stamp})"


def _write_log(line):

    if not _run:
        return
    handle = _run.get("log")
    if handle is None:
        _run["pending"].append(line)
        return
    try:
        handle.write(line + "\n")
        handle.flush()
    except Exception:
        _run["log"] = None


def _open_log():

    if not _run or _run.get("log") is not None or _run.get("log_closed"):
        return
    if not _save_log_enabled():
        _run["pending"] = []
        _run["log_closed"] = True
        return
    path = _run.get("log_path")
    if not path:
        return
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        handle = open(path, "w", encoding="utf-8")
        _run["log"] = handle
        for line in _run["pending"]:
            handle.write(line + "\n")
        handle.flush()
        _run["pending"] = []
    except Exception as exc:
        _run["pending"] = []
        warning(f"Could not write log {path}: {exc}")


def _close_log():

    if not _run:
        return
    handle = _run.get("log")
    if handle is not None:
        try:
            handle.flush()
            handle.close()
        except Exception:
            pass
    _run["log"] = None
    _run["log_closed"] = True
    _run["pending"] = []


def _clear_live_unlocked(console):

    global _live_width
    if _live_width and _console_is_tty(console):
        console.write("\r" + (" " * _live_width) + "\r")
        _live_width = 0


def _write_live(text):

    global _live_width
    console = sys.stdout
    if not _console_is_tty(console):
        return
    pad = max(_live_width - len(text), 0)
    console.write("\r" + text + (" " * pad))
    _live_width = len(text)
    console.flush()


def _commit_line(text, save=True):

    global _live_width
    console = sys.stdout
    with _print_lock:
        if _console_is_tty(console):
            pad = max(_live_width - len(text), 0)
            console.write("\r" + text + (" " * pad) + "\n")
        else:
            console.write(text + "\n")
        console.flush()
        _live_width = 0
        if save:
            _write_log(text)


def _emit_aside(text, save=True):

    # Warnings and lists print immediately. The live line is restored
    # underneath so a freeze still shows the current step.
    console = sys.stdout
    live = None
    if _stages:
        live = _operation_line(_stages[-1])
    with _print_lock:
        _clear_live_unlocked(console)
        console.write(text + "\n")
        console.flush()
        if save:
            _write_log(text)
        if live and _console_is_tty(console) and _stages:
            _write_live(live)


def _show_live(frame):

    if frame is None:
        return
    frame["shown"] = True
    _write_live(_operation_line(frame))


def _heartbeat_tick(frame):

    if not _stages or _stages[-1] is not frame:
        return
    if not _console_is_tty():
        return
    after, interval = _heartbeat_settings()
    elapsed = time.perf_counter() - frame["started"]
    if elapsed < after:
        return
    last = frame.get("heartbeat_at", 0.0)
    if last and (time.perf_counter() - last) < interval:
        return
    frame["heartbeat_at"] = time.perf_counter()
    with _print_lock:
        if _stages and _stages[-1] is frame:
            _show_live(frame)


def _heartbeat_loop(frame, stop):

    _after, interval = _heartbeat_settings()
    while not stop.wait(interval):
        try:
            _heartbeat_tick(frame)
        except Exception:
            return


def _start_operation(label, total=None):

    indent = len(_stages)
    parent = _stages[-1] if _stages else None
    if parent is not None:
        parent["live"] = False
    frame = {
        "label": label,
        "started": time.perf_counter(),
        "indent": indent,
        "total": total if total else None,
        "done": 0 if total else None,
        "extra": None,
        "failed": False,
        "shown": False,
        "heartbeat_at": 0.0,
        "live": True,
        "stop": threading.Event(),
        "beat": None,
    }
    _stages.append(frame)
    beat = threading.Thread(
        target=_heartbeat_loop, args=(frame, frame["stop"]), daemon=True
    )
    frame["beat"] = beat
    if _console_is_tty():
        with _print_lock:
            _show_live(frame)
    beat.start()
    return frame


def _finish_operation(frame, failed=False):

    if frame.get("closed"):
        return
    frame["closed"] = True
    frame["failed"] = bool(failed or frame.get("failed"))
    frame["stop"].set()
    beat = frame.get("beat")
    if beat is not None:
        beat.join(timeout=1.0)
    if frame.get("total") and frame.get("done") is None:
        frame["done"] = 0
    if _stages and _stages[-1] is frame:
        _stages.pop()
    elif frame in _stages:
        _stages.remove(frame)
    _commit_line(_operation_line(frame, failed=frame["failed"]))
    if _stages:
        parent = _stages[-1]
        parent["live"] = True
        if _console_is_tty():
            with _print_lock:
                if _stages and _stages[-1] is parent:
                    _show_live(parent)


@contextmanager
def stage(label):

    # One operation is one timed line. Nested stages and counters each
    # keep their own line. A redirected log gets only the final lines.
    frame = _start_operation(label)
    failed = False
    try:
        yield frame
    except BaseException:
        failed = True
        raise
    finally:
        while _stages and _stages[-1] is not frame:
            leftover = _stages[-1]
            if leftover.get("owner") is not None:
                leftover["owner"].finish(failed=failed)
            else:
                _finish_operation(leftover, failed=failed)
        _finish_operation(frame, failed=failed)


class _Progress:

    # Countable sub-step. Always its own line, so a second phase cannot
    # reset the same counter.
    def __init__(self, label, total=None):

        self.label = label
        self.total = 0 if total is None else int(total)
        self._frame = None
        self._finished = False
        self._stamp = 0.0
        if total is None or self.total > 0:
            self._frame = _start_operation(
                label, total=None if total is None else self.total
            )
            self._frame["owner"] = self

    def __call__(self, done):

        if self._frame is None or self._finished:
            return self
        self._frame["done"] = done
        now = time.perf_counter()
        if not _console_is_tty():
            return self
        if (
            self._frame.get("shown")
            and done < (self.total or done)
            and (now - self._stamp) < 0.2
        ):
            return self
        self._stamp = now
        with _print_lock:
            if _stages and _stages[-1] is self._frame:
                _show_live(self._frame)
        return self

    def status(self, text):

        if self._frame is None or self._finished:
            return self
        self._frame["extra"] = text
        now = time.perf_counter()
        if not _console_is_tty():
            return self
        if self._frame.get("shown") and (now - self._stamp) < 0.2:
            return self
        self._stamp = now
        with _print_lock:
            if _stages and _stages[-1] is self._frame:
                _show_live(self._frame)
        return self

    def finish(self, failed=False):

        if self._finished:
            return
        self._finished = True
        if self._frame is None:
            return
        if self.total and self._frame.get("done") in (None, 0):
            self._frame["done"] = self.total
        elif self.total and self._frame.get("done") is None:
            self._frame["done"] = self.total
        _finish_operation(self._frame, failed=failed)

    def __enter__(self):

        return self

    def __exit__(self, exc_type, exc, tb):

        self.finish(failed=exc_type is not None)
        return False


def progress(label, total=None):

    return _Progress(label, total)


def result(text):

    # Short outcome on the current operation line.
    if not text:
        return
    if _stages:
        frame = _stages[-1]
        frame["extra"] = text
        if _console_is_tty() and frame.get("live"):
            with _print_lock:
                if _stages and _stages[-1] is frame:
                    _show_live(frame)
        return
    note(text)


def note(text):

    if text is None:
        return
    _emit_aside(_stamp_line(str(text)))


def warning(message, items=()):

    if _run is not None:
        _run["warnings"] = int(_run.get("warnings") or 0) + 1
    _emit_aside(_stamp_line(str(message)))
    for item in items or ():
        _emit_aside(f"  {item}")


def details(title, items=()):

    _emit_aside(_stamp_line(str(title)))
    for item in items or ():
        _emit_aside(f"  {item}")


def start_run(output_vmf_path):

    global _run
    log_path = None
    if output_vmf_path:
        root, _ext = os.path.splitext(output_vmf_path)
        log_path = root + ".log"
    _run = {
        "started": time.perf_counter(),
        "output": output_vmf_path,
        "log_path": log_path,
        "log": None,
        "pending": [],
        "warnings": 0,
        "closed": False,
        "log_closed": False,
    }


def configure_log():

    _open_log()


def end_run(wrote=None, path=None, failed=False):

    global _run
    if _run is None or _run.get("closed"):
        return
    while _stages:
        frame = _stages[-1]
        owner = frame.get("owner")
        if owner is not None:
            owner.finish(failed=True)
        else:
            _finish_operation(frame, failed=True)
    if _run.get("log") is None and not _run.get("log_closed"):
        _open_log()
    elapsed = time.perf_counter() - _run["started"]
    bits = ["Railmancer finished"]
    if failed:
        bits.append("FAILED")
    elif wrote is True and path:
        bits.append(f"wrote {path}")
    elif wrote is False and path:
        bits.append(f"did not write {path}")
    warnings = int(_run.get("warnings") or 0)
    if warnings:
        bits.append(f"{warnings} warning" + ("" if warnings == 1 else "s"))
    line = f"{' '.join(bits)} ({display_time(elapsed)})"
    _commit_line(line)
    _close_log()
    _run["closed"] = True


def reset_log_state():

    global _run, _live_width
    while _stages:
        frame = _stages.pop()
        stop = frame.get("stop")
        if stop is not None:
            stop.set()
    _close_log()
    _run = None
    _live_width = 0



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

            note("Successfully read " + path)

            return Dict

    except UnicodeDecodeError as e:
        warning(f"Encoding error: " + str(e))
    except json.JSONDecodeError as e:
        warning(f"JSON parsing error: " + str(e))
    except Exception as e:
        warning(str(e))
        warning('Read failed on "' + str(path) + '".')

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
    reset_log_state()
