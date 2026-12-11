# VBESTLIFE macropad – configuration protocol

Status: verified on the device (firmware 11): query, read back, writing keyboard combinations,
media keys (incl. 2-byte codes), mouse clicks and wheel, knob IDs, clearing a key.
Points marked **(unverified)** still have to be confirmed.

## Device

- USB `514c:8850`, 2 HID interfaces
  - interface 0: vendor page `0xFF00`, **report ID 3**, 64 bytes in / 64 bytes out → configuration
  - interface 1: keyboard (report 1 and 4), mouse (report 2), consumer control (report 5) → the key events
- On Linux the configuration node is the hidraw device whose report descriptor starts with
  `06 00 ff 09 01 a1 01 85 03`.
- Every message is one output report: `[0x03] + 64 bytes` (65 bytes written to hidraw, rest zero).
  Answers are read as `[0x03] + 64 bytes`.
- Only `514c:8850` is supported and tested here.

## Commands

Byte positions count from the report ID (byte 0 = `0x03`).

| Bytes                         | Meaning                                                    |
|-------------------------------|------------------------------------------------------------|
| `03 FB FB FB`                 | query; answer `03 FB keys knobs firmware` (measured: `03 FB 10 03 0B` = 16 keys, 3 knobs, firmware 11) |
| `03 FD key layer kind …`      | bind one key on one layer (see below)                     |
| `03 FD FE FF`                 | commit: store the bound keys (wait ~200 ms afterwards)     |
| `03 FA n 00 layer`            | read back: the device answers with `n` reports, one per key |

The format below applies to firmware **10 and newer**. Older firmware uses a different layout,
which is not supported; the tool refuses to write to it.

## Keys

- Key IDs: buttons `1..16` (row by row, 4×4, starting top left when the knobs are on the right;
  knob 1 is then the top one), then 3 knobs with 3 IDs each:
  knob `n` (0-based): `17 + 3n` = turn left, `18 + 3n` = press, `19 + 3n` = turn right (verified).
- Factory assignment on all 3 layers: keys `a`..`p`, knobs `q r s`, `t u v`, `w x y`.
- Layers: 3 (`layer` = 1..3).

## Bind message

```
byte  0    1    2    3      4     5    6      7..63
      03   FD   key  layer  kind  sub  count  entries, 3 bytes each: [pause_hi, pause_lo, value]
```

`value` is at byte `9 + 3·i` for entry `i`. Byte 5 (`sub`) is always 1.
Bytes `7 + 3·i` and `8 + 3·i` are the pause **before** entry `i` in milliseconds, high byte first
(measured on the device: pauses of 500 and 1500 ms were kept to the millisecond; the program allows
0..6000 ms).

**Not assigned:** write kind 1 with count 0 and no entries. A message with kind 0 only changes the
kind byte; the device keeps the old count and entries (measured on firmware 11).

| kind | meaning   | sub | count | entries                                                      |
|------|-----------|-----|-------|--------------------------------------------------------------|
| 1    | keyboard  | 1   | n     | sequence of HID usages; a modifier is its own entry `F1..F8`  |
| 2    | media     | 1   | 2     | consumer usage, low byte (entry 0), high byte (entry 1)        |
| 3    | mouse     | 1   | 4     | entry 0 modifier (`F1` Ctrl, `F2` Shift, `F3` Alt, or 0), entry 1 buttons (1 left, 2 right, 4 middle), entry 2 dx **(unverified)**, entry 3 dy **(unverified)**, entry 4 wheel (signed byte, +1 up, −1 down) |
| 3    | gesture **(unverified)** | 4 | 4 | entry 0 gesture: 1 "Like", 2 swipe left, 3 swipe right, 4 swipe up, 5 swipe down |
| 5    | key sequence with delays **(unverified)** | 1 | n | like kind 1, with one pause per entry |
| 8    | lighting **(unverified)** | – | – | on firmware ≥ 10 the lighting itself goes through `03 FE B0` (see below) |

For kind 3 (sub 1) the firmware copies entries 1–4 (buttons, dx, dy, wheel) straight into the mouse report, so dx/dy
should move the pointer **(unverified on the device)**.

Modifier entries: `F1` Ctrl, `F2` Shift, `F3` Alt, `F4` Win, `F5` right Ctrl, `F6` right Shift,
`F7` right Alt, `F8` right Win. `Ctrl+C` is the two entries `F1, 06`; a capital letter is `F2` +
the letter. At most 18 entries fit into one message.

## Read back

