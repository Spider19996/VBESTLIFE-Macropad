#!/bin/bash
# Back up, install and restore the macropad's flash (JieLi AC632N, 512 KiB). USE AT YOUR OWN RISK.
#
#   sudo bash flash.sh backup           only READS: the whole flash, twice, into backups/
#   sudo bash flash.sh install IMAGE    writes the custom firmware (refused without a usable backup)
#   sudo bash flash.sh restore BACKUP   writes a backup of the manufacturer's firmware back
#
# Write order: first the first sector is erased (from then on an interrupted chip starts its ROM boot loader
# by itself), then everything behind it is written, the first sector last. Everything is read back and compared.
#
# Environment: JL_UBOOT_TOOL, JL_MISCTOOLS, PYTHON, BACKUPS (defaults below external/ and backups/)
set -euo pipefail
HERE="$(cd "$(dirname "$(realpath "$0")")" && pwd)"
FW="$(dirname "$HERE")"
UBOOT="${JL_UBOOT_TOOL:-$FW/external/jl-uboot-tool}"
export JL_MISCTOOLS="${JL_MISCTOOLS:-$FW/external/jl-misctools}"
PYTHON="${PYTHON:-$FW/external/venv/bin/python}"
[ -x "$PYTHON" ] || PYTHON=python3
BACKUPS="${BACKUPS:-$FW/backups}"
SIZE=0x80000

die() { echo "$*" >&2; exit 1; }
tool() { local name=$1; shift; "$PYTHON" -B "$HERE/$name" "$@"; }
usable() { tool check_backup.py "$@"; }     # prints the usable manufacturer backups; fails if there is none

MODE="${1:-}"
case "$MODE" in backup) ;; install|restore) [ -f "${2:-}" ] || die "File missing: ${2:-?}" ;;
    *) sed -n '2,11p' "$0"; exit 2 ;; esac
[ "$(id -u)" = 0 ] || die "Please run with sudo."
[ -f "$UBOOT/jluboottool.py" ] || die "jl-uboot-tool not found in $UBOOT"
[ -n "${2:-}" ] && FILE="$(realpath "$2")"

mkdir -p "$BACKUPS"
WORK="$(mktemp -d)"
finish() {
    rm -rf "$WORK"
    [ -n "${SUDO_USER:-}" ] && chown -R "$SUDO_USER:" "$BACKUPS" || true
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
First run: sudo bash flash.sh backup (while the manufacturer's firmware is still on the macropad)."
fi

SG="$(sudo -u "${SUDO_USER:-root}" "$PYTHON" -B "$HERE/bootloader.py")" || die "Boot loader not found."
echo "Boot loader: $SG"
jl() { (cd "$WORK" && "$PYTHON" -B "$UBOOT/jluboottool.py" --device "$SG" "$@"); }

write_image() {     # $1 = image, may be shorter than the flash: the rest stays as it is
    head -c 4096 "$1" > "$WORK/head.bin"
    tail -c +4097 "$1" > "$WORK/rest.bin"
    local len; len=$(stat -c %s "$1")
    jl "erase 0 0x1000" "write 0x1000 rest.bin" "write 0 head.bin" "read 0 $(printf '0x%X' "$len") after.bin" \
       "reset" || true
    cmp -s "$1" "$WORK/after.bin" || die "VERIFY FAILED. Do not unplug; run the command again."
}

case "$MODE" in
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
    jl "read 0 $SIZE chip.bin" || true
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
    write_image "$FILE"
    echo "RESTORED and verified."
    ;;
esac
