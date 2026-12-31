"""Repair selected smallfile Oracle blocks in a new offline DBF copy.

python -m core.verified_dbf damaged.dbf new.dbf trusted.json --rfile 3 --mirror other.dbf
trusted.json maps decimal block numbers to pre-damage SHA-256 hashes.
Only selected blocks are authenticated. No online write or transaction recovery.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from core.heap_mine import _Sources, _select_block, _repair_tail_metadata
from core.oracle import OracleBlock


def _unique(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate block")
    return mapping


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _identity(stream):
    info = os.fstat(stream.fileno())
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _metadata(raw, number, rfile, order, expected):
    """Try joint address, redundant header/tail and checksum repairs."""
    endian = "<" if order == "little" else ">"
    for direction in ("tailchk", "header_from_tail"):
        fixed = _repair_tail_metadata(raw, len(raw), order, direction)
        block = OracleBlock(fixed, len(raw), endian, layout="oracle")
        block.fix_rdba(rfile, number)
        if _digest(block.data) == expected:
            return block.data, "rdba+" + direction
        block.fix_checksum()
        if _digest(block.data) == expected:
            return block.data, "rdba+" + direction + "+checksum"
    return None


def repair(source, output, hashes, *, rfile, mirrors=(), size=8192, order="little"):
    if (size not in (2048,4096,8192,16384,32768) or order not in ("little","big")
            or type(rfile) is not int or not 1 <= rfile <= 1023 or len(mirrors) > 7):
        raise ValueError("invalid smallfile geometry or too many mirrors")
    if not isinstance(hashes, dict) or not hashes:
        raise ValueError("trusted block hashes required")
    endian = "<" if order == "little" else ">"
    with ExitStack() as stack:
        files = [stack.enter_context(open(p,"rb")) for p in (source,*mirrors)]
        primary = files[0]
        identity = _identity(primary)
        length = identity[0]
        if not length or length % size or length // size > 1 << 22:
            raise ValueError("need a complete smallfile-sized source")
        selected = {}
        for key, digest in hashes.items():
            if (not isinstance(key,str) or not re.fullmatch("[1-9][0-9]{0,6}", key)
                    or not 2 <= int(key) < length//size or not isinstance(digest,str)
                    or not re.fullmatch("[a-fA-F0-9]{64}", digest)):
                raise ValueError("invalid digest or block outside data area")
            selected[int(key)] = digest.lower()
        readers = _Sources(files, size, order)
        tmp = stack.enter_context(tempfile.TemporaryDirectory(dir=Path(output).parent))
        staged = Path(tmp)/"copy"
        report = []
        total = hashlib.sha256()
        with staged.open("xb") as dest:
            for number in range(length//size):
                raw = primary.read(size)
                if len(raw) != size:
                    raise ValueError("source truncated")
                if number in selected:
                    expected = selected[number]
                    before = _digest(raw)
                    method = 0
                    if before != expected:
                        result = _metadata(raw, number, rfile, order, expected)
                        if result is None:
                            result = _select_block(readers, number, size, hashes, [])
                            primary.seek((number+1)*size)
                        raw, method = result
                    block = OracleBlock(raw, size, endian, layout="oracle")
                    if (not block.check_rdba(rfile, number) or block.seq == 255
                            or not block.check_tailchk() or not block.check_checksum()
                            or _digest(raw) != expected):
                        raise ValueError(f"block {number} failed identity or integrity checks")
                    report.append(dict(block=number, before=before, after=expected, method=method))
                dest.write(raw)
                total.update(raw)
            dest.flush()
            os.fsync(dest.fileno())
        check = hashlib.sha256()
        with staged.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                check.update(chunk)
        if check.digest() != total.digest() or identity != _identity(primary):
            raise ValueError("copy readback failed or source changed")
        os.link(staged, output)
        return dict(verified_blocks=report, unchecked_blocks=length//size-len(selected),
                    output_sha256=total.hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("manifest")
    parser.add_argument("--rfile", type=int, required=True)
    parser.add_argument("--size", type=int, default=8192)
    parser.add_argument("--order", default="little")
    parser.add_argument("--mirror", action="append", default=[])
    args = parser.parse_args()
    try:
        with open(args.manifest, encoding="utf-8") as stream:
            hashes = json.load(stream, object_pairs_hook=_unique)
        print(json.dumps(repair(args.source, args.output, hashes, rfile=args.rfile,
                                size=args.size, order=args.order, mirrors=args.mirror)))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
