"""Read-only evidence extraction for damaged plain Oracle heap blocks."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from collections import defaultdict

from core.oracle import OracleBlock
from core.rowdata import TableDataBlock, decode_column_value


def _piece(data, off, end, order, count):
    if end - off < 3 or data[off] not in (0x2c, 0x3c) or data[off+2] != count:
        return None
    return _columns(data, off, off + 3, end, order, count)


def _columns(data, off, pos, end, order, count):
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


def _chain(source, data, block, slot, off, end, order, count, files):
    """Walk smallfile heap pieces. Only emit a supported physical prefix."""
    from core.constants import ObfIOError

    endian = "<" if order == "little" else ">"
    root = off
    home = (block.rdba, slot)
    migrated = data[off] == 0x20
    sid = block.sid
    file_id = block.rdba >> 22
    pieces, values, seen = [], [], set()
    split = False
    reason = "hop_limit"
    for hop in range(64):
        key = (block.rdba, slot)
        if key in seen:
            reason = "cycle"
            break
        seen.add(key)
        if off + 3 > end:
            reason = "short_header"
            break
        flags, cc = data[off], data[off+2]
        last = bool(flags & 4)
        stub = migrated and hop == 0
        destination = migrated and hop == 1
        expected = 0x20 if stub else 0x08 if destination else 0x28 if not hop else 0
        if ((flags & 0xf8) != expected or (stub and (flags != 0x20 or cc))
                or bool(flags & 2) != split or (not cc and not stub)
                or (last and flags & 1)):
            reason = "unsupported_piece"
            break
        pos = off + 3
        if destination:
            if pos + 6 > end or (int.from_bytes(data[pos:pos+4], "big"),
                                 int.from_bytes(data[pos+4:pos+6], "big")) != home:
                reason = "migration_backlink_mismatch"
                break
            pos += 6
        if not last:
            if pos + 6 > end:
                reason = "short_pointer"
                break
            addr = int.from_bytes(data[pos:pos+4], "big")
            target = int.from_bytes(data[pos+4:pos+6], "big")
            pos += 6
        part = (dict(raw=[], end=pos, unknown_columns=0) if stub else
                _columns(data, off, pos, end, order, cc))
        if not part:
            reason = "missing_columns"
            break
        raw = part["raw"]
        if len(values) + len(raw) > count:
            reason = "column_overflow"
            break
        if split:
            if raw[0] is None:
                reason = "null_continuation"
                break
            raw[0] = pending + raw[0]
        header = OracleBlock(data, len(data), endian)
        pieces.append(dict(file_id=block.rdba >> 22, block_no=block.rdba & 0x3fffff,
                           tail_ok=header.check_tailchk(),
                           checksum_ok=header.check_checksum() if header.flg & 4 else None,
                           rdba=block.rdba, slot=slot, offset=off, end=part["end"],
                           sha256=hashlib.sha256(data).hexdigest()))
        split = bool(flags & 1) and not part["unknown_columns"]
        if split:
            pending = raw.pop()
            if pending is None:
                split = False
                reason = "null_fragment"
                break
        values.extend(raw)
        if part["unknown_columns"]:
            reason = "damaged_columns"
            break
        if last:
            reason = "assembled" if len(values) == count else "column_count"
            break
        pieces[-1].update(next_rdba=addr, next_slot=target)
        target_file = addr >> 22
        reader = source if target_file == file_id else files.get(target_file)
        if not file_id or not target_file or reader is None:
            reason = "foreign_file"
            break
        if addr != block.rdba:
            try:
                data = reader.read_raw(addr & 0x3fffff)
            except (OSError, ObfIOError):
                reason = "unreadable_block"
                break
            if len(data) != source.block_size or data[0] != 6:
                reason = "invalid_block"
                break
            block = TableDataBlock(data, len(data), endian)
            if (not block.valid or not block.kdbh_off or block.ntab != 1
                    or block.rdba != addr or block.sid != sid):
                reason = "identity_mismatch"
                break
        offsets = block.tables[0]["offsets"]
        if target >= len(offsets) or offsets[target] is None:
            reason = "missing_slot"
            break
        slot, off = target, offsets[target]
        if offsets.count(off) != 1:
            reason = "duplicate_slot"
            break
        end = min((v for v in offsets if v and v > off), default=len(data)-4)
    if not pieces:
        return None
    row = dict(offset=root, end=pieces[0]["end"], deleted=False, raw=values,
               unknown_columns=count-len(values), chain=pieces, chain_status=reason, migrated=migrated)
    if split:
        row["partial_column_hex"] = pending
    return row


def mine(data, *, columns, order="little", scan_from=None, deleted=False, types=None,
         lob_resolver=None, chain_io=None, block_no=None, chain_files=None):
    size = len(data)
    if (size not in (2048, 4096, 8192, 16384, 32768)
            or order not in ("little", "big") or not 1 <= columns <= (1000 if chain_io else 255)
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
        if source == "chain" and len({p["file_id"] for p in row["chain"]}) > 1:
            row["cross_file"] = True
        if types is not None:
            row["preview"] = [None if raw is None else
                              decode_column_value(bytes.fromhex(raw), code, endian)
                              for raw, code in zip(row["raw"], types)]
        if lob_resolver is not None:
            row["lobs"] = {}
            for index, raw in enumerate(row["raw"], 1):
                if raw and len(raw) >= 40 and raw.startswith("00540001"):
                    evidence = lob_resolver.fragments(bytes.fromhex(raw))
                    if evidence is not None:
                        row["lobs"][str(index)] = evidence
        rows.append(row)

    offsets = sorted(slots) + [size-4]
    occupied = bytearray(size)
    for off, end in zip(offsets, offsets[1:]):
        row = _piece(data, off, end, order, columns)
        if (chain_io is not None and len(slots[off]) == 1 and data[off] in (0x20, 0x28, 0x29)
                and block.sid and block.rdba & 0x3fffff == block_no):
            row = _chain(chain_io, data, block, slots[off][0], off, end, order, columns,
                         chain_files or {})
        if row is None or len(slots[off]) != 1:
            result["rejected_slots"].extend(slots[off])
            continue
        occupied[off:row["end"]] = bytes([1]) * (row["end"]-off)
        emit(row, "chain" if "chain" in row else "directory", slots[off][0])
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
    parser.add_argument("--lob", action="store_true", help="scan BASICFILE and inline SecureFile evidence")
    parser.add_argument("--chains", action="store_true", help="follow heap row pieces")
    parser.add_argument("--chain-file", action="append", default=[], metavar="RFILE=DBF",
                        help="trusted same-snapshot smallfile mapping, repeatable")
    parser.add_argument("--secure-map", help="trusted SecureFile fragment map JSON")
    args = parser.parse_args()
    maps = {}
    if args.secure_map:
        if not args.lob:
            parser.error("--secure-map requires --lob")
        with open(args.secure_map, encoding="utf-8") as stream:
            maps = json.load(stream)
        if not isinstance(maps, dict):
            parser.error("expected locator SHA-256 map")
    if args.chain_file and not (args.chains or args.lob):
        parser.error("--chain-file requires --chains or --lob")
    types = list(map(int, args.types.split(","))) if args.types else None
    failed = False
    with ExitStack() as stack:
        f = stack.enter_context(open(args.file, "rb", buffering=0))
        files = {}
        resolver = None
        if args.lob or args.chains:
            from core.blockio import BlockIO
            source = BlockIO(args.file, args.size, "<" if args.order == "little" else ">")
            source.fh = f
            for spec in args.chain_file:
                ident, _, path = spec.partition("=")
                if not ident.isdecimal() or len(ident) > 4 or not 1 <= int(ident) <= 1023 or not path:
                    parser.error("expected relative file number 1..1023 and DBF path")
                number = int(ident)
                if number in files:
                    parser.error("duplicate relative file number")
                reader = BlockIO(path, args.size, source.endian)
                reader.fh = stack.enter_context(open(path, "rb", buffering=0))
                files[number] = reader
        if args.lob:
            from recovery.outrow_lob import LobResolver
            resolver = LobResolver(source, forensic=True, files=files, secure_maps=maps)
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
                              lob_resolver=resolver, block_no=number,
                              chain_io=source if args.chains else None, chain_files=files)
                if resolver is not None:
                    report["lob_scan_issues"] = resolver.unreadable
                    report["mapped_lob_issues"] = {k: v.unreadable for k, v in resolver.peers.items()}
            except (OSError, ValueError, OverflowError) as exc:
                failed = True
                report = dict(error=str(exc))
            print(json.dumps(dict(block=number, **report)))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
