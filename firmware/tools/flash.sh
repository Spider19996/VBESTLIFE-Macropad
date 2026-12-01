#!/bin/bash
# Back up, install and restore the macropad's flash (JieLi AC632N, 512 KiB). USE AT YOUR OWN RISK.
#
#   bash flash.sh backup                only READS: the whole flash, twice, into backups/
#   bash flash.sh install IMAGE         writes the custom firmware (refused without a usable backup
#                                        or if the image is made for another key than the chip has)
#   bash flash.sh restore BACKUP        writes a backup of the manufacturer's firmware back
#   bash flash.sh key                   only READS: the key burnt into the chip and the key in its flash
# No root needed: ./install.sh installs a udev rule that lets the logged-in user open the macropad's boot loader.
# Without that rule, run it with sudo.
#
# Write order: first the first sector is erased (from then on an interrupted chip starts its ROM boot loader
# by itself), then everything behind it is written, the first sector last. Everything is read back and compared.
#
# Needs only Python 3 (nothing to download). Environment: PYTHON, BACKUPS (default backups/), BOOTLOADER
# (path of bootloader.py), IGNORE_KEY.
set -euo pipefail
HERE="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
FW="$(dirname "$HERE")"
PYTHON="${PYTHON:-python3}"
BACKUPS="${BACKUPS:-$FW/backups}"
SIZE=0x80000

die() { echo "$*" >&2; exit 1; }
tool() { local name=$1; shift; "$PYTHON" -B "$HERE/$name" "$@"; }
usable() { tool check_backup.py "$@"; }     # prints the usable manufacturer backups; fails if there is none

MODE="${1:-}"
case "$MODE" in backup|key) ;; install|restore) [ -f "${2:-}" ] || die "File missing: ${2:-?}" ;;
    *) sed -n '2,15p' "$0"; exit 2 ;; esac
[ -n "${2:-}" ] && FILE="$(realpath "$2")"

mkdir -p "$BACKUPS"
WORK="$(mktemp -d)"
finish() {
    rm -rf "$WORK"
    [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ] && chown -R "$SUDO_USER:" "$BACKUPS" || true
}
trap finish EXIT

# checks that need no device come first
if [ "$MODE" = restore ]; then
    usable "$FILE" >/dev/null || die "Not a usable backup of the manufacturer's firmware."
