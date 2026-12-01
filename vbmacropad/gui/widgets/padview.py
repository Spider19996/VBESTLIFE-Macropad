"""The picture of the macropad."""
import json
import re

from PyQt6.QtCore import (Qt, QMimeData, pyqtSignal)
from PyQt6.QtGui import (QDrag, QFont, QFontMetrics, QPalette)
from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QToolButton,
    QButtonGroup, QSizePolicy, QStyle, QStyleOptionToolButton, QStylePainter)

from vbmacropad import core as c
from vbmacropad.i18n import T


# ---------------------------------------------------------------- the macropad picture
def wrap_label(metrics, text, width, max_lines):
    """Break a label into at most max_lines lines of the given pixel width (breaks after spaces
    and '+'); whatever still does not fit is shortened with '…'."""
    parts = re.findall(r"[^ +,]+[ +,]*|[ +,]+", text)
    lines, line = [], ""
    for i, part in enumerate(parts):
        if not line or metrics.horizontalAdvance((line + part).rstrip()) <= width:
            line += part
            continue
        if len(lines) == max_lines - 1:                        # last line: keep the rest, elide below
            line += "".join(parts[i:])
            break
        lines.append(line.rstrip())
        line = part
    lines.append(line.rstrip())
    return "\n".join(metrics.elidedText(x, Qt.TextElideMode.ElideRight, width) for x in lines)


KEY_MIME = "application/x-vbestlife-macropad-key"


FUNCTION_MIME = "application/x-vbestlife-macropad-function"      # an entry dragged from the function list


class KeyButton(QToolButton):
    """A key or knob button that can be dragged onto another one."""
    dropped = pyqtSignal(int, int, bool)                       # source key, target key, copy (Ctrl held)
    function_dropped = pyqtSignal(int, str, object)            # target key, editor page, value

    def __init__(self, kid):
        super().__init__()
        self.kid = kid
        self._press = None
        self.setAcceptDrops(True)

    def mousePressEvent(self, ev):
        self._press = ev.position().toPoint() if ev.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press = None
        super().mouseReleaseEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press is None or not ev.buttons() & Qt.MouseButton.LeftButton or \
                (ev.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return super().mouseMoveEvent(ev)
        grabbed, spot = self.grab(), self._press
        self._press = None
        self.setDown(False)                                    # this is not a click any more
        drag = QDrag(self)
        data = QMimeData()
        data.setData(KEY_MIME, str(self.kid).encode())
        drag.setMimeData(data)
        drag.setPixmap(grabbed)
        drag.setHotSpot(spot)
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)

    def _source(self, ev):
        """Key being dragged over this button, if it comes from this window."""
        source = ev.source()
        if ev.mimeData().hasFormat(KEY_MIME) and isinstance(source, KeyButton) and \
                source.window() is self.window() and source is not self:
            return source.kid
        return None

    def dragEnterEvent(self, ev):
        if self._source(ev) is not None or ev.mimeData().hasFormat(FUNCTION_MIME):
            ev.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, ev):
        if ev.mimeData().hasFormat(FUNCTION_MIME):
            try:
                page, value = json.loads(bytes(ev.mimeData().data(FUNCTION_MIME)).decode())
            except (ValueError, TypeError):
                return
            ev.acceptProposedAction()
            self.function_dropped.emit(self.kid, page, tuple(value) if isinstance(value, list) else value)
            return
        source = self._source(ev)
        if source is not None:
            copy = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            ev.acceptProposedAction()
            self.dropped.emit(source, self.kid, copy)


class SideButton(KeyButton):
    """The layer button: a key like the others (drag, drop, right click) that can also stand upright."""
    upright = False

    def paintEvent(self, ev):
        if not self.upright:
            super().paintEvent(ev)
            return
        painter = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        role = QPalette.ColorRole.HighlightedText if self.isChecked() else QPalette.ColorRole.ButtonText
        painter.setPen(self.palette().color(role))
        painter.translate(0, self.height())
        painter.rotate(-90)
        text = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.height() - 12)
        painter.drawText(0, 0, self.height(), self.width(), Qt.AlignmentFlag.AlignCenter, text)