`03 FA n 00 layer` → `n` answers. Answer `k` (1..n) contains the stored bind message of key `k`
of that layer: `03 FA key layer kind sub count entries…` – byte 1 is `FA`, from byte 2 on it is byte-for-byte
the same as the message that was written.
This is used for backups and to verify every write.

## Lighting (verified)

One mode and 16 RGB colours per layer. Here the layer is **0..2**.

| Bytes                                      | Meaning                                            |
|--------------------------------------------|----------------------------------------------------|
| `03 FA B0 layer`                           | read; answer `03 FA mode` + 16 x `R G B`           |
| `03 FE B0 layer mode` + 16 x `R G B`       | write; shown and stored right away                 |

| mode | effect |
|------|--------|
| 0 | lights off |
| 1 | always on, each key in its colour |
| 2 | only the pressed key lights up |
| 3 | keys around the pressed key light up once |
| 4 | all keys lit, neon effect |
| 5 | all keys lit, ripple effect |

Lighting is stored per layer. The device displays the lighting message it received **last**, even if
another layer is active; switching layers shows the right one again (verified).

Do **not** send a commit after lighting messages: the device then stores them but only shows them
after it has been powered up again. A commit for key bindings sent *before* the lighting is fine.

## Writing sequence

1. For every changed key: bind message.
2. Once at the end: `03 FD FE FF`, then wait 200 ms.
3. Read the layer back and compare.

## Custom firmware: additions

Everything above works with both firmwares. The custom firmware in [`firmware/`](../firmware) adds the
following. A program tells the two apart by sending `03 F6 00`: only the custom firmware answers.

Differences: up to **9 layers** (`layer` = 1..9, lighting 0..8); key ID **26** is the layer button, which can
be bound like a key (`03 FA 1A 00 layer` reads 26 records, the last one is the button); kind `0x10` is a
layer function (`sub` 1 next, 2 previous, 3 go to, 4 while held; the target layer 1..9 is the value of
entry 0); lighting modes 6..13 (breathing, ripple, highlight, twinkle, comet, rain, colour cycle, heat map).

| Bytes | Meaning |
|---|---|
| `03 F6 00` | ask; answer `03 F6 active count mask build mask_high release` (mask: bit n = layer n+1 enabled; `mask_high` = layer 9, from build 24 on; `release` = the firmware version shown to people, from firmware 2 (build 30) on, 0 before) |
| `03 F6 n` | switch to layer `n` (1..9), same answer; also sent by the macropad when the layer changes |
| `03 F6 FE mask mask_high` | enable and disable layers, at least one |
| `03 F7 01 seconds` | report key presses for this long (0 = stop): `03 F7 key pressed layer` |
| `03 F8 00 nr` | read a setting; answer `03 F8 nr value ok` |
| `03 F8 01 nr value` | store a setting, same answer (`ok` = read back from flash) |
| `03 F8 02` | play the start animation |
| `03 F8 03 nr value` | try a value without storing it; it ends after 30 s or with `04` |
| `03 F8 04` | back to the stored values |
| `03 F9 op key r g b ttl sleeps` | live colours (RAM only): op 0 clear all, 1 set key 1..16 for `ttl` s (0 = stays), 2 clear key; from build 35: 3 the PC is in use (restarts the idle time), 4 key LEDs off for `ttl` s (0 = end); from build 36: `sleeps` 1 = the colour goes out while the LEDs are off, 0 = it stays; no answer |
| `03 FE B1 seconds mode` + 16 x `R G B` | preview a lighting effect without storing it |
| `03 F5` | system information, see below |
| `03 F4 …` | extra memory, see below |

### Settings (`03 F8`)

| Number | Meaning |
|---|---|
| 0..5, 8..11 | start animation: on, time per step (10 ms), trail, pattern, colour mode, brightness; 8..10 colour; 11 runs |
| 6 | seconds of the pause time, stored as 100 + s (other values count as 0) |
| 7 | knobs, stored as 100 + 8 x acceleration 0..3 (the low 3 bits are unused; up to build 27 they reversed a knob) |
| 12..15 | brightness (%), layer colour on switching (0.1 s), effect speed 1..10, LEDs off after minutes (0 = never) |
| 16..42 | colour of each of the 9 layers, `R G B` (firmware before build 24: 16..39, 8 layers) |
| 43 | layer LEDs: 0 shown while the layer key is held, 1 off, 2 always (experimental: PB4 is driven high) |
| 64..175 | per effect: 64 + mode x 8 + field (speed, size, brightness, colour mode, R, G, B, reverse); 0 = default |
| 66..71 | keys with on/off (build 34 and newer), on the place of the effect "off", which has no settings of its own: brightness (%, 0 = 100), colour mode (0 white, 1 own colour), R, G, B, `71` = 1 for no light. Such a key lights up while it is on. All 0 = white, full brightness, on |

