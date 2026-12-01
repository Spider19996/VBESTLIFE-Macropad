# Third-party code for reading and writing the chip

Included so that backing up, flashing and restoring work without downloading anything (together with the loader in [`../sdk`](../sdk/README.md)).

| Files | From | Licence |
|---|---|---|
| `recrypt.py`, `fwunpack_newfw.py`, `jltech/cipher.py`, `jltech/chipkeybin.py`, `jltech/utils.py` | [jl-misctools](https://github.com/kagaimiq/jl-misctools) by kagaimiq, commit `0a5b12db` | MIT ([copy](LICENSE-jl-misctools)) |
| `jltech/uboot.py`, `scsiio/common.py`, `scsiio/linuxport.py` | [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) by kagaimiq, commit `adb3f188` | MIT ([copy](LICENSE-jl-uboot-tool)) |

Changes: `jltech/crc.py` is new (standard library instead of `crcmod`), `fwunpack_newfw.py` writes its info file as
JSON (no `PyYAML`), `scsiio/__init__.py` only knows Linux. Everything else is unchanged. Thank you, kagaimiq. [`../../tools/jlflash.py`](../../tools/jlflash.py) uses these
modules; the way it starts the loader follows jl-uboot-tool.

The flash loader `bd19loader.bin` that the chip runs while it is read or written is the file of the chip maker in
[`../sdk`](../sdk/README.md) (`cpu/bd19/tools/`). It runs in the chip's memory and is not stored on it.
