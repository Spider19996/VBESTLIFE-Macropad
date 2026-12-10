"""Tests for telling apart single, double and long presses and the release (no device needed)."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402
from vbmacropad.services import ha_service as listen  # noqa: E402
from vbmacropad.homeassistant import lock  # noqa: E402
from vbmacropad.homeassistant import mqtt  # noqa: E402


def run(gestures, steps, until=5.0):
    """steps: [(time, "down"|"up")] for one key; the clock ticks every 10 ms."""
    out, steps = [], list(steps)
    for n in range(int(until * 100) + 1):
        now = n / 100
        while steps and steps[0][0] <= now:
            _, what = steps.pop(0)
            out += [(e, now) for _, e in getattr(gestures, what)("k", now)]
        out += [(e, now) for _, e in gestures.tick(now)]
    return out


class Gestures(unittest.TestCase):
    def names(self, steps, **times):
        return [e for e, _ in run(listen.Gestures(**times), steps)]

    def test_single_press_waits_for_a_possible_second_one(self):
        out = run(listen.Gestures(), [(0.0, "down"), (0.08, "up")])
        self.assertEqual([e for e, _ in out], ["click", "release"])
        self.assertGreater(out[0][1], 0.08 + 0.35)

    def test_double_press(self):
        self.assertEqual(self.names([(0.0, "down"), (0.08, "up"), (0.2, "down"), (0.28, "up")]),
                         ["double_click", "release"])

    def test_two_slow_presses_are_two_single_ones(self):
        self.assertEqual(self.names([(0.0, "down"), (0.1, "up"), (1.0, "down"), (1.1, "up")]),
                         ["click", "release", "click", "release"])

    def test_long_press_is_reported_while_holding_then_the_release(self):
        out = run(listen.Gestures(), [(0.0, "down"), (1.48, "up")])        # as measured on the device
        self.assertEqual([e for e, _ in out], ["hold", "release"])
        self.assertAlmostEqual(out[0][1], 0.6, delta=0.02)
        self.assertAlmostEqual(out[1][1], 1.48, delta=0.02)

    def test_release_never_comes_before_its_event(self):
        import itertools
        for held, pause in itertools.product((0.02, 0.3, 0.59, 0.61, 1.5), (0.01, 0.34, 0.36, 1.0)):
            steps = [(0.0, "down"), (held, "up"), (held + pause, "down"), (2 * held + pause, "up")]
            for double in (0, 0.35):
                events = self.names(steps, double=double)
                self.assertEqual(events[1::2], ["release"] * (len(events) // 2), (held, pause, double, events))
                self.assertNotIn("release", events[::2], (held, pause, double, events))

    def test_without_double_press_a_press_is_immediate(self):
        out = run(listen.Gestures(double=0), [(0.0, "down"), (0.08, "up")])
        self.assertEqual(out, [("click", 0.08), ("release", 0.08)])


class Reports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = kde.TABLE, kde.LOCKS, kde.key_owner, mqtt.CONFIG
        kde.TABLE, kde.LOCKS = os.path.join(self.tmp.name, "t.json"), os.path.join(self.tmp.name, "l.json")
        mqtt.CONFIG = os.path.join(self.tmp.name, "m.json")
        kde.key_owner = lambda letter: ""
        self.sent = []
        self.listener = listen.Listener(lambda name, event: self.sent.append((name, event)))

    def tearDown(self):
        kde.TABLE, kde.LOCKS, kde.key_owner, mqtt.CONFIG = self.old
        self.tmp.cleanup()

    @staticmethod
    def report(letter=None, mods=0x0D):
        return bytes([1, mods if letter else 0, 0, c.KEYS[letter] if letter else 0, 0, 0, 0, 0, 0])

    def test_only_assigned_home_assistant_keys_are_reported(self):
        key = kde.letter_for_launch("mqtt", "button_5")
        other = kde.letter_for_launch("url", "example.org")
        for data in (self.report(other), self.report(), self.report(key, mods=0), self.report()):
            self.listener.report(data, 0.0)
        self.listener.report(bytes.fromhex("010000520000000000"), 0.0)      # a plain arrow key
        self.listener.report(self.report(), 0.0)
        self.assertEqual(self.sent, [])
        self.listener.report(self.report(key), 1.0)
        self.listener.tick(2.0)
        self.listener.report(self.report(), 3.0)
        self.assertEqual(self.sent, [("button_5", "hold"), ("button_5", "release")])

    def test_press_is_optional_per_key_and_comes_first(self):
        key = kde.letter_for_launch("mqtt", "button_5")
        other = kde.letter_for_launch("mqtt", "button_6")
        mqtt.set_press("button_5", True)
        for letter in (key, other):
            self.listener.report(self.report(letter), 1.0)
            self.listener.tick(2.0)
            self.listener.report(self.report(), 3.0)
        self.assertEqual(self.sent, [("button_5", "press"), ("button_5", "hold"), ("button_5", "release"),
                                     ("button_6", "hold"), ("button_6", "release")])
        cfg = mqtt.load_config()
        self.assertEqual(mqtt.event_types("button_5", cfg)[0], "press")
        self.assertNotIn("press", mqtt.event_types("button_6", cfg))
        self.assertEqual(mqtt.event_types("knob_1_left", cfg), ["click"])
        mqtt.set_press("button_5", False)
        self.assertEqual(mqtt.load_config()["press_keys"], [])

    def test_events_can_be_switched_off_per_key(self):
        key = kde.letter_for_launch("mqtt", "button_5")
        mqtt.set_event("button_5", "double_click", False)
        mqtt.set_event("button_5", "release", False)
        self.listener.report(self.report(key), 1.0)
        self.listener.report(self.report(), 1.1)
        self.assertEqual(self.sent, [("button_5", "click")])        # at once: no second click to wait for
        self.assertEqual(mqtt.event_types("button_5", mqtt.load_config()), ["click", "hold"])
        mqtt.set_event("button_5", "double_click", True)
        mqtt.set_event("button_5", "release", True)
        self.assertEqual(mqtt.load_config()["muted_events"], {})

    def test_knob_turns_only_press_and_at_once(self):
        turn = kde.letter_for_launch("mqtt", "knob_2_left")
        for n in range(3):
            self.listener.report(self.report(turn), n / 100)
            self.listener.report(self.report(), n / 100)
        self.listener.tick(9.0)
        self.assertEqual(self.sent, [("knob_2_left", "click")] * 3)

    def test_event_types_offered_to_home_assistant(self):
        self.assertEqual(mqtt.event_types("button_5"), ["click", "double_click", "hold", "release"])
        self.assertEqual(mqtt.event_types("knob_1_press"), mqtt.KEY_EVENTS)
        for name in ("knob_1_left", "layer2_knob_3_right", "My scene"):
            self.assertEqual(mqtt.event_types(name), ["click"])

    def test_lock_tells_whether_the_service_reads_the_pad(self):
        old = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.tmp.name
        try:
            self.assertFalse(lock.listening())
            fd = lock.take_lock()
            listen._state(fd, "waiting")
            self.assertFalse(lock.listening())            # no macropad: KDE keeps sending itself
            listen._state(fd, "open")
            self.assertTrue(lock.listening())
            os.close(fd)
            self.assertFalse(lock.listening())
        finally:
            if old is None:
                del os.environ["XDG_RUNTIME_DIR"]
            else:
                os.environ["XDG_RUNTIME_DIR"] = old


if __name__ == "__main__":
    unittest.main()
