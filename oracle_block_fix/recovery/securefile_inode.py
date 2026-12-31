"""Direct SecureFile v1 BLOB reads from a short INODE or Oracle LOBMAP rows.

The 12-byte layout follows the out-of-line dump in Oracle's NoCOUG 2014
LOB Internals slides 39-40. No allocator bucket is used for logical order.
"""
import hashlib
import re
import struct
from typing import NamedTuple

from core.oracle import OracleBlock


class Extent(NamedTuple):
    offset: int
    length: int
    rdba: int
    blocks: int


def short_inode(inode):
    """One uncompressed, contiguous run with a two-byte logical length."""
    if (len(inode) != 12 or inode[:2] != b"\x21\0"
            or inode[4:7] != b"\x01\0\x01"):
        raise ValueError("unsupported SecureFile INODE layout")
    length = int.from_bytes(inode[2:4], "big")
    rdba = int.from_bytes(inode[7:11], "big")
    return [Extent(0, length, rdba, inode[11])]


def packed_runs(raw):
    """A candidate vector of contiguous short descriptors. Require external proof."""
    if not raw or len(raw) % 12 or len(raw) > 4096*12:
        raise ValueError("invalid packed INODE size")
    runs, offset = [], 0
    for start in range(0,len(raw),12):
        item, = short_inode(raw[start:start+12])
        runs.append(item._replace(offset=offset))
        offset += item.length
    return runs


def bucket_runs(graph):
    """Expand only complete root paths with descriptor-backed terminal edges."""
    descriptors = {(d["bucket"],d["offset"]):d for d in graph.get("inode_candidates",())}
    for route in graph.get("routes",()):
        if route.get("subtree"):
            continue
        parents = {node for node,_,_ in route["edges"]}
        terminal = [(node,pos,target) for node,pos,target in route["edges"]
                    if target not in parents]
        if [t for _,_,t in terminal] != route["leaves"]:
            continue
        runs, logical, i = [], 0, 0
        while i < len(terminal):
            node,pos,addr = terminal[i]
            d = descriptors.get((node,pos))
            if d is None or addr != d["rdba"] or not 0 < d["blocks"] <= 255:
                break
            count = d["blocks"]
            if terminal[i:i+count] != [(node,pos,addr+j) for j in range(count)]:
                break
            runs.append(Extent(logical,d["length"],addr,count))
            logical += d["length"]
            i += count
        if runs and i == len(terminal):
            yield route, runs


def lobmap(text, lid):
    """Read a single BLOB's DBMS_LOBUTIL.GETLOBMAP diagnostic listing."""
    if not isinstance(text, str) or len(text) > 2**20:
        raise ValueError("LOBMAP input too large")
    entries = {}
    fields = {}
    def finish():
        if not fields:
            return
        required = {"lobid", "extent#", "rdba", "nblks", "offset", "length"}
        if not required <= fields.keys() or fields["lobid"].lower() != lid.hex():
            raise ValueError("incomplete extent or foreign LOBID")
        for key in ("hole?", "superchunk cont?", "overallocation"):
            if fields.get(key, "n").lower() != "n":
                raise ValueError("unsupported extent flags")
        address = re.fullmatch(r"(\d{1,10})(?:\s*-\s*0[xX]\s*([0-9a-fA-F]{1,8}))?", fields["rdba"])
        if not address:
            raise ValueError("invalid RDBA")
        rdba = int(address[1])
        if address[2] and int(address[2], 16) != rdba:
            raise ValueError("conflicting RDBA")
        def number(key):
            if not re.fullmatch(r"[0-9]{1,10}", fields[key]):
                raise ValueError("invalid " + key)
            return int(fields[key])
        for key, expected in (("file", rdba >> 22), ("block", rdba & 0x3fffff)):
            if key in fields and number(key) != expected:
                raise ValueError("conflicting " + key)
        index = number("extent#")
        if index in entries or index >= 4096:
            raise ValueError("duplicate or excessive extent number")
        entries[index] = Extent(number("offset"), number("length"), rdba, number("nblks"))

    for line in text.splitlines():
        key, sep, value = line.partition("=")
        key = key.strip().lower()
        if not sep or key in ("rowid", "rownum"):
            continue
        if key == "lobid":
            finish()
            fields.clear()
        if key in fields or key not in ("lobid", "extent#", "rdba", "nblks", "offset", "length",
                                        "file", "block", "hole?", "superchunk cont?", "overallocation"):
            raise ValueError("unexpected or duplicate LOBMAP field")
        fields[key] = value.strip()
    finish()
    if not entries or sorted(entries) != list(range(len(entries))):
        raise ValueError("missing LOBMAP extent")
    return [entries[i] for i in range(len(entries))]


