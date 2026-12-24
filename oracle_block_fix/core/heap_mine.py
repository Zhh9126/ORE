"""Read-only evidence extraction for damaged plain Oracle heap blocks."""
import argparse
import hashlib
import json
from collections import defaultdict

from core.oracle import OracleBlock
from core.rowdata import TableDataBlock, decode_column_value


def _piece(data, off, end, order, count):
    if end - off < 3 or data[off] not in (0x2c, 0x3c) or data[off+2] != count:
        return None
    pos = off + 3
    values = []
    for _ in range(count):
        if pos >= end:
            break
        size = data[pos]
        pos += 1
        if size == 255:
            values.append(None)
            continue
        if size == 254:
            if pos + 2 > end:
                break
            size = int.from_bytes(data[pos:pos+2], order)
            pos += 2
            if size < 250:
                break
        elif size > 250:
            break
        if not size or pos + size > end:
            break
        values.append(data[pos:pos+size].hex())
        pos += size
    if not values:
        return None
    return dict(offset=off, end=pos, deleted=data[off] == 0x3c,
                raw=values, unknown_columns=count-len(values))


def mine(data, *, columns, order="little", scan_from=None, deleted=False, types=None,
         lob_resolver=None):
    size = len(data)
    if (size not in (2048, 4096, 8192, 16384, 32768)
            or order not in ("little", "big") or not 1 <= columns <= 255
            or (types is not None and len(types) != columns)
            or (scan_from is not None and not 24 <= scan_from < size-4)):
        raise ValueError("invalid block or layout")
    endian = "<" if order == "little" else ">"
    header = OracleBlock(data, size, endian)
    rows = []
    result = dict(sha256=hashlib.sha256(data).hexdigest(), rows=rows,
                  tail_ok=header.check_tailchk(), rdba_hint=header.rdba,
                  checksum_ok=header.check_checksum() if header.flg & 4 and header.type == 6 else None,
                  block_type=header.type, directory=False, rejected_slots=[])
    slots = defaultdict(list)
    if header.type == 6:
        block = TableDataBlock(data, size, endian)
        if block.valid and block.kdbh_off and block.ntab == 1:
            result.update(directory=True, object_hint=block.sid)
            for slot, off in enumerate(block.tables[0]["offsets"]):
                if off is not None:
                    slots[off].append(slot)
    if not slots and scan_from is None:
        result["warning"] = "no usable directory, supply explicit scan_from"
        return result

    def emit(row, source, slot=None):
        if row["deleted"] and not deleted:
            return
        row.update(source=source, slot=slot)
        if types is not None:
            row["preview"] = [None if raw is None else
                              decode_column_value(bytes.fromhex(raw), code, endian)
                              for raw, code in zip(row["raw"], types)]
        if lob_resolver is not None:
            row["lobs"] = {}
            for index, raw in enumerate(row["raw"], 1):
                if raw and len(raw) == 40:
                    evidence = lob_resolver.fragments(bytes.fromhex(raw))
                    if evidence is not None:
                        row["lobs"][str(index)] = evidence
        rows.append(row)

    offsets = sorted(slots) + [size-4]
    occupied = bytearray(size)
    for off, end in zip(offsets, offsets[1:]):
        row = _piece(data, off, end, order, columns)
        if row is None or len(slots[off]) != 1:
            result["rejected_slots"].extend(slots[off])
            continue
        occupied[off:row["end"]] = bytes([1]) * (row["end"]-off)
        emit(row, "directory", slots[off][0])
    if scan_from is not None:
        # Require two adjacent complete pieces or one abutting a known row.
        # Never cross a directory boundary or reinterpret a parsed payload.
        candidates = {}
        for lo, hi in zip([0]+offsets, offsets):
            resume = lo
            for pos in range(max(lo, scan_from), hi):
                if pos < resume or occupied[pos] or pos in slots:
                    continue
                row = _piece(data, pos, hi, order, columns)
                if row and not row["unknown_columns"] and any(row["raw"]):
                    candidates[pos] = row
                    resume = row["end"]
        ends = {r["end"] for r in candidates.values()}
        for pos, row in candidates.items():
            if pos in ends or row["end"] in candidates or occupied[row["end"]] and row["end"] in slots:
                emit(row, "heuristic")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("blocks", nargs="+", type=int)
    parser.add_argument("--size", type=int, choices=[2048,4096,8192,16384,32768], default=8192)
    parser.add_argument("--columns", type=int, required=True)
    parser.add_argument("--order", choices=["little", "big"], default="little")
    parser.add_argument("--scan-from", type=int)
    parser.add_argument("--deleted", action="store_true")
    parser.add_argument("--types", help="comma-separated Oracle type codes")
    parser.add_argument("--lob", action="store_true", help="scan same-file BASICFILE evidence")
    args = parser.parse_args()
    types = list(map(int, args.types.split(","))) if args.types else None
    failed = False
    with open(args.file, "rb", buffering=0) as f:
        resolver = None
        if args.lob:
            from core.blockio import BlockIO
            from recovery.outrow_lob import LobResolver
            source = BlockIO(args.file, args.size, "<" if args.order == "little" else ">")
            source.fh = f
            resolver = LobResolver(source, forensic=True)
        for number in args.blocks:
            try:
                if number < 0:
                    raise ValueError("negative block")
                f.seek(number * args.size)
                data = f.read(args.size)
                if len(data) != args.size:
                    raise ValueError("short block")
                report = mine(data, columns=args.columns, order=args.order,
                              scan_from=args.scan_from, deleted=args.deleted, types=types,
                              lob_resolver=resolver)
                if resolver is not None:
                    report["lob_scan_issues"] = resolver.unreadable
            except (OSError, ValueError, OverflowError) as exc:
                failed = True
                report = dict(error=str(exc))
            print(json.dumps(dict(block=number, **report)))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
