"""Source model bounds, and the mounts that hold the ``.mdl`` files.

Reads the studio header (``IDST``) and keeps both the hull box and the view
box. The local AABB is their union. Nothing here invents a box for a model
that was not opened.

A model path such as ``models/props_foliage/tree_pine06.mdl`` is looked up
in this order:

1. Loose files under each mount (``models/``, ``addons/*/models/``,
   ``download/``, and a mount that already sits inside a ``models`` folder).
2. Source ``*_dir.vpk`` archives, version 1 and version 2, including HL2,
   EP2, and TF2 trees.
3. Garry's Mod ``.gma`` addon archives, including Workshop packs.

Mounts come from ``--mount``, from ``model_search_paths`` in
``settings.local.json`` (see ``settings.py``), and from the Steam layout
implied by the track-library paths when those folders exist on this machine.

Successful reads are stored in ``railmancer/model_bounds.cache.json``
(gitignored). A manual box in ``model_bounds`` inside ``config.json``, or in
a JSON file passed to the checker, is used only when no mount opened that
model.

World bounds use Source's ``QAngle`` (``angles = "pitch yaw roll"``), the
same order ``vmfpy`` writes and the same yaw sign as ``tools.rot_orth``:
positive yaw turns ``(x, y)`` into ``(-y, x)``. ``uniformscale`` scales the
local point before that rotation. ``modelscale`` is read only when
``uniformscale`` is absent.
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
from dataclasses import dataclass

from railmancer import settings

MDL_MAGIC = b"IDST"
VPK_SIGNATURE = 0x55AA1234
VPK_EMBEDDED = 0x7FFF
_HEADER_BYTES = 152
_HULL_OFFSET = 104

# Game folders derived from a steamapps path. Only ones that exist are mounted.
_STEAM_GAMES = (
    "common/GarrysMod/garrysmod",
    "common/Half-Life 2/hl2",
    "common/Half-Life 2/episodic",
    "common/Half-Life 2/ep2",
    "common/Source SDK Base 2013 Singleplayer/hl2",
    "common/Source SDK Base 2013 Singleplayer/ep2",
    "common/Team Fortress 2/tf",
    "workshop/content/4000",
)


@dataclass(frozen=True)
class ModelBounds:
    """Hull, view box, and the conservative local union.

    ``aabb`` is ``(min_x, min_y, min_z, max_x, max_y, max_z)`` in model space.
    """

    hull_min: tuple
    hull_max: tuple
    view_bbmin: tuple
    view_bbmax: tuple
    aabb: tuple
    source: str = ""

    def as_dict(self):

        return {
            "hull_min": list(self.hull_min),
            "hull_max": list(self.hull_max),
            "view_bbmin": list(self.view_bbmin),
            "view_bbmax": list(self.view_bbmax),
            "aabb": list(self.aabb),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, raw, source=""):

        if not isinstance(raw, dict):
            raise ValueError("bounds entry is not an object")
        return cls(
            hull_min=tuple(raw["hull_min"]),
            hull_max=tuple(raw["hull_max"]),
            view_bbmin=tuple(raw["view_bbmin"]),
            view_bbmax=tuple(raw["view_bbmax"]),
            aabb=tuple(raw["aabb"]),
            source=raw.get("source") or source,
        )


def normalize_model_path(path):

    text = str(path or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _box(min_corner, max_corner):

    low = tuple(min(a, b) for a, b in zip(min_corner, max_corner))
    high = tuple(max(a, b) for a, b in zip(min_corner, max_corner))
    return low, high


def _union(first_min, first_max, second_min, second_max):

    return tuple(min(a, b) for a, b in zip(first_min, second_min)) + tuple(
        max(a, b) for a, b in zip(first_max, second_max)
    )


def parse_mdl(data, source=""):
    """Read ``studiohdr_t`` hull and view boxes.

    ``hull_min`` / ``hull_max`` are bytes 104..128. ``view_bbmin`` /
    ``view_bbmax`` are bytes 128..152. Twelve little-endian floats.
    """

    if data is None or len(data) < _HEADER_BYTES or data[:4] != MDL_MAGIC:
        raise ValueError("not a Source studio model")
    floats = struct.unpack_from("<12f", data, _HULL_OFFSET)
    hull_min, hull_max = _box(floats[0:3], floats[3:6])
    view_min, view_max = _box(floats[6:9], floats[9:12])
    return ModelBounds(
        hull_min=hull_min,
        hull_max=hull_max,
        view_bbmin=view_min,
        view_bbmax=view_max,
        aabb=_union(hull_min, hull_max, view_min, view_max),
        source=source,
    )


def bounds_from_override(value, source="override"):
    """A hand-written box. A 6-list is used for both hull and view."""

    if isinstance(value, (list, tuple)) and len(value) == 6:
        nums = tuple(float(item) for item in value)
        low, high = _box(nums[:3], nums[3:])
        return ModelBounds(low, high, low, high, low + high, source)
    if isinstance(value, dict):
        if "aabb" in value and "hull_min" not in value:
            return bounds_from_override(value["aabb"], source)
        hull_min, hull_max = _box(value["hull_min"], value["hull_max"])
        view_min, view_max = _box(value["view_bbmin"], value["view_bbmax"])
        return ModelBounds(
            hull_min,
            hull_max,
            view_min,
            view_max,
            _union(hull_min, hull_max, view_min, view_max),
            source,
        )
    raise ValueError("model bound override must be 6 numbers or hull/view boxes")


def angle_matrix(pitch, yaw, roll):
    """Source ``AngleMatrix`` rows.

    ``pitch``, ``yaw``, and ``roll`` are degrees. Positive pitch points the
    model's forward axis down. Positive yaw is counterclockwise from above.
    """

    sp = math.sin(math.radians(pitch))
    cp = math.cos(math.radians(pitch))
    sy = math.sin(math.radians(yaw))
    cy = math.cos(math.radians(yaw))
    sr = math.sin(math.radians(roll))
    cr = math.cos(math.radians(roll))
    return (
        (cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy),
        (cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy),
        (-sp, sr * cp, cr * cp),
    )


def transform_point(point, origin, angles, scale=1.0):
    """Local model point to world. Scale, then QAngle, then origin."""

    x, y, z = (float(point[0]) * scale, float(point[1]) * scale, float(point[2]) * scale)
    matrix = angle_matrix(angles[0], angles[1], angles[2])
    return (
        origin[0] + matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z,
        origin[1] + matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z,
        origin[2] + matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z,
    )


def world_aabb(local_aabb, origin, angles, scale=1.0):
    """Axis-aligned world box of the eight local corners."""

    low = local_aabb[:3]
    high = local_aabb[3:]
    corners = []
    for x in (low[0], high[0]):
        for y in (low[1], high[1]):
            for z in (low[2], high[2]):
                corners.append(transform_point((x, y, z), origin, angles, scale))
    return (
        min(point[0] for point in corners),
        min(point[1] for point in corners),
        min(point[2] for point in corners),
        max(point[0] for point in corners),
        max(point[1] for point in corners),
        max(point[2] for point in corners),
    )


def _cstring(buf, offset):

    end = buf.index(b"\x00", offset)
    return buf[offset:end].decode("utf-8", "replace"), end + 1


class _VpkEntry:

    def __init__(self, archive_index, offset, length, preload):

        self.archive_index = archive_index
        self.offset = offset
        self.length = length
        self.preload = preload


class VpkArchive:
    """Directory reader for a Source ``*_dir.vpk`` (v1 or v2)."""

    def __init__(self, path):

        self.path = os.path.abspath(path)
        with open(self.path, "rb") as handle:
            header = handle.read(28)
            if len(header) < 12:
                raise ValueError(f"short VPK header: {path}")
            signature, version, tree_size = struct.unpack_from("<III", header, 0)
            if signature != VPK_SIGNATURE:
                raise ValueError(f"not a VPK: {path}")
            if version == 1:
                self.header_size = 12
            elif version == 2:
                if len(header) < 28:
                    raise ValueError(f"short VPK v2 header: {path}")
                self.header_size = 28
            else:
                raise ValueError(f"unsupported VPK version {version}: {path}")
            handle.seek(self.header_size)
            tree = handle.read(tree_size)
        if len(tree) != tree_size:
            raise ValueError(f"truncated VPK tree: {path}")
        self.tree_size = tree_size
        self.version = version
        self.entries = {}
        self._parse_tree(tree)

    def _parse_tree(self, tree):

        offset = 0
        limit = len(tree)
        while offset < limit:
            extension, offset = _cstring(tree, offset)
            if extension == "":
                return
            while True:
                folder, offset = _cstring(tree, offset)
                if folder == "":
                    break
                if folder == " ":
                    folder = ""
                while True:
                    name, offset = _cstring(tree, offset)
                    if name == "":
                        break
                    if offset + 18 > limit:
                        raise ValueError(f"truncated VPK entry: {self.path}")
                    _crc, preload_size, archive_index, entry_offset, entry_length, terminator = (
                        struct.unpack_from("<IHHIIH", tree, offset)
                    )
                    offset += 18
                    if terminator != 0xFFFF:
                        raise ValueError(f"bad VPK entry terminator: {self.path}")
                    preload = b""
                    if preload_size:
                        preload = tree[offset : offset + preload_size]
                        offset += preload_size
                    full = f"{name}.{extension}" if not folder else f"{folder}/{name}.{extension}"
                    self.entries[full.replace("\\", "/").lower()] = _VpkEntry(
                        archive_index, entry_offset, entry_length, preload
                    )

    def stamp(self, entry):

        mtime = int(os.path.getmtime(self.path))
        return f"vpk:{self.path}:{mtime}:{entry.archive_index}:{entry.offset}:{entry.length}:{len(entry.preload)}"

    def read(self, entry, count):

        if count <= len(entry.preload):
            return entry.preload[:count]
        blob = bytearray(entry.preload)
        need = count - len(blob)
        take = min(need, entry.length) if entry.length > 0 else 0
        if take:
            if entry.archive_index == VPK_EMBEDDED:
                path = self.path
                file_offset = self.header_size + self.tree_size + entry.offset
            else:
                path = _vpk_archive_path(self.path, entry.archive_index)
                file_offset = entry.offset
            with open(path, "rb") as handle:
                handle.seek(file_offset)
                blob += handle.read(take)
        return bytes(blob)


def _vpk_archive_path(dir_path, index):

    folder, name = os.path.split(dir_path)
    if name.lower().endswith("_dir.vpk"):
        stem = name[:-8]
    else:
        stem = os.path.splitext(name)[0]
    return os.path.join(folder, f"{stem}_{index:03d}.vpk")


class GmaArchive:
    """Reader for a Garry's Mod ``.gma`` addon (version 1 through 3)."""

    def __init__(self, path):

        self.path = os.path.abspath(path)
        self.entries = {}
        with open(self.path, "rb") as handle:
            magic = handle.read(4)
            if magic != b"GMAD":
                raise ValueError(f"not a GMA: {path}")
            version = struct.unpack("<B", handle.read(1))[0]
            handle.seek(16, os.SEEK_CUR)
            files = []
            while True:
                raw = handle.read(4)
                if len(raw) < 4:
                    raise ValueError(f"truncated GMA: {path}")
                file_id = struct.unpack("<I", raw)[0]
                if file_id == 0:
                    break
                name = self._read_cstring(handle)
                size_crc = handle.read(12)
                if len(size_crc) < 12:
                    raise ValueError(f"truncated GMA entry: {path}")
                size, _crc = struct.unpack("<qI", size_crc)
                files.append((name, size))
            if version >= 3:
                # Addon title, description, and author, then an int version.
                self._read_cstring(handle)
                self._read_cstring(handle)
                self._read_cstring(handle)
                handle.read(4)
            data_at = handle.tell()
        for name, size in files:
            for key in _model_keys(name):
                self.entries.setdefault(key, (data_at, size))
            data_at += max(size, 0)

    @staticmethod
    def _read_cstring(handle):

        chars = bytearray()
        while True:
            one = handle.read(1)
            if not one or one == b"\x00":
                break
            chars += one
        return chars.decode("utf-8", "replace")

    def stamp(self, offset, size):

        mtime = int(os.path.getmtime(self.path))
        return f"gma:{self.path}:{mtime}:{offset}:{size}"

    def read(self, offset, size, count):

        with open(self.path, "rb") as handle:
            handle.seek(offset)
            return handle.read(min(size, count))