def read_runs(lid, runs, readers, expected=None):
    """Read only referenced blocks. Every block must corroborate its location."""
    if len(lid) != 10 or not any(lid) or not 1 <= len(runs) <= 4096:
        raise ValueError("invalid SecureFile identity or run count")
    plan, seen, total = [], set(), 0
    for extent in runs:
        offset, length, rdba, count = extent
        fid, first = divmod(rdba, 1 << 22)
        if (not 1 <= fid <= 1023 or first < 2 or count <= 0 or first+count > 1 << 22
                or offset != total or length <= 0 or total+length > 16 << 20):
            raise ValueError("invalid or discontinuous SecureFile extent")
        io = readers(fid)
        if io is None or io.block_size not in (4096, 8192, 16384, 32768) or io.endian not in ("<", ">"):
            raise ValueError("unavailable SecureFile datafile")
        capacity = io.block_size - 132
        if (first+count > io.num_blocks() or not (count-1)*capacity < length <= count*capacity
                or len(plan)+count > 8192):
            raise ValueError("extent exceeds capture or length")
        for i in range(count):
            if rdba+i in seen:
                raise ValueError("overlapping physical extent")
            seen.add(rdba+i)
            plan.append((io, rdba+i, min(capacity, length-i*capacity)))
        total += length

    value, trace = bytearray(), []
    for io, addr, used in plan:
        number = addr & 0x3fffff
        data = bytes(io.read_raw(number) or b"")
        if len(data) != io.block_size:
            raise ValueError("short SecureFile data block")
        block = OracleBlock(data, len(data), io.endian, layout="oracle")
        if (data[0] != 6 or data[20] != 5 or data[76:78] != b"\x20\0"
                or block.rdba != addr or struct.unpack_from(io.endian+"I", data, 72)[0] != addr
                or data[84:94] != lid or block.seq == 255 or not block.check_tailchk()
                or not block.check_checksum()):
            raise ValueError("SecureFile block identity or integrity failure at %08x" % addr)
        if (any(data[100:124]) or any(data[126:128])
                or struct.unpack_from(io.endian+"H", data, 124)[0] != used):
            raise ValueError("unsupported KDLICH flags or high water mark at %08x" % addr)
        trace.append(dict(rdba=addr, offset=len(value), length=used,
                          checksum_checked=bool(block.flg & 4),
                          block_sha256=hashlib.sha256(data).hexdigest()))
        value.extend(data[128:128+used])
    digest = hashlib.sha256(value).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("SecureFile whole digest mismatch")
    return dict(status="mapped_verified" if expected is not None else "inode_candidate",
                length=len(value), sha256=digest, hex=value.hex(), ordered=True, trace=trace)


def main():
    import argparse
    from contextlib import ExitStack
    from io import BytesIO
    import json
    from pathlib import Path

    from core.blockio import BlockIO
    from core.constants import ObfIOError
    from disk_recovery.stream_export import export_stream
    from recovery.outrow_lob import _securefile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("locator", type=bytes.fromhex)
    parser.add_argument("output", type=Path)
    parser.add_argument("--file", action="append", nargs=2, metavar=("RFILE", "DBF"), required=True)
    parser.add_argument("--size", type=int, choices=(4096, 8192, 16384, 32768), default=8192)
    parser.add_argument("--order", choices=("little", "big"), default="little")
    parser.add_argument("--lobmap", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        info = _securefile(args.locator)
        if not info or info.get("error") != "out_of_line_inode":
            raise ValueError("expected a v1 out-of-line SecureFile BLOB locator")
        lid = bytes.fromhex(info["lob_id"])
        inode = bytes.fromhex(info["inode_hex"])
        if args.lobmap:
            with args.lobmap.open(encoding="ascii") as stream:
                runs = lobmap(stream.read((1 << 20)+1), lid)
            try:
                direct = short_inode(inode)
            except ValueError:
                direct = None
            if direct and direct != runs:
                raise ValueError("LOBMAP contradicts direct INODE")
        else:
            runs = packed_runs(inode)
        with ExitStack() as stack:
            files = {}
            for number, path in args.file:
                fid = int(number)
                if not 1 <= fid <= 1023 or fid in files:
                    raise ValueError("duplicate or invalid file number")
                reader = BlockIO(path, args.size, "<" if args.order == "little" else ">", layout="oracle")
                reader.fh = stack.enter_context(open(path, "rb"))
                files[fid] = reader
            report = read_runs(lid, runs, files.get, expected=args.sha256)
        data = bytes.fromhex(report.pop("hex"))
        report.update(export_stream(args.output, BytesIO(data), len(data), args.sha256))
        report.update(lob_id=lid.hex(), ordering_source="lobmap" if args.lobmap else ("short_inode" if len(runs)==1 else "packed_candidate"))
        print(json.dumps(report))
    except (ValueError, OSError, ObfIOError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
