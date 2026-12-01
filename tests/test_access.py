"""Flashing without root: the udev rule for the boot loader and what the program does around it."""
import os, re, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

from vbmacropad.services import firmware as fw  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


class Rule(unittest.TestCase):
    rules = [line for line in read("packaging", "70-vbestlife-macropad.rules").splitlines()
             if line.strip() and not line.startswith("#")]

    def test_the_boot_loader_is_opened_for_the_logged_in_user_only(self):
        boot = [r for r in self.rules if "scsi_generic" in r]
        self.assertEqual(len(boot), 1)
        self.assertIn('ATTRS{vendor}=="BD19*"', boot[0])            # the macropad's chip, nothing else
        self.assertIn('TAG+="uaccess"', boot[0])                    # the user of the active session

    def test_nobody_else_gets_rights_and_nothing_is_opened_for_all(self):
        for rule in self.rules:
            self.assertNotIn("MODE=", rule)                          # no world-readable or -writable node
            self.assertNotIn("GROUP=", rule)
            self.assertNotIn("RUN", rule)                            # nothing is started
            self.assertRegex(rule, r'ATTRS\{(vendor|idVendor)\}')    # never a rule for every device of a kind

    def test_the_installer_installs_it_and_applies_it_to_devices_that_are_there(self):
        script = read("install.sh")
        self.assertIn("70-vbestlife-macropad.rules", script)
        self.assertIn("subsystem-match=scsi_generic", script)
        self.assertIn("rm -rf /usr/local/lib/vbestlife-macropad", script)     # the copy of earlier versions goes


class Command(unittest.TestCase):
    def test_flashing_needs_the_rule_and_then_no_root(self):
        with tempfile.TemporaryDirectory() as folder:
            rule = os.path.join(folder, "rule")
            self.assertFalse(fw.access_ready(rule))
            with self.assertRaises(fw.NoAccess):
                fw.flash_command("install", "/x.bin", rule=rule)
            with open(rule, "w") as f:
                f.write('SUBSYSTEM=="hidraw", ATTRS{idVendor}=="514c", TAG+="uaccess"\n')
            self.assertFalse(fw.access_ready(rule))                  # only the old rule: still not enough
            with open(rule, "w") as f:
                f.write('SUBSYSTEM=="scsi_generic", ATTRS{vendor}=="BD19*", TAG+="uaccess"\n')
            self.assertTrue(fw.access_ready(rule))
            command = fw.flash_command("install", "/x.bin", rule=rule)
        self.assertEqual(command[0], "bash")
        self.assertTrue(command[1].endswith(os.path.join("tools", "flash.sh")))
        self.assertEqual(command[2:], ["install", "/x.bin"])
        self.assertNotIn("pkexec", command)
        self.assertNotIn("sudo", command)

    def test_flash_sh_works_for_a_normal_user_and_checks_that_it_may_open_the_device(self):
        script = read("firmware", "tools", "flash.sh")
        self.assertNotRegex(script, r'id -u\)" = 0 \] \|\| die')       # no "please run with sudo" any more
        self.assertIn('[ -r "$SG" ] && [ -w "$SG" ]', script)              # a clear message instead of a traceback
        self.assertRegex(script, r'No access to \$SG')

    def test_no_script_runs_as_root_from_the_project_folder_any_more(self):
        for name in ("privileged.py", "install_privileged.sh"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "firmware", "tools", name)), name)
        with open(os.path.join(ROOT, "vbmacropad", "services", "firmware.py"), encoding="utf-8") as f:
            self.assertNotIn("pkexec", f.read())


if __name__ == "__main__":
    unittest.main()
