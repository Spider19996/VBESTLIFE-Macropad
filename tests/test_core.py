"""Offline tests for the message format (no device needed): python3 -m unittest discover tests"""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.device import macropad as hw
from vbmacropad.services import backups as bk


class Encode(unittest.TestCase):
    def test_key_combination(self):
        m = c.encode(1, 1, c.parse_action("keys:ctrl+c"))
        self.assertEqual(len(m), 65)
        self.assertEqual(m[:7], bytes([0x03, 0xFD, 1, 1, 1, 1, 2]))
        self.assertEqual(m[7:13], bytes([0, 0, 0xF1, 0, 0, 0x06]))
        self.assertFalse(any(m[13:]))

    def test_sequence_and_text(self):
        a = c.parse_action("text:Ab")
        self.assertEqual(a.entries(), [0xF2, 0x04, 0x05])
        a = c.parse_action("keys:ctrl+c,ctrl+v")
        self.assertEqual(a.entries(), [0xF1, 0x06, 0xF1, 0x19])

    def test_media(self):
        m = c.encode(5, 2, c.parse_action("media:vol-up"))
        self.assertEqual(m[:7], bytes([0x03, 0xFD, 5, 2, 2, 1, 2]))
        self.assertEqual(m[9], 0xE9)
        self.assertEqual(m[12], 0x00)
        m = c.encode(5, 2, c.parse_action("media:calc"))
        self.assertEqual((m[9], m[12]), (0x92, 0x01))

    def test_mouse(self):
        m = c.encode(17, 3, c.parse_action("mouse:ctrl+wheel-down"))
        self.assertEqual(m[:7], bytes([0x03, 0xFD, 17, 3, 3, 1, 4]))
        self.assertEqual((m[9], m[12], m[21]), (0xF1, 0, 0xFF))
        m = c.encode(2, 1, c.parse_action("mouse:right"))
        self.assertEqual(m[12], 2)

    def test_too_long(self):
        with self.assertRaises(ValueError):
            c.parse_action("text:" + "a" * 73)

    def test_off(self):
        # not assigned = keyboard binding without keys (kind 0 would keep the old keys)
        m = c.encode(3, 1, c.parse_action("off"))
        self.assertEqual(m[:7], bytes([0x03, 0xFD, 3, 1, 1, 1, 0]))
        self.assertFalse(any(m[7:]))
        self.assertEqual(c.decode(m).kind, c.KIND_NONE)
        # what the device answers after a kind-0 write: kind 0, old key still stored
        self.assertEqual(c.decode(bytes.fromhex("03fa01010001010000" "04")).kind, c.KIND_NONE)


class RoundTrip(unittest.TestCase):
    CASES = ["off", "keys:ctrl+c", "keys:ctrl+shift+esc", "keys:a,b,enter", "keys:ctrl",
             "media:play", "media:www-back", "mouse:left", "mouse:alt+wheel-up", "mouse:raw:-:1:5:-3:0"]

    def test_decode_encode(self):
        for text in self.CASES:
            a = c.parse_action(text)
            msg = c.encode(4, 2, a)
            b = c.decode(msg)
            self.assertEqual(b.to_text(), text if text != "keys:ctrl" else "keys:ctrl", text)
            self.assertEqual(c.encode(4, 2, b), msg, text)

    def test_unknown_kind_is_kept(self):
        raw = bytearray(c.message([0xFD, 7, 1, 5, 0, 1, 0x12, 0x34, 0x56]))
        a = c.decode(raw)
        self.assertEqual(a.kind, 5)
        self.assertEqual(c.encode(7, 1, a), bytes(raw))
        self.assertEqual(c.encode(7, 1, c.parse_action(a.to_text())), bytes(raw))

    def test_backup_file(self):
        cfg = c.empty_config()
        cfg[1][0] = c.parse_action("keys:ctrl+c")
        cfg[3][24] = c.parse_action("media:mute")
        raw = {lay: [c.encode(k + 1, lay, a) for k, a in enumerate(acts)] for lay, acts in cfg.items()}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.json")
            bk.save_backup(p, bk.backup_data(raw, 12, (1, 2)))
            back = bk.load_backup(p)
        self.assertEqual(c.diff(cfg, back), {})

    def test_diff(self):
        a, b = c.empty_config(), c.empty_config()
        b[2][5] = c.parse_action("keys:f13")
        self.assertEqual(list(c.diff(a, b)), [(2, 6)])


class Microphone(unittest.TestCase):
    def test_mute_sends_f20(self):
        m = c.encode(1, 1, c.parse_action("mic:mute"))
        self.assertEqual((m[4], m[6], m[9]), (1, 1, 0x6F))          # keyboard, one key, HID F20

    def test_recognised_after_read_back(self):
        for name in ("mute", "up", "down"):
            back = c.decode(c.encode(2, 1, c.mic_action(name)))
            self.assertEqual(c.mic_of(back)[0], name)
        self.assertIsNone(c.mic_of(c.parse_action("keys:ctrl+f20")))


class Tables(unittest.TestCase):
    def test_names_and_codes_are_unique_and_in_range(self):
        names = [n for n, _, _ in c.MEDIA]
        codes = [u for _, _, u in c.MEDIA]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(0 < u <= 0x2FF for u in codes))          # limit of the report descriptor
        self.assertEqual(len(c.KEYS), len(set(c.KEYS.values())), "two key names for one code")

    def test_every_entry_survives_the_device_format(self):
        texts = ["media:" + n for n, _, _ in c.MEDIA] + ["mouse:" + n for n, _, _ in c.MOUSE_ACTIONS]
        texts += ["mouse:ctrl+left+right", "mouse:shift+wheel-up"]
        texts += ["keys:" + n for n in c.SPECIAL_KEYS]
        texts += ["keys:" + k for _, items in c.SHORTCUT_GROUPS for _, k in items]
        for text in texts:
            msg = c.encode(1, 1, c.parse_action(text))
            self.assertEqual(c.encode(1, 1, c.decode(msg)), msg, text)
            self.assertEqual(c.decode(msg).to_text(), c.parse_action(text).to_text(), text)


