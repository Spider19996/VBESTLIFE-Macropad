#!/usr/bin/env python3
"""macropad – command line tool for the VBESTLIFE macropad (USB 514c:8850, 4x4 keys + 3 knobs).

Read:    devices | info | show [LAYER] | backup [FILE] | events
Change:  set LAYER KEY ACTION | restore FILE | clear LAYER

Write commands are a DRY RUN; nothing is written without --apply.
Before writing, the old state is saved to ~/.local/share/vbestlife-macropad/backups/, and the
result is read back and compared afterwards.

KEY:     1..16 (row by row) or k1..k16, knobs r1l r1p r1r ... r3r (left / press / right)
ACTION:  off
         keys:ctrl+c            key combination
         keys:ctrl+c,ctrl+v     keys one after another (at most 18 entries)
         keys:a,b@500,c@1500    with pauses: wait 500 ms before b, 1500 ms before c
         text:Hello             type a text (German host layout with MACROPAD_LAYOUT=de)
         media:<name>|0x<usage>  media, program and system functions (names: macropad.py list)
         mic:mute|up|down        microphone (F20 / F15 / F14)
         mouse:<name>            clicks, wheel, pointer (prefix ctrl+ / shift+ / alt+ allowed)
"""
import argparse, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from vbmacropad import core as c  # noqa: E402
from vbmacropad import log as macropad_log  # noqa: E402
from vbmacropad.device import macropad as hw
from vbmacropad.services import backups as bk
from vbmacropad.storage import folders


def die(msg):
    sys.exit("Error: " + str(msg))


def parse_key(text):
    t = text.lower().strip()
    if t.startswith("k"):
        t = t[1:]
    if t.isdigit() and 1 <= int(t) <= c.N_KEYS:
        return int(t)
    if len(t) == 3 and t[0] == "r" and t[1] in "123" and t[2] in "lpr":
        return c.N_BUTTONS + 1 + 3 * (int(t[1]) - 1) + "lpr".index(t[2])
    die(f"invalid key {text!r} (1..25, k1..k16, r1l, r1p, r1r ... r3r)")


def parse_layer(text):
    # the device may not have been asked yet: allow every possible number, check_layer() verifies later
    if text.isdigit() and 1 <= int(text) <= c.MAX_LAYERS:
        return int(text)
    die(f"invalid layer {text!r}")


def check_layer(layer):
    if layer not in c.LAYERS:
        die(f"this macropad has the layers 1..{len(c.LAYERS)}")


def open_pad():
    try:
        pad = hw.Macropad()
        pad.query()
        pad.detect_layers()
        return pad
    except hw.DeviceError as e:
        die(e)


def cmd_devices(args):
    devs = hw.find_devices()
    if not devs:
        print("No macropad found (USB 514c:8850).")
    for d in devs:
        print(f"{d['label']}: config {d['path']}, keys {d['events'] or '-'}")


def cmd_list(args):
    for group, items in c.MEDIA_GROUPS:
        print(f"media – {group}: " + " ".join(n for n, _, _ in items))
    print("mouse: " + " ".join(n for n, _, _ in c.MOUSE_ACTIONS))
    print("keys:  " + " ".join(sorted(c.KEYS)))


def cmd_info(args):
    pad = open_pad()
    print(f"Device:   {pad.path}")
    print(f"Layout:   {pad.layout[0]} keys, {pad.layout[1]} knobs")
    print(f"Firmware: {pad.firmware}" + ("" if pad.firmware >= c.MIN_FIRMWARE else "  (not supported)"))


def cmd_layer(args):
    """layer            show the active layer
    layer N | next | prev    switch (next/prev skip disabled layers)
    layer --enable 1,2,5     use only these layers"""
    pad = open_pad()
    try:
        info = pad.layer_info()
        if info is None:
            die("This firmware cannot report or switch layers.")
        active, count, mask = info
        enabled = [n for n in range(1, count + 1) if mask >> (n - 1) & 1]
        if args.enable:
            wanted = {int(x) for x in args.enable.split(",") if x.strip().isdigit()}
            if not wanted or not all(1 <= n <= count for n in wanted):
                die(f"Layers must be between 1 and {count}.")
            info = pad.layer_info(mask=sum(1 << (n - 1) for n in wanted))
        if args.layer:
            if args.layer in ("next", "prev"):
                step = 1 if args.layer == "next" else -1
                target = enabled[(enabled.index(active) + step) % len(enabled)] if active in enabled else enabled[0]
            elif args.layer.isdigit() and int(args.layer) in enabled:
                target = int(args.layer)
            else:
                die("Layer is not available or disabled.")
            info = pad.layer_info(target)
        if args.enable or args.layer:
            info = info or pad.layer_info()
    except hw.DeviceError as e:
        die(e)
    active, count, mask = info
    print(f"Active layer: {active}")
    print("Enabled:      " + ", ".join(str(n) for n in range(1, count + 1) if mask >> (n - 1) & 1)
          + f"  (of {count})")


