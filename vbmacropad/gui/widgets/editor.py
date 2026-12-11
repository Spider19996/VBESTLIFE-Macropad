"""Editor for the function of one key."""
import os
import subprocess

from PyQt6.QtCore import (Qt, pyqtSignal)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QToolButton,
    QComboBox, QLineEdit, QFileDialog, QDialog, QStackedWidget, QFormLayout, QSizePolicy, QCheckBox, QCompleter)

from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad import i18n
from vbmacropad.homeassistant import mqtt
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.widgets.inputs import CaptureDialog, ChordInput
from vbmacropad.gui.widgets.pickers import DelayDialog, KeyPicker, fill_grouped, first_choice, open_shortcut_settings
from vbmacropad.gui.widgets.functions import FunctionTree, function_groups
from vbmacropad.gui.dialogs.multi import ErrorLabel, MultiDialog
from vbmacropad.gui.dialogs.basic import tool_button
from vbmacropad.gui.widgets.blackscreen_options import BlackScreenOptions


# ---------------------------------------------------------------- action editor
class ActionEditor(QWidget):
    """Edits the action of the selected key."""
    applied = pyqtSignal(object)
    events_changed = pyqtSignal()

    PAGES = ["off", "combo", "sequence", "text", "media", "mouse", "shortcut", "audio", "launch", "layer"]

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.kind = QComboBox()
        for text in (T("Nicht belegt"), T("Tastenkombination"), T("Tasten nacheinander"),
                     T("Text eingeben"), T("Medien und System"), T("Maus"),
                     T("Fertige Kurzbefehle")) + ((T("Audio (über KDE)"), T("Starten")) if kde.available() else ()):
            self.kind.addItem(text)
        self.kind.hide()                                   # holds the current page; chosen via the list
        # small button next to the search field (placed there by the window, with the other two)
        self.record_button = tool_button("media-record", T("Taste oder Maus aufnehmen") + "\n"
                                         + T("Einfach drücken, was die Taste senden soll: Tastatur, Kombination, "
                                             "Maustaste, Mausrad oder Medientaste."), "⏺")
        self.record_button.clicked.connect(lambda _c=False: self.record())
        self.functions = FunctionTree()
        lay.addWidget(self.functions, 1)

        self.stack = QStackedWidget()
        self.stack.addWidget(QWidget())                                         # off

        self.combo = ChordInput(single=True)                                   # combination
        self.stack.addWidget(self._with_clear(self.combo))

        self.sequence = ChordInput(single=False)                               # sequence
        self.stack.addWidget(self._with_clear(self.sequence))

        page = QWidget()                                                        # text
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.text = QLineEdit()
        self.layout_box = QComboBox()
        self.layout_box.addItem("Deutsch (QWERTZ)", "de")
        self.layout_box.addItem("English (US)", "us")
        self.layout_box.setCurrentIndex(0 if i18n.LANG == "de" else 1)
        pl.addWidget(self.text)
        pl.addWidget(self.layout_box)
        self.stack.addWidget(page)

        page = QWidget()                                                        # media and system
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.media = QComboBox()
        groups = [(g, [(lbl, usage) for _, lbl, usage in items]) for g, items in c.MEDIA_GROUPS]
        groups.insert(2, ("Mikrofon", [(lbl, "mic:" + name) for name, lbl, _, _ in c.MICROPHONE]))
        fill_grouped(self.media, groups)
        pl.addWidget(self.media)
        self.mic_button = QPushButton(icon("preferences-desktop-keyboard-shortcut"), T("KDE-Kurzbefehle öffnen"))
        self.mic_button.clicked.connect(open_shortcut_settings)
        pl.addWidget(self.mic_button)
        self.media.currentIndexChanged.connect(self._mic_help)
        self.media_knob_button = QPushButton(icon("audio-volume-high"), T("Ganzen Regler belegen"))
        self.media_knob_button.setToolTip(T("links leiser, drücken stumm, rechts lauter"))
        pl.addWidget(self.media_knob_button)
        self.is_knob = False                                    # set by the window: a knob is selected
        self.stack.addWidget(page)

        page = QWidget()                                                        # mouse
        pf = QFormLayout(page)
        pf.setContentsMargins(0, 0, 0, 0)
        self.mouse = QComboBox()
        for name, lbl, _ in c.MOUSE_ACTIONS:
            self.mouse.addItem(T(lbl), name)             # names: findData cannot search for tuples
        self.mouse_mod = QComboBox()
        for name in c.MOUSE_MODS:
            self.mouse_mod.addItem(c.display_key(name) if name else T("Keiner"), name)
        pf.addRow(T("Mausaktion"), self.mouse)
        pf.addRow(T("Modifier"), self.mouse_mod)
        self.stack.addWidget(page)

        page = QWidget()                                                        # ready-made shortcuts
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.shortcut = QComboBox()
        self.shortcut.addItem(T("Bitte auswählen …"), None)
        fill_grouped(self.shortcut, [(g, items) for g, items in c.SHORTCUT_GROUPS])
        self.shortcut.setCurrentIndex(0)
        pl.addWidget(self.shortcut)
        page.setToolTip(T("Standard-Tastenkürzel von KDE Plasma und üblichen Programmen. "
                          "Haben Sie sie dort geändert, gilt Ihre Einstellung."))
        self.stack.addWidget(page)

        self._mic_help()
        page = QWidget()                                                        # audio via KDE
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.audio_target = QComboBox()
        self.audio_target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.audio_op = QComboBox()
        for op, text in kde.OPS:
            self.audio_op.addItem(T(text), op)
        self._fill_targets()
        pl.addWidget(self.audio_target)
        pl.addWidget(self.audio_op)
        self.pair_box = QWidget()                       # the two outputs of "other output"
        pf = QGridLayout(self.pair_box)                  # labels left, device names get the whole width
        pf.setContentsMargins(0, 0, 0, 0)
        pf.setColumnStretch(1, 1)
        self.pair = [QComboBox(), QComboBox()]
        for i, box in enumerate(self.pair):
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            pf.addWidget(QLabel(T("Ausgabe {n}:").format(n=i + 1)), i, 0)
            pf.addWidget(box, i, 1)
        self.pair_box.setToolTip(T("Regelt immer die Ausgabe von beiden, die gerade nicht aktiv ist."))
        pl.addWidget(self.pair_box)
        self.pair_changed = lambda: None
        self.knob_button = QPushButton(icon("audio-volume-high"), T("Ganzen Regler belegen"))
        self.knob_button.setToolTip(T("links leiser, drücken stumm, rechts lauter"))
        pl.addWidget(self.knob_button)
        page.setToolTip(T("Beim „Anwenden“ wird der KDE-Eintrag „Makropad“ angelegt. KDE führt "
                          "die Funktionen selbst aus."))
        self.stack.addWidget(page)
        self.letters_in_use = lambda: ()
        self.input_id = lambda: mqtt.input_id(1, 1)             # trigger id of the selected key

        page = QWidget()                                                        # start something
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        self.launch_kind = "program"
        self.program = QComboBox()
        self.program.setEditable(True)                      # typing filters the list
        self.program.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.program.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.program.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.program.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        pl.addWidget(self.program)
        self.launch_row = QWidget()
        row = QHBoxLayout(self.launch_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.launch_value = QLineEdit()
        row.addWidget(self.launch_value, 1)
        self.browse = tool_button("folder-open", T("Ordner wählen"), "…")
        row.addWidget(self.browse)
        pl.addWidget(self.launch_row)
        self.multi_button = QPushButton(icon("view-list-details"), T("Aktionen bearbeiten …"))
        self.multi_button.clicked.connect(lambda _c=False: self.edit_multi())
        pl.addWidget(self.multi_button)
        self.multi_steps, self.multi_name = [], ""
        self.black_row = BlackScreenOptions()
        self.black_row.changed.connect(self._apply)
        pl.addWidget(self.black_row)
        self.events_row = QWidget()
        grid = QGridLayout(self.events_row)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(QLabel(T("An Home Assistant senden:")), 0, 0, 1, 3)
        self.event_boxes = {}
        for i, (event, text, tip) in enumerate((
                ("press", "press", "Sofort beim Herunterdrücken, noch vor click, double_click oder hold."),
                ("click", "click", "Kurz gedrückt."),
                ("double_click", "double_click", "Zweimal kurz gedrückt. Ausgeschaltet kommt click sofort."),
                ("hold", "hold", "Lange gedrückt."),
                ("release", "release", "Losgelassen."))):
            box = QCheckBox(text)
            box.setToolTip(T(tip))
            box.toggled.connect(lambda on, e=event: self.toggle_event(e, on))
            grid.addWidget(box, 1 + i // 3, i % 3)
            self.event_boxes[event] = box
        pl.addWidget(self.events_row)
        self.launch_name = QLineEdit()
        self.launch_name.setPlaceholderText(T("Name auf der Taste (freiwillig)"))
        self.launch_name.setMaxLength(40)
        pl.addWidget(self.launch_name)
        tip = T("Mit der Eingabetaste bestätigen. Beim „Anwenden“ zeigt das Programm vorher, "
                "was in KDE eingetragen wird.")
        self.launch_value.setToolTip(tip)
        self.launch_name.setToolTip(tip)
        self.stack.addWidget(page)

        self.stack.addWidget(QWidget())                                         # layer: nothing to fill in
        self.layer_value = "next"
        self.layer_count = 0                                    # set by the window: 0 = firmware cannot do it
        self.layers_unavailable = False                         # original firmware: show them greyed out

        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.delay_button = QPushButton(icon("chronometer"), T("Pausen einstellen …"))
        self.delay_button.clicked.connect(self.edit_delays)
        lay.addWidget(self.stack)
        lay.addWidget(self.delay_button)
        self.kind.currentIndexChanged.connect(
            lambda i: self.delay_button.setVisible(self.PAGES[i] in ("sequence", "text")))
        self.delay_button.setVisible(False)
        self.error = ErrorLabel()
        self.error.setStyleSheet("color: #d04040")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        for hidden in (self.media, self.shortcut, self.audio_target, self.audio_op):
            hidden.hide()                                  # their value is set by the function list
        self.mouse.hide()
        label = self.mouse.parentWidget().layout().labelForField(self.mouse)
        if label:
            label.hide()
        self._outputs = False                              # forces the first fill of the list
        self.fill_functions()
        self.functions.chosen.connect(self._choose)
        self.program.activated.connect(self._apply)
        self.launch_value.editingFinished.connect(self._apply)  # not on every letter typed
        self.launch_name.editingFinished.connect(self._apply)
        self.browse.clicked.connect(self._browse)
        self.functions.drag_done.connect(self.mark_function)    # pressing for a drag moved the highlight
        for box in self.pair:
            box.activated.connect(self._pair_edited)

        self.kind.currentIndexChanged.connect(self._page)
        self.raw = None
        self._loading = False                       # True while load() fills the fields
        # every change goes to the selected key right away (the device is only written on demand)
        for signal_ in (self.kind.currentIndexChanged, self.combo.changed, self.sequence.changed,
                        self.text.textEdited, self.layout_box.currentIndexChanged,
                        self.media.currentIndexChanged, self.mouse.currentIndexChanged,
                        self.mouse_mod.currentIndexChanged,
                        self.shortcut.currentIndexChanged, self.audio_target.currentIndexChanged,
                        self.audio_op.currentIndexChanged):
            signal_.connect(self._apply)

    def record(self):
        dialog = CaptureDialog(self.window())
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.action is not None:
            self.take_recorded(dialog.action)

    def take_recorded(self, action):
        self.load(action)
        self.error.clear()
        self.raw = None
        self._fit_fields()
        self.applied.emit(action)

    def _mic_help(self, *_):
        """Only the microphone volume needs setting up: a button (explanation as tool tip), no text."""
        data = self.media.currentData()
        name = data[4:] if isinstance(data, str) else None
        self.mic_button.setVisible(name not in (None, "mute"))
        if name in (None, "mute"):
            return
        key = c.MIC_BY_NAME[name].upper()
        action = T("Mikrofonlautstärke erhöhen") if name == "up" else T("Mikrofonlautstärke verringern")
        tip = T("Sendet {key}. Einmal einrichten: erst „Anwenden“, dann in den KDE-Kurzbefehlen unter "
                "„Audio-Lautstärke“ bei „{action}“ einen eigenen Kurzbefehl hinzufügen und diese "
                "Makropad-Taste drücken.").format(key=key, action=action)
        if kde.available():
            tip += "\n\n" + T("Einfacher: den Eintrag „Mikro {what}“ nehmen, der richtet sich selbst ein.").format(
                what=T("lauter") if name == "up" else T("leiser"))
        self.mic_button.setToolTip(tip)

    def refill_functions(self):
        """After something in the list was renamed."""
        self._filled_layers = None
        self.fill_functions()

    def fill_functions(self):
        """(Re)build the function list when the set of audio outputs has changed."""
        outputs = kde.outputs() if kde.available() else None
        grey = self.layers_unavailable
        layers = c.BASE_LAYERS if grey else self.layer_count
        if outputs != self._outputs or (layers, grey) != getattr(self, "_filled_layers", None):
            self._outputs, self._filled_layers = outputs, (layers, grey)
            self.functions.fill(function_groups(outputs, layers), disabled=(T("Ebenen"),) if grey else ())

    def _choose(self, page, value):
        """An entry of the function list was chosen: set the fields and apply."""
        self._loading = True
        try:
            if page == "layer":
                self.layer_value = value
            elif page == "media":
                self.media.setCurrentIndex(self.media.findData(value))
            elif page == "mouse":
                self.mouse.setCurrentIndex(self.mouse.findData(value))
            elif page == "shortcut":
                self.shortcut.setCurrentIndex(self.shortcut.findData(value))
            elif page == "launch":
                self.launch_value.clear()
                self.launch_name.clear()
                self.multi_steps, self.multi_name = [], ""
                self.program.setCurrentIndex(-1)
                self.show_launch(value)
            elif page == "audio":
                self.audio_target.setCurrentIndex(self.audio_target.findData(value[0]))
                self.audio_op.setCurrentIndex(self.audio_op.findData(value[1]))
            self.kind.setCurrentIndex(self.PAGES.index(page))
        finally:
            self._loading = False
        self._fit_fields()
        self.error.clear()
        if page == "launch" and value not in kde.NO_INPUT_KINDS:    # these need no input
            if value == "multi":
                self.multi_button.setFocus()
            else:
                (self.program if value == "program" else self.launch_value).setFocus()
            return                                          # applied once something is entered
        if page in ("combo", "sequence", "text"):
            # only choosing the input kind must not clear the key: apply once there is something
            field = {"combo": self.combo.chords, "sequence": self.sequence.chords, "text": self.text.text()}[page]
            (self.text if page == "text" else getattr(self, page)).setFocus()
            if not field:
                return
        self._apply()

    def mark_function(self):
        """Select the list entry that belongs to the fields."""
        page = self.PAGES[max(self.kind.currentIndex(), 0)]
        value = None
        if page == "layer":
            value = self.layer_value
        elif page == "media":
            value = self.media.currentData()
        elif page == "mouse":
            value = self.mouse.currentData()
        elif page == "shortcut":
            value = self.shortcut.currentData()
        elif page == "launch":
            value = self.launch_kind
        elif page == "audio":
            value = (self.audio_target.currentData(), self.audio_op.currentData())
        self.functions.select(page, value)

    def _fill_targets(self):
        """Audio outputs that exist right now, plus the microphone."""
        self.audio_target.clear()
        self.audio_target.addItem(T("Gerät wählen …"), None)
        if kde.available():
            for name, label in kde.outputs():
                self.audio_target.addItem(label, name)
        self.audio_target.addItem(T("Mikrofon (Standard)"), kde.MIC)
        self.audio_target.addItem(T("Andere Ausgabe"), kde.OTHER)

    def audio_action(self, op):
        """Macropad action for the chosen device and `op`. Raises ValueError."""
        letter = kde.letter_for(self.audio_target.currentData(), op, self.audio_target.currentText(),
                                self.letters_in_use(), self.current_pair())
        return kde.action_for(letter)

    def show_launch(self, kind):
        """Show the input fields for one kind of launch function."""
        self.launch_kind = kind
        if kind == "program" and not self.program.count():
            for label, path in kde.programs():
                self.program.addItem(label, path)
            self.program.setCurrentIndex(-1)
            self.program.lineEdit().setPlaceholderText(T("Programm suchen …"))
        self.program.setVisible(kind == "program")
        self.black_row.setVisible(kind == "blackscreen")
        if kind == "blackscreen" and not self.black_row.monitor.count():
            self.black_row.show_value()
        self.launch_row.setVisible(kind not in ("program", "multi") + kde.NO_INPUT_KINDS)
        multi = kind == "multi"
        self.multi_button.setVisible(multi)
        self.launch_name.setVisible(kind not in ("multi",) + kde.NO_INPUT_KINDS)   # they have their own name
        self.browse.setVisible(kind == "folder")
        name = self.input_id()
        self.events_row.setVisible(kind == "mqtt" and mqtt.can_press(name))
        self.show_events()
        self.launch_value.setPlaceholderText({"url": "example.org", "folder": "~/Downloads",
                                              "command": T("Befehl, z. B. konsole -e htop")}.get(kind, ""))

    def show_events(self):
        """Tick what the selected key sends; the last ticked one cannot be removed."""
        cfg = mqtt.load_config()
        name = self.input_id()
        wanted = mqtt.event_types(name, cfg) if mqtt.can_press(name) else []
        for event, box in self.event_boxes.items():
            box.blockSignals(True)
            box.setChecked(event in wanted)
            box.setEnabled(wanted != [event])
            box.blockSignals(False)

    def toggle_event(self, event, on):
        try:
            mqtt.set_event(self.input_id(), event, on)
        except OSError as e:
            self.error.setText(str(e))
            return
        self.show_events()
        self.events_changed.emit()

    @staticmethod
    def run_multi(dialog):
        return dialog.exec()

    def edit_multi(self):
        dialog = MultiDialog(self, self.multi_steps, self.multi_name)
        if self.run_multi(dialog) != QDialog.DialogCode.Accepted or not dialog.steps:
            return
        self.multi_steps, self.multi_name = dialog.steps, dialog.name.text().strip()
        self._apply()
        self.mark_function()

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, T("Ordner wählen"), os.path.expanduser("~"))
        if path:
            self.launch_value.setText(path)
            self._apply()

    def current_pair(self):
        return [box.currentData() for box in self.pair]

    def fill_pair(self):
        """Offer all outputs; preselect the pair in use, else the active output and a virtual (surround) one."""
        outputs = self._outputs or []
        names = [n for n, _ in outputs]
        wanted = next((e["pair"] for e in kde.load().values() if e["target"] == kde.OTHER), None)
        if not wanted and len(names) > 1:
            try:
                active = kde._run("pactl", "get-default-sink").strip()
            except (OSError, subprocess.SubprocessError):
                active = ""
            first = active if active in names else names[0]
            rest = [n for n in names if n != first]
            wanted = [first, next((n for n in rest if n.startswith("effect_input")), rest[0])]
        for i, box in enumerate(self.pair):
            box.blockSignals(True)
            box.clear()
            for name, label in outputs:
                box.addItem(label, name)
            if wanted:
                if box.findData(wanted[i]) < 0:
                    box.addItem(wanted[i], wanted[i])
                box.setCurrentIndex(box.findData(wanted[i]))
            box.blockSignals(False)

    def _pair_edited(self, *_):
        if self._loading:
            return
        if not kde.valid_pair(self.current_pair()):
            self.error.setText(T("Bitte zwei verschiedene Ausgaben wählen."))
            return
        self.error.clear()
        if kde.set_pair(self.current_pair()):
            self.pair_changed()

    def edit_delays(self):
        try:
            action = self.current()
        except ValueError as e:
            self.error.setText(str(e))
            return
        chords = action.chords if action and action.kind == c.KIND_KEYS else []
        if not chords:
            self.error.setText(T("Erst Tasten oder Text eingeben."))
            return
        dlg = DelayDialog(self, chords)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        for ch, ms in zip(chords, dlg.values()):
            ch.delay = ms
        self.load(c.Action(c.KIND_KEYS, chords=chords))      # shows text without pauses as text again
        self.applied.emit(c.Action(c.KIND_KEYS, chords=chords))

    def _page(self, i):
        """Show only the fields of the chosen type (hidden pages take no space)."""
        self.stack.setCurrentIndex(i)
        for n in range(self.stack.count()):
            w = self.stack.widget(n)
            w.setSizePolicy(QSizePolicy.Policy.Preferred,
                            QSizePolicy.Policy.Preferred if n == i else QSizePolicy.Policy.Ignored)
        self.stack.adjustSize()
        self._fit_fields()

    def _fit_fields(self):
        """Without input fields the space belongs to the function list."""
        other = self.PAGES[max(self.stack.currentIndex(), 0)] == "audio" and \
            self.audio_target.currentData() == kde.OTHER
        if other and not self.pair_box.isVisibleTo(self):
            self.fill_pair()
        self.pair_box.setVisible(other)
        page = self.PAGES[max(self.stack.currentIndex(), 0)]
        mic = page == "media" and isinstance(self.media.currentData(), str) \
            and self.media.currentData() != "mic:mute"               # muting needs no further fields
        knob = page == "media" and self.is_knob and self.knob_volume() is not None
        self.media_knob_button.setVisible(knob)
        self.stack.setVisible(page in ("combo", "sequence", "text", "mouse", "audio", "launch") or mic or knob)

    def knob_volume(self):
        """If the chosen media function is a volume function: the actions for (left, press, right)."""
        data = self.media.currentData()
        if data in (0xE9, 0xEA, 0xE2):                          # volume up / down / mute
            return [c.Action(c.KIND_MEDIA, media=m) for m in (0xEA, 0xE2, 0xE9)]
        if isinstance(data, str):                               # the same for the microphone (placeholders:
            return [c.mic_action(name) for name in ("down", "mute", "up")]   # see assign_knob_media)
        return None

    def _with_clear(self, w):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(w)
        pick = QToolButton()
        pick.setIcon(icon("input-keyboard"))
        if pick.icon().isNull():
            pick.setText("⌨")
        pick.setToolTip(T("Taste auswählen"))
        pick.clicked.connect(lambda: self._pick_into(w))
        h.addWidget(pick)
        b = QToolButton()
        b.setIcon(icon("edit-clear"))
        if b.icon().isNull():
            b.setText("✕")
        b.setToolTip(T("Leeren"))
        b.clicked.connect(w.clear_chords)
        h.addWidget(b)
        return box

    def _pick_into(self, w):
        """Key picker: replaces the combination, or appends to the sequence."""
        chord = KeyPicker.ask(self)
        if not chord:
            return
        chords = [chord] if w.single else w.chords + [chord]
        if sum(len(ch.mods) + (1 if ch.usage else 0) for ch in chords) > c.MAX_LONG:
            self.error.setText(T("Zu viele Tasten (höchstens {n}).").format(n=c.MAX_LONG))
            return
        w.set_chords(chords)
        w.changed.emit()

    def load(self, action):
        """Show an action in the editor (without applying anything)."""
        self._loading = True
        try:
            self.fill_functions()
            self._load(action)
            self._fit_fields()
            self.mark_function()
        finally:
            self._loading = False

    def _load(self, action):
        self.error.clear()
        self.raw = None
        # empty all fields, so nothing of the previously selected key can slip into this one
        self.combo.set_chords([])
        self.sequence.set_chords([])
        self.text.clear()
        self.media.setCurrentIndex(first_choice(self.media))
        self.shortcut.setCurrentIndex(0)
        self._fill_targets()
        self.audio_target.setCurrentIndex(0)
        self.audio_op.setCurrentIndex(0)
        self.mouse.setCurrentIndex(0)
        self.mouse_mod.setCurrentIndex(0)
        self.multi_steps, self.multi_name = [], ""
        page = 0
        typed = c.chords_to_text(action.chords, self.layout_box.currentData()) \
            if action.kind == c.KIND_KEYS and len(action.chords) > 1 else None
        letter = kde.letter_of(action)
        entry = kde.load().get(letter) if letter and kde.available() else None
        mic = c.mic_of(action)
        if entry and entry["target"] == kde.LAUNCH:
            page = 8
            self.show_launch(entry["op"])
            if entry["op"] == "program":
                if self.program.findData(entry["value"]) < 0:       # program not installed here
                    self.program.addItem(entry.get("label", entry["value"]), entry["value"])
                self.program.setCurrentIndex(self.program.findData(entry["value"]))
            elif entry["op"] == "multi":
                self.multi_steps = kde.steps_of(entry["value"])
                self.multi_name = entry.get("label", "")
            elif entry["op"] == "blackscreen":
                self.black_row.show_value(entry["value"])
            else:
                self.launch_value.setText(entry["value"])
            self.launch_name.setText(entry.get("label", ""))
        elif entry:
            page = 7
            if self.audio_target.findData(entry["target"]) < 0:         # device not connected right now
                self.audio_target.addItem(entry.get("label", entry["target"]), entry["target"])
            self.audio_target.setCurrentIndex(self.audio_target.findData(entry["target"]))
            self.audio_op.setCurrentIndex(self.audio_op.findData(entry["op"]))
        elif mic:
            page = 4
            self.media.setCurrentIndex(self.media.findData("mic:" + mic[0]))
        elif typed:
            page = 3
            self.text.setText(typed)
            self.sequence.set_chords(action.chords)
        elif action.kind == c.KIND_KEYS:
            if len(action.chords) == 1:
                page = 1
                self.combo.set_chords(action.chords)
                self.sequence.set_chords(action.chords)
            else:
                page = 2
                self.sequence.set_chords(action.chords)
                self.combo.set_chords([])
        elif action.kind == c.KIND_LAYER:
            page = 9
            self.layer_value = action.to_text().partition(":")[2]
        elif action.kind == c.KIND_MEDIA:
            page = 4
            i = self.media.findData(action.media)
            if i < 0:
                self.media.addItem(f"0x{action.media:03X}", action.media)
                i = self.media.count() - 1
            self.media.setCurrentIndex(i)
        elif action.kind == c.KIND_MOUSE:
            page = 5
            value = (action.buttons, action.wheel, action.dx, action.dy)
            i = self.mouse.findData(next((n for n, _, v in c.MOUSE_ACTIONS if v == value), None))
            self.mouse.setCurrentIndex(max(i, 0))
            self.mouse_mod.setCurrentIndex(max(self.mouse_mod.findData(action.mouse_mod), 0))
        elif action.kind != c.KIND_NONE:
            self.raw = action                                        # unknown kind: kept as it is
        self.kind.setCurrentIndex(page)

    def current(self):
        """Action from the editor fields. Raises ValueError."""
        page = self.PAGES[self.kind.currentIndex()]
        if page == "off":
            return self.raw or c.Action()
        if page == "layer":
            return c.parse_action("layer:" + self.layer_value)
        if page == "combo":
            return c.Action(c.KIND_KEYS, chords=list(self.combo.chords)) if self.combo.chords else c.Action()
        if page == "sequence":
            a = c.Action(c.KIND_KEYS, chords=list(self.sequence.chords))
            a.entries()
            return a if a.chords else c.Action()
        if page == "text":
            a = c.Action(c.KIND_KEYS, chords=c.text_to_chords(self.text.text(), self.layout_box.currentData()))
            for new, previous in zip(a.chords, self.sequence.chords):
                if (new.mods, new.usage) == (previous.mods, previous.usage):
                    new.delay = previous.delay
            a.entries()
            return a if a.chords else c.Action()
        if page == "launch":
            kind = self.launch_kind
            name = self.launch_name.text().strip()
            if kind == "blackscreen":
                value, name = self.black_row.value(), ""
            elif kind == "mqtt":
                value, name = self.input_id(), ""
            elif kind == "multi":
                if not self.multi_steps:
                    return None
                value, name = kde.pack_steps(self.multi_steps), self.multi_name
            elif kind == "program":
                value = self.program.currentData()
                if not value or self.program.currentText() != self.program.itemText(self.program.currentIndex()):
                    return None
                name = name or self.program.currentText()
            else:
                value = self.launch_value.text()
                if not value.strip():
                    return None
            return kde.action_for(kde.letter_for_launch(kind, value, name, self.letters_in_use()))
        if page == "audio":
            if self.audio_target.currentData() is None:
                return None                                          # nothing chosen yet
            return self.audio_action(self.audio_op.currentData())
        if page == "shortcut":
            keys = self.shortcut.currentData()
            return c.parse_action("keys:" + keys) if keys else None      # nothing chosen yet
        if page == "media":
            data = self.media.currentData()
            if isinstance(data, str):                       # microphone entries are F keys
                return c.mic_action(data[4:])
            return c.Action(c.KIND_MEDIA, media=data)
        b, w, dx, dy = c.MOUSE_BY_NAME[self.mouse.currentData()]
        return c.Action(c.KIND_MOUSE, mouse_mod=self.mouse_mod.currentData(), buttons=b, wheel=w, dx=dx, dy=dy)

    def _apply(self, *_):
        if self._loading:
            return
        try:
            a = self.current()
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.error.clear()
        if a is None:
            return
        if self.kind.currentIndex() != 0:
            self.raw = None
        self.applied.emit(a)
