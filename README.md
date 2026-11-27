# VBESTLIFE Macropad for Linux

An unofficial configuration tool for the **VBESTLIFE macropad** with 4×4 keys and 3 knobs
(USB `514c:8850`), written in Python with PyQt6. Simple KDE-style window (German and English),
plus a command line tool. Not affiliated with VBESTLIFE or the device manufacturer.

The device: [VBESTLIFE macropad on Amazon](https://www.amazon.de/dp/B0GLGPLB7F)

> **Use at your own risk.** The program writes directly into the macropad.
> Every write is preceded by an automatic backup and verified by reading back, but there is no warranty.

<p align="center">
  <img src="docs/screenshots/keys.png" width="59%" alt="Keys, knobs and the function list">
  <img src="docs/screenshots/lighting.png" width="39%" alt="Lighting">
</p>
<p align="center">
  <img src="docs/screenshots/profiles.png" width="59%" alt="Named profiles">
</p>

## Features

- 16 keys and 3 knobs (turn left, press, turn right), 3 layers
- Key combinations (`Ctrl+C`), key sequences, typing text (German or US keyboard layout)
- A pause of its own before every step of a sequence (up to 18 steps), run by the macropad itself
- All functions in one list with a search field; click an entry or drag it onto a key
- Key picker with all keys, including F13–F24 and the numpad
- 68 media, program, browser and system functions; special keys (Undo, Copy, Help, Power, …)
- Mouse clicks, wheel and pointer movement, with Ctrl/Shift/Alt; microphone mute and volume
- Ready-made shortcuts for editing, browser tabs, KDE windows and screenshots
- Macro library: save assignments under a name, reuse them, import / export
- Several actions on one key, run one after another with optional waits
- Home Assistant through MQTT: keys and knobs as triggers for automations
- Named profiles (all layers with lighting), also switchable from the tray icon
- Drag a key or knob onto another to move or swap them (with Ctrl: copy), or onto the function list to clear it
- Copy and paste keys, copy a whole layer, reset a layer to the factory default
- Display can be turned to match the desk (knobs at the back, right, front or left)
- Reads the current assignment from the macropad, shows unwritten changes, writes only what changed
- Backup before every write, restore, export / import
- Key test: shows what a pressed key sends
- Lighting: effect per layer and colour per key: choose a colour, then click or drag over keys to paint
  them (right click picks up a colour); favourites and recently used colours; changes show right after *Apply*
- Compact window; changes are written with *Apply*
- Start programs, web pages, folders or your own commands with a key (KDE)
- Undo / redo (Ctrl+Z, Ctrl+Shift+Z) for changes that are not written yet
- Backups and library files also keep the audio and start functions
- Tray icon, autostart, single instance, crash report
- Log window (filter, copy, verbose mode), info window, adjustable number of backups, choice between several macropads
- Command line: `tools/macropad.py` (read, backup, restore, write with `--apply`)

## Microphone (mute, louder, quieter)

Choose *Volume and audio → Microphone* in the function list:

- **Microphone mute** sends F20. Linux treats it as the *microphone mute* key, so KDE handles it
  without any setup.
- **Mic louder / quieter** are added to KDE automatically: press *Apply* and confirm the entry
  *Makropad* (see below). Nothing has to be assigned by hand.

This changes the system microphone, so it works for every program (also Discord). A program's own
mute button does not change its icon.

## Audio on its own keys (KDE)

*Volume and audio* in the function list: put louder / quieter / mute / make default of any audio output (e.g.
monitor or headset) or the microphone on a key, or a whole knob with one click. After *Apply* the
program asks and then creates **one** KDE entry, *Makropad*, with all of them (shortcuts
Meta+Ctrl+Alt+letter, commands run by `pactl`). KDE runs them; this program does not need to run.
*Louder* stops at 100 %.

*Other output*: choose two outputs; the function always controls the one that is **not** active. Put
the normal *Volume up / down / mute* on your main knob (that always follows the active output) and
*Other output* on a second knob. KDE calls `tools/macropad_kde.py` for it, so keep the folder where
it is. Nothing is written to the macropad when you switch outputs.

Only this entry is changed. Remove it in the settings, or with `./install.sh --uninstall`.

## Start programs, web pages, folders and commands (KDE)

*Start* in the function list: choose a program from the application menu, or enter a web address, a
folder or a command line, and confirm with Enter. They go into the same KDE entry *Makropad*; before
anything is added you see exactly what will be started. Commands from imported backup or library
files are only added after this confirmation too, so read them before you agree.

The program uses Meta+Ctrl+Alt+A…X. Before anything goes into KDE it checks again that none of them
has been taken by another shortcut, and moves its own functions if so. Shortcuts that exist only
inside a program cannot be detected: lock such combinations in *Settings → Lock combinations*.

### Several actions on one key

Choose *Start → Several actions* in the function list and click *Edit actions …*. A key can run up to
10 steps from top to bottom: programs, web pages, folders, commands and waits (0.1 to 30 seconds). A step
that fails does not stop the following ones. All steps are shown in full before they are added to KDE.

## Profiles

The *Profiles* tab stores the complete setup (all 3 layers with lighting) under a name, for example
"Work" and "Games". *Apply to the macropad* writes only what differs; the profile matching the keys on
the device is marked. With the tray icon enabled, profiles can be switched from its menu.

The KDE shortcuts of all saved profiles stay registered, so switching does not change anything in KDE.
They count towards the 24 available combinations. Profiles are switched by you; the program does not
switch them automatically.

## Home Assistant (MQTT)

1. *Settings → Set up MQTT …*: enter the broker that Home Assistant uses, then *Save, test and register keys*.
2. Assign *Start → Home Assistant* to the keys that should report to Home Assistant, apply, and let the
   program set up the KDE entry. A key always reports its own position, also after moving it. They count
   towards the 24 key combinations.
3. The device *Makropad* in Home Assistant then has one event entity per assigned key, such as *Key 1* or
   *Knob 2 left*. Keys that are not assigned (any more) do not appear. Keys of saved profiles stay listed.
4. In Home Assistant create an automation with a *State* trigger on the entity of the key (it changes with
   every event) and check the attribute `event_type`.

### Click, double click, hold and release

Keys and knob presses send these event types:

| `event_type` | when |
|---|---|
| `press` | optional, off by default: the moment the key goes down, before everything else |
| `click` | pressed once, shortly. Sent after the double click time has passed. |
| `double_click` | pressed twice quickly |
| `hold` | held for the hold time (sent while still holding) |
| `release` | when the key is let go; always right after one of the events above |

Every action is `click`, `double_click` or `hold` followed by `release`. `press` is switched on per key with
*Also send "press" when the key goes down* below the function list, for example for "light on while the key
is down" (`press` on, `release` off). The setting belongs to the key position. A short click is only known after the double
click time, so its `release` is sent together with it, not at the moment you let go.

For example, start dimming on `hold` and stop on `release`. Turning a knob only sends `click`. Both times
can be changed in the MQTT dialog; setting the double click time to *off* sends `click` at once.

KDE only reports that a key went down, so while Home Assistant keys are assigned a small systemd user
service (`vbestlife-macropad-ha.service`) reads the key reports of the macropad, and of no other device. It
reacts only to the combinations assigned to Home Assistant. It is removed when no such key is left. A step
inside a key with several actions sends `click` only.

Keys on layers 2 and 3 appear as *Layer 2 Key 1* and so on. Entity names follow the program language at the
time of registration.

For every event the program connects to the broker, sends for example `{"event_type": "click"}` to
`vbestlife_macropad/button_5` (or `knob_1_left`, ...) and disconnects. The PC has to be on with you logged
in. A step of a key with several actions can also use a name of your choice, which becomes its own entity.
Knobs send one message per notch. Topic prefix and discovery prefix can be changed; without discovery, use
an MQTT trigger on the topic of the key. Own names are used in lower case with `_` for spaces and special
characters; names that differ only in such characters count as the same key.

The settings are in their own file, `~/.config/vbestlife-macropad/mqtt.json`, readable for your user only.
The password is stored there unencrypted. It is not part of backups, profiles, the KDE entry or the log.
Without TLS it is sent unencrypted through your network. TLS needs a certificate your system trusts.

## What is changed on your PC

*Info → Changes to the system* lists everything the program and the installer create or change
(udev rule, menu entry, autostart, the KDE entry and its shortcuts, settings, backups, log), whether
it is there right now, and whether `./install.sh --uninstall` removes it.

## Tip: other PC functions

The macropad sends keys, not commands. Put an unused key such as F13 or F16–F19 on a key (key
picker → *Function keys*) and give that key a command in KDE under
*System Settings → Keyboard → Shortcuts → Add New → Command or Script*.

## Window rules (tiling)

The window class is `vbestlife-macropad`, e.g. for KWin rules or the Krohnkite ignore list.

## Install (3 steps)

1. **Download** this project (green *Code* button → *Download ZIP*) and unpack it, or clone it with git.
2. **Open a terminal in the unpacked folder** and run:

   ```bash
   ./install.sh
   ```

   It installs what is missing (Python's PyQt6), lets your user talk to the macropad (asks for your
   password once) and adds **Macropad** to your application menu. Only the macropad (`514c:8850`)
   is unlocked, other keyboards are not touched.
3. **Start "Macropad"** from the application menu. If the macropad is not found, unplug it and plug it in again.

Please keep the folder where it is, the menu entry points to it. To remove everything again: `./install.sh --uninstall`.

## Using the command line (optional)

```bash
python3 tools/macropad_gui.py --demo                  # look around without a macropad
python3 tools/macropad.py info                        # firmware and layout
python3 tools/macropad.py show 1                      # assignment of layer 1
python3 tools/macropad.py set 1 k1 keys:ctrl+c        # dry run
python3 tools/macropad.py set 1 k1 keys:ctrl+c --apply
python3 tools/macropad.py set 1 r1r media:vol-up --apply   # knob 1 turn right
python3 tools/macropad.py events                      # key test
python3 tools/macropad.py --help
```

Settings (language, orientation, tray, autostart): button at the bottom right. Or `MACROPAD_LANG=en python3 tools/macropad_gui.py`.

## Safety

- Before every write the old state is saved to `~/.local/share/vbestlife-macropad/backups/`
  (the newest 10 are kept, adjustable from 3 to 100; the standard backup `original-…` with the initial state is always kept in addition). Afterwards the keys are read back and compared.
- Restore: `python3 tools/macropad.py restore FILE --apply`, or *Backup* tab in the window.
- Log file: `~/.local/state/vbestlife-macropad/macropad.log` (`--debug` logs every message).

## Protocol

The USB protocol is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md). Notes from other models and
firmware versions are welcome.

## Tests

```bash
python3 -m unittest discover tests
```

## License

GNU General Public License version 3 or later, see [LICENSE](LICENSE).