def cmd_startanim(args):
    pad = open_pad()
    try:
        value = pad.setting(c.SETTING_BOOT_ANIM, None if args.state is None else int(args.state == "on"))
    except hw.DeviceError as e:
        die(e)
    if value is None:
        die("This firmware has no start animation setting.")
    print("Start animation:", "on" if value else "off")


def cmd_led(args):
    """led <1-16|L1-L3|all> <rrggbb> [--seconds N]     show a colour without storing it
    led clear                                   back to the normal lighting"""
    pad = open_pad()
    try:
        if pad.setting(c.LIGHT_NUMBERS["flash"]) is None:
            die("This firmware cannot show live colours.")
        if args.key == "clear":
            pad.live_clear()
            return
        keys = range(1, c.N_LEDS + 1) if args.key == "all" else \
            [int(args.key)] if args.key.isdigit() and 1 <= int(args.key) <= c.N_LEDS else \
            [c.N_LEDS + int(args.key[1])] if args.key.lower() in ("l1", "l2", "l3") else \
            die("Key: 1..16, L1..L3 (layer LEDs) or all.")
        color = (args.color or "").lstrip("#")
        if len(color) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in color):
            die("Colour as rrggbb, e.g. ff0000.")
        if not 0 <= args.seconds <= 255:
            die("Seconds: 0..255 (0 = until cleared).")
        for key in keys:
            pad.live_led(key, bytes.fromhex(color), args.seconds)
    except hw.DeviceError as e:
        die(e)


def cmd_button(args):
    """button                         what the layer button does on every layer
    button <layer|all> <action> [--apply]     e.g. button all layer:next / button 2 media:mute --apply"""
    pad = open_pad()
    try:
        if pad.layer_info() is None:
            die("This firmware cannot change the layer button.")
        if args.action is None:
            for layer in c.LAYERS:
                print(f"  layer {layer}: {pad.read_button(layer).to_text()}")
            return
        try:
            action = c.parse_action(args.action)
        except ValueError as e:
            die(e)
        if args.layer == "all":
            layers = c.LAYERS
        else:
            layers = [parse_layer(args.layer or "")]
            check_layer(layers[0])
        for layer in layers:
            print(f"  layer {layer}: {pad.read_button(layer).to_text()}  ->  {action.to_text()}")
        if not args.apply:
            print("Dry run. Add --apply to write.")
            return
        pad.write_button({layer: action for layer in layers})
        print("Written and verified.")
    except hw.DeviceError as e:
        die(e)


def print_layer(layer, actions):
    print(f"Layer {layer}")
    for k, a in enumerate(actions):
        print(f"  {c.key_short(k + 1):5} {c.key_label(k + 1):18} {a.to_text()}")


def cmd_show(args):
    pad = open_pad()
    try:
        layers = [parse_layer(args.layer)] if args.layer else c.LAYERS
        for layer in layers:
            check_layer(layer)
        for layer in layers:
            print_layer(layer, pad.read_layer(layer))
    except hw.DeviceError as e:
        die(e)


def cmd_backup(args):
    pad = open_pad()
    try:
        data = bk.backup_data(pad.read_all_raw(), pad.firmware, pad.layout, pad.read_lights())
    except hw.DeviceError as e:
        die(e)
    path = args.file or os.path.join(folders.backup_dir(), "manual-" + data["created"].replace(":", "") + ".json")
    bk.save_backup(path, data)
    print("Backup saved:", path)


def write(pad, old_raw, changes, apply):
    """Show the changes; with --apply: backup, write, verify."""
    if not changes:
        print("Nothing to change.")
        return
    for (layer, key_id), a in sorted(changes.items()):
        old = c.decode(old_raw[layer][key_id - 1]).to_text()
        print(f"  layer {layer} {c.key_short(key_id):5} {old}  ->  {a.to_text()}")
    if not apply:
        print("Dry run. Add --apply to write.")
        return
    path = bk.auto_backup(old_raw, pad.firmware, pad.layout)
    print("Backup:", path)
    try:
        pad.write_changes(changes)
    except hw.DeviceError as e:
        die(f"{e}\nRestore with: macropad.py restore {path} --apply")
    print("Written and verified.")


