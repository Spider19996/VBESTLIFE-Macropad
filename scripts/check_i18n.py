#!/usr/bin/env python3
"""Check that every T("...") text in the tools has an English translation.

Usage: python3 scripts/check_i18n.py   (exit code 1 if texts are missing)
"""
import ast, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["MACROPAD_LANG"] = "en"
from vbmacropad import i18n  # noqa: E402


def texts(path):
    """All string literals passed to T() (implicit concatenation is resolved by the parser)."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "T"
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            yield node.args[0].value


def main():
    missing = set()
    for folder, _, names in os.walk(os.path.join(ROOT, "vbmacropad")):
        for name in sorted(names):
            if name.endswith(".py") and name != "en.py":
                missing |= {t for t in texts(os.path.join(folder, name)) if t not in i18n.EN}
    # texts passed indirectly (tables in the core and the window)
    from vbmacropad import core as c
    indirect = [lbl for _, lbl, _ in c.MEDIA + c.MOUSE_ACTIONS]
    from vbmacropad.desktop import kde as macropad_kde
    indirect += [text for _, text in macropad_kde.OPS + macropad_kde.LAUNCH_KINDS + macropad_kde.STEP_KINDS]
    indirect += list(c.LIGHT_MODE_NAMES)
    from vbmacropad.desktop import events as macropad_events
    indirect += [t for label, tip, _ in macropad_events.EVENTS.values() for t in (label, tip) if t]
    indirect += [label for _, label in c.SPECIAL_KEYS.values()]
    indirect += [group for group, _ in c.MEDIA_GROUPS + c.SHORTCUT_GROUPS]
    indirect += [label for _, items in c.SHORTCUT_GROUPS for label, _ in items]
    indirect += [m[1] for m in c.MICROPHONE] + [m[3] for m in c.MICROPHONE]
    from vbmacropad.gui.widgets import triggers
    indirect += list(triggers.LABELS.values())
    indirect += ["Regler {n} links", "Regler {n} drücken", "Regler {n} rechts"]
    missing |= {t for t in indirect if t not in i18n.EN}
    for t in sorted(missing):
        print("missing:", repr(t))
    print(f"{len(missing)} texts without translation")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
