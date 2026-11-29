"""Main window: layers tab."""
from PyQt6.QtCore import (QTimer)
from PyQt6.QtGui import (QColor)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QLabel, QPushButton, QComboBox, QLineEdit,
    QFormLayout, QCheckBox, QTreeWidget, QTreeWidgetItem, QHeaderView, QToolButton,
    QColorDialog)

from vbmacropad import core as c
from vbmacropad.desktop import events as macropad_events
from vbmacropad.desktop import watch as macropad_watch
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.common import icon, load_settings, save_setting
from vbmacropad.gui.dialogs.basic import hint, tool_button
from vbmacropad.storage import layer_names


class LayersTab:
    """Part of the main window."""

    # -- "Ebenen" tab: the layers on the left, automatic switching on the right
    def _layers_tab(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        settings = load_settings()
        self.layer_hint = hint(T("Mehr Ebenen, Abschalten und automatisches Umschalten brauchen die "
                                 "Custom-Firmware."))
        outer.addWidget(self.layer_hint)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        outer.addLayout(columns, 1)
        left = QVBoxLayout()
        columns.addLayout(left, 5)
        left.addWidget(self._layer_table())
        self.notify_box = QCheckBox(T("Benachrichtigung beim Ebenenwechsel anzeigen"))
        self.notify_box.setChecked(bool(settings.get("layer_notify", True)))
        self.notify_box.toggled.connect(lambda on: save_setting("layer_notify", on))
        left.addWidget(self.notify_box)
        left.addStretch()
        columns.addWidget(self._rule_box(settings), 6)
        self._start_rules(settings)
        return w

    def _layer_table(self):
        box = QGroupBox(T("Ebenen"))
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        for column, text in enumerate((T("An"), T("Name"), T("Farbe"), T("Am Makropad"))):
            title = QLabel(text)
            title.setEnabled(False)                         # a quiet column heading
            grid.addWidget(title, 0, column)
        self.layer_checks, self.layer_name_edits = [], []
        self.layer_colors, self.layer_buttons, self.layer_rows = [], [], []
        for n in range(1, c.MAX_LAYERS + 1):
            check = QCheckBox(str(n))
            check.setToolTip(T("Ausgeschaltete Ebenen werden beim Umschalten übersprungen."))
            check.clicked.connect(lambda _on: self.apply_layer_mask())
            name = QLineEdit(layer_names.name(n))
            name.setMaxLength(layer_names.MAX_LENGTH)
            name.setPlaceholderText(T("Ebene {n}").format(n=n))
            name.setToolTip(T("Name der Ebene, auch in der Benachrichtigung. Er wird auf dem PC gespeichert."))
            name.editingFinished.connect(lambda n=n, edit=name: self.rename_layer(n, edit.text()))
            color = QToolButton()
            color.setFixedSize(44, 24)
            color.setToolTip(T("Farbe dieser Ebene: beim Wechsel auf den Tasten und beim Halten der Ebenentaste auf der Ebenen-LED."))
            color.clicked.connect(lambda _c=False, n=n: self.pick_layer_color(n))
            use = QPushButton(T("Aktivieren"))
            use.clicked.connect(lambda _c=False, n=n: self.query_active(n))
            widgets = (check, name, color, use)
            for column, widget in enumerate(widgets):
                grid.addWidget(widget, n, column)
            self.layer_checks.append(check)
            self.layer_name_edits.append(name)
            self.layer_colors.append(color)
            self.layer_buttons.append(use)
            self.layer_rows.append(widgets)
        return box

    def _rule_box(self, settings):
        box = QGroupBox(T("Automatisch umschalten"))
        v = QVBoxLayout(box)
        self.auto_box = QCheckBox(T("Einschalten (solange das Programm läuft)"))
        self.auto_box.setChecked(bool(settings.get("layer_auto", False)))
        v.addWidget(self.auto_box)
        self.rule_list = QTreeWidget()
        self.rule_list.setHeaderLabels([T("Wenn"), T("Bedingung"), T("Ebene")])
        self.rule_list.setRootIsDecorated(False)
        self.rule_list.setAlternatingRowColors(True)
        self.rule_list.setToolTip(T("Treffen mehrere Regeln zu, gilt die obere."))
        self.rule_list.header().setStretchLastSection(False)
        self.rule_list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (0, 2):
            self.rule_list.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.rule_list.setMinimumHeight(110)
        v.addWidget(self.rule_list, 1)
        row = QHBoxLayout()
        row.addStretch()
        for text, name, fallback, fn in ((T("Nach oben (wichtiger)"), "go-up", "↑", lambda: self.move_rule(-1)),
                                         (T("Nach unten"), "go-down", "↓", lambda: self.move_rule(1)),
                                         (T("Entfernen"), "edit-delete", "✕", self.remove_rule)):
            button = tool_button(name, text, fallback)
            button.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(button)
        v.addLayout(row)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(QLabel("<b>" + T("Neue Regel") + "</b>"))
        self.rule_event = QComboBox()
        for key, (label, _hint, _needed) in macropad_events.EVENTS.items():
            self.rule_event.addItem(T(label), key)
        form.addRow(T("Wenn:"), self.rule_event)
        self.rule_value = QComboBox()
        self.rule_value.setEditable(True)
        self.rule_value.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.rule_value.setMinimumContentsLength(14)
        self.rule_value_label = QLabel(T("Bedingung:"))
        form.addRow(self.rule_value_label, self.rule_value)
        target = QHBoxLayout()
        self.rule_layer = QComboBox()
        target.addWidget(self.rule_layer, 1)
        add = QPushButton(icon("list-add"), T("Regel hinzufügen"))
        add.clicked.connect(self.add_rule)
        target.addWidget(add)
        form.addRow(T("Dann zu:"), target)
        self.rule_default = QComboBox()
        form.addRow(T("Sonst:"), self.rule_default)
        v.addLayout(form)
        self.layer_auto_group = box
        return box

    def _start_rules(self, settings):
        rules = settings.get("event_rules")
        if rules is None:                                   # rules by program from the earlier version
            rules = [{"event": "window", "value": p, "layer": n} for p, n in settings.get("layer_rules", [])]
        self.event_rules = [r for r in rules if isinstance(r, dict) and r.get("event") in macropad_events.EVENTS]
        self.default_layer = int(settings.get("layer_default", 0))
        self.window_state = ("", False)
        self.engine = macropad_events.Engine()
        self.event_timer = QTimer(self)
        self.event_timer.setInterval(1500)
        self.event_timer.timeout.connect(self.check_events)
        self.watcher = macropad_watch.WindowWatcher(self)
        self.watcher.changed.connect(self.on_window)
        self.auto_box.toggled.connect(self.set_auto_layers)
        self.rule_event.currentIndexChanged.connect(lambda _i: self.show_value_field())
        self.rule_default.activated.connect(lambda _i: self.set_default_layer(self.rule_default.currentData()))
        self.fill_layer_choices()
        self.show_value_field()
        self.refresh_rules()
        if self.auto_box.isChecked() and not self.demo:
            QTimer.singleShot(0, lambda: self.set_auto_layers(True))

    def layer_color(self, layer):
        first = c.SETTING_LAYER_RGB + 3 * (layer - 1)
        found = self.doc.edit.settings
        return tuple(found[first + i] for i in range(3)) if first + 2 in found else None

    def pick_layer_color(self, layer):
        current = self.layer_color(layer)
        if current is None:
            return
        color = QColorDialog.getColor(QColor(*current), self)
        if color.isValid():
            first = c.SETTING_LAYER_RGB + 3 * (layer - 1)
            self.change_settings({first: color.red(), first + 1: color.green(), first + 2: color.blue()})

    def fill_layer_choices(self):
        for box, extra in ((self.rule_layer, None), (self.rule_default, T("zurück zur vorherigen Ebene"))):
            box.clear()
            if extra:
                box.addItem(extra, 0)
            for n in c.LAYERS:
                box.addItem(layer_names.title(n), n)
        self.rule_default.setCurrentIndex(max(self.rule_default.findData(self.default_layer), 0))

    def show_layer_state(self):
        if not hasattr(self, "layer_checks"):
            return
        supported = self.active_layer is not None
        self.layer_hint.setVisible(self.custom_firmware is False)
        self.layer_auto_group.setEnabled(supported)
        self.notify_box.setEnabled(supported)
        mask = self.doc.edit.mask or self.layer_mask
        for n, (check, _name, color, use) in enumerate(self.layer_rows, 1):
            for widget in self.layer_rows[n - 1]:
                widget.setVisible(n <= len(c.LAYERS))
            on = bool(mask >> (n - 1) & 1)
            check.setEnabled(bool(self.doc.edit.mask))
            check.setChecked(on)
            rgb = self.layer_color(n)
            color.setEnabled(rgb is not None)
            color.setStyleSheet("" if rgb is None else
                                f"QToolButton {{ background: rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); "
                                "border: 1px solid palette(mid); border-radius: 4px; }")
            active = supported and n == self.active_layer
            use.setText(T("● Aktiv") if active else T("Aktivieren"))
            use.setEnabled(supported and not active and bool(self.layer_mask >> (n - 1) & 1))

    def rename_layer(self, layer, text):
        text = layer_names.clean(text)
        if text == self.doc.edit.names.get(layer, ""):
            return
        names = {**self.doc.edit.names, layer: text}
        self.doc.edit.names = {n: v for n, v in names.items() if v}
        layer_names.shown = self.doc.edit.names
        self.show_names()
        self.refresh()

    def show_names(self):
        """Lists that contain layer names."""
        for n, edit in enumerate(self.layer_name_edits, 1):
            if not edit.hasFocus():
                edit.setText(self.doc.edit.names.get(n, ""))
        self.fill_layer_choices()
        self.refresh_rules(self.selected_rule())
        self.editor.refill_functions()
        self.editor.load(self.action_at(self.key))

    def apply_layer_mask(self):
        mask = sum(1 << i for i, cb in enumerate(self.layer_checks[:len(c.LAYERS)]) if cb.isChecked())
        if not mask:                                        # at least one layer stays on
            self.show_layer_state()
            return
        self.doc.edit.mask = mask
        self.refresh()

    def show_value_field(self):
        """The text field belongs to the chosen event; some events need none."""
        event = self.rule_event.currentData()
        _label, tip, _needed = macropad_events.EVENTS[event]
        self.rule_value.setVisible(bool(tip))
        self.rule_value_label.setVisible(bool(tip))
        self.rule_value.clear()
        if event in ("window", "fullscreen"):
            self.rule_value.addItems(self.seen_windows)
        self.rule_value.setCurrentText("")
        self.rule_value.lineEdit().setPlaceholderText(T(tip) if tip else "")
        self.rule_value.setToolTip(T(tip) if tip else "")

    def refresh_rules(self, select=-1):
        self.rule_list.clear()
        for rule in self.event_rules:
            self.rule_list.addTopLevelItem(QTreeWidgetItem([T(macropad_events.EVENTS[rule["event"]][0]),
                                                            rule.get("value") or "–",
                                                            layer_names.title(rule["layer"])]))
        if 0 <= select < self.rule_list.topLevelItemCount():
            self.rule_list.setCurrentItem(self.rule_list.topLevelItem(select))

    def selected_rule(self):
        item = self.rule_list.currentItem()
        return self.rule_list.indexOfTopLevelItem(item) if item else -1

    def save_rules(self, select=-1):
        save_setting("event_rules", self.event_rules)
        self.engine.reset()
        self.refresh_rules(select)

    def add_rule(self):
        event = self.rule_event.currentData()
        _label, tip, needed = macropad_events.EVENTS[event]
        value = self.rule_value.currentText().strip() if tip else ""
        if needed and not value or event == "time" and not macropad_events.time_range(value):
            self._set_status(T("Bitte ausfüllen: {what}").format(what=T(tip)))
            return
        rule = {"event": event, "value": value, "layer": self.rule_layer.currentData()}
        self.event_rules = [r for r in self.event_rules if (r["event"], r.get("value", "")) != (event, value)]
        self.event_rules.append(rule)
        self.save_rules(len(self.event_rules) - 1)

    def remove_rule(self):
        i = self.selected_rule()
        if 0 <= i < len(self.event_rules):
            del self.event_rules[i]
            self.save_rules()

    def move_rule(self, step):
        i = self.selected_rule()
        j = i + step
        if 0 <= i < len(self.event_rules) and 0 <= j < len(self.event_rules):
            self.event_rules[i], self.event_rules[j] = self.event_rules[j], self.event_rules[i]
            self.save_rules(j)

    def set_default_layer(self, layer):
        self.default_layer = int(layer or 0)
        save_setting("layer_default", self.default_layer)

    def set_auto_layers(self, on):
        save_setting("layer_auto", bool(on))
        self.engine.reset()
        if on and not self.demo:
            if not self.watcher.start():                    # window rules need KDE, the others work anyway
                self._set_status(T("Fensterüberwachung nicht möglich (nur mit KDE)."))
            self.event_timer.start()
        else:
            self.watcher.stop()
            self.event_timer.stop()

    def on_window(self, window_class, fullscreen):
        """KWin reports the active window (also when it enters or leaves full screen)."""
        if not window_class or "macropad" in window_class.lower():      # our own window: change nothing
            return
        self.window_state = (window_class, fullscreen)
        if window_class not in self.seen_windows:
            self.seen_windows.append(window_class)
            if self.rule_event.currentData() in ("window", "fullscreen"):
                typed = self.rule_value.currentText()
                self.rule_value.addItem(window_class)
                self.rule_value.setCurrentText(typed)
        self.check_events()

    def check_events(self):
        if not self.auto_box.isChecked() or not self.layer_supported or self.active_layer is None or self.worker:
            return
        usable = [n for n in c.LAYERS if self.layer_mask >> (n - 1) & 1]
        target = self.engine.decide(self.event_rules, macropad_events.State(self.window_state), self.active_layer,
                                    usable, self.default_layer)
        if target:
            log.info("Ereignis: wechsle zu Ebene %d", target)
            self.query_active(target)
