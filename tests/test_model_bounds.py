"""Studio bounds, VPK and GMA mounts, and Source QAngle world boxes."""

import os
import struct
import tempfile
import unittest

from railmancer import model_bounds, settings, tools


def make_mdl(hull_min, hull_max, view_min, view_max):

    data = bytearray(152)
    data[0:4] = b"IDST"
    struct.pack_into("<i", data, 4, 48)
    struct.pack_into(
        "<12f",
        data,
        104,
        *hull_min,
        *hull_max,
        *view_min,
        *view_max,
    )
    return bytes(data)


def _cstr(buf, text):

    buf.extend(text.encode("utf-8") + b"\x00")


def build_vpk(dir_path, files, version=1, embed=True):

    groups = {}
    for path, data in files.items():
        path = path.replace("\\", "/")
        folder, _, filename = path.rpartition("/")
        name, dot, ext = filename.rpartition(".")
        if not dot:
            name, ext = filename, "mdl"
        groups.setdefault(ext, {}).setdefault(folder, {})[name] = data
    tree = bytearray()
    embedded = bytearray()
    external = bytearray()
    for ext in sorted(groups):
        _cstr(tree, ext)
        for folder in sorted(groups[ext]):
            _cstr(tree, folder if folder else " ")
            for name in sorted(groups[ext][folder]):
                data = groups[ext][folder][name]
                _cstr(tree, name)
                if embed:
                    offset = len(embedded)
                    archive = 0x7FFF
                    embedded.extend(data)
                else:
                    offset = len(external)
                    archive = 0
                    external.extend(data)
                tree.extend(struct.pack("<IHHIIH", 0, 0, archive, offset, len(data), 0xFFFF))
            _cstr(tree, "")
        _cstr(tree, "")
    _cstr(tree, "")
    header = struct.pack("<III", 0x55AA1234, version, len(tree))
    if version == 2:
        header += struct.pack("<IIII", len(embedded), 0, 0, 0)
    os.makedirs(os.path.dirname(dir_path), exist_ok=True)
    with open(dir_path, "wb") as handle:
        handle.write(header)
        handle.write(tree)
        handle.write(embedded)
    if external:
        archive_path = dir_path[:-8] + "_000.vpk"
        with open(archive_path, "wb") as handle:
            handle.write(external)


def build_preload_vpk(dir_path, model_path, data):

    folder, _, filename = model_path.replace("\\", "/").rpartition("/")
    name, _, ext = filename.rpartition(".")
    tree = bytearray()
    _cstr(tree, ext)
    _cstr(tree, folder if folder else " ")
    _cstr(tree, name)
    tree.extend(struct.pack("<IHHIIH", 0, len(data), 0x7FFF, 0, 0, 0xFFFF))
    tree.extend(data)
    _cstr(tree, "")
    _cstr(tree, "")
    _cstr(tree, "")
    header = struct.pack("<III", 0x55AA1234, 1, len(tree))
    os.makedirs(os.path.dirname(dir_path), exist_ok=True)
    with open(dir_path, "wb") as handle:
        handle.write(header + tree)


def build_gma(path, files, version=3):

    buf = bytearray()
    buf += b"GMAD"
    buf += struct.pack("<B", version)
    buf += struct.pack("<QQ", 0, 0)
    for index, (name, data) in enumerate(files.items(), start=1):
        buf += struct.pack("<I", index)
        buf += name.encode("utf-8") + b"\x00"
        buf += struct.pack("<qI", len(data), 0)
    buf += struct.pack("<I", 0)
    if version >= 3:
        buf += b"addon\x00"
        buf += b"{}\x00"
        buf += b"\x00"
        buf += struct.pack("<i", 1)
    for data in files.values():
        buf += data
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(buf)


