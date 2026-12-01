#!/usr/bin/env python3
"""Download the toolchain that building the custom firmware needs into firmware/external/.  (Not needed to flash
or restore.)

  python3 get_tools.py            shows what is needed and from where, then asks
  python3 get_tools.py --yes      does not ask
  python3 get_tools.py --toolchain-file FILE --postbuild-file FILE    use archives you downloaded yourself
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
from vbmacropad.services import fwtools  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--folder", default=fwtools.FOLDER)
    parser.add_argument("--toolchain-file")
    parser.add_argument("--postbuild-file")
    args = parser.parse_args()
    open_items = [(name, page) for name, page, ready in fwtools.status(args.folder) if not ready]
    if open_items:
        print("Software of other publishers, which will be run on this PC to build the firmware:")
        for name, page in open_items:
            print(f"  {name:18} {page}")
        if not args.yes and input("Download it? [y/N] ").strip().lower() != "y":
            sys.exit("Nothing was downloaded.")
    local = {name: path for name, path in (("Toolchain", args.toolchain_file),
                                           ("Post-build tools", args.postbuild_file)) if path}
    try:
        fwtools.setup(args.folder, local)
    except fwtools.SetupError as error:
        sys.exit(str(error))
    print("All tools are ready.")


if __name__ == "__main__":
    main()
