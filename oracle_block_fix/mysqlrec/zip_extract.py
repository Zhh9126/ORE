"""Extract one external value matching an independent whole-value digest.

python -m mysqlrec.zip_extract TABLE.ibd SHA256 OUTPUT [--index-id ID]
Use a stable offline capture. Matching bytes do not establish row visibility.
"""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import struct
import tempfile

from mysqlrec.innodb import InnodbScanner, InnoDBError
from mysqlrec.lob import LobError, read_lob_checked


def geometry(header):
    if len(header) < 58 or header[4:8] != bytes(4) or header[24:26] != b"\0\x08":
        raise ValueError("expected page-zero FSP header")
    space, duplicate = struct.unpack_from(">II", header, 34)
    flags, = struct.unpack_from(">I", header, 54)
    physical = 512 << ((flags >> 1) & 15)
    logical = 512 << (((flags >> 6) & 15) or 5)
    if space != duplicate or space == 0xffffffff or flags & (1 << 13):
        raise ValueError("inconsistent space ID or encrypted tablespace")
    if (physical not in (1024, 2048, 4096, 8192)
            or logical not in (4096, 8192, 16384) or physical >= logical):
        raise ValueError("unsupported compressed tablespace geometry")
    return space, physical, logical


def find_value(image, digest, index_id=None):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("expected lowercase SHA-256 of inline prefix plus external data")
    space, physical, logical = geometry(image[:58])
    scanner = InnodbScanner.from_bytes(image, physical)
    damaged = examined = 0
    for number in range(1, scanner.num_pages):
        raw = scanner.page(number)
        if raw[24:26] != b"\x45\xbf" or raw[64:66] != bytes(2):
            continue
        index, = struct.unpack_from(">Q", raw, 66)
        if index_id is not None and index_id != index:
            continue
        if (int.from_bytes(raw[4:8], "big") != number
                or int.from_bytes(raw[34:38], "big") != space):
            damaged += 1
            continue
        try:
            result = scanner.view_page_zip_records(number, index_is_clustered=True,
                                                   logical_page_size=logical)
        except InnoDBError:
            damaged += 1
            continue
        for record in result["records"]:
            if record["deleted"]:
                continue
            for field in record["external"]:
                examined += 1
                trace = []
                try:
                    tail = read_lob_checked(scanner, field["ref"], physical, zip_space=space,
                                            trace=trace, max_lob_bytes=64 << 20)
                except LobError:
                    damaged += 1
                    continue
                value = field["prefix"] + tail
                if hashlib.sha256(value).hexdigest() == digest:
                    return value, dict(space_id=space, index_id=index, page=number,
                                       physical=physical, logical=logical,
                                       record_offset=record["offset"], group=field["field_group"],
                                       length=len(value), sha256=digest, pages=trace,
                                       examined=examined, rejected=damaged)
    raise ValueError("no verified value: examined %d fields, rejected %d pages/fields" %
                     (examined, damaged))


def extract(path, digest, output, index_id=None):
    output = Path(output)
    with open(path, "rb") as src, mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as image:
        value, report = find_value(image, digest, index_id)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "value"
        staged.write_bytes(value)
        if hashlib.sha256(staged.read_bytes()).hexdigest() != digest:
            raise ValueError("read-back mismatch")
        os.link(staged, output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("digest")
    parser.add_argument("output")
    parser.add_argument("--index-id", type=int)
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.path, args.digest, args.output, args.index_id)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
