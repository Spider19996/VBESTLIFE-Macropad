"""Imported first by every test file: all user folders point to a temporary one, so that no test can
ever read or change the real settings, backups or profiles, even if one forgets to replace a path."""
import atexit, os, shutil, tempfile

ROOT = tempfile.mkdtemp(prefix="macropad-tests-")
atexit.register(shutil.rmtree, ROOT, True)
for _name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "HOME"):
    os.environ[_name] = os.path.join(ROOT, _name.lower())
    os.makedirs(os.environ[_name], mode=0o700, exist_ok=True)
os.environ["MACROPAD_SYSFS"] = os.path.join(ROOT, "no-devices")
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)          # no calls into the real desktop