def _model_keys(name):

    norm = normalize_model_path(name).lower()
    keys = {norm}
    marker = norm.find("models/")
    if marker > 0:
        keys.add(norm[marker:])
    return keys


def _safe_children(folder):

    try:
        return list(os.scandir(folder))
    except OSError:
        return []


def _find_vpks(root):

    found = []

    def take(folder):
        for entry in _safe_children(folder):
            if entry.is_file() and entry.name.lower().endswith("_dir.vpk"):
                found.append(entry.path)

    take(root)
    for entry in _safe_children(root):
        if not entry.is_dir():
            continue
        take(entry.path)
        if entry.name.lower() == "custom":
            for sub in _safe_children(entry.path):
                if sub.is_dir():
                    take(sub.path)
    return found


def _find_gmas(root):

    found = []

    def take(folder, depth):
        for entry in _safe_children(folder):
            if entry.is_file() and entry.name.lower().endswith(".gma"):
                found.append(entry.path)
            elif depth > 0 and entry.is_dir():
                take(entry.path, depth - 1)

    take(root, 0)
    for name in ("addons", "download", "cache", "workshop"):
        folder = os.path.join(root, name)
        if os.path.isdir(folder):
            take(folder, 1)
    # workshop/content/4000/<id>/*.gma is two levels under the content folder
    # and one level under 4000. Digit children are workshop ids.
    for entry in _safe_children(root):
        if entry.is_dir() and entry.name.isdigit():
            take(entry.path, 0)
    return found


