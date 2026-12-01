#!/bin/bash
# Copy the scripts that run as root when flashing to /usr/local/lib/vbestlife-macropad (only root can change them).
# Run it once, and again after the files in firmware/tools or firmware/vendor changed:
#   sudo bash firmware/tools/install_privileged.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Please run with sudo." >&2; exit 1; }
exec python3 -B "$(dirname "$(realpath "$0")")/privileged.py" install
