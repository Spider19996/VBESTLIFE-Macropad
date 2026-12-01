#!/bin/sh
# VBESTLIFE macropad for Linux - installer. Run it with:  ./install.sh
# Remove again with:                                     ./install.sh --uninstall
set -e
cd "$(dirname "$0")"
APPDIR=$(pwd)
RULE=/etc/udev/rules.d/70-vbestlife-macropad.rules
ICON="$HOME/.local/share/icons/hicolor/scalable/apps/vbestlife-macropad.svg"
DESKTOP="$HOME/.local/share/applications/vbestlife-macropad.desktop"

say() { printf '\n==> %s\n' "$1"; }
as_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi; }

if [ "$1" = "--uninstall" ]; then
    say "Removing the macropad tool (your backups in ~/.local/share/vbestlife-macropad stay)"
    command -v systemctl >/dev/null 2>&1 && python3 -B bin/macropad_listen.py remove || true
    command -v kbuildsycoca6 >/dev/null 2>&1 && python3 -B bin/macropad_kde.py remove || true
    rm -f "$ICON" "$DESKTOP" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/vbestlife-macropad.desktop"
    [ -f "$RULE" ] && as_root rm -f "$RULE" && as_root udevadm control --reload-rules
    [ -d /usr/local/lib/vbestlife-macropad ] && as_root rm -rf /usr/local/lib/vbestlife-macropad || true
    echo "Done. You can delete this folder now."
    exit 0
fi

say "1/4  Checking Python"
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is missing. Please install it with your package manager and run this again."
    exit 1
fi

say "2/4  Checking PyQt6 (the window toolkit)"
if ! python3 -c "import PyQt6.QtWidgets" >/dev/null 2>&1; then
    echo "PyQt6 is missing, installing it (your password may be asked)."
    if command -v apt >/dev/null 2>&1; then as_root apt install -y python3-pyqt6
    elif command -v dnf >/dev/null 2>&1; then as_root dnf install -y python3-pyqt6
    elif command -v pacman >/dev/null 2>&1; then as_root pacman -S --needed --noconfirm python-pyqt6
    elif command -v zypper >/dev/null 2>&1; then as_root zypper install -y python3-qt6
    else
        echo "Could not detect your package manager. Please install PyQt6 for Python 3 and run this again."
        exit 1
    fi
fi

say "3/4  Allowing your user to talk to the macropad, also while it is flashed (your password is asked once)"
as_root cp packaging/70-vbestlife-macropad.rules "$RULE"
as_root udevadm control --reload-rules
as_root udevadm trigger --action=add --subsystem-match=hidraw
as_root udevadm trigger --action=add --subsystem-match=scsi_generic

say "4/4  Adding the macropad tool to your application menu"
mkdir -p "$(dirname "$ICON")" "$(dirname "$DESKTOP")"
cp packaging/vbestlife-macropad.svg "$ICON"
sed "s|@APPDIR@|$APPDIR|" packaging/vbestlife-macropad.desktop > "$DESKTOP"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

# an earlier version copied the flash scripts to a root-owned place; flashing needs no root any more
[ -d /usr/local/lib/vbestlife-macropad ] && as_root rm -rf /usr/local/lib/vbestlife-macropad || true

say "Done!"
echo "Start 'Macropad' from your application menu (or run: python3 bin/macropad_gui.py)."
echo "If the program does not find the macropad, unplug it and plug it in again."
echo "Do not move or delete this folder - the menu entry points to it."
