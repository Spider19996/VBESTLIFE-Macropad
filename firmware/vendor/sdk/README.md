# Files of the chip maker's SDK

The part of JieLi's [AC63 SDK](https://github.com/Jieli-Tech/fw-AC63_BT_SDK) that building the firmware needs,
taken from commit `62bf8355f27129339580468bcd813aa3b451373f`, at the same paths as there (253 files).
Everything here is the chip maker's work. The files are **unchanged**, except the ones that
[`sdk.patch`](../../sdk.patch) lists: the build copies everything to `firmware/external/sdk-work` and applies
the patch there, so the files themselves stay as they are in the original. The patch also marks what we changed.

**Left out on purpose**, because the firmware does not use it: the audio code (codecs, USB audio, resampling,
SBC), the Bluetooth libraries and sources (`btstack.a`, `btctrler.a`; [`nobt/bt_stub.c`](../../nobt/bt_stub.c)
replaces the few functions still called), the SDK's example programs for other devices, drivers for hardware this
pad does not have, the SDK's code for other boards, USB host and mass storage code, debug helpers, and everything the build then no longer opens. The build was
compared with one that contains all of it: the program in the image is the same except for the build time stamp
(the audio glue, about 25 bytes, is the only difference to the very first full build). The patch removes the
left-out sources and libraries from the SDK's `Makefile` and one `#include` from three files. The firmware built this
way was flashed to a macropad and works.

**Licence:** the SDK repository is under the Apache License 2.0 ([copy](LICENSE-APACHE-2.0)); it names no copyright
holder. Individual files carry their own notice in the file header, and that notice applies to them. These
11 files name the GNU General Public License **version 2**, with the FreeRTOS exception that allows combining
FreeRTOS with other code:

- `include_lib/system/os/FreeRTOS/FreeRTOS.h`
- `include_lib/system/os/FreeRTOS/FreeRTOSConfig.h`
- `include_lib/system/os/FreeRTOS/deprecated_definitions.h`
- `include_lib/system/os/FreeRTOS/list.h`
- `include_lib/system/os/FreeRTOS/mpu_wrappers.h`
- `include_lib/system/os/FreeRTOS/portable.h`
- `include_lib/system/os/FreeRTOS/projdefs.h`
- `include_lib/system/os/FreeRTOS/q32s/portmacro.h`
- `include_lib/system/os/FreeRTOS/queue.h`
- `include_lib/system/os/FreeRTOS/semphr.h`
- `include_lib/system/os/FreeRTOS/task.h`

The libraries `cpu/bd19/liba/*.a` (3 of the chip maker's: `cpu.a`, `system.a`, `update.a`) and the
files in `cpu/bd19/tools/` are binaries of the chip maker, taken from the same repository.
