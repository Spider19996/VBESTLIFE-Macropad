"""Main window: kde mqtt."""
import subprocess
import threading

from PyQt6.QtCore import (Qt, QTimer)
from PyQt6.QtWidgets import (QMessageBox, QDialog, QCheckBox)

from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad.services import ha_service as macropad_listen
from vbmacropad.homeassistant import mqtt
from vbmacropad.services import profiles
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.dialogs.mqtt import MqttDialog
from vbmacropad.gui.dialogs.basic import LockDialog
from vbmacropad.gui.common import load_settings, save_setting


class KdeMqtt:
    """Part of the main window."""

    # -- audio functions through KDE
    def assign_knob_audio(self):
        """Left = quieter, press = mute, right = louder for the chosen device, on the selected knob."""
        if self.editor.audio_target.currentData() is None:
            self.editor.error.setText(T("Bitte zuerst ein Gerät wählen."))
            return
        first = c.N_BUTTONS + 1 + 3 * ((self.key - c.N_BUTTONS - 1) // 3)
        try:
            for offset, op in enumerate(("down", "mute", "up")):
                self.edit[self.layer][first + offset - 1] = self.editor.audio_action(op)
        except ValueError as e:
            self.editor.error.setText(str(e))
            return
        self.editor.load(self.action_at(self.key))
        self.refresh()
        self.apply_knob_steps()

    def assign_knob_media(self):
        """Left = quieter, press = mute, right = louder (system volume or microphone) on the selected knob."""
        actions = self.editor.knob_volume()
        if actions is None or not c.N_BUTTONS < self.key <= c.N_KEYS:
            return
        first = c.N_BUTTONS + 1 + 3 * ((self.key - c.N_BUTTONS - 1) // 3)
        if isinstance(self.editor.media.currentData(), str) and kde.available():
            # the plain F keys need a shortcut set up by hand; the KDE functions set themselves up
            try:
                actions = []
                for op in ("down", "mute", "up"):
                    letter = kde.letter_for(kde.MIC, op, T("Mikrofon (Standard)"), self.audio_letters_in_use())
                    actions.append(kde.action_for(letter))
            except ValueError as e:
                self.editor.error.setText(str(e))
                return
        for offset, action in enumerate(actions):
            self.edit[self.layer][first + offset - 1] = action
        self.editor.load(self.action_at(self.key))
        self.refresh()
        self.apply_knob_steps()

    MEDIA_VOLUME = (0xE9, 0xEA)                 # louder / quieter: KDE's own volume keys

    def apply_knob_steps(self):
        """Louder/quieter on a knob use that knob's step: KDE functions get a variant with this step, for the
        media volume keys KDE's own step is set. Changes stay in the window until "Apply"."""
        if self.demo or not kde.available():
            return
        steps, snaps, table, changed = kde.knob_steps(), kde.knob_snap(), kde.load(), False
        for layer in self.edit:
            for k in range(c.N_KNOBS):
                for kid in (c.N_BUTTONS + 1 + 3 * k, c.N_BUTTONS + 3 + 3 * k):     # turning left / right
                    action = self.edit[layer][kid - 1]
                    media = action.kind == c.KIND_MEDIA and action.media in self.MEDIA_VOLUME
                    if media and not snaps[k]:
                        if steps[k] != kde.volume_step():
                            kde.set_volume_step(steps[k])
                        continue
                    if media:                       # KDE's own keys cannot snap: a function of our own
                        e = {"target": kde.DEFAULT_SINK, "label": "",
                             "op": "up" if action.media == self.MEDIA_VOLUME[0] else "down"}
                    else:
                        e = table.get(kde.letter_of(action))
                        if not e or e["target"] == kde.LAUNCH or e["op"] not in ("up", "down"):
                            continue
                        if e["target"] == kde.DEFAULT_SINK and not snaps[k]:     # back to KDE's key
                            usage = self.MEDIA_VOLUME[0 if e["op"] == "up" else 1]
                            self.edit[layer][kid - 1] = c.Action(c.KIND_MEDIA, media=usage)
                            changed = True
                            continue
                        if e.get("step") == steps[k] and bool(e.get("snap")) == snaps[k]:
                            continue
                    try:
                        letter = kde.letter_for(e["target"], e["op"], e.get("label", ""),
                                                self.audio_letters_in_use(), e.get("pair"), steps[k], snaps[k])
                    except ValueError as err:
                        log.warning("Regler-Schritt: %s", err)
                        continue
                    self.edit[layer][kid - 1] = kde.action_for(letter)
                    table, changed = kde.load(), True
        if changed:
            self.editor.load(self.action_at(self.key))
            self.refresh()

    def audio_letters_in_use(self):
        actions = self.doc.edit.actions() + self.doc.stored.actions()
        actions += [a for _, a in self.library] + profiles.all_actions()
        return {kde.letter_of(a) for a in actions} - {None}

    def audio_wanted(self):
        """Audio functions that keys (or library entries) use: exactly these belong into KDE."""
        actions = self.doc.edit.actions() + [a for _, a in self.library]
        actions += profiles.all_actions()           # all profiles stay set up: switching changes nothing in KDE
        used = {kde.letter_of(a) for a in actions} - {None}
        return {k: v for k, v in kde.load().items() if k in used}

    def resolve_conflicts(self):
        """Before anything goes into KDE: functions whose combination is locked or has been taken by
        another shortcut get a new one. Returns the number of moved functions, None if cancelled."""
        if self.demo or not kde.available():
            return 0
        bad = kde.conflicts(self.audio_wanted())
        if not bad:
            return 0
        table = kde.load()
        lines = []
        for letter, owner in bad.items():
            keys = [f"{T('Ebene {n}').format(n=lay)}, {c.key_label(i + 1)}" for lay, acts in self.edit.items()
                    for i, a in enumerate(acts) if kde.letter_of(a) == letter]
            reason = T("von dir gesperrt") if owner is None else T("jetzt belegt durch „{owner}“").format(owner=owner)
            where = "; ".join(keys) or T("Bibliothek")
            lines.append(f"• Meta+Ctrl+Alt+{letter.upper()} – {reason}\n      {kde.entry_name(table[letter])}: {where}")
        box = QMessageBox(QMessageBox.Icon.Warning, T("KDE-Kurzbefehle"),
                          T("Diese Kombinationen dürfen nicht mehr benutzt werden. Die Funktionen bekommen "
                            "neue, die betroffenen Tasten werden neu belegt:") + "\n\n" + "\n".join(lines),
                          QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if self.ask_box(box) != QMessageBox.StandardButton.Ok:
            return None
        try:
            mapping = kde.move_functions(bad, self.audio_letters_in_use())
        except ValueError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
            return None
        everything = self.doc.edit.actions() + [a for _, a in self.library]
        kde.remap(everything, mapping)                        # `stored` stays: it is what the device has
        if any(kde.letter_of(a) in mapping.values() for _, a in self.library):
            self.save_library()
        profiles.remap(mapping)
        self.doc.forget_history()                             # old steps would bring back the old letters
        self.editor.load(self.action_at(self.key))
        self.refresh()
        return len(mapping)

    def edit_locks(self):
        dlg = LockDialog(self)
        if self.run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        kde.set_locked(dlg.chosen())
        self._set_status(T("{n} Kombinationen gesperrt.").format(n=len(kde.locked())))
        if kde.conflicts(self.audio_wanted()):
            self.sync_kde()

    @staticmethod
    def run_dialog(dlg):
        return dlg.exec()

    def sync_kde(self, ask=True):
        if self.demo or not kde.available():
            return
        if self.resolve_conflicts() is None:
            return
        if self.doc.changes().for_device() and self.audio_wanted():
            # the macropad does not send the new combinations yet: write first, KDE follows afterwards
            self._set_status(T("Bitte jetzt „Anwenden“ klicken, danach wird KDE eingetragen."))
            return
        wanted = self.audio_wanted()
        if not wanted and not kde.installed():
            return
        if wanted and not kde.pending(wanted):
            return
        if ask and load_settings().get("kde_confirm", True):
            def line(k, e):                    # for things that get started: show exactly what
                what = "".join(f"\n      {x}" for x in kde.details(e)) if e["target"] == kde.LAUNCH else ""
                return f"• {kde.entry_name(e)}   (Meta+Ctrl+Alt+{k.upper()}){what}"
            listing = "\n".join(line(k, e) for k, e in sorted(wanted.items())) \
                or T("(keine – der Eintrag wird entfernt)")
            box = QMessageBox(QMessageBox.Icon.Question, T("KDE-Kurzbefehle"),
                              T("Den KDE-Eintrag „Makropad“ so einrichten?") + "\n\n" + listing,
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
            box.setTextFormat(Qt.TextFormat.PlainText)          # commands must be shown as they are
            never = QCheckBox(T("Nicht mehr fragen (wieder einschaltbar unter Einstellungen)"))
            box.setCheckBox(never)
            if self.ask_box(box) != QMessageBox.StandardButton.Yes:
                return
            if never.isChecked():
                save_setting("kde_confirm", False)
        self._install_kde(wanted)

    def _install_kde(self, wanted):
        """KDE needs a few seconds to read the entry: done in the background, with the busy bar."""
        if self.worker:                         # the macropad is still busy: KDE follows afterwards
            QTimer.singleShot(300, lambda: self._install_kde(wanted))
            return

        def done(_res):
            self._set_status(T("KDE-Kurzbefehle eingerichtet."))
            if kde.trigger_names(wanted) and not mqtt.configured():
                self._set_status(T("MQTT ist noch nicht eingerichtet (Einstellungen → Home Assistant)."))

        self.run(lambda: kde.install(wanted), done, T("Trage KDE-Kurzbefehle ein …"))

    @staticmethod
    def ask_box(box):
        return box.exec()

    def edit_mqtt(self):
        if self.run_dialog(MqttDialog(self, self.ha_names())) == QDialog.DialogCode.Accepted:
            self.announce_triggers()
            self.update_ha_service()

    def update_ha_service(self, restart=False):
        """The background service runs exactly while Home Assistant keys are assigned."""
        if self.demo or self.raw is None or not kde.available():
            return
        table = kde.load()
        actions = self.doc.stored.actions() + profiles.all_actions()
        cfg = mqtt.load_config()
        needed = mqtt.configured() and (cfg["expose"] != "assigned" or cfg["leds"] != "off"
                                        or bool(cfg["lights_announced"])
                                        or any(table.get(kde.letter_of(a), {}).get("op") == "mqtt" for a in actions))
        try:
            macropad_listen.set_service(needed, restart)
        except (OSError, subprocess.SubprocessError) as e:
            log.error("Home-Assistant-Dienst: %s", e)
            self._set_status(T("Der Hintergrunddienst ließ sich nicht einrichten: {err}").format(err=e))

    def ha_names(self):
        """Home Assistant shows only what is really assigned: on the macropad or in a saved profile."""
        actions = self.doc.stored.actions() + profiles.all_actions()
        table = kde.load()
        used = {kde.letter_of(a) for a in actions}
        assigned = kde.trigger_names({letter: e for letter, e in table.items() if letter in used})
        return list(assigned) + [n for n in mqtt.exposed_names(mqtt.load_config()) if n not in assigned]

    def announce_triggers(self):
        """Tell Home Assistant about new or removed keys, without blocking the window."""
        if self.demo or self.raw is None:                   # without knowing the keys nothing is removed
            return
        names = self.ha_names()
        cfg = mqtt.load_config()
        if not mqtt.configured() or mqtt.up_to_date(cfg, names):
            return

        def work():
            try:
                mqtt.announce(names)
            except OSError as e:
                log.warning("MQTT: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def remove_kde(self):
        if QMessageBox.question(self, T("KDE-Kurzbefehle"),
                                T("Den KDE-Eintrag „Makropad“ entfernen?")) != QMessageBox.StandardButton.Yes:
            return
        try:
            kde.remove()
            self._set_status(T("KDE-Eintrag entfernt."))
        except (OSError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, T("Fehler"), str(e))