class MdlHeaderTests(unittest.TestCase):

    def test_union_keeps_hull_and_view(self):

        data = make_mdl((-1, -2, -3), (4, 5, 6), (-8, 0, 1), (2, 9, 3))
        bounds = model_bounds.parse_mdl(data, "mem")
        self.assertEqual(bounds.hull_min, (-1, -2, -3))
        self.assertEqual(bounds.hull_max, (4, 5, 6))
        self.assertEqual(bounds.view_bbmin, (-8, 0, 1))
        self.assertEqual(bounds.view_bbmax, (2, 9, 3))
        self.assertEqual(bounds.aabb, (-8, -2, -3, 4, 9, 6))

    def test_swapped_corners_are_ordered(self):

        data = make_mdl((4, 5, 6), (-1, -2, -3), (2, 9, 3), (-8, 0, 1))
        bounds = model_bounds.parse_mdl(data)
        self.assertEqual(bounds.aabb, (-8, -2, -3, 4, 9, 6))

    def test_rejects_a_short_or_foreign_file(self):

        with self.assertRaises(ValueError):
            model_bounds.parse_mdl(b"IDST" + b"\x00" * 10)
        with self.assertRaises(ValueError):
            model_bounds.parse_mdl(b"IDSV" + b"\x00" * 200)


