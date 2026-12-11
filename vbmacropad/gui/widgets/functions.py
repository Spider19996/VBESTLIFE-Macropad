"""The function list."""
import json

from PyQt6.QtCore import (Qt, QMimeData, pyqtSignal)
from PyQt6.QtGui import (QDrag)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem)

from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad.i18n import T
from vbmacropad.gui.widgets.padview import FUNCTION_MIME, KEY_MIME, KeyButton
from vbmacropad.storage import layer_names


# ---------------------------------------------------------------- function list
LEAF = Qt.ItemDataRole.UserRole                              # (editor page, value) of a selectable entry


def layer_functions(count):
    """Entries of the layer group (needs firmware support)."""
    return [(T("Nächste Ebene"), "layer", "next"), (T("Vorherige Ebene"), "layer", "prev"),
            (T("Zu Ebene wechseln"), [(layer_names.title(n), "layer", str(n)) for n in range(1, count + 1)]),
            (T("Ebene nur beim Halten"), [(layer_names.title(n) + " " + T("(beim Halten)"), "layer",
                                           f"hold:{n}") for n in range(1, count + 1)])]


def function_groups(audio_outputs, layers=0):
    """The list of all functions: [(title, [(label, page, value) or (title, [...])])].
    audio_outputs is None when audio through KDE is not available."""
    def media(index):
        return [(T(lbl), "media", usage) for _, lbl, usage in c.MEDIA_GROUPS[index][1]]

    audio = media(1)                                           # system volume
    mic = [(T("Mikrofon stumm"), "media", "mic:mute")]
    if audio_outputs is not None:
        for name, label in audio_outputs:
            audio.append((label, [(f"{kde.short_name(label)}: {T(text)}", "audio", (name, op))
                                  for op, text in kde.OPS]))
        audio.append((T("Andere Ausgabe (nicht die aktive)"),
                      [(f"{T('Andere Ausgabe')}: {T(text)}", "audio", (kde.OTHER, op))
                       for op, text in kde.OPS if op != "default"]))
        mic += [(f"{T('Mikro')} {T(text)}", "audio", (kde.MIC, op))
                for op, text in kde.OPS if op in ("up", "down")]
    for name, lbl, key, _ in c.MICROPHONE:
        if name != "mute" and audio_outputs is None:          # without KDE: assign the F key yourself
            mic.append((f"{T(lbl)} ({key.upper()}, {T('selbst zuweisen')})", "media", "mic:" + name))
    audio.append((T("Mikrofon"), mic))

    groups = [(T("Tastatur"), [(T("Tastenkombination"), "combo", None),
                               (T("Tasten nacheinander"), "sequence", None),
                               (T("Text eingeben"), "text", None)]),
              (T("Lautstärke und Audio"), audio),
              (T(c.MEDIA_GROUPS[0][0]), media(0))]
    groups += [(T(title), media(i)) for i, (title, _) in enumerate(c.MEDIA_GROUPS) if i > 1]
    groups.append((T("Maus"), [(T(lbl), "mouse", name) for name, lbl, _ in c.MOUSE_ACTIONS]))
    if audio_outputs is not None:                              # launching also goes through KDE
        groups.insert(1, (T("Starten"), [(T(label) if kind in kde.NO_INPUT_KINDS else f"{T(label)} …", "launch", kind)
                                          for kind, label in kde.LAUNCH_KINDS]))
    if layers:
        groups.insert(1, (T("Ebenen"), layer_functions(layers)))
    groups.append((T("Fertige Kurzbefehle"),
                   [(T(title), [(T(lbl), "shortcut", keys) for lbl, keys in items])
                    for title, items in c.SHORTCUT_GROUPS]))
    return groups


