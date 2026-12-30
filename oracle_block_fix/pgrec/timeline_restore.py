"""Build a private raw archive for PostgreSQL restore_command.

python -m pgrec.timeline_restore SPEC.json OUTPUT_PARENT ARCHIVE [MIRROR ...]
SPEC: target (integer TLI), start and stop (integer byte LSN, stop exclusive),
segment_size and hashes (trusted SHA256 by bare WAL and history filename).
Each root may contain raw, .gz, .bz2 or .xz single-stream files. Hashes
cover decoded bytes. Point an isolated PostgreSQL recovery instance at the resulting directory.
The server must still validate WAL, choose a recovery target and execute PITR.
"""
import argparse
import bz2
import lzma
import zlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile


def _history(data, target):
    chain = []
    for line in data.splitlines():
        line = line.strip()
        if not line or line.startswith(b"#"):
            continue
        fields = line.split(None, 2)
        if (len(fields) < 2 or not re.fullmatch(rb"[0-9]{1,10}", fields[0])
                or not re.fullmatch(rb"[0-9A-Fa-f]{1,8}/[0-9A-Fa-f]{1,8}", fields[1])):
            raise ValueError("invalid timeline history")
        parent = int(fields[0])
        hi, lo = fields[1].split(b"/")
        fork = (int(hi, 16) << 32) | int(lo, 16)
        if not 0 < parent < target or not fork or (chain and (
                parent <= chain[-1][0] or fork <= chain[-1][1])):
            raise ValueError("invalid timeline ancestry")
        chain.append((parent, fork))
    if not chain or chain[0][0] != 1:
        raise ValueError("incomplete history")
    return chain


def _chunks(src, suffix, limit):
    """Bound both output and decoder working memory, require a complete stream."""
    if not suffix:
        while chunk := src.read(1 << 20):
            yield chunk
        return
    if suffix == ".gz":
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif suffix == ".xz":
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=64 << 20)
    else:
        decoder = bz2.BZ2Decompressor()
    pending = b""
    while not decoder.eof:
        if not pending and getattr(decoder, "needs_input", True):
            pending = src.read(65536)
            if not pending:
                raise ValueError("truncated compressed member")
        data = decoder.decompress(pending, min(limit + 1, 1 << 20))
        pending = getattr(decoder, "unconsumed_tail", b"")
        limit -= len(data)
        if limit < 0:
            raise ValueError("decoded archive member exceeds limit")
        if data:
            yield data
    if decoder.unused_data or src.read(1):
        raise ValueError("trailing compressed archive data")


def _fetch(roots, directory, name, digest, size=None):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("missing trusted digest for " + name)
    limit = size if size is not None else 1 << 20
    candidates = ((root / (name + ext), ext) for root in roots
                  for ext in ("", ".gz", ".bz2", ".xz"))
    for candidate, suffix in candidates:
        try:
            # Archive inputs are evidence, not trusted filesystem paths. Do not
            # follow symlinks or accept devices/FIFOs/directories as WAL files.
            info = candidate.lstat()
            if candidate.is_symlink() or not stat.S_ISREG(info.st_mode):
                raise ValueError("archive member is not a regular non-symlink file")
            if info.st_size > limit + ((1 << 20) if suffix else 0):
                raise ValueError("oversized archive member")
            if not suffix and size is not None and info.st_size != size:
                raise ValueError("unexpected WAL size")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = os.open(candidate, flags)
            try:
                opened = os.fstat(fd)
                if not stat.S_ISREG(opened.st_mode) or (
                        opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                    raise ValueError("archive member changed during open")
                with os.fdopen(fd, "rb", closefd=False) as src, (directory/name).open("xb") as dst:
                    count = 0
                    h = hashlib.sha256()
                    for chunk in _chunks(src, suffix, limit):
                        count += len(chunk)
                        if count > limit:
                            raise ValueError("archive member grew during read")
                        h.update(chunk)
                        dst.write(chunk)
                    if ((size is not None and count != size) or src.tell() != info.st_size
                            or h.hexdigest() != digest):
                        raise ValueError("invalid copy")
                    after = os.fstat(fd)
                    if (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) != (
                            after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                        raise ValueError("archive member changed while being copied")
                    dst.flush()
                    os.fsync(dst.fileno())
            finally:
                os.close(fd)
            return
        except (OSError, ValueError, lzma.LZMAError, zlib.error):
            (directory/name).unlink(missing_ok=True)
    raise ValueError("no verified copy of " + name)


def stage(roots, parent, *, target, start, stop, segment_size, hashes, max_bytes=1 << 36):
    if (any(type(v) is not int for v in (target, start, stop, segment_size, max_bytes))
            or not 1 < target < 2**32 or not 0 <= start < stop <= 2**64
            or not 2**20 <= segment_size <= 2**30 or segment_size & (segment_size-1)
            or not isinstance(hashes, dict)):
        raise ValueError("invalid archive range")
    parent = Path(parent).resolve(strict=True)
    raw_roots = [Path(p) for p in roots]
    if not raw_roots or any(p.is_symlink() for p in raw_roots):
        raise ValueError("archive roots must be explicit non-symlink directories")
    roots = [p.resolve(strict=True) for p in raw_roots]
    if (len(set(roots)) != len(roots) or
            any(not p.is_dir() for p in roots) or
            any(p == parent or p in parent.parents for p in roots)):
        raise ValueError("archive roots must be distinct directories separate from output")
    container = Path(tempfile.mkdtemp(dir=parent, prefix="ore-tli-"))
    tmp = container/".pending"
    try:
        tmp.mkdir()
        def history(tli):
            name = "%08X.history" % tli
            _fetch(roots, tmp, name, hashes.get(name))
            return _history((tmp/name).read_bytes(), tli)

        chain = history(target)
        if len(chain) > 256:
            raise ValueError("history exceeds timeline limit")
        if stop <= chain[-1][1]:
            raise ValueError("target timeline not reached")
        lower = 0
        files = 0
        for i, (tli, upper) in enumerate(chain + [(target, stop)]):
            if tli not in (1, target) and history(tli) != chain[:i]:
                raise ValueError("conflicting parent history")
            left, right = max(start, lower), min(stop, upper)
            lower = upper
            if left >= right:
                continue
            # A mid-segment fork needs both names, even for the same segment.
            for number in range(left//segment_size, (right-1)//segment_size + 1):
                files += 1
                if files*segment_size > max_bytes:
                    raise ValueError("archive exceeds byte limit")
                log, seg = divmod(number, (1 << 32)//segment_size)
                name = "%08X%08X%08X" % (tli, log, seg)
                _fetch(roots, tmp, name, hashes.get(name), segment_size)
        tmp.rename(container/"wal")
        return container/"wal"
    except BaseException:
        shutil.rmtree(container)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("parent")
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    print(stage(args.roots, args.parent, **json.loads(args.spec.read_text())))