class ArchiveTests(unittest.TestCase):

    def test_vpk_v1_v2_and_preload(self):

        pine = make_mdl((0, 0, 0), (10, 10, 100), (0, 0, 0), (12, 12, 120))
        rock = make_mdl((0, 0, 0), (30, 40, 50), (-5, -5, -5), (30, 40, 50))
        with tempfile.TemporaryDirectory() as folder:
            v1 = os.path.join(folder, "hl2_misc_dir.vpk")
            build_vpk(v1, {"models/props_foliage/tree_pine06.mdl": pine}, version=1, embed=True)
            v2 = os.path.join(folder, "ep2", "ep2_pak_dir.vpk")
            build_vpk(
                v2,
                {"models/props_wasteland/rockcliff_cluster01b.mdl": rock},
                version=2,
                embed=False,
            )
            pre = os.path.join(folder, "preload_dir.vpk")
            build_preload_vpk(pre, "models/props/preload.mdl", pine)
            index = model_bounds.ModelIndex(mounts=[folder], cache_path=None)
            tree = index.bounds_for("models/props_foliage/tree_pine06.mdl")
            self.assertEqual(tree.aabb, (0, 0, 0, 12, 12, 120))
            self.assertTrue(tree.source.startswith("vpk:"))
            stone = index.bounds_for("models/props_wasteland/rockcliff_cluster01b.mdl")
            self.assertEqual(stone.aabb[3:], (30, 40, 50))
            cached = index.bounds_for("models/props/preload.mdl")
            self.assertEqual(cached.aabb, tree.aabb)
            self.assertIsNone(index.bounds_for("models/missing/nope.mdl"))
            self.assertIn("models/missing/nope.mdl", index.missing)

    def test_gma_versions_and_backslash_names(self):

        box = make_mdl((1, 2, 3), (4, 5, 6), (0, 0, 0), (4, 5, 7))
        with tempfile.TemporaryDirectory() as folder:
            gma3 = os.path.join(folder, "addons", "pack.gma")
            build_gma(gma3, {"models\\props\\box.mdl": box}, version=3)
            gma1 = os.path.join(folder, "old.gma")
            build_gma(gma1, {"models/props/old.mdl": box}, version=1)
            index = model_bounds.ModelIndex(mounts=[folder], cache_path=None)
            found = index.bounds_for("models/props/box.mdl")
            self.assertEqual(found.view_bbmax, (4, 5, 7))
            self.assertTrue(found.source.startswith("gma:"))
            old = index.bounds_for("models/props/old.mdl")
            self.assertEqual(old.hull_min, (1, 2, 3))

    def test_loose_library_folder_and_cache(self):

        piece = make_mdl((0, 0, 0), (8, 1, 2), (-1, -1, 0), (8, 1, 2))
        with tempfile.TemporaryDirectory() as folder:
            library = os.path.join(folder, "models", "trakpak3_rsg", "straights")
            os.makedirs(library)
            path = os.path.join(library, "s.mdl")
            path_bytes = piece
            with open(path, "wb") as handle:
                handle.write(path_bytes)
            cache = os.path.join(folder, "bounds.cache.json")
            mount = os.path.join(folder, "models", "trakpak3_rsg")
            index = model_bounds.ModelIndex(mounts=[mount], cache_path=cache)
            model = "models/trakpak3_rsg/straights/s.mdl"
            first = index.bounds_for(model)
            self.assertEqual(first.aabb, (-1, -1, 0, 8, 1, 2))
            index.save()
            stamp = os.stat(path)
            # Same size and mtime, different bytes: the cache must win.
            other = make_mdl((0, 0, 0), (1, 1, 1), (0, 0, 0), (9, 9, 9))
            with open(path, "wb") as handle:
                handle.write(other)
            os.utime(path, (stamp.st_atime, stamp.st_mtime))
            again = model_bounds.ModelIndex(mounts=[mount], cache_path=cache)
            second = again.bounds_for(model)
            self.assertEqual(second.aabb, first.aabb)

    def test_override_only_when_the_model_is_unmounted(self):

        real = make_mdl((0, 0, 0), (3, 3, 3), (0, 0, 0), (3, 3, 3))
        override = model_bounds.bounds_from_override([-50, -50, 0, 50, 50, 200])
        with tempfile.TemporaryDirectory() as folder:
            loose = os.path.join(folder, "models", "props", "here.mdl")
            os.makedirs(os.path.dirname(loose))
            with open(loose, "wb") as handle:
                handle.write(real)
            index = model_bounds.ModelIndex(
                mounts=[folder],
                cache_path=None,
                overrides={
                    "models/props/here.mdl": override,
                    "models/props/absent.mdl": override,
                },
            )
            present = index.bounds_for("models/props/here.mdl")
            self.assertEqual(present.aabb, (0, 0, 0, 3, 3, 3))
            absent = index.bounds_for("models/props/absent.mdl")
            self.assertEqual(absent.aabb, (-50, -50, 0, 50, 50, 200))
            self.assertNotIn("models/props/absent.mdl", index.missing)
            self.assertIsNone(index.bounds_for("models/props/unknown.mdl"))
            self.assertEqual(index.missing, ["models/props/unknown.mdl"])

    def test_unreadable_file_is_not_given_a_box(self):

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "models", "props", "bad.mdl")
            os.makedirs(os.path.dirname(path))
            with open(path, "wb") as handle:
                handle.write(b"not a model")
            index = model_bounds.ModelIndex(mounts=[folder], cache_path=None)
            self.assertIsNone(index.bounds_for("models/props/bad.mdl"))
            self.assertEqual(index.unreadable, ["models/props/bad.mdl"])
            self.assertEqual(index.missing, [])

    def test_hint_finds_gmod_hl2_and_workshop(self):

        pine = make_mdl((0, 0, 0), (1, 1, 10), (0, 0, 0), (1, 1, 10))
        rock = make_mdl((0, 0, 0), (2, 2, 2), (0, 0, 0), (4, 4, 4))
        with tempfile.TemporaryDirectory() as folder:
            gmod = os.path.join(folder, "steamapps", "common", "GarrysMod", "garrysmod")
            os.makedirs(os.path.join(gmod, "models", "props_foliage"))
            with open(os.path.join(gmod, "models", "props_foliage", "tree_pine06.mdl"), "wb") as handle:
                handle.write(pine)
            hl2 = os.path.join(folder, "steamapps", "common", "Half-Life 2", "hl2")
            build_vpk(
                os.path.join(hl2, "hl2_misc_dir.vpk"),
                {"models/props_wasteland/rockcliff_cluster01b.mdl": rock},
            )
            workshop = os.path.join(folder, "steamapps", "workshop", "content", "4000", "123")
            build_gma(os.path.join(workshop, "pack.gma"), {"models/props/workshop.mdl": pine})
            hint = os.path.join(gmod, "addons", "trakpak", "models", "trakpak3_rsg")
            mounts = model_bounds.existing_mounts(model_bounds.game_dirs_from_hint(hint))
            self.assertTrue(any(path.replace("\\", "/").endswith("garrysmod") for path in mounts))
            self.assertTrue(any(path.replace("\\", "/").endswith("/hl2") for path in mounts))
            index = model_bounds.ModelIndex(mounts=mounts, cache_path=None)
            self.assertIsNotNone(index.bounds_for("models/props_foliage/tree_pine06.mdl"))
            self.assertEqual(
                index.bounds_for("models/props_wasteland/rockcliff_cluster01b.mdl").aabb,
                (0, 0, 0, 4, 4, 4),
            )
            self.assertIsNotNone(index.bounds_for("models/props/workshop.mdl"))


