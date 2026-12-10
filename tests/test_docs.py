"""Paths named in the README exist."""
import os, re, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

ROOT = os.path.join(os.path.dirname(__file__), "..")


class Readme(unittest.TestCase):
    def test_script_paths_exist(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            found = set(re.findall(r"\b(?:bin|scripts|tests)/\w+\.py", f.read()))
        self.assertTrue(found)
        self.assertEqual([p for p in sorted(found) if not os.path.exists(os.path.join(ROOT, p))], [])

    def test_linked_files_exist(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            links = re.findall(r"\]\((?!https?:)([^)#]+)\)", f.read())
        self.assertEqual([p for p in links if not os.path.exists(os.path.join(ROOT, p))], [])


if __name__ == "__main__":
    unittest.main()
