"""Halt control for a Trackhammer pass started from the IDE.

The map run is `railmancer.py`. There is no separate editor chrome, so
this module is the run's halt UI: a small window with F8 and a Halt
button while Trackhammer is searching, plus F8 in the run terminal.
"""

import os
import sys
import threading
from contextlib import contextmanager

from railmancer import trackhammer

HOTKEY = "F8"
HINT = "Trackhammer running. Press F8 to halt and write the partial map."
HALTING = "Halting Trackhammer — generating partial map..."
TOOLTIP = "Halt Trackhammer (F8) and keep the partial map"
BUTTON = "Halt (F8)"

_running = False
_announced = False
_root = None
_status = None
_stop_keys = None
_key_thread = None
_f8_was_down = False


def is_running():

    return _running


def handle_halt_key(key, running=None):

    # Headless tests call this with the same names the window and the
    # terminal listener use. A press while Trackhammer is idle is ignored.
    if running is None:
        running = _running
    if not running:
        return False
    if str(key).upper() != HOTKEY:
        return False
    return request_halt_from_ide()


def request_halt_from_ide():

    global _announced

    if not _running:
        return False
    trackhammer.request_halt()
    if not _announced:
        from railmancer import tools

        tools.warning(HALTING)
        _announced = True
        _set_status(HALTING)
    return True


def pump():

    _poll_windows_f8()
    root = _root
    if root is None:
        return
    try:
        root.update_idletasks()
        root.update()
    except Exception:
        pass


def _set_status(text):

    label = _status
    if label is None:
        return
    try:
        label.config(text=text)
    except Exception:
        pass


def _under_test():

    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def _open_window():

    global _root, _status

    if _under_test():
        return
    try:
        import tkinter as tk
    except ImportError:
        return
    try:
        root = tk.Tk()
    except Exception:
        return

    root.title("Trackhammer")
    root.attributes("-topmost", True)
    root.resizable(False, False)

    hint = tk.Label(root, text=HINT, padx=12, pady=8, justify="left")
    hint.pack(anchor="w")

    halt = tk.Button(root, text=BUTTON, command=request_halt_from_ide, padx=10, pady=4)
    halt.pack(anchor="w", padx=12, pady=(0, 8))
    _bind_tooltip(halt, TOOLTIP)

    status = tk.Label(root, text="Running — " + HOTKEY + " halts", anchor="w", padx=12, pady=6)
    status.pack(fill="x")

    root.bind("<F8>", lambda _event: handle_halt_key(HOTKEY, running=True))
    halt.bind("<F8>", lambda _event: handle_halt_key(HOTKEY, running=True))
    root.protocol("WM_DELETE_WINDOW", lambda: None)

    _root = root
    _status = status
    try:
        root.update_idletasks()
        root.update()
        root.focus_force()
    except Exception:
        _close_window()


def _bind_tooltip(widget, text):

    tip = {"win": None}

    def show(_event):

        if tip["win"] is not None:
            return
        try:
            import tkinter as tk
        except ImportError:
            return
        win = tk.Toplevel(widget)
        win.wm_overrideredirect(True)
        win.attributes("-topmost", True)
        label = tk.Label(win, text=text, relief="solid", borderwidth=1, padx=6, pady=3)
        label.pack()
        x = widget.winfo_rootx() + 12
        y = widget.winfo_rooty() + widget.winfo_height() + 4
        win.wm_geometry(f"+{x}+{y}")
        tip["win"] = win

    def hide(_event):

        win = tip["win"]
        tip["win"] = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)


def _close_window():

    global _root, _status

    root = _root
    _root = None
    _status = None
    if root is None:
        return
    try:
        root.destroy()
    except Exception:
        pass


def _poll_windows_f8():

    # Metaladon runs the IDE on Windows. Polling F8 lets the hotkey fire
    # while the editor still has focus, without a global hook library.
    global _f8_was_down

    if sys.platform != "win32" or not _running:
        return
    try:
        import ctypes

        down = bool(ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000)
    except Exception:
        return
    if down and not _f8_was_down:
        handle_halt_key(HOTKEY)
    _f8_was_down = down


def _stdin_is_tty():

    isatty = getattr(sys.stdin, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except Exception:
        return False


def _listen_for_keys(stop_event):

    if sys.platform == "win32":
        _listen_windows(stop_event)
        return
    _listen_unix(stop_event)


def _listen_windows(stop_event):

    try:
        import msvcrt
    except ImportError:
        return
    while not stop_event.is_set():
        if not msvcrt.kbhit():
            stop_event.wait(0.05)
            continue
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            scan = msvcrt.getwch()
            # F8 scan code.
            if scan == "B":
                handle_halt_key(HOTKEY)
        elif ch.upper() == HOTKEY:
            handle_halt_key(HOTKEY)


def _listen_unix(stop_event):

    try:
        import select
        import termios
        import tty
    except ImportError:
        return
    if not _stdin_is_tty():
        return
    fd = sys.stdin.fileno()
    try:
        old = termios.tcgetattr(fd)
    except Exception:
        return
    try:
        tty.setcbreak(fd)
        buf = ""
        while not stop_event.is_set():
            ready, _, _ = select.select([sys.stdin], [], [], 0.1)
            if not ready:
                continue
            ch = sys.stdin.read(1)
            if not ch:
                continue
            buf += ch
            if len(buf) > 8:
                buf = buf[-8:]
            if buf.endswith("\x1b[19~") or buf.endswith("\x1b[[C"):
                handle_halt_key(HOTKEY)
                buf = ""
    except Exception:
        pass
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except Exception:
            pass


@contextmanager
def watching():

    global _running, _announced, _stop_keys, _key_thread, _f8_was_down

    _running = True
    _announced = False
    _f8_was_down = False
    from railmancer import tools

    tools.note(HINT)
    trackhammer.set_halt_pump(pump)
    _open_window()

    stop_event = threading.Event()
    _stop_keys = stop_event
    thread = None
    if not _under_test() and (_stdin_is_tty() or sys.platform == "win32"):
        thread = threading.Thread(
            target=_listen_for_keys,
            args=(stop_event,),
            name="trackhammer-halt",
            daemon=True,
        )
        thread.start()
        _key_thread = thread

    try:
        yield
    finally:
        _running = False
        stop_event.set()
        trackhammer.set_halt_pump(None)
        _close_window()
        if thread is not None:
            thread.join(timeout=0.4)
        _key_thread = None
        _stop_keys = None
