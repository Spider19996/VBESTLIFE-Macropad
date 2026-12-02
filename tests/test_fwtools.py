"""Getting the firmware tools and the state of the firmware tab (no network, no device)."""
import hashlib, io, os, sys, tarfile, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

from vbmacropad.services import firmware as fw, fwtools  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def make_archive(path, members):
    with tarfile.open(path, "w:xz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return fwtools.file_hash(path)


class Archives(unittest.TestCase):
    """Both ways of unpacking: with the filter of newer Python, and the own checks for older ones."""
    filter = None                       # None = whatever this Python has

    def setUp(self):
        if self.filter is not None:
            patch = mock.patch.object(fwtools, "HAS_FILTER", self.filter)
            patch.start()
            self.addCleanup(patch.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = os.path.join(temp.name, "external")
        os.makedirs(self.folder)
        self.packed = os.path.join(temp.name, "a.tar.xz")

    def archive(self, digest):
        return fwtools.Archive("Tool", "tool/inner", "page", "https://invalid/a.tar.xz", digest, ())

    def test_unpacks_the_expected_file_without_its_top_folder(self):
        item = self.archive(make_archive(self.packed, {"top-1/bin/x": b"hi"}))
        fwtools.get_archive(item, self.folder, self.packed)
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "tool/inner/bin/x")))
        self.assertTrue(fwtools.present(item, self.folder))

    def test_only_the_needed_parts_are_unpacked(self):
        digest = make_archive(self.packed, {"top/bin/x": b"1", "top/tool": b"2", "top/toolbox": b"3", "top/no/y": b"4"})
        item = self.archive(digest)._replace(keep=("bin/", "tool"))
        fwtools.get_archive(item, self.folder, self.packed)
        place = os.path.join(self.folder, "tool/inner")
        self.assertEqual(sorted(os.listdir(place)), [".sha256", "bin", "tool"])

    def test_another_file_is_not_unpacked(self):
        make_archive(self.packed, {"top/x": b"hi"})
        item = self.archive("0" * 64)
        with self.assertRaises(fwtools.SetupError):
            fwtools.get_archive(item, self.folder, self.packed)
        self.assertEqual(os.listdir(os.path.join(self.folder, "tool")), [])

    def test_paths_leading_outside_are_refused(self):
        item = self.archive(make_archive(self.packed, {"top/../../evil": b"x"}))
        with self.assertRaises(fwtools.SetupError):
            fwtools.get_archive(item, self.folder, self.packed)
        self.assertFalse(fwtools.present(item, self.folder))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.folder), "evil")))

    def test_links_leading_outside_are_refused(self):
        with tarfile.open(self.packed, "w:xz") as tar:
            link = tarfile.TarInfo("top/bin/escape")
            link.type, link.linkname = tarfile.SYMTYPE, "../../../../outside"
            tar.addfile(link)
        item = self.archive(fwtools.file_hash(self.packed))
        with self.assertRaises(fwtools.SetupError):
            fwtools.get_archive(item, self.folder, self.packed)

    def test_a_link_inside_the_archive_is_fine(self):
        with tarfile.open(self.packed, "w:xz") as tar:
            data = tarfile.TarInfo("top/common/x")
            data.size = 2
            tar.addfile(data, io.BytesIO(b"hi"))
            link = tarfile.TarInfo("top/q32s/clang")
            link.type, link.linkname = tarfile.SYMTYPE, "../common/x"
            tar.addfile(link)
        fwtools.get_archive(self.archive(fwtools.file_hash(self.packed)), self.folder, self.packed)
        self.assertTrue(os.path.islink(os.path.join(self.folder, "tool/inner/q32s/clang")))

    def test_an_existing_folder_is_never_replaced(self):
        item = self.archive(make_archive(self.packed, {"top/x": b"hi"}))
        os.makedirs(os.path.join(self.folder, "tool/inner"))
        with self.assertRaises(fwtools.SetupError):
            fwtools.get_archive(item, self.folder, self.packed)


class ArchivesWithFilter(Archives):
    filter = True


class ArchivesWithoutFilter(Archives):
    filter = False