def cmd_set(args):
    layer, key_id = parse_layer(args.layer), parse_key(args.key)
    try:
        action = c.parse_action(args.action)
    except ValueError as e:
        die(e)
    pad = open_pad()
    check_layer(layer)
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        new = {lay: list(acts) for lay, acts in old.items()}
        new[layer][key_id - 1] = action
        write(pad, old_raw, c.diff(old, new), args.apply)
    except hw.DeviceError as e:
        die(e)


def cmd_clear(args):
    layer = parse_layer(args.layer)
    pad = open_pad()
    check_layer(layer)
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        new = {lay: list(acts) for lay, acts in old.items()}
        new[layer] = [c.Action() for _ in range(c.N_KEYS)]
        write(pad, old_raw, c.diff(old, new), args.apply)
    except hw.DeviceError as e:
        die(e)


def cmd_restore(args):
    try:
        new = bk.load_backup(args.file)
        from vbmacropad.desktop import kde
        kde.adopt_functions(bk.load_backup_functions(args.file), [a for acts in new.values() for a in acts])
    except ValueError as e:
        die(e)
    pad = open_pad()
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        skipped = sorted(set(new) - set(old))
        if skipped:
            print(f"Note: layers {skipped} of the file do not exist on this macropad and are skipped.")
        write(pad, old_raw, c.diff(old, new), args.apply)
    except hw.DeviceError as e:
        die(e)


def cmd_events(args):
    dev = hw.find_device()
    if not dev or not dev["events"]:
        die("No macropad found (USB 514c:8850).")
    try:
        lst = hw.EventListener(dev["events"])
    except OSError as e:
        die(e)
    print("Press keys on the macropad (Ctrl+C to stop).")
    try:
        while True:
            r = lst.read(1.0)
            if r:
                text = hw.describe_event(r)
                if text:
                    print(text, "   ", r.hex(" ") if args.raw else "")
    except KeyboardInterrupt:
        pass
    finally:
        lst.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--debug", action="store_true", help="log every message (log file)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("devices", help="list connected macropads").set_defaults(fn=cmd_devices)
    sub.add_parser("info", help="firmware and layout").set_defaults(fn=cmd_info)
    sub.add_parser("list", help="names of all functions and keys").set_defaults(fn=cmd_list)
    s = sub.add_parser("layer", help="show or switch the active layer (needs firmware support)")
    s.add_argument("layer", nargs="?", help="number, next or prev")
    s.add_argument("--enable", help="comma separated list of layers to use, e.g. 1,2,5")
    s.set_defaults(fn=cmd_layer)
    s = sub.add_parser("startanim", help="start animation on/off (needs firmware support)")
    s.add_argument("state", nargs="?", choices=["on", "off"])
    s.set_defaults(fn=cmd_startanim)
    s = sub.add_parser("led", help="show colours on keys without storing them (needs firmware support)")
    s.add_argument("key", help="1..16, L1..L3 (layer LEDs), all, or clear")
    s.add_argument("color", nargs="?", help="rrggbb")
    s.add_argument("--seconds", type=int, default=0, help="switch off after N seconds (0 = stays)")
    s.set_defaults(fn=cmd_led)
    s = sub.add_parser("button", help="what the layer button does (needs firmware support)")
    s.add_argument("layer", nargs="?", help="1..9 or all")
    s.add_argument("action", nargs="?", help="e.g. layer:next, layer:2, layer:hold:3, media:mute, keys:ctrl+c")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_button)
    s = sub.add_parser("show", help="show the key assignment")
    s.add_argument("layer", nargs="?")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("backup", help="save all layers to a file")
    s.add_argument("file", nargs="?")
    s.set_defaults(fn=cmd_backup)
    s = sub.add_parser("set", help="assign an action to a key")
    s.add_argument("layer"); s.add_argument("key"); s.add_argument("action")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_set)
    s = sub.add_parser("clear", help="remove all assignments of a layer")
    s.add_argument("layer")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_clear)
    s = sub.add_parser("restore", help="write a backup file to the macropad")
    s.add_argument("file")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_restore)
    s = sub.add_parser("events", help="show what the keys send (key test)")
    s.add_argument("--raw", action="store_true")
    s.set_defaults(fn=cmd_events)
    args = p.parse_args()
    macropad_log.setup(args.debug)
    args.fn(args)


if __name__ == "__main__":
    main()
