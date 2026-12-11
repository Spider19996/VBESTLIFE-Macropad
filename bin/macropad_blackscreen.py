#!/usr/bin/env python3
"""Black full-screen window on the monitor with the mouse; started again, it closes. Options: --help."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from vbmacropad.gui.blackscreen import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
