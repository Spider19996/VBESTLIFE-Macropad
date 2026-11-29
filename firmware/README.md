# Custom firmware for the VBESTLIFE macropad

Own firmware for the macropad (chip JieLi AC632N / BD19), built with the chip maker's public SDK. Same protocol as
the factory firmware, plus 9 layers, gestures (hold, double click, two keys), knob functions, long macros, more
lighting effects and the layer LEDs (shown while the layer key is held). Protocol: [docs/PROTOCOL.md](../docs/PROTOCOL.md).

**Use at your own risk.** Flashing replaces the factory firmware. No binaries are provided. USB only, no Bluetooth.

## What you need

Linux, Python 3, `git`, `make`, and below `firmware/external/` (ignored by git):

| Folder | What |
|---|---|
| `fw-AC63_BT_SDK/` | [the SDK](https://github.com/Jieli-Tech/fw-AC63_BT_SDK), `git checkout 62bf8355` |
| `toolchain/` | [toolchain](https://pkgman.jieliapp.com/s/linux-toolchain) and [post-build tools](https://pkgman.jieliapp.com/s/linux-postbuild) of the chip maker |
| `jl-misctools/`, `jl-uboot-tool/` | [jl-misctools](https://github.com/kagaimiq/jl-misctools), [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) by kagaimiq |
| `venv/` | `python3 -m venv venv && venv/bin/pip install crcmod pyyaml pycryptodomex tqdm` |

## Steps

```bash
sudo bash firmware/tools/flash.sh backup                                          # 1. back up the factory firmware
firmware/external/venv/bin/python firmware/build.py --backup firmware/backups/manufacturer-DATE.bin   # 2. build
sudo bash firmware/tools/flash.sh install firmware/build/macropad.bin             # 3. install
```

1. **Backup first.** The factory firmware cannot be downloaded anywhere; without the backup the script refuses
   to install. Keep the file private (it contains the manufacturer's software). Also back up your keys in the program.
2. The build takes the chip key from your backup and writes `firmware/build/macropad.bin`.
3. Writes, reads back, restarts. Settings are kept on updates; after the factory firmware all keys start unassigned.

**Version numbers:** [`VERSION`](VERSION) holds two numbers. `release` is the firmware version shown in the
program (firmware 2, 3, …); raise it for a published update. `build` is an internal counter that goes up with
every change of the firmware; the program uses it to know what the firmware can do, so it never goes back.

Back to the factory firmware: `sudo bash firmware/tools/flash.sh restore firmware/backups/manufacturer-DATE.bin`

**If the macropad does not start:** hold key 1 (top left) while plugging in, then run `install` or `restore` again.
Never use `burnchipkey` of jl-uboot-tool, it cannot be undone.

## Files

`src/` firmware, `board/` board configuration, `sdk.patch` changes to SDK files, `tools/` backup and flash,
`tests/` gesture engine on the PC (`python3 firmware/tests/run.py`). Comments in the sources are German.

## Licence

This folder is under the project [licence](../LICENSE). `sdk.patch` and `board/` derive from the SDK and stay under
the Apache License 2.0 ([copy](board/LICENSE-APACHE-2.0)). The SDK links closed libraries of the chip maker:
check their terms before passing on built images.
