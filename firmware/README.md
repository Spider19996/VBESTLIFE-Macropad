# Custom firmware for the VBESTLIFE macropad

An independent firmware for the macropad (chip JieLi AC632N / BD19, USB `514c:8850`), built with the public
SDK of the chip maker. It speaks the same protocol as the factory firmware
(so the keys stay compatible) and adds, among other things, 8 layers, holding / double click / two-key
combinations, knob functions, long macros, more lighting effects and live colours from the PC. See
[docs/PROTOCOL.md](../docs/PROTOCOL.md). Comments in the sources are German.

**Use at your own risk.** Flashing can leave the macropad unusable, and it removes the factory firmware.
No binaries are provided: everyone builds the image for their own chip. USB only, no Bluetooth.

## What you need

- Linux, Python 3, `git`, `make`, and for the program of this repository PyQt6
- the SDK [fw-AC63_BT_SDK](https://github.com/Jieli-Tech/fw-AC63_BT_SDK) at commit
  `62bf8355f27129339580468bcd813aa3b451373f`
- the Linux toolchain and post-build tools from the chip maker
  ([toolchain](https://pkgman.jieliapp.com/s/linux-toolchain),
  [post-build tools](https://pkgman.jieliapp.com/s/linux-postbuild),
  [documentation](https://doc.zh-jieli.com/Tools/zh-cn/dev_tools/dev_env/index.html))
- [jl-misctools](https://github.com/kagaimiq/jl-misctools) and
  [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) by kagaimiq
- the Python packages `crcmod`, `pyyaml`, `pycryptodomex`, `tqdm`

Put them below `firmware/external/` (ignored by git):

```
firmware/external/
  fw-AC63_BT_SDK/                  git clone, then: git checkout 62bf8355
  toolchain/jieli/q32s/bin/...     the unpacked toolchain
  toolchain/post-build/isd_download
  jl-misctools/
  jl-uboot-tool/
  venv/                            python3 -m venv venv && venv/bin/pip install crcmod pyyaml pycryptodomex tqdm
```

## 1. Back up the factory firmware (do this first)

The factory firmware cannot be downloaded anywhere. **Without your own backup there is no way back**, and the
flash script refuses to install anything. With the factory firmware still on the macropad:

```bash
sudo bash firmware/tools/flash.sh backup
```

It only reads: the whole flash twice, compares both, checks the content and saves
`firmware/backups/manufacturer-DATE.bin`. Copy that file to a safe place. It contains the manufacturer's
software: keep it to yourself and never commit or publish it. Back up your key assignment as well
(`python3 bin/macropad.py backup FILE`).

## 2. Build

The flash is encrypted with a key of the chip. The build reads it from your backup:

```bash
firmware/external/venv/bin/python firmware/build.py --backup firmware/backups/manufacturer-DATE.bin
```

On its first run it applies [`sdk.patch`](sdk.patch) to the SDK and links `src/` and `board/` into it. The
result is `firmware/build/macropad.bin`. The version comes from the file [`VERSION`](VERSION).

## 3. Install

```bash
sudo bash firmware/tools/flash.sh install firmware/build/macropad.bin
```

The script switches the macropad into the chip's boot loader, writes, reads everything back, compares and
restarts. The first sector is written last, so an interrupted run leaves a chip that starts its ROM boot loader
by itself: run the command again. When updating from an earlier build the settings are kept if the layout of
the flash is unchanged. After installing from the factory firmware the macropad starts with its defaults;
restore your key backup in the program.

## Going back

```bash
sudo bash firmware/tools/flash.sh restore firmware/backups/manufacturer-DATE.bin
```

## If the macropad does not start

- **Hold key 1** (the first key, top left with the knobs on the right) while plugging in: the custom
  firmware jumps into the boot loader before anything else runs.
- With an empty or half written first sector the chip enters its boot loader by itself.
- Then run `flash.sh install` or `flash.sh restore` again.

Never use the `burnchipkey` command of jl-uboot-tool: it cannot be undone.

## Files and tests

| | |
|---|---|
| `src/` | the firmware: keys and gestures, settings and protocol, extra memory, LEDs, USB |
| `board/` | board configuration, derived from the SDK's AC632N demo board |
| `sdk.patch` | the small changes to existing SDK files (USB IDs and descriptor, app and board selection, boot escape) |
| `tools/` | backup, flash and checks |
| `tests/` | the gesture engine compiled and run on the PC: `python3 firmware/tests/run.py` |

## Licence

The files in this folder are part of this project and under its [licence](../LICENSE). The SDK is under the
Apache License 2.0; `sdk.patch` and the files in `board/` are modifications of SDK files and stay under that
licence ([copy](board/LICENSE-APACHE-2.0)). The SDK links closed libraries of the chip maker: this repository
contains only source code, and you should not pass on built images without checking their terms.
