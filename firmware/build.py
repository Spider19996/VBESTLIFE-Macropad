#!/usr/bin/env python3
"""Build the custom firmware and make an image for YOUR chip. Writes nothing to the device.

  python3 build.py --backup backups/manufacturer-....bin
  python3 build.py --chip-key 0x1234 --out build/macropad.bin

The image has to be encrypted for the key of the chip it is written to. Every chip can have its own, so it is
read from the backup of your macropad (see README.md). The SDK files are in vendor/sdk; they are copied to
external/sdk-work and changed there (sdk.patch), vendor/sdk itself stays as it is. The toolchain is a download:
--toolchain (or JL_TOOLCHAIN), default below external/.
"""
import argparse
import hashlib
import os
import resource
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SDK_SOURCE = os.path.join(HERE, "vendor", "sdk")
BOARD_FILES = ("board_ac632n_macropad.c", "board_ac632n_macropad_cfg.h",
               "board_ac632n_macropad_global_build_cfg.h")
IMAGE_END = 0x3E000                         # behind this the chip keeps data of its own: never part of an image


def run(*command, **options):
    return subprocess.run([str(x) for x in command], check=True, **options)


def link(target, place):
    """`place` in the SDK becomes a link to our file or folder."""
    if os.path.islink(place):
        if os.path.realpath(place) == os.path.realpath(target):
            return
        os.remove(place)
    elif os.path.exists(place):
        sys.exit(f"{place} exists and is not a link - please move it away.")
    os.makedirs(os.path.dirname(place), exist_ok=True)      # the SDK files may not have this folder any more
    os.symlink(target, place)


def apply_patch(work):
    """sdk.patch onto the copy. The copy gets a repository of its own first: inside another repository (this
    project) git apply silently skips every path that is not below the repository's top folder."""
    run("git", "init", "--quiet", work)
    done = subprocess.run(["git", "apply", "--whitespace=nowarn", os.path.join(HERE, "sdk.patch")], cwd=work,
                          capture_output=True, text=True)
    with open(os.path.join(work, "apps/hid/board/bd19/board_config.h"), encoding="utf-8", errors="replace") as f:
        patched = "CONFIG_BOARD_AC632N_MACROPAD" in f.read()
    if done.returncode or not patched:                  # judge by the result, not by the exit code
        sys.exit("sdk.patch could not be applied:\n" + done.stderr[-2000:])
    shutil.rmtree(os.path.join(work, ".git"))


def prepare(work):
    """A fresh copy of the SDK files, with our changes applied and our sources linked in."""
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(SDK_SOURCE, work)
    apply_patch(work)
    link(os.path.join(HERE, "src"), os.path.join(work, "apps/hid/examples/macropad"))
    for name in BOARD_FILES:
        link(os.path.join(HERE, "board", name), os.path.join(work, "apps/hid/board/bd19", name))
    shutil.copy(os.path.join(HERE, "nobt", "bt_stub.c"), os.path.join(work, "apps/hid/modules/bt_stub.c"))