def _loose_roots(root):

    roots = [root]
    addons = os.path.join(root, "addons")
    if os.path.isdir(addons):
        for entry in _safe_children(addons):
            if entry.is_dir():
                roots.append(entry.path)
    download = os.path.join(root, "download")
    if os.path.isdir(download):
        roots.append(download)
    return roots


def _loose_candidates(root, model_path):

    rel = normalize_model_path(model_path)
    yield os.path.join(root, *rel.split("/"))
    if rel.lower().startswith("models/"):
        yield os.path.join(root, *rel.split("/")[1:])
    parts = os.path.normpath(root).split(os.sep)
    lowered = [part.lower() for part in parts]
    if "models" not in lowered:
        return
    index = len(lowered) - 1 - lowered[::-1].index("models")
    suffix = parts[index + 1 :]
    prefix = ["models", *suffix]
    rel_parts = rel.split("/")
    if [part.lower() for part in rel_parts[: len(prefix)]] == [part.lower() for part in prefix]:
        rest = rel_parts[len(prefix) :]
        yield os.path.join(root, *rest)


class _Mount:

    def __init__(self, path):

        self.path = path
        self.loaded = False
        self.loose_roots = []
        self.vpks = []
        self.gmas = []

    def load(self):

        if self.loaded:
            return
        self.loaded = True
        if os.path.isfile(self.path):
            lower = self.path.lower()
            try:
                if lower.endswith("_dir.vpk"):
                    self.vpks.append(VpkArchive(self.path))
                elif lower.endswith(".gma"):
                    self.gmas.append(GmaArchive(self.path))
            except (OSError, ValueError) as exc:
                print(f"Skipping {self.path}: {exc}", file=sys.stderr)
            return
        if not os.path.isdir(self.path):
            return
        self.loose_roots = _loose_roots(self.path)
        for path in _find_vpks(self.path):
            try:
                self.vpks.append(VpkArchive(path))
            except (OSError, ValueError) as exc:
                print(f"Skipping {path}: {exc}", file=sys.stderr)
        for path in _find_gmas(self.path):
            try:
                self.gmas.append(GmaArchive(path))
            except (OSError, ValueError) as exc:
                print(f"Skipping {path}: {exc}", file=sys.stderr)

    def candidates(self, model_path):

        # Loose files win over an archive in the same mount. A later mount
        # is only reached when this one has nothing readable.
        self.load()
        key = normalize_model_path(model_path).lower()
        seen = set()
        for root in self.loose_roots:
            for candidate in _loose_candidates(root, model_path):
                if not os.path.isfile(candidate):
                    continue
                full = os.path.abspath(candidate)
                if full in seen:
                    continue
                seen.add(full)
                stat = os.stat(candidate)
                stamp = f"file:{full}:{stat.st_size}:{int(stat.st_mtime)}"

                def read(path=candidate):
                    with open(path, "rb") as handle:
                        return handle.read(_HEADER_BYTES)

                yield read, stamp, f"file:{candidate}"
        for archive in self.vpks:
            entry = archive.entries.get(key)
            if entry is None:
                continue
            try:
                stamp = archive.stamp(entry)
            except OSError:
                continue

            def read(archive=archive, entry=entry):
                return archive.read(entry, _HEADER_BYTES)

            yield read, stamp, f"vpk:{archive.path}"
        for archive in self.gmas:
            found = archive.entries.get(key)
            if found is None:
                continue
            offset, size = found
            try:
                stamp = archive.stamp(offset, size)
            except OSError:
                continue

            def read(archive=archive, offset=offset, size=size):
                return archive.read(offset, size, _HEADER_BYTES)

            yield read, stamp, f"gma:{archive.path}"


