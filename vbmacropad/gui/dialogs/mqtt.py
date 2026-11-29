"""Home Assistant (MQTT) dialogs."""
import threading

from PyQt6.QtCore import (Qt, QTimer, pyqtSignal)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit, QDialog,
    QDialogButtonBox, QFormLayout, QSizePolicy, QCheckBox, QSpinBox, QTreeWidget, QTreeWidgetItem)

from vbmacropad import core as c
from vbmacropad.homeassistant import mqtt
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import hint
from vbmacropad.storage import layer_names


# ---------------------------------------------------------------- Home Assistant
class KeySelectDialog(QDialog):
    """Tick the keys (per layer) that Home Assistant should show."""

    def __init__(self, parent, selected):
        super().__init__(parent)
        self.setWindowTitle(T("Tasten für Home Assistant"))
        self.resize(360, 560)
        lay = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        chosen = set(selected)
        for layer in c.LAYERS:
            top = QTreeWidgetItem(self.tree, [layer_names.title(layer)])
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            for key in list(range(1, c.N_KEYS + 1)) + [c.BUTTON_KEY]:
                item = QTreeWidgetItem(top, [c.key_label(key)])
                name = mqtt.input_id(layer, key)
                item.setData(0, Qt.ItemDataRole.UserRole, name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked if name in chosen else Qt.CheckState.Unchecked)
            top.setExpanded(layer == 1)
        lay.addWidget(self.tree, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            out += [top.child(j).data(0, Qt.ItemDataRole.UserRole) for j in range(top.childCount())
                    if top.child(j).checkState(0) == Qt.CheckState.Checked]
        return out


class MqttDialog(QDialog):
    """Connection to the MQTT broker that Home Assistant uses. Stored in its own file, see macropad_mqtt."""
    saved = pyqtSignal()

    def __init__(self, parent, names):
        super().__init__(parent)
        self.setWindowTitle(T("Home Assistant (MQTT)"))
        self.names = names
        self.old = mqtt.load_config()
        self.job = None
        lay = QVBoxLayout(self)
        lay.addWidget(hint(T("Trag hier den MQTT-Server ein, den Home Assistant benutzt. Das Makropad erscheint "
                             "dann dort als Gerät, und jede Taste als Auslöser für Automationen.")))
        form = QFormLayout()
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setMinimumHeight(self.state.fontMetrics().lineSpacing() * 2 + 4)   # room for error texts
        self.state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(T("Verbindung:"), self.state)
        self.enabled = QCheckBox(T("MQTT einschalten"))
        self.enabled.setChecked(self.old["enabled"])
        form.addRow("", self.enabled)
        self.host = QLineEdit(self.old["host"])
        self.host.setPlaceholderText(T("IP-Adresse oder Rechnername"))
        form.addRow(T("Server:"), self.host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(self.old["port"])
        form.addRow(T("Port:"), self.port)
        self.user = QLineEdit(self.old["user"])
        self.user.setPlaceholderText(T("leer = ohne Anmeldung"))
        form.addRow(T("Benutzer:"), self.user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        if self.old["password"]:
            self.password.setPlaceholderText(T("leer = gespeichertes Passwort behalten"))
        eye = self.password.addAction(icon("view-visible"), QLineEdit.ActionPosition.TrailingPosition)
        eye.setToolTip(T("Passwort anzeigen"))
        eye.triggered.connect(lambda: self.password.setEchoMode(
            QLineEdit.EchoMode.Normal if self.password.echoMode() == QLineEdit.EchoMode.Password
            else QLineEdit.EchoMode.Password))
        form.addRow(T("Passwort:"), self.password)
        self.tls = QCheckBox(T("Verschlüsselt verbinden (TLS)"))
        self.tls.setChecked(self.old["tls"])
        self.tls.toggled.connect(lambda on: self.port.setValue(8883 if on else 1883)
                                 if self.port.value() in (1883, 8883) else None)
        form.addRow("", self.tls)
        self.topic = QLineEdit(self.old["topic"])
        self.topic.setPlaceholderText(T("leer = {name}").format(name=mqtt.NODE))
        form.addRow(T("Topic-Präfix:"), self.topic)
        self.discovery = QCheckBox(T("Bei Home Assistant automatisch anmelden"))
        self.discovery.setChecked(self.old["discovery"])
        form.addRow(T("HA-Erkennung:"), self.discovery)
        self.prefix = QLineEdit(self.old["prefix"])
        self.prefix.setPlaceholderText(T("leer = {name}").format(name=mqtt.DEFAULT_PREFIX))
        self.discovery.toggled.connect(self.prefix.setEnabled)
        self.prefix.setEnabled(self.discovery.isChecked())
        form.addRow(T("HA-Präfix:"), self.prefix)
        self.long_ms = QSpinBox()
        self.long_ms.setRange(300, 3000)
        self.long_ms.setSingleStep(50)
        self.long_ms.setSuffix(" ms")
        self.long_ms.setValue(self.old["long_ms"])
        form.addRow(T("Hold ab:"), self.long_ms)
        self.double_ms = QSpinBox()
        self.double_ms.setRange(0, 1000)
        self.double_ms.setSingleStep(50)
        self.double_ms.setSuffix(" ms")
        self.double_ms.setSpecialValueText(T("aus"))
        self.double_ms.setValue(self.old["double_ms"])
        self.double_ms.setToolTip(T("So lange wartet ein Klick, ob noch ein zweiter folgt. "
                                    "„aus“ schickt ihn sofort, dann gibt es keinen Doppelklick."))
        form.addRow(T("Zeit für Doppelklick:"), self.double_ms)
        # what Home Assistant gets to see
        self.exposed = list(self.old["exposed"])
        self.expose = QComboBox()
        for key, text in (("assigned", "Nur Tasten, die mit Home Assistant belegt sind"),
                          ("all", "Alle Tasten der gewählten Ebenen"), ("selected", "Eigene Auswahl")):
            self.expose.addItem(T(text), key)
        self.expose.setCurrentIndex(max(self.expose.findData(self.old["expose"]), 0))
        self.expose.setToolTip(T("Tasten ohne Home-Assistant-Belegung brauchen die Custom-Firmware. Ihre "
                                 "normale Funktion senden sie weiterhin: für reine HA-Tasten „Nicht belegt“ wählen."))
        form.addRow(T("Tasten in HA:"), self.expose)
        row = QHBoxLayout()
        self.layer_checks = []
        for n in c.LAYERS:
            box = QCheckBox(str(n))
            box.setChecked(n in self.old["expose_layers"])
            row.addWidget(box)
            self.layer_checks.append(box)
        row.addStretch()
        self.layers_widget = QWidget()
        self.layers_widget.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.layers_label = QLabel(T("Ebenen:"))
        form.addRow(self.layers_label, self.layers_widget)
        self.pick = QPushButton()
        self.pick.setAutoDefault(False)
        self.pick.clicked.connect(lambda _c=False: self.pick_keys())
        self.pick_label = QLabel("")
        form.addRow(self.pick_label, self.pick)
        self.leds = QComboBox()
        for key, text in (("off", "Aus"), ("all", "Ein Licht für alle LEDs"),
                          ("each", "Ein Licht für alle und jede Taste einzeln")):
            self.leds.addItem(T(text), key)
        self.leds.setCurrentIndex(max(self.leds.findData(self.old["leds"]), 0))
        self.leds.setToolTip(T("Home Assistant kann Farbe und Helligkeit setzen. Die Farben liegen über der normalen "
                               "Beleuchtung und werden nicht im Makropad gespeichert."))
        form.addRow(T("LEDs in HA steuern:"), self.leds)
        if getattr(parent, "custom_firmware", None) is False:
            for widget in (self.expose, self.leds, *self.layer_checks, self.pick):
                widget.setEnabled(False)
                widget.setToolTip(T("Braucht die Custom-Firmware."))
        self.expose.currentIndexChanged.connect(lambda _i: self.show_expose())
        lay.addLayout(form)
        self.show_expose()
        lay.addWidget(hint(T("Gespeichert wird in einer eigenen Datei, lesbar nur für dich: {file}. Ohne TLS "
                             "geht das Passwort unverschlüsselt durch dein Netzwerk.").format(file=mqtt.CONFIG)))
        self.test = QPushButton(icon("network-connect"), T("Speichern, testen und Tasten anmelden"))
        self.test.setAutoDefault(False)
        self.test.clicked.connect(lambda _c=False: self.register())
        lay.addWidget(self.test)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText(T("Speichern"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(T("Abbrechen"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(520)
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self._poll)
        if self.old["enabled"] and self.old["host"]:
            self._run(lambda: mqtt.check(self.old) or T("Verbunden mit {server}").format(
                server=f"{self.old['host']}:{self.old['port']}"))
        else:
            self.state.setText(T("Nicht eingerichtet") if not self.old["host"] else T("MQTT ist ausgeschaltet."))

    # -- talking to the broker must not freeze the window
    def _run(self, work):
        job = self.job = {}

        def run():
            try:
                job["text"] = work()
            except (OSError, ValueError) as e:
                log.warning("MQTT: %s", e)
                job["text"] = str(e)
        self.state.setText(T("Verbinde …"))
        self.test.setEnabled(False)
        job["thread"] = threading.Thread(target=run, daemon=True)
        job["thread"].start()
        self.poll.start()

    def _poll(self):
        if self.job and not self.job["thread"].is_alive():
            self.poll.stop()
            self.state.setText(self.job.get("text", ""))
            self.test.setEnabled(True)

    # -- settings
    def config(self):
        """The settings as entered. Raises ValueError."""
        current = mqtt.load_config()
        user = self.user.text().strip()
        cfg = {**current, "enabled": self.enabled.isChecked(), "host": self.host.text().strip(),
               "port": self.port.value(), "user": user, "tls": self.tls.isChecked(),
               "password": (self.password.text() or current["password"]) if user else "",
               "topic": mqtt.clean_prefix(self.topic.text()), "discovery": self.discovery.isChecked(),
               "prefix": mqtt.clean_prefix(self.prefix.text()),
               "long_ms": self.long_ms.value(), "double_ms": self.double_ms.value(),
               "expose": self.expose.currentData(), "exposed": list(self.exposed), "leds": self.leds.currentData(),
               "expose_layers": [n for n, box in enumerate(self.layer_checks, 1) if box.isChecked()] or [1]}
        if (cfg["host"], cfg["port"]) != (current["host"], current["port"]):
            cfg["announced"] = []                           # another server knows nothing yet
        return cfg

    def show_expose(self):
        mode = self.expose.currentData()
        for widget in (self.layers_label, self.layers_widget):
            widget.setVisible(mode == "all")
        for widget in (self.pick_label, self.pick):
            widget.setVisible(mode == "selected")
        self.pick.setText(T("Tasten auswählen … ({n} gewählt)").format(n=len(self.exposed)))
        self.adjustSize()

    def pick_keys(self):
        dialog = KeySelectDialog(self, self.exposed)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.exposed = dialog.selected()
            self.show_expose()

    def save(self):
        try:
            mqtt.save_config(self.config())
            self.saved.emit()
            return True
        except (OSError, ValueError) as e:
            self.state.setText(str(e))
            return False

    def all_names(self):
        """The assigned keys plus the ones chosen to be shown."""
        extra = mqtt.exposed_names(mqtt.load_config())
        return list(self.names) + [n for n in extra if n not in self.names]

    def register(self):
        if self.save():
            names = self.all_names()
            self._run(lambda: T("Verbindung klappt. {n} Auslöser angemeldet.").format(n=mqtt.announce(names)))

    def accept(self):
        if self.save():
            super().accept()