def main():
    external = os.path.join(HERE, "external")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    key = parser.add_mutually_exclusive_group(required=True)
    key.add_argument("--backup", help="dump of your macropad; the chip key is read from it")
    key.add_argument("--chip-key", type=lambda x: int(x, 0))
    parser.add_argument("--out", default=os.path.join(HERE, "build", "macropad.bin"))
    parser.add_argument("--toolchain", default=os.environ.get("JL_TOOLCHAIN") or os.path.join(external, "toolchain"))
    args = parser.parse_args()
    sdk, chain = os.path.join(external, "sdk-work"), os.path.abspath(args.toolchain)
    sys.path.insert(0, os.path.join(HERE, "tools"))
    import chip_header
    chip_key = args.chip_key
    if args.backup:
        with open(args.backup, "rb") as f:
            found = chip_header.check(f.read())
        if not chip_header.ok(found):
            sys.exit("No valid flash header in the backup.")
        chip_key = int(found["key"], 16)

    compiler = os.path.join(chain, "jieli", "q32s", "bin")
    prepare(sdk)
    with open(os.path.join(HERE, "VERSION"), encoding="utf-8") as f:
        numbers = dict(line.split() for line in f if line.strip())
    release, build = int(numbers["release"]), int(numbers["build"])   # shown to people / internal counter
    with open(os.path.join(HERE, "src", "macropad_version.h"), "w", encoding="utf-8") as f:
        f.write("/* written by build.py from the file VERSION */\n"
                f"#define MP_RELEASE {release}\n#define MP_BUILD {build}\n")

    out = os.path.abspath(args.out)
    info = os.path.splitext(out)[0] + ".info"
    if os.path.exists(info):
        os.remove(info)                     # it describes the old image
    work = os.path.splitext(out)[0] + ".work"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    tools = os.path.join(sdk, "cpu/bd19/tools")
    elf = os.path.join(tools, "sdk.elf")
    if os.path.exists(elf):
        os.remove(elf)                      # never continue with an old result
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(8192, hard), hard))       # the linker opens many files
    # always build everything: old results remember full paths (a moved folder would not build any more)
    shutil.rmtree(os.path.join(sdk, "apps/hid/board/bd19/objs"), ignore_errors=True)
    log = os.path.join(work, "make.log")
    with open(log, "w") as f:               # the SDK's Makefile fails after linking: judge by the result
        subprocess.run(["make", "-C", os.path.join(sdk, "apps/hid/board/bd19"), f"-j{os.cpu_count()}",
                        f"TOOL_DIR={compiler}"], stdout=f, stderr=subprocess.STDOUT)
    with open(log, errors="replace") as f:
        errors = [line for line in f if "error:" in line]
    if errors or not os.path.exists(elf):
        sys.exit("The build failed, see " + log + "\n" + "".join(errors[:10]))

    program = b""
    for section in ("text", "data", "data_code"):
        part = os.path.join(work, section + ".bin")
        run(os.path.join(compiler, "objcopy"), "-O", "binary", "-j", "." + section, elf, part)
        with open(part, "rb") as f:
            program += f.read()
    with open(os.path.join(work, "app.bin"), "wb") as f:
        f.write(program)
    for name in ("isd_config.ini", "uboot.boot", "cfg_tool.bin", "p11_code.bin", "bd19loader.bin", "tone.cfg",
                 "script.ver", "ota.bin"):
        shutil.copy(os.path.join(tools, name), work)
    packed = subprocess.run(
        [os.path.join(chain, "post-build", "isd_download"), "isd_config.ini", "-tonorflash", "-dev", "bd19",
         "-boot", "0x2000", "-div8", "-wait", "300", "-uboot", "uboot.boot", "-app", "app.bin", "cfg_tool.bin",
         "-res", "p11_code.bin", "-uboot_compress"], cwd=work, capture_output=True, text=True, errors="replace")
    if not os.path.exists(os.path.join(work, "jl_isd.bin")):    # it always "fails" without a device
        sys.exit("isd_download made no image:\n" + packed.stdout[-2000:])
    sizes = [line.split(":")[1].split()[0] for line in packed.stdout.splitlines() if "FLASH_BIN_SIZE" in line]
    end = int(sizes[-1], 16) if sizes else 0
    if end % 0x1000 or not 0x16000 <= end <= 0x24000:
        sys.exit(f"Unexpected size {end:#x}")

    run(sys.executable, "-B", os.path.join(chip_header.VENDOR, "recrypt.py"), "jl_isd.bin", "recrypted.bin", "0xFFFF",
        hex(chip_key), "0x2000", hex(end), cwd=work, stdout=subprocess.DEVNULL)
    with open(os.path.join(work, "recrypted.bin"), "rb") as f:
        image = chip_header.set_key(f.read(), chip_key)
    if len(image) != end:
        sys.exit("Unexpected image length")
    image += b"\xff" * (IMAGE_END - end)

    import check_backup
    verify = os.path.join(work, "verify")
    os.makedirs(verify)
    _, unpacked = check_backup.unpack(image, verify)
    with open(unpacked, "rb") as f:
        if f.read() != program:
            sys.exit("The program inside the image differs from the build.")
    with open(out, "wb") as f:
        f.write(image)
    digest = hashlib.sha256(image).hexdigest()
    with open(info, "w", encoding="utf-8") as f:       # what is inside the image, whatever VERSION says later
        f.write(f"release {release}\nbuild {build}\nsha256 {digest}\n")
    print(f"Firmware {release} (build {build}): {out}")
    print("sha256", digest)


if __name__ == "__main__":
    main()