def game_dirs_from_hint(path):
    """Steam, GMod, HL2, EP2, TF2, and Workshop folders implied by one path."""

    if not path or not isinstance(path, str):
        return []
    text = path.replace("\\", "/")
    lower = text.lower()
    found = [text]
    marker = "/steamapps/"
    index = lower.find(marker)
    if index >= 0:
        steamapps = text[: index + len(marker) - 1]
        for relative in _STEAM_GAMES:
            found.append(steamapps + "/" + relative)
    for game_dir in ("garrysmod", "hl2", "episodic", "ep2", "tf"):
        token = "/" + game_dir + "/"
        at = lower.rfind(token)
        if at >= 0:
            found.append(text[: at + len(token) - 1])
    return found


def existing_mounts(paths):
    """Unique paths that exist, in the order given."""

    chosen = []
    seen = set()
    for path in paths:
        if not path or not isinstance(path, str):
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key in seen or not os.path.exists(path):
            continue
        seen.add(key)
        chosen.append(path)
    return chosen


def mounts_from_settings(extra=()):
    """Explicit mounts first, then search paths, then folders implied by settings."""

    hinted = list(extra or ())
    try:
        hinted.extend(settings.get("model_search_paths"))
    except (KeyError, TypeError):
        pass
    for key in ("track_library", "switchstands_track_library", "abs_data_dir"):
        try:
            value = settings.get(key)
        except (KeyError, TypeError):
            continue
        if isinstance(value, str):
            hinted.extend(game_dirs_from_hint(value))
    return existing_mounts(hinted)


