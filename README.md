# VBESTLIFE Macropad for Linux

An unofficial configuration tool for the **VBESTLIFE macropad** (4×4 keys, 3 knobs, USB `514c:8850`), with a
window (German and English, PyQt6) and a command line. Not affiliated with VBESTLIFE.
The device: [VBESTLIFE macropad on Amazon](https://www.amazon.de/dp/B0GLGPLB7F)

> **Use at your own risk.** The program writes into the macropad. Every write is backed up first and read back
> afterwards, but there is no warranty.

<p align="center">
  <img src="docs/screenshots/keys.png" width="59%" alt="Keys, knobs, gestures and the function list">
  <img src="docs/screenshots/lighting.png" width="39%" alt="Lighting">
</p>
<p align="center">
  <img src="docs/screenshots/layers.png" width="59%" alt="Layers with names, colours and automatic switching">
  <img src="docs/screenshots/gestures.png" width="39%" alt="Gestures, knobs and the extra memory">
</p>
<p align="center">
  <img src="docs/screenshots/firmware.png" width="59%" alt="Firmware tab: back up, get the toolchain, build, flash">
</p>

## Install

1. Download this project (*Code* → *Download ZIP*) and unpack it, or clone it.
2. In a terminal in that folder: `./install.sh` (installs PyQt6, gives your user access to the macropad and
   adds **Macropad** to the menu).
3. Start **Macropad** from the menu. Not found? Unplug the macropad and plug it in again.

The program looks for updates when it starts and every 24 hours (change it under *Info*) and asks before
installing; or use *Info → Check now*.

Keep the folder where it is. Remove everything with `./install.sh --uninstall`.

## Two firmwares

The program works with the manufacturer's firmware, but **most features need the custom firmware** in
[`firmware/`](firmware/README.md) (source code; back up the factory firmware first). The program shows
which one is on the macropad and greys out what is not possible. The custom firmware is built on your PC and
installed in the program's *Firmware* tab, see [`firmware/README.md`](firmware/README.md).

| Manufacturer's firmware | Custom firmware, in addition |
|---|---|
| 3 layers, key combinations, sequences, text, media, mouse | Up to 9 layers, layer functions, assignable layer key |
| 6 lighting effects, a colour per key | More effects with settings, preview, layer LEDs, start animation, LEDs off after a pause |
| Profiles, library, backups, undo, key test | Hold, double click, two keys together, repeat, on/off (the key lights up while it is on), long macros |
| KDE audio and start functions, Home Assistant | Switching layers from the PC or on events, live LEDs from the PC |

## What it can do

- Assign keys and knobs by clicking or dragging from one searchable function list
- Combinations (`Ctrl+C`), sequences with pauses, typed text, media keys, mouse, F13–F24
- Optional snapping per knob: louder/quieter jump to even steps first (43 % → 45 % or 40 %)
- Volume of any audio output or the microphone, start programs, web pages, folders or commands (through a KDE entry
  *Makropad* that the program creates after asking); *Black screen* turns a monitor black
  (OLED): the one with the mouse, a fixed one or all; pressing the key again closes it, and
  the key can light up in its own colour while the screen is black and/or while it is not
- Home Assistant through MQTT: keys and knobs become event entities (`click`, `double_click`, `hold`, `release`),
  the key LEDs become lights. Example automation:
  [one key switches two lights and shows their state](examples/homeassistant_key_toggles_lights.yaml)
- Lighting: an effect per layer, paint key colours, layer colours on the layer LEDs
- Named layers and profiles, macro library, undo/redo, everything is written only with *Apply*
- Tray icon, autostart, log window

## Command line

```bash
python3 bin/macropad_gui.py --demo             # look around without a macropad
python3 bin/macropad.py show 1                 # assignment of layer 1
python3 bin/macropad.py set 1 k1 keys:ctrl+c --apply
python3 bin/macropad.py --help
```

## Safety

- Before every write the old state goes to `~/.local/share/vbestlife-macropad/backups/`; restore in the
  *Backup* tab or with `python3 bin/macropad.py restore FILE --apply`.
- Log: `~/.local/state/vbestlife-macropad/macropad.log`.
- *Info → Changes to the system* lists everything the program has set up on your PC.

## For developers

USB protocol: [docs/PROTOCOL.md](docs/PROTOCOL.md). Code: `bin/` start scripts, `vbmacropad/` the program
(core, device, storage, homeassistant, desktop, services, gui), `firmware/` the custom firmware, `tests/`.
Tests: `python3 -m unittest discover tests` and `python3 scripts/check_i18n.py`.

## Third-party code

Parts of the firmware tooling and of the chip maker's SDK are included with their own licenses, see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

Copyright (C) 2026 Robin Zimmermann

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later
version. This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the
implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the [LICENSE](LICENSE) file for the
full text.
