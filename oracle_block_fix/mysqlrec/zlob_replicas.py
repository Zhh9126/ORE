"""Join independently decoded ZLOB slots from copies of one tablespace.

Run python -m mysqlrec.zlob_replicas REF_HEX SHA256 OUTPUT COPY1 COPY2 ...
The trusted digest covers external bytes only (no inline prefix).
"""
import argparse
import hashlib
import itertools
import json
import os
import re
import struct
import tempfile
from contextlib import ExitStack
from pathlib import Path

from mysqlrec.lob import LobError, PartialZlobError, PT_ZLOB_FIRST, read_lob_checked


def recover(scanners, ref, digest, page_size=16384, *, inline_prefix=b""):
    """Return external bytes. Digest covers inline_prefix + external bytes."""
    if not 2 <= len(scanners) <= 8 or not re.fullmatch("[0-9a-f]{64}", digest):
        raise LobError("require 2-8 copies and trusted lowercase SHA-256")
    if not isinstance(ref, bytes) or len(ref) != 20:
        raise LobError("invalid external reference")
    space, root, version, length = struct.unpack(">IIIQ", ref)
    if not version or not 0 < length <= 16 << 20:
        raise LobError("invalid version or logical size")
    groups = {}
    errors = {}
    for source, scanner in enumerate(scanners):
        trace, parts = [], []
        try:
            value = read_lob_checked(scanner, ref, page_size, zip_space=space,
                                     max_lob_bytes=16 << 20, trace=trace, decoded_slots=parts)
        except PartialZlobError as exc:
            parts = exc.pieces
        except (LobError, OSError) as exc:
            errors[source] = str(exc)
            continue
        else:
            if trace[0]["page_type"] == PT_ZLOB_FIRST and hashlib.sha256(inline_prefix + value).hexdigest() == digest:
                return value, [dict(offset=0, length=length, source=source,
                                    pages=[p["page"] for p in trace])]
            errors[source] = "unexpected root or whole digest mismatch"
            # A valid zlib stream can be stale. Its other slots can still
            # contribute, but only a whole-field digest can authorize output.
            if not parts:
                continue
        layout = tuple((p["offset"], p["length"], p["start_page"], p["fragment"]) for p in parts)
        slots = groups.setdefault(layout, [{} for _ in parts])
        for choices, part in zip(slots, parts):
            if "gap" in part:
                continue
            data = part["data"] if "data" in part else bytes.fromhex(part["hex"])
            if len(data) != part["length"] or hashlib.sha256(data).hexdigest() != part["sha256"]:
                raise LobError("invalid decoded slot")
            choices.setdefault(data, dict(source=source, **{k: v for k, v in part.items()
                                                           if k not in ("hex", "data")}))
    budget = 128 << 20
    attempts = 4096
    missing = []
    for layout, slots in groups.items():
        gaps = [(entry[0], entry[0]+entry[1]) for entry, slot in zip(layout, slots) if not slot]
        if gaps:
            missing.append(gaps)
            continue
        for candidate in itertools.product(*slots):
            attempts -= 1
            budget -= length
            if budget < 0 or attempts < 0:
                raise LobError("ZLOB combination budget exhausted")
            value = b"".join(candidate)
            if len(value) == length and hashlib.sha256(inline_prefix + value).hexdigest() == digest:
                return value, [slot[part] for slot, part in zip(slots, candidate)]
    raise LobError("no verified ZLOB reconstruction; missing ranges %s; copies %s" %
                   (missing, errors))


class _Pages:
    def __init__(self, stream, size):
        self.stream, self.size = stream, size

    def page(self, number):
        self.stream.seek(number * self.size)
        return self.stream.read(self.size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", type=bytes.fromhex)
    parser.add_argument("digest")
    parser.add_argument("output", type=Path)
    parser.add_argument("copies", nargs="+")
    parser.add_argument("--page-size", type=int, default=16384)
    args = parser.parse_args()
    try:
        if not 2 <= len(args.copies) <= 8:
            raise LobError("require 2-8 copies")
        with ExitStack() as stack:
            readers = [_Pages(stack.enter_context(open(p, "rb")), args.page_size)
                       for p in args.copies]
            value, ranges = recover(readers, args.ref, args.digest, args.page_size)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp) / "recovered"
            staged.write_bytes(value)
            if hashlib.sha256(staged.read_bytes()).hexdigest() != args.digest:
                raise LobError("export verification failed")
            os.link(staged, args.output)
        print(json.dumps(dict(sha256=args.digest, length=len(value), ranges=ranges)))
    except (LobError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

