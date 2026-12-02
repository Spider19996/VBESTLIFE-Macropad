# Custom firmware for the VBESTLIFE macropad

Own firmware for the macropad (chip JieLi AC632N / BD19), built with the chip maker's public SDK (without its Bluetooth
libraries: the firmware does not use them; [`nobt/bt_stub.c`](nobt/bt_stub.c) replaces the few functions still called). Same protocol as
the factory firmware, plus 9 layers, gestures (hold, double click, two keys), knob functions, long macros, more
lighting effects and the layer LEDs (shown while the layer key is held). Protocol: [docs/PROTOCOL.md](../docs/PROTOCOL.md).

**Use at your own risk.** Flashing replaces the factory firmware. No firmware images are provided (the chip maker's libraries in `vendor/sdk` are, see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)). USB only, no Bluetooth.

## In the program

Run `./install.sh` first. It gives your user access to the macropad, also while it is flashed: while the chip is in
its boot loader it shows up as a SCSI device of the vendor "BD19", and the installed udev rule lets the logged-in
user open exactly that, no other device. So flashing needs **no root and no password**. Unplug and plug in the
macropad once after installing. Then open the tab **Firmware** and go from top to bottom: back up the factory
firmware, get the toolchain, build, flash. The rest of this page is the same by hand (without the rule, put `sudo`
in front of `flash.sh`).

## What you need

Linux and Python 3. For the steps below that is all you need to back up, flash and restore; the code for it is
included: [`vendor/jl`](vendor/jl/README.md) by [kagaimiq](https://github.com/kagaimiq) (MIT) and the files of the
chip maker's [SDK](https://github.com/Jieli-Tech/fw-AC63_BT_SDK) in [`vendor/sdk`](vendor/sdk/README.md) (Apache 2.0;
individual files have notices of their own, listed there).

**To build** you also need `git`, `make` and the chip maker's toolchain, which is not part of this project (no license
that allows passing it on). One command puts it into `firmware/external/` (ignored by git) and checks the checksums:

```bash
python3 firmware/get_tools.py
```

| What | Source |
|---|---|
| Toolchain ([tested file](https://jl-update.oss-cn-shenzhen.aliyuncs.com/jieli-linux-toolchains-20260730.1.tar.xz)) | <https://pkgman.jieliapp.com/s/linux-toolchain> |
| Post-build tools ([tested file](https://jl-update.oss-cn-shenzhen.aliyuncs.com/jieli-linux-post-build-tools-20260923.1.tar.xz)) | <https://pkgman.jieliapp.com/s/linux-postbuild> |

If a download no longer works, give the file you have with `--toolchain-file` / `--postbuild-file`; only exactly
the tested file is accepted.

## Steps

```bash
bash firmware/tools/flash.sh backup                                          # 1. back up the factory firmware
python3 firmware/build.py --backup firmware/backups/manufacturer-DATE.bin   # 2. build
bash firmware/tools/flash.sh install firmware/build/macropad.bin             # 3. install
```

1. **Backup first.** The factory firmware cannot be downloaded anywhere; without the backup the script refuses
   to install. Keep the file private (it contains the manufacturer's software). Also back up your keys in the program.
2. The build takes the chip key from your backup and writes `firmware/build/macropad.bin`, plus `macropad.info`
   (version and checksum of that image).
3. Writes, reads back, restarts. flash.sh keeps your settings only if the new image leaves the settings area where it is; otherwise they are reset. The program (tab *Firmware*) therefore saves them before flashing and writes them back afterwards. After the factory firmware all keys start unassigned.

**Version numbers:** [`VERSION`](VERSION) holds two numbers. `release` is the firmware version shown in the
program (firmware 2, 3, …); raise it for a published update. `build` is an internal counter that goes up with
every change of the firmware; the program uses it to know what the firmware can do, so it never goes back.

Back to the factory firmware: `bash firmware/tools/flash.sh restore firmware/backups/manufacturer-DATE.bin`

**Wrong chip key:** the image is encrypted for the key of the chip (it comes from your backup). `flash.sh` asks the
chip for the key burnt into it and refuses an image made for another one (`bash firmware/tools/flash.sh key` shows
it). Only if the chip does not answer, the key in the flash header is used. `IGNORE_KEY=1` writes anyway.

**If the macropad does not start:** hold key 1 (top left) while plugging in, then run `install` or `restore` again.
If you use other tools for this chip: never use `burnchipkey`, it cannot be undone.

## Files

`src/` firmware, `board/` board configuration, `sdk.patch` changes to SDK files (applied to a copy), `tools/` backup and flash, `vendor/` third-party code,
`tests/` gesture engine on the PC (`python3 firmware/tests/run.py`). Comments in the sources are in
English; the SDK-derived files in `board/` and `sdk.patch` keep their original comments.

## License

This folder is under the project [license](../LICENSE). `sdk.patch` and `board/` derive from the SDK and stay under
the Apache License 2.0 ([copy](board/LICENSE-APACHE-2.0)). The SDK links closed libraries of the chip maker:
check their terms before passing on built images.
