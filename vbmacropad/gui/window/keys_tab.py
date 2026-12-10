"""Main window: keys tab."""
from PyQt6.QtCore import (Qt, QTimer)
from PyQt6.QtGui import (QKeySequence, QShortcut)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QToolButton, QComboBox, QMenu, QFrame)

from vbmacropad.gui.widgets.triggers import TriggerBar
from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad.homeassistant import mqtt
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon, load_settings
from vbmacropad.gui.widgets.editor import ActionEditor
from vbmacropad.gui.widgets.padview import PadView
from vbmacropad.gui.dialogs.basic import tool_button
from vbmacropad.storage import layer_names


class KeysTab:
    """Part of the main window."""

    # -- tabs
    def _keys_tab(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        self.pad = PadView(load_settings().get("rotation", 0))
        self.pad.selected.connect(self.set_key)
        self.pad.context.connect(self.key_context_menu)
        self.pad.moved.connect(self.move_key)
        # queued: assigning may rebuild things while the drag is still running
        self.pad.function_dropped.connect(self.drop_function, Qt.ConnectionType.QueuedConnection)
        lay.addWidget(self.pad, 0, Qt.AlignmentFlag.AlignVCenter)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(line)
        panel = QWidget()
        panel.setFixedWidth(380)
        panel.setMinimumHeight(540)                      # sets the window height
        right = QVBoxLayout(panel)
        right.setContentsMargins(0, 0, 0, 0)
        self.editor = ActionEditor()
        self.editor.applied.connect(self.apply_action)
        self.editor.events_changed.connect(self.announce_triggers)
        self.editor.letters_in_use = self.audio_letters_in_use
        self.editor.input_id = lambda: mqtt.input_id(self.layer, self.key)
        self.editor.knob_button.clicked.connect(self.assign_knob_audio)
        self.editor.media_knob_button.clicked.connect(self.assign_knob_media)
        self.editor.functions.key_dropped.connect(self.clear_key, Qt.ConnectionType.QueuedConnection)
        # other devices chosen: offer to update KDE right away (the macropad itself does not change)
        self.editor.pair_changed = lambda: kde.installed() and QTimer.singleShot(0, self.sync_kde)
        self.trigger_bar = TriggerBar()
        self.trigger_bar.chosen.connect(self.choose_trigger)
        self.trigger_bar.options_changed.connect(self.set_options)
        self.trigger_bar.delete_requested.connect(self.delete_shown)
        right.addWidget(self.trigger_bar)
        right.addWidget(self.editor, 1)
        self.gesture_button = QPushButton(icon("configure"), T("Gesten und Regler …"))
        self.gesture_button.clicked.connect(lambda _c=False: self.open_gesture_dialog())
        right.addWidget(self.gesture_button)
        b = tool_button("edit-undo", T("Taste auf Werkseinstellung"), "↶")
        b.clicked.connect(lambda: self.set_action(self.key, self.factory_of(self.key)))
        more = tool_button("application-menu", T("Kopieren, Einfügen, Bibliothek …"), "≡")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        more.setMenu(QMenu(more))
        more.menu().aboutToShow.connect(lambda m=more.menu(): self.fill_key_menu(m, self.key))
        side = self.editor.functions.search.sizeHint().height()
        for button in (self.editor.record_button, b, more):
            button.setFixedSize(side, side)                  # as high as the search field
            self.editor.functions.top.addWidget(button)
        lay.addWidget(panel)
        return w

    def _action_bar(self):
        """Below the tabs: layer on the left, write / factory / reload on the right."""
        bar = QHBoxLayout()
        layer_menu = tool_button("document-edit", T("Ebene kopieren, zurücksetzen, leeren …"), "✎")
        layer_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layer_menu.setMenu(QMenu(layer_menu))
        layer_menu.menu().aboutToShow.connect(lambda m=layer_menu.menu(): self.fill_layer_menu(m))
        bar.addWidget(layer_menu)
        self.layer_box = QComboBox()
        self.layer_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layer_box.setMinimumContentsLength(16)
        for layer in c.LAYERS:
            self.layer_box.addItem(layer_names.title(layer), layer)
        self.layer_box.currentIndexChanged.connect(lambda _i: self.set_layer(self.layer_box.currentData()))
        bar.addWidget(self.layer_box)
        # switch the macropad to the selected layer (only shown if the firmware can report the active one)
        self.active_layer = None
        self.layer_supported = False
        self.last_active = None
        self.layer_mask = 0x07
        self.activate_btn = QPushButton(T("Aktivieren"))
        self.activate_btn.setToolTip(T("Gewählte Ebene am Makropad einschalten"))
        self.activate_btn.clicked.connect(lambda: self.query_active(self.layer))
        bar.addWidget(self.activate_btn)
        self.activate_btn.setEnabled(False)
        self.active_timer = QTimer(self)
        self.active_timer.setInterval(500)
        self.active_timer.timeout.connect(self.query_active)
        bar.addStretch()
        self.write_btn = QPushButton(icon("document-save"), T("Anwenden"))
        self.write_btn.setToolTip(T("Ins Makropad schreiben"))
        self.write_btn.setDefault(True)
        self.write_btn.clicked.connect(self.write)
        bar.addWidget(self.write_btn)
        b = QPushButton(icon("edit-undo"), T("Werkseinstellung"))
        b.setToolTip(T("Ebene auf Werkszustand (erst mit „Anwenden“ geschrieben)"))
        b.clicked.connect(lambda: self.replace_layer(self.factory_layer()))
        bar.addWidget(b)
        self.undo_button = tool_button("edit-undo", T("Letzten Schritt rückgängig (Strg+Z, wiederholen: Strg+Umschalt+Z)"), "↶")
        self.undo_button.clicked.connect(self.undo)
        bar.addWidget(self.undo_button)
        for keys, fn in ((QKeySequence.StandardKey.Undo, self.undo), (QKeySequence("Ctrl+Shift+Z"), self.redo)):
            QShortcut(QKeySequence(keys), self).activated.connect(fn)
        self.read_btn = tool_button("view-refresh", T("Neu laden (verwirft ungeschriebene Änderungen)"), "⟳")
        self.read_btn.clicked.connect(self.read)
        bar.addWidget(self.read_btn)
        return bar
