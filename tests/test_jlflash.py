"""jlflash.py, which writes the chip's flash, against a pretend chip (no device, no root)."""
import contextlib, importlib.util, io, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402,F401

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location("jlflash", os.path.join(ROOT, "firmware", "tools", "jlflash.py"))
jlflash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jlflash)


class FakeLoader:
    """The commands of the loader running on the chip, with a flash of 512 KiB that starts erased."""
    def __init__(self, io_max=512):
        self.flash = bytearray(b"\xff" * 0x80000)
        self.calls, self.io_max = [], io_max

    def usb_buffer_size(self):
        return self.io_max

    def flash_erase_block(self, address):
        self.calls.append(("block", address))
        self.flash[address:address + 0x10000] = b"\xff" * 0x10000

    def flash_erase_sector(self, address):
        self.calls.append(("sector", address))
        self.flash[address:address + 0x1000] = b"\xff" * 0x1000

    def flash_write(self, address, data):
        self.calls.append(("write", address, len(data)))
        assert all(b == 0xFF for b in self.flash[address:address + len(data)]), "written over data that was not erased"
        self.flash[address:address + len(data)] = data

    def flash_read(self, address, length):
        self.calls.append(("read", address, length))
        return bytes(self.flash[address:address + length])

    def run_app(self, code):
        self.calls.append(("run_app", code))

    def chip_key(self):
        return 0x9B72


class FakeRom:
    def __init__(self, device):
        self.log = device.log

    def mem_write(self, address, data):
        self.log.append(("mem_write", address, bytes(data)))

    def mem_jump(self, address, argument):
        self.log.append(("mem_jump", address, argument))


class FakeDevice:
    def __init__(self, vendor="BD19", product="UBOOT1.00"):
        self.vendor, self.product, self.dev, self.log = vendor, product, self, []

    def inquiry(self):
        return self.vendor, self.product, "1.00"


def run(*args):
    """Run main() with a pretend device; returns (device, loader, printed text)."""
    device, loader, out = FakeDevice(), FakeLoader(), io.StringIO()

    class Connection:
        def __init__(self, path): self.path = path
        def __enter__(self): return device
        def __exit__(self, *a): return False
    with mock.patch.object(jlflash, "JL_MSCDevice", Connection), mock.patch.object(jlflash, "JL_UBOOT", FakeRom), \
            mock.patch.object(jlflash, "JL_LoaderV2", lambda dev: loader), contextlib.redirect_stdout(out):
        jlflash.main(["/dev/sg0", *args])
    return device, loader, out.getvalue()