class Delays(unittest.TestCase):
    def test_bytes_as_measured_on_the_device(self):
        m = c.encode(1, 1, c.parse_action("keys:a,b@500,c@1500"))
        self.assertEqual(m[7:16], bytes([0, 0, 4, 0x01, 0xF4, 5, 0x05, 0xDC, 6]))
        self.assertEqual(c.decode(m).to_text(), "keys:a,b@500,c@1500")

    def test_pause_before_a_combination(self):
        m = c.encode(1, 1, c.parse_action("keys:ctrl+c@300"))
        self.assertEqual(m[7:13], bytes([0x01, 0x2C, 0xF1, 0, 0, 6]))
        self.assertEqual(c.decode(m).to_text(), "keys:ctrl+c@300")
        self.assertEqual(c.copy_action(c.decode(m)).chords[0].delay, 300)

    def test_limit(self):
        with self.assertRaises(ValueError):
            c.parse_action("keys:a@999999")


class Lighting(unittest.TestCase):
    def test_message_and_answer(self):
        colors = [(i, 2 * i, 255 - i) for i in range(16)]
        m = c.encode_light(2, 1, colors)
        self.assertEqual(m[:8], bytes([0x03, 0xFE, 0xB0, 1, 1, 0, 0, 255]))      # layer is 0-based here
        answer = bytes([0x03, 0xFA, 1]) + m[5:53] + bytes(14)
        self.assertEqual(c.decode_light(answer), (1, colors))

    def test_backup_keeps_lighting(self):
        lights = {1: (0, [(1, 2, 3)] * 16)}
        raw = {1: [c.encode(1, 1, c.Action())]}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.json")
            bk.save_backup(p, bk.backup_data(raw, 11, (16, 3), lights))
            self.assertEqual(bk.load_backup_lights(p), lights)

    def test_shown_layer_is_sent_last(self):
        lights = {1: 0, 2: 0, 3: 0}
        self.assertEqual([k for k, _ in c.send_order(lights, show=1)], [2, 3, 1])
        self.assertEqual([k for k, _ in c.send_order(lights)], [1, 2, 3])

    def test_invalid_values(self):
        with self.assertRaises(ValueError):
            c.encode_light(1, 14, [(0, 0, 0)] * 16)           # 14: first mode that does not exist


class Labels(unittest.TestCase):
    def test_key_labels(self):
        self.assertEqual(c.key_label(16), "Key 16")
        self.assertEqual(c.key_label(17), "Knob 1 left")
        self.assertEqual(c.key_label(25), "Knob 3 right")
        self.assertEqual(c.key_short(18), "R1●")


class Discovery(unittest.TestCase):
    def test_only_macropad_is_matched(self):
        with tempfile.TemporaryDirectory() as d:
            def node(name, vid_pid, desc):
                p = os.path.join(d, name, "device")
                os.makedirs(p)
                with open(os.path.join(p, "uevent"), "w") as f:
                    f.write(f"HID_ID=0003:{vid_pid}\nHID_PHYS=usb-0000:00:00.0-1/input0\n")
                with open(os.path.join(p, "report_descriptor"), "wb") as f:
                    f.write(desc)
            node("hidraw1", "0000514C:00008850", c.CONFIG_DESC_START + b"\x09\x02")
            node("hidraw2", "0000514C:00008850", bytes.fromhex("05010906a101"))
            node("hidraw3", "000031E3:00001302", c.CONFIG_DESC_START)      # some other keyboard
            old = hw.SYSFS
            hw.SYSFS = d
            try:
                devs = hw.find_devices()
            finally:
                hw.SYSFS = old
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0]["path"], "/dev/hidraw1")
        self.assertEqual(devs[0]["events"], "/dev/hidraw2")


class FreeRam(unittest.TestCase):
    def test_page_size_follows_from_the_probe(self):
        self.assertEqual(hw.free_ram(200, 192, 29368), 200 * 128)
        self.assertEqual(hw.free_ram(200, 191, 29368), 200 * 128)       # one extra page for bookkeeping

    def test_numbers_that_do_not_fit_are_not_shown(self):
        for pages, probe in ((200, 200), (200, 0), (524, 523)):               # last: more than there is
            self.assertIsNone(hw.free_ram(pages, probe, 29368))


class IdleTime(unittest.TestCase):
    def pad(self, stored):
        pad = hw.Macropad.__new__(hw.Macropad)

        def setting(number, value=None):
            if value is not None:
                stored[number] = value
            return stored[number]
        pad.setting = setting
        return pad

    def test_minutes_and_seconds(self):
        stored = {15: 0, 6: 0}
        self.assertTrue(self.pad(stored).set_idle_time(5 * 60 + 30))
        self.assertEqual(stored, {15: 5, 6: 130})
        self.assertEqual(self.pad(stored).idle_time(), 330)

    def test_old_values_in_the_seconds_slot_count_as_zero(self):
        self.assertEqual(self.pad({15: 2, 6: 1}).idle_time(), 120)


if __name__ == "__main__":
    unittest.main()
