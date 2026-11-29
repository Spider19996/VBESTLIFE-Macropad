"""Main window: profile tab."""
from PyQt6.QtCore import (Qt)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QMessageBox, QListWidget,
    QInputDialog, QListWidgetItem)

from vbmacropad import core as c
from vbmacropad.services import profiles
from vbmacropad.i18n import T
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import hint


class ProfileTab:
    """Part of the main window."""

    # -- named profiles
    def _profile_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(hint(T("Ein Profil ist die komplette Belegung aller Ebenen mit Ebenentaste, Beleuchtung und "
                             "Ebenennamen. Beim Anwenden wird nur geschrieben, was sich ändert.")))
        row = QHBoxLayout()
        self.profile_list = QListWidget()
        self.profile_list.setAlternatingRowColors(True)
        self.profile_list.itemDoubleClicked.connect(lambda _it: self.profile_apply(self._profile_current()))
        self.profile_list.currentRowChanged.connect(lambda _i: self._profile_buttons())
        row.addWidget(self.profile_list, 1)
        side = QVBoxLayout()
        self.profile_needs_selection = []
        for text, ico, fn, needs in (
                (T("Auf Makropad anwenden"), "document-save", lambda: self.profile_apply(self._profile_current()), True),
                (T("Nur ins Fenster laden"), "document-revert", lambda: self.profile_load(self._profile_current()), True),
                (T("Neues Profil speichern …"), "list-add", self.profile_new, False),
                (T("Mit aktuellem Stand überschreiben"), "document-save-as", self.profile_overwrite, True),
                (T("Umbenennen …"), "edit-rename", self.profile_rename, True),
                (T("Löschen"), "edit-delete", self.profile_delete, True)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            side.addWidget(b)
            if needs:
                self.profile_needs_selection.append(b)
        side.addStretch()
        row.addLayout(side)
        lay.addLayout(row)
        self.fill_profiles()
        return w

    def _profile_current(self):
        item = self.profile_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _profile_buttons(self):
        for b in self.profile_needs_selection:
            b.setEnabled(self._profile_current() is not None)

    def fill_profiles(self, select=None):
        select = select or self._profile_current()
        self.profile_list.clear()
        for name in profiles.names():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.profile_list.addItem(item)
            if name == select:
                self.profile_list.setCurrentItem(item)
        self._profile_buttons()
        self.mark_active_profile()

    def mark_active_profile(self):
        """Mark the profile whose keys are exactly what the macropad has now."""
        if not hasattr(self, "profile_list"):
            return
        known = self.raw is not None
        for i in range(self.profile_list.count()):
            item = self.profile_list.item(i)
            name = item.data(Qt.ItemDataRole.UserRole)
            cfg = self._profile_cache.get(name) if name in self._profile_cache else profiles.peek(name)
            self._profile_cache[name] = cfg
            active = known and cfg is not None and not c.diff(self.stored, cfg)
            item.setText(f"{name}    ✓ {T('auf dem Makropad')}" if active else name)

    def _profiles_changed(self, select=None):
        self._profile_cache = {}
        self.fill_profiles(select)
        self.announce_triggers()
        self.update_ha_service()

    def profile_new(self):
        name, ok = QInputDialog.getText(self, T("Neues Profil speichern …"), T("Name:"))
        if not ok:
            return
        try:
            name = profiles.clean_name(name)
            if profiles.exists(name) and QMessageBox.question(
                    self, T("Profile"), T("„{name}“ überschreiben?").format(name=name)) != QMessageBox.StandardButton.Yes:
                return
            profiles.save(name, self.doc.edit)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return
        self._profiles_changed(name)
        self._set_status(T("Profil „{name}“ gespeichert.").format(name=name))

    def profile_overwrite(self):
        name = self._profile_current()
        if name and QMessageBox.question(self, T("Profile"), T("„{name}“ überschreiben?").format(name=name)) \
                == QMessageBox.StandardButton.Yes:
            try:
                profiles.save(name, self.doc.edit)
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, T("Fehler"), str(e))
            self._profiles_changed(name)

    def profile_rename(self):
        old = self._profile_current()
        if not old:
            return
        name, ok = QInputDialog.getText(self, T("Umbenennen …"), T("Name:"), text=old)
        if ok:
            try:
                self._profiles_changed(profiles.rename(old, name))
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, T("Fehler"), str(e))

    def profile_delete(self):
        name = self._profile_current()
        if name and QMessageBox.question(self, T("Löschen"), T("„{name}“ löschen?").format(name=name)) \
                == QMessageBox.StandardButton.Yes:
            try:
                profiles.delete(name)
            except OSError as e:
                QMessageBox.warning(self, T("Fehler"), str(e))
            self._profiles_changed()

    def profile_load(self, name):
        """Put a profile into the window (nothing is written yet). Returns True on success."""
        if not name:
            return False
        try:
            loaded = profiles.load(name, self.doc.edit, self.audio_letters_in_use())
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return False
        self.show_loaded(loaded)
        self._set_status(T("Profil „{name}“ geladen (noch nicht geschrieben).").format(name=name))
        return True

    def profile_apply(self, name):
        """Load a profile and write it to the macropad."""
        if not name:
            return
        if self.worker or not self.device or self.raw is None:
            self.show_window()
            QMessageBox.information(self, T("Profile"), T("Das Makropad ist gerade nicht bereit. Bitte erst "
                                                           "anschließen und neu laden."))
            return
        if self.dirty():
            self.show_window()
            if QMessageBox.question(self, T("Profile"), T("Ungeschriebene Änderungen verwerfen?")) \
                    != QMessageBox.StandardButton.Yes:
                return
        if not self.profile_load(name):
            return
        if self.dirty():
            self.write()
        else:
            self._set_status(T("Profil „{name}“ ist schon auf dem Makropad.").format(name=name))

    def fill_tray_profiles(self, menu):
        menu.clear()
        for name in profiles.names():
            action = menu.addAction(name.replace("&", "&&"))
            action.triggered.connect(lambda _c=False, n=name: self.profile_apply(n))
        menu.setEnabled(bool(profiles.names()))
