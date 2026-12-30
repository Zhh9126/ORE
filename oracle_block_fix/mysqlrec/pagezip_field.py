"""Extract a binary field from a replayed clustered leaf and ZLOB copies."""
import argparse
import hashlib
import json
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path

from mysqlrec.lob import LobError, read_lob_checked
from mysqlrec.pagezip import decode_page_zip_frame, reconstruct_secondary_leaf_page
from mysqlrec.zlob_replicas import recover


class Image:
    def __init__(self, stream, size):
        self.stream, self.size = stream, size
        self.pages = {}

    def page(self, number):
        self.stream.seek(number * self.size)
        data = self.stream.read(self.size)
        if len(data) != self.size:
            raise LobError("short page %d" % number)
        self.pages[number] = dict(type=int.from_bytes(data[24:26], "big"),
                                  sha256=hashlib.sha256(data).hexdigest())
        return data


def extract(streams, size, leaf, index, offset, group, digest, logical=16384):
    """Return exact field bytes and provenance. Only image zero determines the row."""
    if not 1 <= len(streams) <= 8 or size not in (1024, 2048, 4096, 8192):
        raise ValueError("require 1-8 images and a valid physical page size")
    if not 0 < leaf < 0xffffffff:
        raise ValueError("invalid leaf number")
    images = [Image(s, size) for s in streams]
    raw = images[0].page(leaf)
    frame = decode_page_zip_frame(raw, logical_page_size=logical)
    if (frame["page_number"], frame["index_id"]) != (leaf, index):
        raise ValueError("wrong leaf or index")
    result = reconstruct_secondary_leaf_page(raw, frame, index_is_clustered=True)
    row = next((r for r in result["records"] if r["offset"] == offset), None)
    if row is None or row["deleted"]:
        raise ValueError("record absent or delete-marked")
    field = next((f for f in row["external"] if f["field_group"] == group), None)
    if field is None:
        raise ValueError("no external field at group")
    prefix, ref = field["prefix"], field["ref"]
    if ref[:4] != raw[34:38]:
        raise LobError("foreign tablespace")
    if len(images) == 1:
        tail = read_lob_checked(images[0], ref, size, zip_space=int.from_bytes(ref[:4], "big"),
                                max_lob_bytes=16 << 20)
        ranges = [dict(offset=0, length=len(tail), source=0)]
    else:
        tail, ranges = recover(images, ref, digest, size, inline_prefix=prefix)
    value = prefix + tail
    if hashlib.sha256(value).hexdigest() != digest:
        raise LobError("field digest mismatch")
    return value, dict(leaf=leaf, index=index, offset=offset, group=group,
                       row_sha256=row["sha256"], reference=ref.hex(),
                       replay=result["updated_heap_numbers"], inserted=result["inserted_heap_numbers"],
                       prefix_length=len(prefix), external_ranges=ranges,
                       read_pages=[i.pages for i in images], length=len(value), sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("images", nargs="+")
    for name in ("size", "leaf", "index", "offset", "group"):
        parser.add_argument("--" + name, type=int, required=True)
    parser.add_argument("--logical", type=int, default=16384)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if len(args.images) > 8:
        parser.error("at most eight images")
    try:
        with ExitStack() as stack:
            streams = [stack.enter_context(open(p, "rb")) for p in args.images]
            value, report = extract(streams, args.size, args.leaf, args.index, args.offset,
                                    args.group, args.sha256, args.logical)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            staged = Path(tmp) / "value"
            staged.write_bytes(value)
            if staged.read_bytes() != value:
                raise LobError("readback mismatch")
            os.link(staged, args.output)
        print(json.dumps(report))
    except (OSError, ValueError, LobError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
