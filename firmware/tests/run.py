#!/usr/bin/env python3
"""Build and run the firmware tests on the PC (needs gcc or clang)."""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, "..", "src")
TESTS = ("keys_test", "storage_test")


def run(sources=SOURCES):
    compiler = shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        print("no C compiler found")
        return None
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for name in TESTS:
            binary = os.path.join(tmp, name)
            build = subprocess.run([compiler, "-std=gnu11", "-w", "-I", os.path.join(HERE, "stubs"), "-I", sources,
                                    os.path.join(HERE, name + ".c"), "-o", binary], capture_output=True, text=True)
            if build.returncode:
                print(build.stderr[:4000])
                return False
            result = subprocess.run([binary], capture_output=True, text=True, timeout=30)
            print(result.stdout)
            ok &= result.returncode == 0
    return ok

if __name__ == "__main__":
    ok = run(sys.argv[1] if len(sys.argv) > 1 else SOURCES)
    sys.exit(0 if ok else 1)