class DragTree(QTreeWidget):
    """The function list; its entries can be dragged onto a key."""
    drag_done = pyqtSignal()
    key_dropped = pyqtSignal(int)                              # a key was dragged onto the list

    def _key_of(self, ev):
        source = ev.source()
        if ev.mimeData().hasFormat(KEY_MIME) and isinstance(source, KeyButton) and \
                source.window() is self.window():
            return source.kid
        return None

    def dragEnterEvent(self, ev):
        if self._key_of(ev) is None:
            ev.ignore()                                        # the list accepts nothing but keys
        else:
            ev.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, ev):
        kid = self._key_of(ev)
        if kid is None:
            ev.ignore()
            return
        ev.acceptProposedAction()
        self.key_dropped.emit(kid)

    def startDrag(self, _actions):
        item = self.currentItem()
        data = item.data(0, LEAF) if item else None
        if data is None:                                       # headings cannot be dragged
            return
        mime = QMimeData()
        mime.setData(FUNCTION_MIME, json.dumps([data[0], data[1]]).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        label = QLabel(item.text(0))
        label.setStyleSheet("background: palette(highlight); color: palette(highlighted-text); "
                            "padding: 4px 8px; border-radius: 4px;")
        label.adjustSize()
        drag.setPixmap(label.grab())
        drag.exec(Qt.DropAction.CopyAction)
        self.drag_done.emit()


class FunctionTree(QWidget):
    """Search field above a collapsible list of all functions."""
    chosen = pyqtSignal(str, object)                           # editor page, value
    drag_done = pyqtSignal()
    key_dropped = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Funktion suchen …"))
        self.search.setClearButtonEnabled(True)
        self.tree = DragTree()
        self.tree.setDragEnabled(True)
        self.tree.setAutoScroll(False)                       # selecting must not move or unfold the list
        self.tree.drag_done.connect(self.drag_done.emit)
        self.tree.setAcceptDrops(True)
        self.tree.viewport().setAcceptDrops(True)
        self.tree.key_dropped.connect(self.key_dropped.emit)
        self.tree.setToolTip(T("Eintrag anklicken oder auf eine Taste ziehen. Eine Taste hierher ziehen leert sie."))
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(True)              # striped rows like in KDE lists
        self.tree.setIndentation(14)
        self.tree.setMinimumHeight(130)                  # shrinks when input fields are shown below
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.top = QHBoxLayout()                            # search field, buttons are added to the right
        self.top.addWidget(self.search, 1)
        lay.addLayout(self.top)
        lay.addWidget(self.tree, 1)
        self.leaves = []
        self.search.textChanged.connect(self._filter)
        # a finished click (or Enter) chooses; merely pressing the button may be the start of a drag
        self.tree.itemActivated.connect(lambda item, _col: self._current(item))
        self._open_before_search = None
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemExpanded.connect(self._close_others)

    def fill(self, groups, disabled=()):
        """`disabled`: titles of groups that are shown greyed out (the firmware cannot do them)."""
        self.tree.blockSignals(True)
        self.tree.clear()
        self.leaves = []
        self._open_before_search = None

        def add(parent, entry):
            item = QTreeWidgetItem(parent, [entry[0]])
            item.setToolTip(0, entry[0])
            if len(entry) == 2:                                # heading
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
                for child in entry[1]:
                    add(item, child)
            else:
                item.setData(0, LEAF, (entry[1], entry[2]))
                self.leaves.append(item)

        for group in groups:
            add(self.tree.invisibleRootItem(), group)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.text(0) in disabled:
                item.setDisabled(True)
                item.setToolTip(0, T("Braucht die Custom-Firmware."))
        self.tree.blockSignals(False)
        self._filter(self.search.text())

    def _close_others(self, opened):
        """Only one menu is open at a time (per level; a submenu keeps its menu open). While searching,
        every menu with a hit stays open."""
        if self.search.text().split():
            return
        parent = opened.parent() or self.tree.invisibleRootItem()
        for i in range(parent.childCount()):
            if parent.child(i) is not opened:
                parent.child(i).setExpanded(False)

    def _clicked(self, item, _column):
        if item.data(0, LEAF) is None:                         # a click anywhere on a heading folds it
            item.setExpanded(not item.isExpanded())
        else:
            self._current(item)

    def _current(self, item):
        data = item.data(0, LEAF) if item else None
        if data is not None:
            self.chosen.emit(data[0], tuple(data[1]) if isinstance(data[1], list) else data[1])

    def _headings(self):
        todo = [self.tree.invisibleRootItem()]
        while todo:
            item = todo.pop()
            for i in range(item.childCount()):
                child = item.child(i)
                if child.childCount():
                    todo.append(child)
                    yield child

    def _filter(self, text):
        """Show the entries whose name, or whose group's name, contains every word."""
        words = text.lower().split()
        if words and self._open_before_search is None:         # remember what was unfolded
            self._open_before_search = [h for h in self._headings() if h.isExpanded()]

        def visit(item, trail):
            trail = f"{trail} {item.text(0).lower()}"
            if not item.childCount():
                hit = all(w in trail for w in words)
            else:
                hit = any([visit(item.child(i), trail) for i in range(item.childCount())])
            item.setHidden(not hit)
            if item.childCount() and words:
                item.setExpanded(hit)
            return hit

        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            visit(root.child(i), "")
        if not words and self._open_before_search is not None:
            for heading in self._headings():
                heading.setExpanded(heading in self._open_before_search)
            self._open_before_search = None

    def select(self, page, value):
        """Highlight the entry of the shown action. The list stays as the user left it: nothing is
        folded, unfolded, filtered or scrolled."""
        found = None
        for item in self.leaves:
            p, v = item.data(0, LEAF)
            v = tuple(v) if isinstance(v, list) else v
            if p == page and (v == value or page in ("combo", "sequence", "text")):
                found = item
                break
        position = self.tree.verticalScrollBar().value()
        self.tree.setCurrentItem(found)
        if found is None:
            self.tree.clearSelection()
        self.tree.verticalScrollBar().setValue(position)
