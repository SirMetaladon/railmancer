"""Machine paths for the scripts. Map numbers stay in config.json.

Lookup order for each key:

1. The environment variable named below, when it is set and not empty.
2. The same key in railmancer/settings.local.json, which is gitignored.
3. The default in this file.

The defaults are the paths Metaladon's machine already uses, so a checkout
with no local file and no variables runs the same way it did before.
Copy settings.example.json to settings.local.json to point the scripts
somewhere else. The example file lists the same defaults.

``model_search_paths`` is a list of extra folders, ``*_dir.vpk`` files, and
``.gma`` addons for the bounds check. The environment variable
``RAILMANCER_MODEL_SEARCH_PATHS`` is a path-separator list. An empty list
adds nothing. The checker still derives Steam, Garry's Mod, HL2, EP2, and
TF2 folders from the path strings above when those folders exist.
"""

import json
import os

from railmancer import tools

_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_PATH = os.path.join(_DIR, "settings.local.json")

# Kept equal to settings.example.json. tests/test_settings.py checks that.
DEFAULTS = {
    "track_library": (
        "C:/Program Files (x86)/Steam/steamapps/common/GarrysMod/"
        "garrysmod/addons/trakpak/models/trakpak3_rsg"
    ),
    "vmf_input": "vmf inputs/gm_cascadia.vmf",
    "vmf_output_dir": "C:/Users/Metaladon/Desktop/railmancer vmfs",
    "switchstands_track_library": (
        "C:/Program Files (x86)/Steam/steamapps/common/"
        "Source SDK Base 2013 Singleplayer/ep2/custom/trakpak/models/trakpak3_rsg"
    ),
    "switchstands_vmf_input": "vmf inputs/hb_terminal_track.vmf",
    # ABS lua trees. A path in config.json wins. This default is the addon
    # folder. Point this at the output folder to keep the files beside the VMF.
    "abs_data_dir": (
        "C:/Program Files (x86)/Steam/steamapps/common/GarrysMod/"
        "garrysmod/addons/gm_cascadia"
    ),
    # Extra model mounts for the bounds check. Folders, *_dir.vpk, or .gma.
    "model_search_paths": [],
}

ENV = {
    "track_library": "RAILMANCER_TRACK_LIBRARY",
    "vmf_input": "RAILMANCER_VMF_INPUT",
    "vmf_output_dir": "RAILMANCER_VMF_OUTPUT_DIR",
    "switchstands_track_library": "RAILMANCER_SWITCHSTANDS_TRACK_LIBRARY",
    "switchstands_vmf_input": "RAILMANCER_SWITCHSTANDS_VMF_INPUT",
    "abs_data_dir": "RAILMANCER_ABS_DATA_DIR",
    "model_search_paths": "RAILMANCER_MODEL_SEARCH_PATHS",
}

# These come back as lists of paths. Every other key is one string.
_LIST_KEYS = {"model_search_paths"}


def _read(path):

    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        tools.warning(f"Could not read {path}: {exc}")
        return {}
    if not isinstance(loaded, dict):
        tools.warning(f"Could not read {path}: expected an object of path strings.")
        return {}
    return loaded


def _split_paths(value):

    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [part.strip() for part in value.split(os.pathsep) if part.strip()]
    return []


def get(key):

    env_name = ENV[key]
    override = os.environ.get(env_name)
    if key in _LIST_KEYS:
        parsed = _split_paths(override)
        if parsed:
            return parsed
        parsed = _split_paths(_read(LOCAL_PATH).get(key))
        if parsed:
            return parsed
        return list(DEFAULTS[key])
    if override:
        return override
    local = _read(LOCAL_PATH).get(key)
    if local not in (None, ""):
        return local
    return DEFAULTS[key]
