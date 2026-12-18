#!/usr/bin/env python3
"""Unpack a package's page, webui.bz2, for gate.sh (DDB-447).

    webui_unpack.py <webui.bz2> <out dir> <headers file> <name to show>

TerraMaster's .sock mode needs the app's page as usr/local/<app>/webui.bz2,
a bzip2 tar (TOS 7 guide 8.3.2.2). The gate scans its files as the
package's own, so every byte of it must reach the scan, as the layers of an
image do (image_unpack.py, whose checks this uses):

  <out dir>       its files and folders. Files are written 644 (755 if
                  executable), folders 755.
  <headers file>  what each entry's header says besides its content (owner
                  and group names, PAX records), then every byte of the tar
                  but its files' content, as text.

Exits 1, having printed "<name>: <problem>" for each, if it can't be checked
as it is:
  - anything after its bzip2 streams: a bzip2 reader skips it, and it is
    published with them; or a stream that isn't bzip2 or is cut short;
  - more than 64 MiB once decompressed;
  - anything but zero bytes after the tar's end-of-archive marker, or in the
    padding after a file's content: a tar reader skips both;
  - a global PAX header, or a sparse file;
  - anything but files and folders: a link, a device, a fifo;
  - a path that is absolute or climbs out (..), or the same path twice
    (both copies are published, and only the last would be unpacked);
  - <out dir> or <headers file> already there: the package's own file
    would be replaced before the scan, and published unscanned.
"""
import bz2
import os
import shutil
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import image_unpack as iu  # noqa: E402

MAX_TAR = 64 * 1024 * 1024
CHUNK = 1 << 20


def check_bzip2(path):
    """True if the file is whole bzip2 streams and nothing more, holding at
    most MAX_TAR bytes. It stops counting there, without decompressing the
    rest."""
    with open(path, "rb") as f:
        data = f.read()
    size = 0
    while data:
        if not data.startswith(b"BZh"):
            iu.problem("data after its bzip2 stream that isn't bzip2")
            return False
        d = bz2.BZ2Decompressor()
        try:
            size += len(d.decompress(data, CHUNK))
            while not d.eof and not d.needs_input and size <= MAX_TAR:
                size += len(d.decompress(b"", CHUNK))
        except OSError:
            iu.problem("a bzip2 stream that can't be read")
            return False
        if size > MAX_TAR:
            iu.problem(f"over {MAX_TAR >> 20} MiB once decompressed")
            return False
        if not d.eof:
            iu.problem("a bzip2 stream cut short")
            return False
        data = d.unused_data
    return True


def decompress(path, tar_file):
    """The tar inside the bzip2 file, into tar_file. False if it's too big."""
    size = 0
    with bz2.open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            size += len(chunk)
            if size > MAX_TAR:
                iu.problem(f"over {MAX_TAR >> 20} MiB once decompressed")
                return False
            tar_file.write(chunk)
    tar_file.flush()
    return True


def unpack_member(tar, m, rel, dest):
    path = os.path.join(dest, rel)
    if m.isdir():
        os.makedirs(path, exist_ok=True)
        os.chmod(path, 0o755)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    iu.copy_member(tar, m, path)


def unpack(tar_path, dest, headers):
    """The tar's files and folders into dest, its headers into headers."""
    seen = set()
    spans = []
    with open(tar_path, "rb") as stream, tarfile.open(fileobj=stream, mode="r:") as tar:
        for m in tar:
            headers.write(iu.header_line(m))
            spans.append(iu.content_span(m))
            rel = iu.clean_name(m.name)
            if not iu.check_entry(m, rel, "the page", "it") or rel == "":
                continue
            if rel in seen:
                iu.problem(f"{iu.shown(rel)} twice")
                continue
            seen.add(rel)
            if not (m.isreg() or m.isdir()):
                iu.problem(f"a link or special file: {iu.shown(rel)} (type {m.type!r})")
                continue
            unpack_member(tar, m, rel, dest)
        iu.check_globals(tar, "the page")
        iu.check_tail(tar, stream, "the page")
        end = tar.offset
    iu.write_raw_headers(tar_path, spans, end, headers, "the page")


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    path, dest, headers_path, iu.LABEL = argv
    # Where the unpacked copy goes must be free: a file of the package's own
    # there would be replaced before the scan, and published unscanned.
    for out in (dest, headers_path):
        if os.path.lexists(out):
            iu.problem(f"{iu.shown(os.path.basename(out))} is in the package already, where the unpacked copy goes")
    if iu.problems or not check_bzip2(path):
        return 1
    os.makedirs(dest)
    with tempfile.NamedTemporaryFile(suffix=".tar") as tar_file:
        if not decompress(path, tar_file):
            return 1
        try:
            with open(headers_path, "w", encoding="utf-8", errors="backslashreplace") as headers:
                unpack(tar_file.name, dest, headers)
        except (tarfile.TarError, OSError) as e:
            iu.problem(f"can't be read as a tar: {e}")
    return 1 if iu.problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
