"""Rules that switch layers on events (no device, no desktop needed)."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vbmacropad.desktop import events as ev  # noqa: E402


class Fake(ev.State):
    def __init__(self, window=("", False), mic=(), audio=(), minute=600, **flags):
        super().__init__(window, minute)
        self._cache = {"mic": list(mic), "audio": list(audio), "muted": flags.get("muted", False),
                       "camera": flags.get("camera", False), "locked": flags.get("locked", False),
                       "processes": set(flags.get("processes", ()))}


def rule(event, layer, value=""):
    return {"event": event, "value": value, "layer": layer}


class Rules(unittest.TestCase):
    def test_events(self):
        self.assertTrue(ev.happening(rule("window", 2, "Fire"), Fake(("org.mozilla.firefox", False))))
        self.assertFalse(ev.happening(rule("window", 2, ""), Fake(("firefox", False))))
        self.assertTrue(ev.happening(rule("fullscreen", 2), Fake(("mpv", True))))
        self.assertFalse(ev.happening(rule("fullscreen", 2, "steam"), Fake(("mpv", True))))
        self.assertTrue(ev.happening(rule("mic_used", 2), Fake(mic=["discord"])))
        self.assertFalse(ev.happening(rule("mic_used", 2, "obs"), Fake(mic=["discord"])))
        self.assertTrue(ev.happening(rule("process", 2, "obs"), Fake(processes=["obs"])))
        self.assertFalse(ev.happening(rule("process", 2, "ob"), Fake(processes=["obs"])))

    def test_time_over_midnight(self):
        night = rule("time", 2, "22:00-06:00")
        for minute, expected in ((23 * 60, True), (5 * 60, True), (12 * 60, False), (22 * 60, True), (360, False)):
            self.assertEqual(ev.happening(night, Fake(minute=minute)), expected, minute)
        self.assertIsNone(ev.time_range("25:00-26:00"))

    def test_streams(self):
        streams = [{"corked": False, "properties": {"application.name": "Discord"}},
                   {"corked": True, "properties": {"application.name": "Paused"}},
                   {"corked": False, "properties": {"media.name": "Peak detect"}},
                   {"corked": False, "properties": {"application.name": "x", "stream.monitor": "true"}}]
        self.assertEqual(len(ev.active_streams(streams)), 1)

    def test_switch_and_back(self):
        e, rules = ev.Engine(), [rule("mic_used", 3), rule("fullscreen", 2)]
        enabled = (1, 2, 3, 4)
        self.assertIsNone(e.decide(rules, Fake(), 1, enabled))
        self.assertEqual(e.decide(rules, Fake(("game", True)), 1, enabled), 2)
        self.assertEqual(e.decide(rules, Fake(("game", True), mic=["x"]), 2, enabled), 3)   # first rule wins
        self.assertEqual(e.decide(rules, Fake(("game", True)), 3, enabled), 2)
        self.assertEqual(e.decide(rules, Fake(), 2, enabled), 1)                            # back to before

    def test_hand_switching_is_kept(self):
        e, rules = ev.Engine(), [rule("camera", 2)]
        self.assertEqual(e.decide(rules, Fake(camera=True), 1, (1, 2, 3)), 2)
        self.assertIsNone(e.decide(rules, Fake(camera=True), 3, (1, 2, 3)))     # user switched: leave it
        self.assertEqual(e.decide(rules, Fake(), 3, (1, 2, 3)), 1)

    def test_default_and_disabled_layer(self):
        e = ev.Engine()
        self.assertIsNone(e.decide([rule("locked", 5)], Fake(locked=True), 1, (1, 2)))     # layer 5 is off
        self.assertEqual(e.decide([rule("locked", 2)], Fake(locked=True), 1, (1, 2)), 2)
        self.assertEqual(e.decide([rule("locked", 2)], Fake(), 2, (1, 2, 4), default=4), 4)


if __name__ == "__main__":
    unittest.main()
