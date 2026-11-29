#!/usr/bin/env python3
"""Run by KDE for audio and start functions; `remove` is used by install.sh."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from vbmacropad.desktop.kde import main  # noqa: E402

if __name__ == "__main__":
    main()