### System information (`03 F5`)

Answer `03 F5 02` followed by nine 32 bit numbers, low byte first: total RAM, size of the heap, free memory
pages, program size, system clock in Hz, uptime in seconds, free pages while 1 KiB is occupied, failed writes to
the settings flash since the start, and the last of them (low 16 bits: storage entry, high 16 bits: error code,
for example `-251` = storage full). The page size (a power of two) follows from the two page counts. Firmware
before build 17 sends only the first seven numbers.

The settings flash holds only about 11 KiB. Layers are therefore stored compactly: only assigned keys, each with
just its own entries.

### Extra memory (`03 F4`)

1856 bytes for everything that does not fit into a key record. It is always written as a whole.

| Bytes | Meaning |
|---|---|
| `03 F4 00 off_hi off_lo` | read; answer `03 F4 00 off_hi off_lo n` + n data bytes (n <= 58) |
| `03 F4 01 off_hi off_lo n` + data | write into a staging buffer (n <= 58), no answer |
| `03 F4 02` | check, take over and store; answer `03 F4 02 ok size_lo size_hi`. A damaged block is refused and the old one stays |

```
header   4D 01 hold double length_lo length_hi checksum 00
entry    layer key trigger arg kind sub count, then count x [pause_hi pause_lo value]
```

`hold` and `double` are the hold and double click time in steps of 10 ms. `length` includes the header,
`checksum` is the sum of all bytes from byte 8 on (low byte). `kind`, `sub` and the entries mean the same as
in a bind message.

| trigger | meaning |
|---|---|
| 1 | held |
| 2 | double click |
| 3 | together with key `arg` (stored under the smaller key ID) |
| 4 | turned while the knob is pressed (`key` is the ID of turning left or right) |
| 5 | continuation of the key's keyboard sequence after its 18 entries (up to 54 more) |
| 6 | options: `sub` bit 0 repeat, bit 1 on/off; `arg` repeat pause in 10 ms; count 0 |

A key without entries acts the moment it goes down. If another key is pressed while a key is still undecided,
the undecided one is sent first; a hold function that is a layer function or only modifiers then applies.

## Commands that must not be sent

| Bytes            | Effect                                                                          |
|------------------|---------------------------------------------------------------------------------|
| `03 EF EF`       | starts the bootloader (verified): the macropad disconnects and comes back as `4c4a:3442 BR34UBOOT1.00`, a USB mass storage device (JieLi AC632N); it no longer works as a keyboard until it is reset or plugged in again |
| `03 FC FC a b c` | switches the device type / key layout; can leave the device with the wrong layout **(unverified)** |
| `03 ED ED`       | erases all stored settings (key bindings, lighting, device type) **(unverified)** |

## Reading the firmware (verified)

| Item                    | Value                                                                    |
|-------------------------|--------------------------------------------------------------------------|
| Chip                    | JieLi **AC632N** series (family BD19), a Bluetooth SoC, CPU core `q32s`  |
| Flash                   | SPI NOR on SPI0, ID `0xCD7113`, 512 KiB                                  |
| Bootloader USB ID       | `4c4a:3442`, USB product string `BR34UBOOT1.00`                          |
| Bootloader SCSI inquiry | `BD19 UBOOT1.00 1.00`                                                    |
| Flash layout            | header at `0x0` (contains `AC632N`), data up to about `0x2C000`, empty (`FF`) from `0x30000` |

Its USB bootloader can read the flash with the open source
[jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) (Python; needs `crcmod`, `pyyaml`, `tqdm`).

1. Back up the key assignment: `python3 bin/macropad.py backup FILE`.
2. Send `03 EF EF` once. The macropad comes back as `4c4a:3442 BR34UBOOT1.00`, a USB mass storage
   device; on Linux it shows up as `/dev/sgN` (owned by `root:disk`).
3. `sudo python jluboottool.py --device /dev/sgN "read 0 0x80000 flash.bin"`
   The tool loads its loader into RAM only and prints the chip key and flash ID
   (`0xCD7113` → 2^0x13 = 512 KiB). Read twice and compare to be sure.
4. Back to normal: the tool's `reset` command, or unplug and plug in again.

The flash content is encrypted with the chip key. Only use the tool's read commands; `write`, `erase`
and especially `burnchipkey` (cannot be undone) change the chip.

## Open points

- Confirm kinds 5 and 8 and the gesture binding on the device.
