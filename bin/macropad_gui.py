#!/usr/bin/env python3
"""Graphical configuration tool for the VBESTLIFE macropad (USB 514c:8850, 4x4 keys + 3 knobs).

Start:  python3 bin/macropad_gui.py           (normal)
        python3 bin/macropad_gui.py --demo    (look around without a macropad)
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from vbmacropad.gui.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
