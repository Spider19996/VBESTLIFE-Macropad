"""The flash scripts run as root only from a root-owned copy (no root, no flashing here)."""
import importlib.util, os, shutil, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

from vbmacropad.services import firmware as fw  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location("privileged", os.path.join(ROOT, "firmware", "tools", "privileged.py"))
privileged = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privileged)


class Copy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = os.path.join(temp.name, "lib")
        self.root = os.path.join(temp.name, "firmware")
        shutil.copytree(os.path.join(ROOT, "firmware"), self.root,
                        ignore=shutil.ignore_patterns("external", "build", "backups", "vendor"))
        for path in privileged.files(os.path.join(ROOT, "firmware")):         # only what is needed
            target = os.path.join(self.root, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, "firmware", path), target)

    def test_everything_that_runs_as_root_is_listed_and_present(self):
        files = privileged.files(self.root)
        self.assertIn("tools/flash.sh", files)
        self.assertIn(privileged.LOADER, files)
        self.assertTrue(all(os.path.isfile(os.path.join(self.root, f)) for f in files))
        self.assertNotIn("tools/bootloader.py", files)          # runs as the user, not as root

    def test_not_installed_means_not_ready(self):
        self.assertFalse(privileged.installed(self.dest, self.root))

    def test_a_change_makes_the_copy_out_of_date(self):
        privileged.install(self.dest, self.root)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "firmware", "tools", "flash.sh")))
        with mock.patch("os.stat") as stat:                       # not run as root: pretend root owns the stamp
            real = os.stat
            stat.side_effect = lambda path, *a, **k: type("S", (), {"st_uid": 0})() \
                if str(path).endswith(".digest") or str(path) == self.dest else real(path, *a, **k)
            self.assertTrue(privileged.installed(self.dest, self.root))
            with open(os.path.join(self.root, "tools", "jlflash.py"), "a") as f:
                f.write("\n# changed\n")
            self.assertFalse(privileged.installed(self.dest, self.root))

    def test_a_copy_not_owned_by_root_is_not_trusted(self):
        privileged.install(self.dest, self.root)
        if os.geteuid() != 0:                                      # the files belong to this user here
            self.assertFalse(privileged.installed(self.dest, self.root))


class Command(unittest.TestCase):
    def test_flashing_is_refused_without_the_installed_copy(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(fw.NotInstalled):
                fw.flash_command("install", "/x.bin", dest=empty)

    def test_the_command_starts_the_root_owned_copy_and_names_the_user_side_helpers(self):
        module = mock.Mock(DEST="/usr/local/lib/x", installed=lambda dest: True)
        with mock.patch.object(fw, "privileged", lambda: module):
            command = fw.flash_command("install", "/image.bin")
        self.assertEqual(command[0], "pkexec")
        self.assertIn("/usr/local/lib/x/firmware/tools/flash.sh", command)
        self.assertTrue(any(part.startswith("BACKUPS=") for part in command))
        self.assertTrue(any(part.startswith("BOOTLOADER=") and part.endswith("bootloader.py") for part in command))
        self.assertEqual(command[-2:], ["install", "/image.bin"])


if __name__ == "__main__":
    unittest.main()
