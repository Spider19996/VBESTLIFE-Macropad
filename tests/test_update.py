"""The updater: version comparison and copying the ZIP over the folder."""
import io, os, sys, tempfile, unittest, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

from vbmacropad.services import update  # noqa: E402


def archive(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, text in files.items():
            z.writestr("project-main/" + name, text)
    return data.getvalue()


class Update(unittest.TestCase):
    def test_versions_compare_as_numbers(self):
        self.assertTrue(update.newer("1.10.0", "1.9.0"))
        self.assertFalse(update.newer("1.0.0", "1.0.0"))
        self.assertEqual(update.parse_version('X = 1\nVERSION = "2.3.4"\n'), "2.3.4")

    def test_zip_overwrites_and_keeps_other_files(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "own.txt"), "w") as f:
                f.write("mine")
            update.unpack(archive({update.VERSION_FILE: "new", "own2.txt": "x"}), root)
            with open(os.path.join(root, update.VERSION_FILE)) as f:
                self.assertEqual(f.read(), "new")
            self.assertTrue(os.path.exists(os.path.join(root, "own.txt")))

    def test_bad_zip_changes_nothing(self):
        for files in ({"readme": "x"}, {update.VERSION_FILE: "new", "../evil": "x"}):
            with tempfile.TemporaryDirectory() as root:
                with self.assertRaises(RuntimeError):
                    update.unpack(archive(files), root)
                self.assertEqual(os.listdir(root), [])


if __name__ == "__main__":
    unittest.main()
