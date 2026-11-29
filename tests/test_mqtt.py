"""Tests for the Home Assistant connection, against a small fake broker on this computer."""
import base64, json, os, socket, stat, sys, tempfile, threading, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401  (must come before the program is imported)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MACROPAD_LANG"] = "en"

from vbmacropad import core as c  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402
from vbmacropad.homeassistant import mqtt  # noqa: E402


class Broker(threading.Thread):
    """Accepts connections and records what is published."""

    def __init__(self, code=0):
        super().__init__(daemon=True)
        self.code, self.logins, self.messages = code, [], []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                try:
                    self.serve(conn)
                except OSError:
                    pass

    def serve(self, conn):
        stream = conn.makefile("rb")
        while True:
            first = stream.read(1)
            if not first:
                return
            length = shift = 0
            while True:
                byte = stream.read(1)[0]
                length |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            body = stream.read(length)
            kind = first[0] >> 4
            if kind == 1:
                self.logins.append(body)
                conn.sendall(bytes([0x20, 2, 0, self.code]))
            elif kind == 3:
                n = int.from_bytes(body[:2], "big")
                topic, number, payload = body[2:2 + n].decode(), body[2 + n:4 + n], body[4 + n:].decode()
                self.messages.append((topic, payload, bool(first[0] & 1)))
                conn.sendall(bytes([0x40, 2]) + number)
            elif kind == 14:
                return

    def stop(self):
        self.server.close()


