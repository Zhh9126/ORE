"""Build a private raw archive for PostgreSQL restore_command.

python -m pgrec.timeline_restore SPEC.json OUTPUT_PARENT ARCHIVE [MIRROR ...]
SPEC: target (integer TLI), start and stop (integer byte LSN, stop exclusive),
segment_size and hashes (trusted SHA256 by bare WAL and history filename).
Point an isolated PostgreSQL recovery instance at the resulting directory.
The server must still validate WAL, choose a recovery target and execute PITR.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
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


def _fetch(roots, directory, name, digest, size=None):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("missing trusted digest for " + name)
    for root in roots:
        try:
            with (root/name).open("rb") as src, (directory/name).open("xb") as dst:
                remaining = size or (1 << 20)
                h = hashlib.sha256()
                while remaining:
                    chunk = src.read(min(remaining, 1 << 20))
                    if not chunk:
                        break
                    h.update(chunk)
                    dst.write(chunk)
                    remaining -= len(chunk)
                if src.read(1) or (size and remaining) or h.hexdigest() != digest:
                    raise ValueError("invalid copy")
                dst.flush()
                os.fsync(dst.fileno())
            return
        except (OSError, ValueError):
            (directory/name).unlink(missing_ok=True)
    raise ValueError("no verified copy of " + name)


def stage(roots, parent, *, target, start, stop, segment_size, hashes, max_bytes=1 << 36):
    if (any(type(v) is not int for v in (target, start, stop, segment_size, max_bytes))
            or not 1 < target < 2**32 or not 0 <= start < stop <= 2**64
            or not 2**20 <= segment_size <= 2**30 or segment_size & (segment_size-1)
            or not isinstance(hashes, dict)):
        raise ValueError("invalid archive range")
    parent = Path(parent).resolve(strict=True)
    roots = [Path(p).resolve(strict=True) for p in roots]
    if not roots or any(p == parent or p in parent.parents for p in roots):
        raise ValueError("separate archive and output required")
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