class PadView(QWidget):
    """The macropad as it lies on the desk: a 4x4 grid of square keys and 3 knobs.
    Every knob has three square buttons side by side (turn left / press / turn right). With the knobs
    at a side, the three knobs share exactly the height of the keys.

    rotation = where the knobs are, seen by the user:
      0 = back (default, knobs above the keys), 90 = right, 180 = front, 270 = left.
    The device itself is turned clockwise by that angle, so key and knob positions turn with it.
    """
    selected = pyqtSignal(int)
    context = pyqtSignal(int, object)                  # key id, global position (right click)
    moved = pyqtSignal(int, int, bool)                 # drag and drop: source, target, copy
    function_dropped = pyqtSignal(int, str, object)    # a function from the list: key, page, value
    ROTATIONS = (0, 90, 180, 270)
    KEY, GAP = 76, 6                                   # edge length of a key, space between keys
    GRID = 4 * KEY + 3 * GAP
    TITLE = 16                                         # height of the "Knob n" line
    KNOB_GAP = 4                                       # space between the 3 buttons of a knob
    SIDE_KNOB = (GRID - 2 * GAP) // 3 - TITLE          # square edge: 3 knobs fill the height of the keys
    FLAT_KNOB = 62                                     # square edge above / below the keys (9 in a row)

    def knob_edge(self):
        return self.SIDE_KNOB if getattr(self, "rotation", 0) in (90, 270) else self.FLAT_KNOB

    def __init__(self, rotation=0):
        super().__init__()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for n in range(c.N_KNOBS):
            for part in range(3):
                self._button(c.N_BUTTONS + 1 + 3 * n + part, "←●→"[part])
        for kid in range(1, c.N_BUTTONS + 1):
            self._button(kid, str(kid)).setFixedSize(self.KEY, self.KEY)
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.layer_button = SideButton(c.BUTTON_KEY)            # only for firmware that can reassign it
        self.layer_button.setCheckable(True)
        self.layer_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.layer_button.clicked.connect(lambda _c: self.selected.emit(c.BUTTON_KEY))
        self.layer_button.dropped.connect(self.moved.emit)
        self.layer_button.function_dropped.connect(self.function_dropped.emit)
        self.layer_button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.layer_button.customContextMenuRequested.connect(lambda pos: (
            self.selected.emit(c.BUTTON_KEY),
            self.context.emit(c.BUTTON_KEY, self.layer_button.mapToGlobal(pos))))
        self.group.addButton(self.layer_button, c.BUTTON_KEY)
        self.layer_button.hide()
        self.body = None
        self.set_rotation(rotation)

    @staticmethod
    def cell(kid, rotation):
        """(row, column) of key 1..16 in the 4x4 grid for an orientation (where the knobs are).
        The device numbers its keys row by row, starting top left, with the knobs on the RIGHT."""
        r, col = divmod(kid - 1, 4)
        turned = (rotation - 90) % 360                     # clockwise turn away from "knobs right"
        return {0: (r, col), 90: (col, 3 - r), 180: (3 - r, 3 - col), 270: (3 - col, r)}[turned]

    def set_rotation(self, rotation):
        """Lay out keys and knobs for one orientation (rebuilds the widget tree, keeps the buttons)."""
        self.rotation = rotation if rotation in self.ROTATIONS else 0
        side = self.rotation in (90, 270)
        body = QWidget()
        main = QGridLayout(body)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(2 * self.GAP)

        grid = QGridLayout()
        grid.setSpacing(self.GAP)
        for kid in range(1, c.N_BUTTONS + 1):
            grid.addWidget(self.buttons[kid], *self.cell(kid, self.rotation))

        knobs = QVBoxLayout() if side else QHBoxLayout()
        knobs.setSpacing(self.GAP if side else 2 * self.GAP)
        knobs.setContentsMargins(0, 0, 0, 0)
        # Knob 1 is left when the knobs are at the back; turning the pad moves it around clockwise:
        # right side -> top, front -> right, left side -> bottom.
        order = list(range(c.N_KNOBS))
        if self.rotation in (180, 270):
            order.reverse()
        edge = self.knob_edge()
        free = self.GRID - 2 * self.GAP                # height of the 3 knob blocks at a side
        spans = [free // 3 + (1 if i < free % 3 else 0) for i in range(3)]
        for span, n in zip(spans, order):
            block = QWidget()
            column = QVBoxLayout(block)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            title = QLabel(T("Regler {n}").format(n=n + 1))
            font = title.font()
            font.setBold(True)
            font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
            title.setFont(font)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setFixedHeight(self.TITLE)
            column.addWidget(title)
            if side:
                column.addStretch()                    # a spare pixel goes between title and buttons
            row = QHBoxLayout()
            row.setSpacing(self.KNOB_GAP)
            for part in range(3):                      # left, press, right side by side
                b = self.buttons[c.N_BUTTONS + 1 + 3 * n + part]
                b.setFixedSize(edge, edge)
                row.addWidget(b)
            column.addLayout(row)
            block.setFixedSize(3 * edge + 2 * self.KNOB_GAP, span if side else self.TITLE + edge)
            knobs.addWidget(block)

        # the layer button sits on one side of the keys and turns with the pad (top with the knobs on the right)
        place = {90: (0, 1), 180: (1, 2), 270: (2, 1), 0: (1, 0)}[self.rotation]
        self.layer_button.upright = place[0] == 1
        thick, length = 34, self.GRID
        self.layer_button.setFixedSize(*((thick, length) if self.layer_button.upright else (length, thick)))
        around = QGridLayout()
        around.setSpacing(self.GAP)
        around.addLayout(grid, 1, 1)
        around.addWidget(self.layer_button, *place)

        pos = {0: ((0, 0), (1, 0)), 180: ((1, 0), (0, 0)),
               90: ((0, 1), (0, 0)), 270: ((0, 0), (0, 1))}[self.rotation]
        main.addLayout(knobs, *pos[0], Qt.AlignmentFlag.AlignTop)
        main.addLayout(around, *pos[1], Qt.AlignmentFlag.AlignTop if side else Qt.AlignmentFlag.AlignHCenter)

        if self.body is not None:                      # buttons now belong to the new body
            self.outer.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
        self.body = body
        self.outer.addWidget(body, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        body.show()                        # a widget that is not shown yet would not count for the size
        if getattr(self, "_shown", None):
            self.show_actions(*self._shown)

    def _right_click(self, kid, button, pos):
        """Right click: the menu is about the key under the mouse. Selecting it first would also reset "applies
        to" (holding, two keys, ...) to the normal function, so a key that is already selected stays as it is:
        then the menu works on the function that is shown (for instance a combination)."""
        if not button.isChecked():
            self.selected.emit(kid)
        self.context.emit(kid, button.mapToGlobal(pos))

    def _button(self, kid, title):
        b = KeyButton(kid)
        b.dropped.connect(self.moved.emit)
        b.function_dropped.connect(self.function_dropped.emit)
        b.setCheckable(True)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        b.setProperty("title", title)
        self.group.addButton(b, kid)
        b.clicked.connect(lambda _, k=kid: self.selected.emit(k))
        b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        b.customContextMenuRequested.connect(lambda pos, k=kid, w=b: self._right_click(k, w, pos))
        self.buttons[kid] = b
        return b

    def show_actions(self, actions, changed, more=()):
        """`more` = keys that have further functions (holding, double click, ...)."""
        self._shown = (actions, changed, more)
        for kid, b in self.buttons.items():
            a = actions[kid - 1]
            text = a.describe() if a.kind != c.KIND_NONE else "–"
            b.setToolTip(f"{c.key_label(kid)}: {text}"
                         + ("\n" + T("● hat weitere Funktionen") if kid in more else ""))
            # shorter wording on the buttons, the tooltip keeps the full text
            for full, brief in (("Mausrad hoch", T("Rad hoch")), ("Mausrad runter", T("Rad runter"))):
                text = text.replace(T(full), brief)
            font = QFont(self.font())
            knob = kid > c.N_BUTTONS
            font.setPointSizeF(max(7.0, font.pointSizeF() - (1.5 if knob else 1.0)))
            font.setBold(kid in changed)
            b.setFont(font)
            metrics = QFontMetrics(font)
            edge = self.knob_edge() if knob else self.KEY
            lines = max(1, min(4, (edge - 6) // metrics.height() - 1))          # one line is the title
            # the style needs about 6 px on each side, otherwise it shortens the text itself
            title = f"{b.property('title')} ●" if kid in more else b.property("title")
            b.setText(f"{title}\n{wrap_label(metrics, text, edge - 12, lines)}")
            # orange frame = changed but not written yet; blue background = selected key
            border = "2px solid #e0a030" if kid in changed else "1px solid palette(mid)"
            b.setStyleSheet(f"QToolButton {{ border: {border}; border-radius: 6px; padding: 0; background: palette(button); }}"
                            "QToolButton:checked { background: palette(highlight); color: palette(highlighted-text); }")

    def show_layer_button(self, action, changed, unavailable=False):
        """action None = the firmware cannot reassign the layer button: greyed out if `unavailable` (original
        firmware), else not shown (not read yet)."""
        self.layer_button.setVisible(action is not None or unavailable)
        self.layer_button.setEnabled(action is not None)
        if action is None and unavailable:
            self.layer_button.setText(T("Ebenentaste"))
            self.layer_button.setToolTip(T("Braucht die Custom-Firmware."))
            self.layer_button.setStyleSheet("")
        if action is None:
            return
        text = action.describe() if action.kind != c.KIND_NONE else "–"
        self.layer_button.setText(f"{T('Ebenentaste')}: {text}")
        self.layer_button.setToolTip(self.layer_button.text())
        border = "2px solid #e0a030" if changed else "1px solid palette(mid)"
        self.layer_button.setStyleSheet(f"QToolButton {{ border: {border}; border-radius: 6px; background: palette(button); }}"
                                        "QToolButton:checked { background: palette(highlight); color: palette(highlighted-text); }")

    def select(self, kid):
        (self.layer_button if kid == c.BUTTON_KEY else self.buttons[kid]).setChecked(True)