class Parsing(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(jlflash.parse("read 0 0x80000 a.bin"), ("read", [0, 0x80000, "a.bin"]))
        self.assertEqual(jlflash.parse("read 0 16 my file.bin"), ("read", [0, 16, "my file.bin"]))
        self.assertEqual(jlflash.parse("erase 0x1000 0x1000"), ("erase", [0x1000, 0x1000]))
        self.assertEqual(jlflash.parse("write 0 a b.bin"), ("write", [0, "a b.bin"]))
        self.assertEqual(jlflash.parse("key"), ("key", []))
        self.assertEqual(jlflash.parse("reset"), ("reset", []))

    def test_wrong_commands_stop_before_anything_touches_the_device(self):
        for bad in ("burnchipkey 0x0000", "erase 0", "write", "reset now", "read 0 1", "erasechip", ""):
            with self.subTest(bad):
                with self.assertRaises(SystemExit):
                    run(bad)

    def test_a_wrong_command_late_in_the_list_still_stops_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(SystemExit):
                run(f"read 0 16 {folder}/x.bin", "burnchipkey 0")
            self.assertFalse(os.path.exists(os.path.join(folder, "x.bin")))          # not even the first one ran


class Loader(unittest.TestCase):
    def test_the_loader_is_uploaded_in_blocks_and_started(self):
        device, _loader, _out = run("reset")
        uploaded = [c for c in device.log if c[0] == "mem_write"]
        with open(jlflash.LOADER, "rb") as f:
            blob = f.read()
        self.assertEqual(b"".join(c[2] for c in uploaded), blob)
        self.assertEqual(uploaded[0][1], jlflash.ADDRESS)
        self.assertTrue(all(len(c[2]) <= jlflash.BLOCK for c in uploaded))
        self.assertEqual([b - a for a, b in zip([c[1] for c in uploaded], [c[1] for c in uploaded[1:]])][:1],
                         [jlflash.BLOCK])
        self.assertEqual(device.log[-1], ("mem_jump", jlflash.ADDRESS, jlflash.ARGUMENT))

    def test_it_is_not_uploaded_again_when_it_already_runs(self):
        device = FakeDevice(product="UDISK")
        loader = FakeLoader()
        with mock.patch.object(jlflash, "JL_UBOOT", FakeRom):
            jlflash.start_loader(device)
        self.assertEqual(device.log, [])

    def test_another_chip_is_refused(self):
        with self.assertRaises(SystemExit):
            jlflash.start_loader(FakeDevice(vendor="BR25"))


class Flashing(unittest.TestCase):
    def test_erase_uses_blocks_where_it_can_and_rounds_up_to_sectors(self):
        _d, loader, _o = run("erase 0 0x20000")
        self.assertEqual(loader.calls, [("block", 0), ("block", 0x10000)])
        _d, loader, _o = run("erase 0x1800 0x100")                   # inside one sector
        self.assertEqual(loader.calls, [("sector", 0x1000)])
        _d, loader, _o = run("erase 0x8000 0x10000")                 # not aligned to a block: sectors
        self.assertEqual(len(loader.calls), 16)
        self.assertTrue(all(kind == "sector" for kind, _ in loader.calls))
        self.assertEqual(loader.calls[0], ("sector", 0x8000))
        self.assertEqual(loader.calls[-1], ("sector", 0x17000))

    def test_write_erases_first_and_writes_in_chunks_that_fit(self):
        data = bytes(range(256)) * 20                                # 5120 bytes: 2 sectors
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            _d, loader, _o = run(f"write 0x1000 {f.name}")
        self.assertEqual(loader.calls[:2], [("sector", 0x1000), ("sector", 0x2000)])
        writes = [c for c in loader.calls if c[0] == "write"]
        self.assertTrue(all(c[2] <= 512 for c in writes))
        self.assertEqual(bytes(loader.flash[0x1000:0x1000 + len(data)]), data)
        self.assertEqual(bytes(loader.flash[0:0x1000]), b"\xff" * 0x1000)          # nothing before it was touched
        self.assertEqual(bytes(loader.flash[0x3000:0x3100]), b"\xff" * 0x100)       # nor behind the erased sectors

    def test_read_gets_exactly_what_is_there(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "dump.bin")
            device, loader, out = FakeDevice(), FakeLoader(io_max=300), io.StringIO()
            loader.flash[0x100:0x100 + 1000] = bytes(range(250)) * 4

            class Connection:
                def __init__(self, path): pass
                def __enter__(self): return device
                def __exit__(self, *a): return False
            with mock.patch.object(jlflash, "JL_MSCDevice", Connection), mock.patch.object(jlflash, "JL_UBOOT", FakeRom), \
                    mock.patch.object(jlflash, "JL_LoaderV2", lambda dev: loader), contextlib.redirect_stdout(out):
                jlflash.main(["/dev/sg0", f"read 0x100 1000 {target}"])
            with open(target, "rb") as f:
                self.assertEqual(f.read(), bytes(range(250)) * 4)
            self.assertEqual([c[2] for c in loader.calls if c[0] == "read"], [300, 300, 300, 100])

    def test_commands_run_in_the_given_order_and_the_key_is_reported(self):
        _d, loader, out = run("key", "reset")
        self.assertIn("Chip key: 9B72", out)
        self.assertEqual(loader.calls, [("run_app", 1)])

    def test_nothing_in_the_tool_can_burn_the_chip_key(self):
        with open(jlflash.__file__, encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("write_chipkey", source)
        self.assertNotIn("burnchipkey", source)


if __name__ == "__main__":
    unittest.main()