fi
if [ "$MODE" = install ]; then
    LEN=$(stat -c %s "$FILE")
    [ $((LEN % 4096)) = 0 ] && [ "$LEN" -le $((SIZE)) ] && [ "$LEN" -ge 8192 ] || die "Unexpected image size $LEN"
    shopt -s nullglob
    FOUND=("$BACKUPS"/*.bin)
    shopt -u nullglob
    [ ${#FOUND[@]} -gt 0 ] && usable "${FOUND[@]}" >/dev/null 2>&1 || die \
"LOCKED: there is no usable backup of the manufacturer's firmware in $BACKUPS - you could not go back.
First run: bash flash.sh backup (while the manufacturer's firmware is still on the macropad)."
fi

# bootloader.py runs as the user, not as root (BOOTLOADER: the program passes the one of the project folder)
BOOT="${BOOTLOADER:-$HERE/bootloader.py}"
[ -f "$BOOT" ] || die "bootloader.py not found: $BOOT"
if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
    SG="$(sudo -u "$SUDO_USER" "$PYTHON" -B "$BOOT")" || die "Boot loader not found."
else
    SG="$("$PYTHON" -B "$BOOT")" || die "Boot loader not found."
fi
case "$SG" in /dev/sg[0-9]*) ;; *) die "Unexpected boot loader device: $SG" ;; esac
[ -r "$SG" ] && [ -w "$SG" ] || die "No access to $SG. Run ./install.sh once (it installs the udev rule that allows it) and plug the macropad in again, or run this with sudo."
echo "Boot loader: $SG"
jl() { (cd "$WORK" && "$PYTHON" -B "$HERE/jlflash.py" "$SG" "$@"); }

read_chip() {       # $1 = how many bytes of the flash to read into chip.bin; also learns the key burnt into the chip
    jl "key" "read 0 $1 chip.bin" >"$WORK/jl.out" 2>&1 || true
    CHIPKEY="$(tr '\r' '\n' < "$WORK/jl.out" | sed -n 's/^Chip key: //p' | tail -1)"
    [ -n "$CHIPKEY" ] && echo "Chip key (burnt into the chip): $CHIPKEY"
    return 0
}

same_key() {        # $1 = what the chip holds, $2 = image: never write an image made for another chip's key
    local chip new from
    new="$(tool chip_header.py key "$2" 2>/dev/null)" || die "The image has no valid flash header: nothing was written."
    chip="${CHIPKEY:-}"; from="burnt into the chip"
    if [ -z "$chip" ]; then             # the chip did not tell: use what its flash holds
        chip="$(tool chip_header.py key "$1" 2>/dev/null)" || {
            echo "The key of the chip cannot be read and its flash has no valid header: the key cannot be compared."; return 0; }
        from="in the flash"
    fi
    if [ "$chip" != "$new" ]; then
        jl "reset" >/dev/null 2>&1 || true          # nothing is written: let the macropad start again
        [ "${IGNORE_KEY:-}" = 1 ] && { echo "WARNING: the chip has key $chip ($from), the image has $new: written anyway (IGNORE_KEY=1)."; return 0; }
        die "WRONG CHIP KEY: the chip has key $chip ($from), the image is made for $new. Nothing was written. Build again with the backup of THIS macropad (or run with IGNORE_KEY=1 if you are sure)."
    fi
    echo "Chip key $chip: the image fits this chip."
}

write_image() {     # $1 = image, may be shorter than the flash: the rest stays as it is
    head -c 4096 "$1" > "$WORK/head.bin"
    tail -c +4097 "$1" > "$WORK/rest.bin"
    local len; len=$(stat -c %s "$1")
    jl "erase 0 0x1000" "write 0x1000 rest.bin" "write 0 head.bin" "read 0 $(printf '0x%X' "$len") after.bin" \
       "reset" || true
    cmp -s "$1" "$WORK/after.bin" || die "VERIFY FAILED. Do not unplug; run the command again."
}

case "$MODE" in
key)
    jl "key" "read 0 0x2000 head.bin" "reset" || true
    IN_FLASH="$(tool chip_header.py key "$WORK/head.bin" 2>/dev/null)" || IN_FLASH="(no valid header)"
    echo "Key in the flash: $IN_FLASH"
    ;;
backup)
    jl "read 0 $SIZE a.bin" "read 0 $SIZE b.bin" "reset" || true
    [ "$(stat -c %s "$WORK/a.bin" 2>/dev/null)" = $((SIZE)) ] || die "Reading failed."
    cmp -s "$WORK/a.bin" "$WORK/b.bin" || die "The two readings differ - nothing saved."
    if usable "$WORK/a.bin" >/dev/null; then KIND=manufacturer; else KIND=other; fi
    OUT="$BACKUPS/$KIND-$(date +%Y%m%d-%H%M%S).bin"
    cp -n "$WORK/a.bin" "$OUT"
    sha256sum "$OUT"
    [ $KIND = manufacturer ] && echo "BACKUP OK. Keep a copy somewhere safe, and do not publish it." \
        || echo "Saved, but this is NOT a usable backup of the manufacturer's firmware."
    ;;
install)
    cp "$FILE" "$WORK/image.bin"
    read_chip "$SIZE"
    same_key "$WORK/chip.bin" "$FILE"
    if [ "${SETTINGS:-keep}" = keep ] && AT="$(tool settings_area.py "$WORK/chip.bin" "$WORK/image.bin")"; then
        head -c $((AT)) "$FILE" > "$WORK/image.bin"
        echo "Your settings are kept (nothing is written from $AT on)."
    else
        echo "The settings are reset."
    fi
    write_image "$WORK/image.bin"
    echo "INSTALLED and verified."
    ;;
restore)
    read_chip 0x2000
    same_key "$WORK/chip.bin" "$FILE"
    write_image "$FILE"
    echo "RESTORED and verified."
    ;;
esac
