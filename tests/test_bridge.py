"""Lasting Home Assistant connection against a small fake broker and a fake macropad."""
import json, os, socket, sys, tempfile, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad.homeassistant import bridge  # noqa: E402
from vbmacropad.homeassistant import claims, mqtt  # noqa: E402


class FakePad:
    def __init__(self):
        self.r, self.w = os.pipe()
        os.set_blocking(self.r, False)
        self.fd, self.leds, self.cleared, self.sent = self.r, {}, [], []

    def live_led(self, key, rgb, seconds, sleeps=False):
        self.leds[key] = tuple(rgb)

    def live_clear(self, key=None):
        self.leds.pop(key, None)
        self.cleared.append(key)

    def send(self, payload):
        self.sent.append(list(payload))

    def close(self):
        pass


class FakeBroker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.published, self.subscribed, self.client = [], [], None

    def run(self):
        self.client, _ = self.server.accept()
        try:
            while True:
                first, body = bridge.read_frame(self.client)
                kind = first >> 4
                if kind == 1:
                    self.connect_body = body
                    self.client.sendall(b"\x20\x02\x00\x00")
                elif kind == 3:
                    self.published.append((*bridge.parse_publish(first, body), bool(first & 1)))
                elif kind == 8:
                    self.subscribed.append(body[4:-1].decode())
                    self.client.sendall(b"\x90\x03\x00\x01\x00")
        except (OSError, mqtt.MqttError):
            pass

    def say(self, topic, payload):
        self.client.sendall(bridge.publish_frame(topic, payload))


def wait(condition, seconds=3):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class Lights(unittest.TestCase):
    def test_single_key_wins_over_all(self):
        lights = bridge.Lights()
        lights.command("all", json.dumps({"state": "ON", "color": {"r": 10, "g": 20, "b": 30}}))
        lights.command("key_3", json.dumps({"state": "ON", "color": {"r": 200, "g": 0, "b": 0}, "brightness": 128}))
        colors = lights.colors()
        self.assertEqual((len(colors), colors[1], colors[3]), (16, (10, 20, 30), (100, 0, 0)))
        lights.command("all", '{"state": "OFF"}')
        self.assertEqual(list(lights.colors()), [3])

    def test_bad_commands_change_nothing(self):
        lights = bridge.Lights()
        for bad in ("no json", '{"color": {"r": 1}}', '{"brightness": "x"}', "[1]"):
            self.assertIsNone(lights.command("all", bad), bad)
        self.assertEqual(lights.colors(), {})


class Priority(unittest.TestCase):
    def test_keys_of_the_window_are_left_alone(self):
        pad = FakePad()
        b = bridge.Bridge(None, lambda: pad)
        b.lights.state.clear()
        b.lights.command("key_3", '{"state": "ON", "color": {"r": 0, "g": 255, "b": 0}}')
        try:
            claims.claim("pc", {3}, 5)
            b.update_device(False, 100.0)
            self.assertEqual((pad.leds, claims.claimed("ha")), ({}, {3}))
            claims.claim("pc", set(), 5)
            b.update_device(False, 100.1)                      # freed: coloured again at once
            self.assertEqual(pad.leds, {3: (0, 255, 0)})
            claims.claim("pc", {3}, 5)
            b.update_device(False, 100.2)
            self.assertEqual(pad.cleared, [])                  # must not erase the window's colour
            claims.claim("pc", {3}, -1)
            self.assertEqual(claims.claimed("pc"), set())      # expired
        finally:
            claims.claim("pc", set(), 0)


class Restart(unittest.TestCase):
    def test_colours_come_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, mqtt.CONFIG = mqtt.CONFIG, os.path.join(tmp, "mqtt.json")
            try:
                first = bridge.Bridge(None)
                first.lights.command("key_3", '{"state": "ON", "color": {"r": 200, "g": 0, "b": 0}}')
                first.lights.save()
                self.assertEqual(bridge.Bridge(None).lights.colors(), {3: (200, 0, 0)})
                with open(bridge.lights_file(), "w") as f:
                    f.write("[broken")
                self.assertEqual(bridge.Bridge(None).lights.colors(), {})
            finally:
                mqtt.CONFIG = old


class Names(unittest.TestCase):
    def test_exposed(self):
        cfg = {**mqtt.DEFAULTS, "expose": "all", "expose_layers": [1, 5]}
        names = mqtt.exposed_names(cfg)
        self.assertEqual(len(names), 52)
        self.assertIn("layer5_knob_3_right", names)
        self.assertEqual(mqtt.display_name("layer5_layer_button"), "Layer 5 Layer button")
        self.assertEqual(mqtt.exposed_names(mqtt.DEFAULTS), [])


class Session(unittest.TestCase):
    def test_lights_and_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, mqtt.CONFIG = mqtt.CONFIG, os.path.join(tmp, "mqtt.json")
            try:
                broker = FakeBroker()
                broker.start()
                mqtt.save_config({**mqtt.DEFAULTS, "host": "127.0.0.1", "port": broker.port, "leds": "each",
                                  "expose": "all"})
                pad, keys = FakePad(), []
                b = bridge.Bridge(lambda name, pressed: name and keys.append((name, pressed)), lambda: pad)
                thread = threading.Thread(target=b.run, daemon=True)
                thread.start()
                self.assertTrue(wait(lambda: broker.subscribed), "no subscription")
                self.assertEqual(broker.subscribed, ["vbestlife_macropad/light/+/set"])
                self.assertIn(b"offline", broker.connect_body)                       # last will
                configs = [t for t, p, _ in broker.published if t.endswith("/config") and p]
                self.assertEqual(len(configs), 17)
                light = json.loads(next(p for t, p, _ in broker.published if t.endswith("/key_7/config")))
                self.assertTrue(light["retain"])                    # the server keeps the last colour
                self.assertNotIn("availability_topic", light)       # so it can be set while the PC is off
                self.assertIn(("vbestlife_macropad/status", "online", True), broker.published)
                broker.say("vbestlife_macropad/light/key_7/set", json.dumps(
                    {"state": "ON", "color": {"r": 0, "g": 255, "b": 0}}))
                self.assertTrue(wait(lambda: pad.leds.get(7) == (0, 255, 0)), pad.leds)
                broker.say("vbestlife_macropad/light/key_7/set", '{"state": "OFF"}')
                self.assertTrue(wait(lambda: 7 not in pad.leds))
                self.assertTrue(wait(lambda: [0xF7, 1, bridge.REPORT_TTL] in pad.sent))
                os.write(pad.w, bytes([3, 0xF7, 5, 1, 2]) + bytes(60))              # key 5 down on layer 2
                self.assertTrue(wait(lambda: ("layer2_button_5", True) in keys), keys)
                b.stop.set()
                thread.join(3)
                self.assertTrue(wait(lambda: ("vbestlife_macropad/status", "offline", True) in broker.published))
            finally:
                mqtt.CONFIG = old


if __name__ == "__main__":
    unittest.main()
