"""Main window: device extras."""


from vbmacropad import core as c
from vbmacropad.gui.dialogs import live as macropad_live
from vbmacropad.desktop import watch as macropad_watch
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.dialogs.effects import AnimDialog, FxDialog, LatchDialog
from vbmacropad.device import macropad as hw
from vbmacropad.storage import layer_names


class DeviceExtras:
    """Part of the main window."""

    def query_active(self, switch_to=None, mask=None):
        """Show (and optionally switch) the active layer. Firmware without this extension is asked only once;
        otherwise keep asking, so that the button comes back after the macropad was unplugged or restarted."""
        if self.worker or not self.device or self.demo:
            return
        info = None
        dev = hw.find_device()                               # the device node can change after replugging
        if dev:
            try:
                with hw.Macropad(dev["path"]) as pad:
                    info = pad.layer_info(switch_to, mask)
            except (hw.DeviceError, OSError) as e:           # OSError: unplugged or restarting right now
                log.debug("Aktive Ebene: %s", e)
        active = info[0] if info else None
        previous = self.last_active
        if info:
            self.layer_supported = True
            self.last_active = active
            self.layer_mask = info[2]
            if self.editor.layer_count != info[1]:          # offer the layer functions
                self.editor.layer_count = info[1]
                self.editor.fill_functions()
                self.editor.load(self.action_at(self.key))
        self.active_layer = active
        self.update_activate_button()
        self.show_layer_state()
        if active and previous and active != previous and self.notify_box.isChecked():
            macropad_watch.notify(T("Makropad"), layer_names.announcement(active))
        if self.layer_supported:
            if not self.active_timer.isActive():
                self.active_timer.start()
        else:
            self.active_timer.stop()

    def with_macropad(self, work):
        """Run a short device call; None if the macropad cannot be reached."""
        if self.worker or not self.device or self.demo:
            return None
        dev = hw.find_device()
        if not dev:
            return None
        try:
            with hw.Macropad(dev["path"]) as pad:
                return work(pad)
        except (hw.DeviceError, OSError) as e:
            log.info("Einstellung: %s", e)
            return None

    def set_idle(self, total):
        minutes, seconds = divmod(total, 60)
        self.change_settings({c.LIGHT_NUMBERS["idle"]: minutes,
                              c.SETTING_IDLE_SECONDS: c.IDLE_MARK + seconds if seconds else 0})

    def show_idle(self):
        if hasattr(self, "light_tab"):
            values = self.doc.edit.settings
            seconds = values.get(c.SETTING_IDLE_SECONDS, 0)
            seconds = seconds - c.IDLE_MARK if c.IDLE_MARK <= seconds < c.IDLE_MARK + 60 else 0
            self.light_tab.fill_idle(values.get(c.LIGHT_NUMBERS["idle"], 0) * 60 + seconds)

    def try_settings(self, values, action, seconds):
        """Show on the macropad how not yet written settings look, then go back to the stored ones."""
        def work(pad):
            pad.preview_settings(values)
            action(pad)
            return True
        if self.with_macropad(work):
            self.preview_timer.start(seconds * 1000)
            self._set_status(T("Vorschau auf dem Makropad (noch nicht gespeichert)."))

    def end_preview(self):
        self.with_macropad(lambda pad: pad.revert_settings())

    def apply_firmware(self, custom):
        """There are two states: the manufacturer's firmware (custom = False), which gets everything it cannot do
        greyed out, and the current custom firmware (True). None = not asked yet."""
        original = custom is False
        changed = original != (self.custom_firmware is False)
        self.custom_firmware = custom
        self.light_tab.set_extended(bool(custom))
        self.light_tab.test_button.setEnabled(bool(custom))
        self.light_tab.fx_button.setEnabled(bool(custom))
        self.anim_button.setEnabled(bool(custom))
        self.latch_button.setEnabled(bool(custom) and self.firmware_build >= c.LATCH_MIN_BUILD)
        if original:                                        # (e.g. right after flashing back)
            self.active_layer, self.layer_supported, self.last_active = None, False, None
            self.active_timer.stop()
            self.editor.layer_count = 0
            self.update_activate_button()
        self.editor.layers_unavailable = original
        self.editor.fill_functions()
        self.editor.load(self.action_at(self.key))
        self.show_layer_state()
        self.firmware_note.setVisible(original)
        if changed:
            self.fit_window()

    def open_fx_dialog(self, mode):
        self.fx_dialog = FxDialog(self, mode)
        self.fx_dialog.show()
        self.fx_dialog.preview()

    def preview_light(self, mode, colors):
        if not self.light_tab.test_button.isEnabled():
            return

        def work(pad):
            pad.preview_light(mode, colors)
            return True
        if self.with_macropad(work):
            self._set_status(T("Vorschau auf dem Makropad (noch nicht gespeichert)."))

    def check_live(self):
        """Ask the macropad which firmware it runs."""
        build = self.with_macropad(lambda p: (p.query(), p.build_number() or 0)[1])
        if build is None:
            return                                          # no answer: keep what is known
        custom = build > 0
        self.firmware_build = build
        self.apply_firmware(custom)
        self.light_button.setEnabled(custom)
        self.light_tab.enable_idle(custom)
        self.update_pc_light()
        self.refresh()
        self.live.set_supported(custom)

    def open_light_dialog(self):
        self.light_dialog = macropad_live.LightSettingsDialog(self, self.live)
        self.light_dialog.show()

    def open_latch_dialog(self):
        self.latch_dialog = LatchDialog(self)
        self.latch_dialog.show()
        self.latch_dialog.preview()

    def open_anim_dialog(self):
        self.anim_dialog = AnimDialog(self)
        self.anim_dialog.show()

    def update_activate_button(self):
        """Greyed out while the selected layer is the active one (or switched off)."""
        self.activate_btn.setToolTip(T("Gewählte Ebene am Makropad einschalten") if self.active_layer else
                                     T("Braucht die Custom-Firmware."))
        self.activate_btn.setEnabled(self.active_layer is not None and self.active_layer != self.layer
                                     and bool(self.layer_mask >> (self.layer - 1) & 1))
