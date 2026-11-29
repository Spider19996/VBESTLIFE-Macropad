#!/usr/bin/env python3
"""Build and run the firmware tests on the PC (needs gcc or clang)."""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "..", "src")


def run(sources=SOURCES):
    compiler = shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        print("no C compiler found")
        return None
    with tempfile.TemporaryDirectory() as tmp:
        binary = os.path.join(tmp, "keys_test")
        build = subprocess.run([compiler, "-std=gnu11", "-w", "-I", os.path.join(HERE, "stubs"), "-I", sources,
                                os.path.join(HERE, "keys_test.c"), "-o", binary], capture_output=True, text=True)
        if build.returncode:
            print(build.stderr[:4000])
            return False
        result = subprocess.run([binary], capture_output=True, text=True, timeout=30)
        print(result.stdout)
        return result.returncode == 0


if __name__ == "__main__":
    ok = run(sys.argv[1] if len(sys.argv) > 1 else SOURCES)
    sys.exit(0 if ok else 1)
