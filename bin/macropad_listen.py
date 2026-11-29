#!/usr/bin/env python3
"""Background service for Home Assistant; `remove` is used by install.sh."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from vbmacropad.services.ha_service import main  # noqa: E402

if __name__ == "__main__":
    main()