class AngleTests(unittest.TestCase):

    def test_yaw_matches_the_track_rotation(self):

        # tools.rot_orth is the yaw Hammer stores on a prop. Positive yaw
        # turns (x, y) into (-y, x).
        for yaw in (0, 90, -90, 180, 270):
            for point in ((3.0, 5.0, 7.0), (1.0, 0.0, 0.0), (0.0, -4.0, 2.0)):
                got = model_bounds.transform_point(point, (0, 0, 0), (0, yaw, 0), 1)
                expect = tools.rot_orth(point, yaw)
                self.assertAlmostEqual(got[0], float(expect[0]), places=6)
                self.assertAlmostEqual(got[1], float(expect[1]), places=6)
                self.assertAlmostEqual(got[2], float(expect[2]), places=6)

    def test_pitch_and_roll_follow_source(self):

        # Positive pitch points forward down: +X goes to -Z.
        pitched = model_bounds.transform_point((1, 0, 0), (0, 0, 0), (90, 0, 0), 1)
        self.assertAlmostEqual(pitched[0], 0, places=6)
        self.assertAlmostEqual(pitched[1], 0, places=6)
        self.assertAlmostEqual(pitched[2], -1, places=6)
        # Positive roll turns +Y toward +Z.
        rolled = model_bounds.transform_point((0, 1, 0), (0, 0, 0), (0, 0, 90), 1)
        self.assertAlmostEqual(rolled[0], 0, places=6)
        self.assertAlmostEqual(rolled[1], 0, places=6)
        self.assertAlmostEqual(rolled[2], 1, places=6)

    def test_scale_then_rotate_then_translate(self):

        local = (0, 0, 0, 10, 4, 2)
        world = model_bounds.world_aabb(local, (5, 6, 7), (0, 90, 0), scale=2)
        # (10, 4) scaled by 2 is (20, 8); yaw 90 maps that corner to (-8, 20).
        self.assertAlmostEqual(world[0], 5 - 8, places=6)
        self.assertAlmostEqual(world[1], 6, places=6)
        self.assertAlmostEqual(world[2], 7, places=6)
        self.assertAlmostEqual(world[3], 5, places=6)
        self.assertAlmostEqual(world[4], 6 + 20, places=6)
        self.assertAlmostEqual(world[5], 7 + 4, places=6)


class SettingsPathTests(unittest.TestCase):

    def setUp(self):

        self._saved_env = os.environ.get("RAILMANCER_MODEL_SEARCH_PATHS")
        self._saved_local = settings.LOCAL_PATH
        os.environ.pop("RAILMANCER_MODEL_SEARCH_PATHS", None)
        settings.LOCAL_PATH = os.path.join(tempfile.gettempdir(), "no-such-railmancer-settings.json")

    def tearDown(self):

        settings.LOCAL_PATH = self._saved_local
        if self._saved_env is None:
            os.environ.pop("RAILMANCER_MODEL_SEARCH_PATHS", None)
        else:
            os.environ["RAILMANCER_MODEL_SEARCH_PATHS"] = self._saved_env

    def test_search_paths_are_a_list(self):

        self.assertEqual(settings.get("model_search_paths"), [])
        os.environ["RAILMANCER_MODEL_SEARCH_PATHS"] = os.pathsep.join(["/one", "/two"])
        self.assertEqual(settings.get("model_search_paths"), ["/one", "/two"])
