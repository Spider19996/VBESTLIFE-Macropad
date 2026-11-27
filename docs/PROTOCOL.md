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

For kind 3, entries 2 and 3 (dx/dy) are probably unused; modifier, buttons and wheel are enough.

Modifier entries: `F1` Ctrl, `F2` Shift, `F3` Alt, `F4` Win, `F5` right Ctrl, `F6` right Shift,
`F7` right Alt, `F8` right Win. `Ctrl+C` is the two entries `F1, 06`; a capital letter is `F2` +
the letter. At most 18 entries fit into one message.

## Read back

`03 FA n 00 layer` → `n` answers. Answer `k` (1..n) contains the stored bind message of key `k`
of that layer. From byte 1 on it is byte-for-byte the same as the message that was written.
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

## Commands that must not be sent

Not tested on the device **(unverified)**:

| Bytes            | Effect                                                                          |
|------------------|---------------------------------------------------------------------------------|
| `03 EF EF`       | starts the firmware update (bootloader)                                         |
| `03 FC FC a b c` | switches the device type / key layout; can leave the device with the wrong layout |

## Open points

- Confirm kinds 5 and 8 and the gesture binding on the device.