class Mqtt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, mqtt.CONFIG = mqtt.CONFIG, os.path.join(self.tmp.name, "mqtt.json")
        self.broker = Broker()
        mqtt.save_config({"host": "127.0.0.1", "port": self.broker.port, "user": "u", "password": "secret"})

    def tearDown(self):
        self.broker.stop()
        mqtt.CONFIG = self.old
        self.tmp.cleanup()

    def test_settings_are_private(self):
        self.assertEqual(stat.S_IMODE(os.stat(mqtt.CONFIG).st_mode), 0o600)

    def test_first_press_announces_then_triggers(self):
        mqtt.fire("Licht Büro")
        mqtt.fire("Licht Büro")
        topic = "homeassistant/event/vbestlife_macropad/licht_buero/config"
        press = "vbestlife_macropad/licht_buero"
        self.assertEqual([m[0] for m in self.broker.messages], [topic, press, press])
        self.assertEqual(json.loads(self.broker.messages[1][1]), {"event_type": "click"})
        data = json.loads(self.broker.messages[0][1])
        self.assertEqual((data["name"], data["unique_id"], data["state_topic"], data["event_types"]),
                         ("Licht Büro", "vbestlife_macropad_licht_buero", press, ["click"]))
        self.assertEqual([m[2] for m in self.broker.messages], [True, False, False])   # never retain a press
        self.assertIn(b"secret", self.broker.logins[0])

    def test_announce_removes_old_entries_also_after_a_prefix_change(self):
        mqtt.announce(["A", "B"])
        cfg = mqtt.load_config()
        cfg["prefix"], cfg["topic"] = "ha", "desk"
        mqtt.save_config(cfg)
        self.broker.messages.clear()
        self.assertEqual(mqtt.announce(["A"]), 1)
        deleted = [t for t, payload, _ in self.broker.messages if payload == ""]
        self.assertEqual(len(deleted), 2)
        self.assertTrue(all(t.startswith("homeassistant/") for t in deleted))
        topic, payload, retain = self.broker.messages[-1]
        self.assertTrue(topic.startswith("ha/") and retain)
        self.assertEqual(json.loads(payload)["state_topic"], "desk/a")

    def test_without_discovery_only_presses_are_sent(self):
        mqtt.announce(["A"])
        cfg = mqtt.load_config()
        cfg["discovery"] = False
        mqtt.save_config(cfg)
        self.broker.messages.clear()
        self.assertEqual(mqtt.announce(["A"]), 0)                   # removes what was announced
        mqtt.fire("A")
        self.assertEqual([m[1] for m in self.broker.messages], ["", '{"event_type": "click"}'])

    def test_every_key_and_knob_has_its_own_trigger(self):
        inputs = [mqtt.input_id(1, key) for key in range(1, 26)]
        self.assertEqual(len(set(inputs)), 25)
        self.assertEqual((inputs[0], inputs[15], inputs[16], inputs[24]),
                         ("button_1", "button_16", "knob_1_left", "knob_3_right"))
        self.assertEqual(mqtt.display_name("button_5"), "Key 5")
        self.assertEqual(mqtt.display_name(mqtt.input_id(2, 5)), "Layer 2 Key 5")
        self.assertEqual(mqtt.display_name("Scene"), "Scene")
        self.assertEqual(kde.trigger_names({}), [])                 # only assigned keys are announced
        mqtt.announce(["button_1"])
        self.broker.messages.clear()
        self.assertEqual(mqtt.announce([]), 0)
        self.assertEqual(self.broker.messages,                      # ... and removed when unassigned
                         [("homeassistant/event/vbestlife_macropad/button_1/config", "", True)])

    def test_a_moved_key_reports_its_new_position(self):
        old = kde.TABLE, kde.LOCKS, kde.key_owner
        kde.TABLE = os.path.join(self.tmp.name, "t.json")
        kde.LOCKS = os.path.join(self.tmp.name, "l.json")
        kde.key_owner = lambda letter: ""
        try:
            cfg = {1: [c.Action() for _ in range(25)], 2: [c.Action() for _ in range(25)]}
            cfg[1][2] = cfg[2][2] = kde.action_for(kde.letter_for_launch("mqtt", "Test"))
            kde.bind_inputs(cfg)
            values = [kde.load()[kde.letter_of(cfg[layer][2])]["value"] for layer in (1, 2)]
            self.assertEqual(values, ["button_3", "layer2_button_3"])
            cfg[1][20], cfg[1][2] = cfg[1][2], c.Action()
            kde.bind_inputs(cfg)
            self.assertEqual(kde.load()[kde.letter_of(cfg[1][20])]["value"], "knob_2_press")
        finally:
            kde.TABLE, kde.LOCKS, kde.key_owner = old

    def test_errors_are_reported(self):
        self.broker.code = 5
        with self.assertRaisesRegex(mqtt.MqttError, "password"):
            mqtt.check()
        cfg = mqtt.load_config()
        cfg["enabled"] = False
        with self.assertRaises(mqtt.MqttError):
            mqtt.check(cfg)
        self.broker.stop()
        cfg["enabled"], cfg["port"] = True, 1
        with self.assertRaises(mqtt.MqttError):
            mqtt.check(cfg)
        for bad in ("a b", "a/#", "+"):
            with self.assertRaises(ValueError):
                mqtt.clean_prefix(bad)

    def test_key_function_and_password_stay_apart(self):
        value = kde.normalize_value("mqtt", "  Fan   office ")
        self.assertEqual(value, "Fan office")
        table = {"a": {"target": kde.LAUNCH, "op": "mqtt", "value": value, "label": value},
                 "b": {"target": kde.LAUNCH, "op": "multi", "label": "x",
                       "value": kde.pack_steps([("mqtt", "Scene", ""), ("wait", "1", "")])}}
        self.assertEqual(kde.trigger_names(table), ["Fan office", "Scene"])
        self.assertNotIn("secret", kde.desktop_file(table))
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.tmp.name           # not the service that may be running here
        try:
            kde.run_start("mqtt", base64.urlsafe_b64encode(value.encode()).decode().rstrip("="))
        finally:
            if runtime is None:
                del os.environ["XDG_RUNTIME_DIR"]
            else:
                os.environ["XDG_RUNTIME_DIR"] = runtime
        self.assertEqual(self.broker.messages[-1][0], "vbestlife_macropad/fan_office")


if __name__ == "__main__":
    unittest.main()
