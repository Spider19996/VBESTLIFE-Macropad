"""The layers may only use the layers below them."""
import ast, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

ROOT = os.path.join(os.path.dirname(__file__), "..", "vbmacropad")
# layer -> layers it may import (besides itself and the helpers i18n, log, paths)
ALLOWED = {"core": set(), "device": {"core"}, "storage": {"core"}, "homeassistant": {"core", "storage", "device"},
           "desktop": {"core", "storage", "device", "homeassistant"},
           "services": {"core", "storage", "device", "homeassistant", "desktop"},
           "gui": {"core", "storage", "device", "desktop", "homeassistant", "services"}}
HELPERS = {"i18n", "log", "paths"}


def imported_layers(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not node.level, f"{path}: use absolute imports"
            parts = (node.module or "").split(".")
            if parts[0] == "vbmacropad":
                yield from ([parts[1]] if len(parts) > 1 else [a.name for a in node.names])


class Layers(unittest.TestCase):
    def test_each_layer_only_looks_down(self):
        wrong = []
        for layer, allowed in ALLOWED.items():
            for folder, _dirs, files in os.walk(os.path.join(ROOT, layer)):
                for name in files:
                    if name.endswith(".py"):
                        path = os.path.join(folder, name)
                        wrong += [f"{os.path.relpath(path, ROOT)} -> {other}" for other in imported_layers(path)
                                  if other not in allowed | HELPERS | {layer}]
        self.assertEqual(wrong, [])

    def test_only_the_window_needs_qt_widgets(self):
        for layer in ("core", "device", "storage", "homeassistant", "services"):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, layer)):
                for name in files:
                    if name.endswith(".py"):
                        with open(os.path.join(folder, name), encoding="utf-8") as f:
                            self.assertNotIn("PyQt6", f.read(), name)


if __name__ == "__main__":
    unittest.main()