class State(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name

    def write(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_version_belongs_to_the_image(self):
        image = self.write("macropad.bin", b"image")
        self.assertIsNone(fw.built_image(image))
        self.write("macropad.info", f"release 2\nbuild 30\nsha256 {hashlib.sha256(b'image').hexdigest()}\n".encode())
        self.assertEqual(fw.built_image(image), (2, 30))
        self.write("macropad.bin", b"changed")
        self.assertIsNone(fw.built_image(image))

    def test_the_window_never_waits_for_a_check(self):
        folder = os.path.join(self.folder, "backups")
        os.makedirs(folder)
        path = os.path.join(folder, "dump.bin")
        with open(path, "wb") as f:
            f.write(b"x")
        fw._checked.clear()
        with mock.patch.object(fw.subprocess, "run", side_effect=AssertionError("must not start a process")):
            self.assertIsNone(fw.known(path))
            self.assertIsNone(fw.backup(folder))                # unknown counts as "not a backup yet"
            self.assertEqual(fw.pending(folder), [path])
        done = mock.Mock(returncode=0)
        with mock.patch.object(fw.subprocess, "run", return_value=done) as run:
            self.assertEqual(fw.scan(folder), 1)
            self.assertEqual(fw.scan(folder), 0)                # checked once, then remembered
            self.assertEqual(run.call_count, 1)
        self.assertEqual(fw.backup(folder), path)
        self.assertEqual(fw.pending(folder), [])

    def test_only_usable_backups_count_and_nothing_is_overwritten(self):
        good = lambda path: open(path, "rb").read() == b"good"
        source = self.write("mine.bin", b"good")
        saved = os.path.join(self.folder, "backups")
        self.assertIsNone(fw.import_backup(self.write("bad.bin", b"bad"), saved, good))
        first, second = fw.import_backup(source, saved, good), fw.import_backup(source, saved, good)
        self.assertNotEqual(first, second)
        self.assertIn(fw.backup(saved, good), (first, second))


class Sdk(unittest.TestCase):
    """The SDK files in the project are complete for our patch and carry their license."""
    folder = os.path.join(ROOT, "firmware", "vendor", "sdk")

    def test_everything_the_patch_changes_is_there(self):
        with open(os.path.join(ROOT, "firmware", "sdk.patch"), encoding="utf-8", errors="replace") as f:
            patched = [line.split(" b/")[-1].strip() for line in f if line.startswith("diff --git")]
        self.assertTrue(patched)
        self.assertEqual([p for p in patched if not os.path.isfile(os.path.join(self.folder, p))], [])

    def test_license_and_origin_are_with_the_files(self):
        for name in ("LICENSE-APACHE-2.0", "README.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.folder, name)), name)

    def test_the_patch_applies_also_inside_another_repository(self):
        """The build copy lives in firmware/external, inside this project's repository."""
        import importlib.util, shutil, subprocess
        spec = importlib.util.spec_from_file_location("fwbuild", os.path.join(ROOT, "firmware", "build.py"))
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(["git", "init", "--quiet", temp], check=True)
            work = os.path.join(temp, "inner", "sdk-work")
            shutil.copytree(self.folder, work)
            build.apply_patch(work)
            with open(os.path.join(work, "apps/hid/board/bd19/board_config.h"), encoding="utf-8", errors="replace") as f:
                self.assertIn("CONFIG_BOARD_AC632N_MACROPAD", f.read())
            with open(os.path.join(work, "apps/hid/board/bd19/Makefile"), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("audio_digital_vol.c", text)
            self.assertNotIn("liba/btstack.a", text)
            self.assertNotIn("liba/btctrler.a", text)
            self.assertIn("bt_stub.c", text)

    def test_the_patch_applies_to_a_copy(self):
        import shutil, subprocess
        with tempfile.TemporaryDirectory() as temp:
            work = os.path.join(temp, "sdk")
            shutil.copytree(self.folder, work)
            done = subprocess.run(["git", "apply", "--whitespace=nowarn", os.path.join(ROOT, "firmware", "sdk.patch")],
                                  cwd=work, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)


class Status(unittest.TestCase):
    def test_an_empty_folder_has_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual([ready for _name, _link, ready in fwtools.status(folder)], [False] * 2)
        self.assertIsInstance(fw.tools_ready(), bool)


class Documentation(unittest.TestCase):
    def test_the_readme_names_every_source(self):
        with open(os.path.join(ROOT, "firmware", "README.md"), encoding="utf-8") as f:
            readme = f.read()
        for item in fwtools.ARCHIVES:
            self.assertIn(item.page, readme)


if __name__ == "__main__":
    unittest.main()
