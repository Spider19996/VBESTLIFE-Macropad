"""Get the toolchain that building the custom firmware needs, from its publisher. (Backing up, flashing, restoring
and the SDK files need no downloads: they are included in firmware/vendor.)

The toolchain does not ship with this project. Archives are pinned by their SHA-256. This is the only place that
names the sources (firmware/README.md has to name the same links).
Everything goes into one folder (firmware/external); an interrupted run is continued by running it again.
"""
import hashlib
import os
import shutil
import tarfile
import tempfile
import urllib.request
from collections import namedtuple

from vbmacropad import paths

FOLDER = os.path.join(paths.ROOT, "firmware", "external")
HAS_FILTER = hasattr(tarfile, "data_filter")   # Python 3.12, and the security releases 3.8.17, 3.9.17, 3.10.12, 3.11.4
STAMP = ".sha256"                           # written into an unpacked archive, last
Archive = namedtuple("Archive", "name folder page url sha256 keep")     # keep: what to unpack, () = everything

# `page` is the publisher's "latest" link, `url` the dated file it pointed to when it was tested
ARCHIVES = (
    Archive("Toolchain", "toolchain/jieli", "https://pkgman.jieliapp.com/s/linux-toolchain",
            "https://jl-update.oss-cn-shenzhen.aliyuncs.com/jieli-linux-toolchains-20260730.1.tar.xz",
            "a1545cddbc451a06bac43eb5cd96d831470c42a97c5c0b1f98879a20fc7647bd", ("q32s/", "common/", "README.md")),
    Archive("Post-build tools", "toolchain/post-build", "https://pkgman.jieliapp.com/s/linux-postbuild",
            "https://jl-update.oss-cn-shenzhen.aliyuncs.com/jieli-linux-post-build-tools-20260923.1.tar.xz",
            "6949d48c4cd82e274d7943d4ca67f214593fdb4f699ef9f51c2ecc78125ab739", ("isd_download",)),
)
PROGRAMS = ("git", "make")


class SetupError(Exception):
    pass


def missing_programs():
    """System programs the user has to install with the package manager."""
    return [name for name in PROGRAMS if not shutil.which(name)]


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def present(item, folder):
    """Is this archive there, in the pinned version?"""
    target = os.path.join(folder, item.folder)
    return read(os.path.join(target, STAMP)) == item.sha256


def status(folder=FOLDER):
    """[(name, link, ready)] of everything that building needs."""
    return [(item.name, item.page, present(item, folder)) for item in ARCHIVES]


def must_be_free(target):
    if os.path.lexists(target):         # never delete what we did not just create
        raise SetupError(f"{target} exists but is not the expected version - please move it away.")


def download(url, path, progress):
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(path, "wb") as f:
            total, done = int(response.headers.get("Content-Length") or 0), 0
            for block in iter(lambda: response.read(1 << 18), b""):
                f.write(block)
                done += len(block)
                progress(done, total)
    except OSError as error:
        raise SetupError(f"Download failed: {url}\n{error}") from error


def keeps(archive, name):
    """Is this member (below the archive's top folder) needed for building?"""
    inner = name.partition("/")[2]
    return not archive.keep or any(inner == part.rstrip("/") or (part.endswith("/") and inner.startswith(part))
                                   for part in archive.keep)


def unsafe(member, destination):
    """Why this member may not be unpacked (names or links that lead outside, devices), or None."""
    root = os.path.realpath(destination)
    inside = lambda path: os.path.realpath(path) == root or os.path.realpath(path).startswith(root + os.sep)
    if os.path.isabs(member.name) or not inside(os.path.join(destination, member.name)):
        return "path outside the target folder"
    if member.issym() and not inside(os.path.join(destination, os.path.dirname(member.name), member.linkname)):
        return "link leading outside the target folder"
    if member.islnk() and not inside(os.path.join(destination, member.linkname)):
        return "link leading outside the target folder"
    if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
        return "device or special file"
    return None


def extract(tar, members, destination):
    """Unpack only these members, and nothing that leads outside `destination`. Newer Python does the checking
    itself (filter="data"); older versions, which have no such filter, are checked here."""
    if HAS_FILTER:
        try:
            tar.extractall(destination, members=members, filter="data")
        except tarfile.FilterError as error:
            raise SetupError(f"Unsafe content in the archive: {error}") from error
        return
    for member in members:
        why = unsafe(member, destination)
        if why:
            raise SetupError(f"Unsafe content in the archive: {member.name}: {why}")
    for member in members:
        member.mode = (member.mode | 0o600) & 0o755          # no setuid, nothing writable by others
        tar.extract(member, destination)


def get_archive(archive, folder, local=None, progress=lambda done, total: None):
    """Unpack the archive; `local` is a file the user downloaded, otherwise it is downloaded."""
    target = os.path.join(folder, archive.folder)
    must_be_free(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".tmp-") as temp:
        packed = local
        if not packed:
            packed = os.path.join(temp, "archive.tar.xz")
            download(archive.url, packed, progress)
        if file_hash(packed) != archive.sha256:
            raise SetupError(f"{archive.name}: this is not the expected file (checksum differs). Nothing was "
                             f"unpacked. Expected: {os.path.basename(archive.url)}")
        unpacked = os.path.join(temp, "files")
        with tarfile.open(packed) as tar:
            wanted = [m for m in tar.getmembers() if keeps(archive, m.name)]
            extract(tar, wanted, unpacked)
        top = os.listdir(unpacked)
        if len(top) != 1:
            raise SetupError(f"{archive.name}: unexpected content")
        inner = os.path.join(unpacked, top[0])
        with open(os.path.join(inner, STAMP), "w", encoding="utf-8") as f:
            f.write(archive.sha256)
        os.rename(inner, target)


def setup(folder=FOLDER, local=None, say=print, progress=lambda done, total: None):
    """Get whatever is missing. `local`: {archive name: file the user downloaded}."""
    missing = missing_programs()
    if missing:
        raise SetupError("Please install with your package manager: " + ", ".join(missing))
    os.makedirs(folder, exist_ok=True)
    for item in ARCHIVES:
        if present(item, folder):
            say(f"{item.name}: ready")
            continue
        say(f"{item.name}: getting it from {item.url}")
        get_archive(item, folder, (local or {}).get(item.name), progress)
