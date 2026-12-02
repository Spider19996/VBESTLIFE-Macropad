# Third-party software

This project is under the GNU General Public License version 3 or later ([LICENSE](LICENSE)). The parts below were
written by others and keep their own licenses. Nothing else of other people's work is in this repository; the
factory firmware of the macropad is never part of it (the program reads it from your own device).

## Included in this repository

| What | Where | Author | License |
|---|---|---|---|
| Parts of [jl-misctools](https://github.com/kagaimiq/jl-misctools) and [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool): reading and writing the chip, unpacking and checking images | [`firmware/vendor/jl`](firmware/vendor/jl/README.md) | Andrey Grigoryev (kagaimiq) | MIT: [`LICENSE-jl-misctools`](firmware/vendor/jl/LICENSE-jl-misctools), [`LICENSE-jl-uboot-tool`](firmware/vendor/jl/LICENSE-jl-uboot-tool) |
| Files of the [AC63 SDK](https://github.com/Jieli-Tech/fw-AC63_BT_SDK) that building the firmware needs (253 files, commit `62bf8355`), including 3 libraries and 5 binary files of the chip maker | [`firmware/vendor/sdk`](firmware/vendor/sdk/README.md) | JieLi (Zhuhai Jieli Technology) | Apache License 2.0 for the repository: [`LICENSE-APACHE-2.0`](firmware/vendor/sdk/LICENSE-APACHE-2.0). **Individual files have notices of their own, see below.** |
| Board files and the patch that adapt the SDK to this macropad | [`firmware/board`](firmware/board), [`firmware/sdk.patch`](firmware/sdk.patch) | derived from the SDK files | Apache License 2.0: [`LICENSE-APACHE-2.0`](firmware/board/LICENSE-APACHE-2.0) |

The unchanged SDK files are copied from the manufacturer's repository and were compared with it file by file. The
patch is applied to a copy while building; it also marks what was changed.

### Files with a notice of their own
These 11 files of the SDK carry the notice of FreeRTOS (Real Time Engineers Ltd.): the GNU General Public
License **version 2** with the FreeRTOS exception, which allows combining FreeRTOS with other code. The notice in the
file header applies to them; the Apache license of the repository does not replace it.

- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/FreeRTOS.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/FreeRTOSConfig.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/deprecated_definitions.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/list.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/mpu_wrappers.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/portable.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/projdefs.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/q32s/portmacro.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/queue.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/semphr.h`
- `firmware/vendor/sdk/include_lib/system/os/FreeRTOS/task.h`

The SDK repository names no copyright holder in its license file. Files without a notice of their own are treated as
under the repository's Apache License 2.0; so are the libraries and binary files of the chip maker, which cannot carry
a notice. That is our reading of the repository, not a statement by the chip maker.

## Not included, downloaded by the user
The chip maker's toolchain and post-build tools, needed only to build the firmware
([`firmware/get_tools.py`](firmware/get_tools.py), [`firmware/README.md`](firmware/README.md)). They are not part
of this project and are not redistributed here.

## Installed by the user, not included
Python 3 and PyQt6 (for the window), from your distribution. `install.sh` installs them.
