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

import macropad_core as c
import macropad_log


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
    if text.isdigit() and int(text) in c.LAYERS:
        return int(text)
    die(f"invalid layer {text!r} (1..3)")


def open_pad():
    try:
        pad = c.Macropad()
        pad.query()
        return pad
    except c.DeviceError as e:
        die(e)


def cmd_devices(args):
    devs = c.find_devices()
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


def print_layer(layer, actions):
    print(f"Layer {layer}")
    for k, a in enumerate(actions):
        print(f"  {c.key_short(k + 1):5} {c.key_label(k + 1):18} {a.to_text()}")


def cmd_show(args):
    pad = open_pad()
    try:
        layers = [parse_layer(args.layer)] if args.layer else c.LAYERS
        for layer in layers:
            print_layer(layer, pad.read_layer(layer))
    except c.DeviceError as e:
        die(e)


def cmd_backup(args):
    pad = open_pad()
    try:
        data = c.backup_data(pad.read_all_raw(), pad.firmware, pad.layout, pad.read_lights())
    except c.DeviceError as e:
        die(e)
    path = args.file or os.path.join(c.backup_dir(), "manual-" + data["created"].replace(":", "") + ".json")
    c.save_backup(path, data)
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
    path = c.auto_backup(old_raw, pad.firmware, pad.layout)
    print("Backup:", path)
    try:
        pad.write_changes(changes)
    except c.DeviceError as e:
        die(f"{e}\nRestore with: macropad.py restore {path} --apply")
    print("Written and verified.")


def cmd_set(args):
    layer, key_id = parse_layer(args.layer), parse_key(args.key)
    try:
        action = c.parse_action(args.action)
    except ValueError as e:
        die(e)
    pad = open_pad()
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        new = {lay: list(acts) for lay, acts in old.items()}
        new[layer][key_id - 1] = action
        write(pad, old_raw, c.diff(old, new), args.apply)
    except c.DeviceError as e:
        die(e)


def cmd_clear(args):
    layer = parse_layer(args.layer)
    pad = open_pad()
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        new = {lay: list(acts) for lay, acts in old.items()}
        new[layer] = [c.Action() for _ in range(c.N_KEYS)]
        write(pad, old_raw, c.diff(old, new), args.apply)
    except c.DeviceError as e:
        die(e)


def cmd_restore(args):
    try:
        new = c.load_backup(args.file)
        import macropad_kde
        macropad_kde.adopt_functions(c.load_backup_functions(args.file), [a for acts in new.values() for a in acts])
    except ValueError as e:
        die(e)
    pad = open_pad()
    try:
        old_raw = pad.read_all_raw()
        old = {lay: [c.decode(r) for r in ans] for lay, ans in old_raw.items()}
        write(pad, old_raw, c.diff(old, new), args.apply)
    except c.DeviceError as e:
        die(e)


def cmd_events(args):
    dev = c.find_device()
    if not dev or not dev["events"]:
        die("No macropad found (USB 514c:8850).")
    try:
        lst = c.EventListener(dev["events"])
    except OSError as e:
        die(e)
    print("Press keys on the macropad (Ctrl+C to stop).")
    try:
        while True:
            r = lst.read(1.0)
            if r:
                text = c.describe_event(r)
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