def default_cache_path():

    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_bounds.cache.json")


def load_override_file(path):
    """``model_bounds`` from a config file, or a bare map of model path to box."""

    with open(path, encoding="utf-8") as handle:
        loaded = json.load(handle)
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} is not a JSON object")
    if "model_bounds" in loaded:
        block = loaded["model_bounds"]
    elif "Biomes" in loaded:
        block = {}
    else:
        block = loaded
    if not isinstance(block, dict):
        raise ValueError(f"{path} model_bounds is not an object")
    overrides = {}
    for key, value in block.items():
        overrides[normalize_model_path(key).lower()] = bounds_from_override(value)
    return overrides


class ModelIndex:
    """Resolves model paths to bounds. Never fills in a missing model."""

    def __init__(self, mounts=(), cache_path=None, overrides=None):

        self.mounts = [_Mount(path) for path in mounts]
        self.cache_path = cache_path
        self.overrides = dict(overrides or {})
        self.missing = []
        self.unreadable = []
        self._seen_missing = set()
        self._seen_bad = set()
        self._cache = {}
        self._dirty = False
        if cache_path and os.path.isfile(cache_path):
            self._load_cache(cache_path)

    def _load_cache(self, path):

        try:
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return
        entries = loaded.get("models") if isinstance(loaded, dict) else None
        if not isinstance(entries, dict):
            return
        self._cache = entries

    def save(self):

        if not self.cache_path or not self._dirty:
            return
        folder = os.path.dirname(os.path.abspath(self.cache_path))
        os.makedirs(folder, exist_ok=True)
        payload = {"version": 1, "models": self._cache}
        temporary = self.cache_path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.cache_path)
        self._dirty = False

    def _remember(self, bucket, seen, model_path):

        if model_path not in seen:
            seen.add(model_path)
            bucket.append(model_path)

    def _from_cache(self, key, stamp):

        entry = self._cache.get(key)
        if not isinstance(entry, dict) or entry.get("stamp") != stamp:
            return None
        try:
            return ModelBounds.from_dict(entry, entry.get("source") or "cache")
        except (KeyError, TypeError, ValueError):
            return None

    def _store_cache(self, key, stamp, bounds):

        raw = bounds.as_dict()
        raw["stamp"] = stamp
        self._cache[key] = raw
        self._dirty = True

    def bounds_for(self, model_path):
        """The studio box, an override, or None. None is never a guessed box."""

        norm = normalize_model_path(model_path)
        key = norm.lower()
        if not key:
            self._remember(self.missing, self._seen_missing, norm)
            return None
        found_bad = False
        for mount in self.mounts:
            for read, stamp, source in mount.candidates(norm):
                cached = self._from_cache(key, stamp)
                if cached is not None:
                    return cached
                try:
                    data = read()
                    bounds = parse_mdl(data, source)
                except (OSError, ValueError):
                    found_bad = True
                    continue
                self._store_cache(key, stamp, bounds)
                return bounds
        if found_bad:
            self._remember(self.unreadable, self._seen_bad, norm)
            return None
        override = self.overrides.get(key)
        if override is not None:
            return override
        self._remember(self.missing, self._seen_missing, norm)
        return None
