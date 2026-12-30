"""Read-only evidence extraction for damaged plain Oracle heap blocks."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
import re
from collections import Counter, defaultdict, deque
from itertools import combinations, product
import base64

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


def _chain(source, data, block, slot, off, end, order, count, files, short_rows=False):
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
    stored_columns = None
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
        header = OracleBlock(data, len(data), endian)
        checksum = header.check_checksum() if header.flg & 4 else None
        if hop and checksum is False:
            reason = "dependent_checksum"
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
        pieces.append(dict(file_id=block.rdba >> 22, block_no=block.rdba & 0x3fffff,
                           tail_ok=header.check_tailchk(),
                           checksum_ok=checksum,
                           rdba=block.rdba, slot=slot, offset=off, end=part["end"],
                           sha256=hashlib.sha256(data).hexdigest()))
        split = bool(flags & 1) and not part["unknown_columns"]
        if split:
            pending = raw.pop()
            if pending is None:
                split = False
                values.extend(raw)
                reason = "null_fragment"
                break
        values.extend(raw)
        if part["unknown_columns"]:
            reason = "damaged_columns"
            break
        if last:
            if len(values) == count:
                reason = "assembled"
            elif short_rows:
                stored_columns = len(values)
                reason = "assembled"
            else:
                reason = "column_count"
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
    if stored_columns is not None:
        row["stored_columns"] = stored_columns
    return row


def _typed_preview(raw, code, endian, charset, ncharset):
    """Strict explicit heap scalars. Keep the shared decoder for other types."""
    from datetime import datetime, timedelta
    from core import rowdata as rd
    codec = (charset if code in (rd.TYPE_CHAR, rd.TYPE_VARCHAR2) else
             ncharset if code in (rd.TYPE_NCHAR, rd.TYPE_NVARCHAR2) else None)
    if codec:
        return raw.decode(codec, "strict")
    if code == rd.TYPE_NUMBER:
        if raw == b"\x80":
            return "0"
        if not raw:
            raise ValueError("empty NUMBER")
        positive = raw[0] >= 128
        body = raw[1:]
        if not positive and body.endswith(b"\x66"):
            body = body[:-1]
        elif not positive and len(body) != 20:
            raise ValueError("incomplete negative NUMBER")
        digits = [v-1 if positive else 101-v for v in body]
        if (not 1 <= len(digits) <= 20 or not digits[0] or len(raw) > 21
                or any(not 0 <= n <= 99 for n in digits)):
            raise ValueError("invalid NUMBER digits")
        # 0x80 with a mantissa is exponent -65, not the single-byte zero.
        return rd._format_digits(digits, raw[0]-193 if positive else 62-raw[0],
                                 "" if positive else "-")
    if code in (rd.TYPE_DATE, rd.TYPE_TIMESTAMP, rd.TYPE_TIMESTAMP_LTZ, rd.TYPE_TIMESTAMP_TZ):
        zoned = code == rd.TYPE_TIMESTAMP_TZ
        if (not 7 <= len(raw) <= 11+2*zoned or (zoned and len(raw) != 13)
                or (code == rd.TYPE_DATE and len(raw) != 7)
                or not 100 <= raw[1] <= 199):
            raise ValueError("unsupported date encoding")
        year = (raw[0]-100)*100 + raw[1]-100
        stamp = datetime(year, raw[2], raw[3], raw[4]-1, raw[5]-1, raw[6]-1)
        ns = int.from_bytes(raw[7:11].ljust(4,b"\0"),"big")
        if ns >= 10**9:
            raise ValueError("invalid timestamp nanoseconds")
        suffix = ""
        if zoned:
            hour, minute = raw[11]-20, raw[12]-60
            offset = hour*60 + minute
            if abs(minute) > 59 or hour*minute < 0 or not -720 <= offset <= 840:
                raise ValueError("unsupported timezone region or invalid offset")
            stamp += timedelta(minutes=offset)
            suffix = " %s%02d:%02d" % ("-" if offset < 0 else "+", abs(hour), abs(minute))
        fraction = f".{ns:09d}" if len(raw) > 7 else ""
        return stamp.isoformat(" ")+fraction+suffix
    if code in (rd.TYPE_INTERVAL_YM, rd.TYPE_INTERVAL_DS):
        ym = code == rd.TYPE_INTERVAL_YM
        if len(raw) != (5 if ym else 11):
            raise ValueError("invalid interval width")
        first = int.from_bytes(raw[:4],"big") - 2**31
        fields = [first] + [b-60 for b in raw[4:7]]
        limits = [999999999, 11] if ym else [999999999, 23, 59, 59, 999999999]
        if not ym:
            fields.append(int.from_bytes(raw[7:],"big") - 2**31)
        if min(fields) < 0 < max(fields) or any(abs(v)>m for v,m in zip(fields,limits)):
            raise ValueError("inconsistent interval components")
        if not ym:
            sign = "-" if min(fields)<0 else "+"
            return sign + "%02d %02d:%02d:%02d.%09d" % tuple(map(abs,fields))
    return decode_column_value(raw, code, endian)


def mine(data, *, columns, order="little", scan_from=None, deleted=False, types=None,
         lob_resolver=None, chain_io=None, block_no=None, chain_files=None,
         short_rows=False, aliases=False, physical_size=None, charset=None, ncharset=None):
    actual = len(data)
    size = actual if physical_size is None else physical_size
    if actual != size and (not 128 <= actual < size or chain_io or lob_resolver):
        raise ValueError("invalid partial heap block")
    if (size not in (2048, 4096, 8192, 16384, 32768)
            or order not in ("little", "big") or not 1 <= columns <= (1000 if chain_io else 255)
            or (types is not None and len(types) != columns)
            or (scan_from is not None and not 24 <= scan_from < size-4)):
        raise ValueError("invalid block or layout")
    endian = "<" if order == "little" else ">"
    # Padding is restricted to directory parsing. Row reads use physical bytes.
    layout = data.ljust(size, b"\x00")
    header = OracleBlock(layout, size, endian)
    rows = []
    result = dict(sha256=hashlib.sha256(data).hexdigest(), rows=rows,
                  tail_ok=header.check_tailchk(), rdba_hint=header.rdba,
                  checksum_ok=header.check_checksum() if header.flg & 4 and header.type == 6 else None,
                  block_type=header.type, directory=False, rejected_slots=[])
    if actual < size:
        result.update(available_bytes=actual, missing_bytes=size-actual,
                      checksum_ok=None, tail_ok=None)
    slots = defaultdict(list)
    if header.type == 6:
        block = TableDataBlock(layout, size, endian)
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
            row["preview"] = []
            for index, (raw, code) in enumerate(zip(row["raw"], types), 1):
                try:
                    value = None if raw is None else _typed_preview(
                        bytes.fromhex(raw), code, endian, charset, ncharset)
                except (ValueError, OverflowError) as exc:
                    row.setdefault("column_errors", {})[str(index)] = str(exc)
                    value = "0x" + raw
                row["preview"].append(value)
        if lob_resolver is not None:
            row["lobs"] = {}
            for index, raw in enumerate(row["raw"], 1):
                if raw and len(raw) >= 40 and raw.startswith("00540001"):
                    evidence = lob_resolver.fragments(bytes.fromhex(raw))
                    if evidence is not None:
                        row["lobs"][str(index)] = evidence
        rows.append(row)

    limit = min(actual, size-4)
    for off in list(slots):
        if off >= limit:
            result["rejected_slots"].extend(slots.pop(off))
    offsets = sorted(slots) + [limit]
    anchors = set()
    occupied = bytearray(size)
    for off, end in zip(offsets, offsets[1:]):
        row = _piece(data, off, end, order, columns)
        if short_rows and end-off >= 3 and 0 < data[off+2] < columns:
            row = _piece(data, off, end, order, data[off+2])
            if row:
                row.update(stored_columns=data[off+2], unknown_columns=columns-len(row["raw"]))
        if (chain_io is not None and len(slots[off]) == 1 and data[off] in (0x20, 0x28, 0x29)
                and block.sid and block.rdba & 0x3fffff == block_no):
            row = _chain(chain_io, data, block, slots[off][0], off, end, order, columns,
                         chain_files or {}, short_rows)
        if row is not None and len(slots[off]) > 1 and aliases:
            result["rejected_slots"].extend(slots[off])
            row["slot_candidates"] = slots[off]
            occupied[off:row["end"]] = bytes([1]) * (row["end"]-off)
            emit(row, "ambiguous_directory")
            continue
        if row is None or len(slots[off]) != 1:
            result["rejected_slots"].extend(slots[off])
            continue
        occupied[off:row["end"]] = bytes([1]) * (row["end"]-off)
        if not row["unknown_columns"] and "chain" not in row:
            anchors.add(row["end"])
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
            if pos in anchors or pos in ends or row["end"] in candidates or (row["end"] in slots and occupied[row["end"]]):
                emit(row, "heuristic")
    return result


def _review_reasons(report):
    """Also inspect raw evidence in older JSONL reports with stale summaries."""
    reasons = set()
    def integrity(item, prefix):
        if item.get("checksum_ok") is False:
            reasons.add(prefix + "checksum")
        if item.get("tail_ok") is False:
            reasons.add(prefix + "tail")
    integrity(report, "block_")
    for field in ("missing_bytes", "missing_slots", "rejected_slots"):
        if report.get(field):
            reasons.add(field)
    if report.get("lob_scan_issues") or any(report.get("mapped_lob_issues", {}).values()):
        reasons.add("lob_scan")
    for row in report.get("rows", []):
        if row.get("column_errors"):
            reasons.add("invalid_column")
        if row.get("unknown_columns"):
            reasons.add("unknown_columns")
        if row.get("chain_status", "assembled") != "assembled":
            reasons.add("broken_chain")
        for lob in row.get("lobs", {}).values():
            if lob.get("status") in ("partial", "unresolved", "physical_candidates", "inode_candidate"):
                reasons.add("lob_" + lob["status"])
            for part in lob.get("pieces", lob.get("trace", [])):
                integrity(part, "lob_")
                if "gap" in part:
                    reasons.add("lob_gap")
        if row.get("source") == "heuristic":
            reasons.add("heuristic")
        for piece in row.get("chain", []):
            integrity(piece, "chain_")
    return sorted(reasons)


def _blocks(tokens, retry):
    seen = set()
    for token in tokens:
        left, sep, right = token.partition(":")
        first = int(left)
        stop = int(right) if sep else first + 1
        if not 0 <= first < stop <= 2**32 or stop-first > 1000000:
            raise ValueError("invalid block interval")
        for number in range(first, stop):
            if number not in seen:
                seen.add(number)
                yield number
    if retry:
        with open(retry, encoding="utf-8") as previous:
            for line in previous:
                entry = json.loads(line)
                if "error" in entry or entry.get("incomplete") or _review_reasons(entry):
                    number = entry["block"]
                    if type(number) is not int or not 0 <= number < 2**32:
                        raise ValueError("invalid retry block")
                    if number not in seen:
                        seen.add(number)
                        yield number


class _Sources:
    def __init__(self, files, size, order="little"):
        self.order = order
        self.word_budget = 64 << 20
        self.splice_budget = 128 << 20
        self.layout_budget = 64 << 20
        self.files = files
        self.fragments = []
        self.pack = {}
        self.image = {}
        self.image_limited = False
        self.end = max((os.fstat(f.fileno()).st_size for f in files if f is not None), default=0)
        self.size = size

    def add_fragment(self, offset, stream):
        length = os.fstat(stream.fileno()).st_size
        if not length:
            return
        end = offset + length
        self.fragments.append((offset, end, stream))
        self.end = max(self.end, end)

    def index_pack(self, stream, hashes):
        # Retain offsets only for requested digests. Recheck on every read.
        wanted = {v.lower() for v in hashes.values() if isinstance(v, str)}
        while wanted:
            offset = stream.tell()
            data = stream.read(self.size)
            if len(data) != self.size:
                break
            digest = hashlib.sha256(data).hexdigest()
            if digest in wanted:
                self.pack[digest] = (stream, offset)
                wanted.remove(digest)
        for number, digest in hashes.items():
            if (number.isdecimal() and len(number) <= 10 and isinstance(digest, str)
                    and digest.lower() in self.pack):
                self.end = max(self.end, (int(number)+1)*self.size)

    def index_image(self, stream, hashes):
        """Carve heap/index and BasicFile blocks at arbitrary image offsets."""
        # The format byte survives some tears that destroy the block type.
        markers = re.compile(b"\xa2")
        endian = "<" if self.order == "little" else ">"
        tail = b""
        clean_budget = damaged_budget = 64 << 20
        while chunk := stream.read(65536):
            window = tail+chunk
            origin = stream.tell()-len(window)
            for hit in markers.finditer(window):
                start = hit.start()-1
                if start < 0:
                    continue
                if start+self.size > len(window):
                    break
                number = int.from_bytes(window[start+4:start+8], self.order) & 0x3fffff
                expected = hashes.get(str(number))
                if not isinstance(expected, str) or number in self.image:
                    continue
                candidate = window[start:start+self.size]
                tail_type = (int.from_bytes(candidate[-4:], self.order) >> 8) & 255
                if candidate[0] not in (6, 40) and tail_type not in (6, 40):
                    continue
                # The manifest binds the complete image even if the supplied
                # block was captured after its tail was damaged.
                if OracleBlock(candidate, self.size, endian).check_tailchk():
                    if clean_budget < self.size:
                        self.image_limited = True
                        return
                    clean_budget -= self.size
                else:
                    if damaged_budget < self.size:
                        self.image_limited = True
                        continue
                    damaged_budget -= self.size
                method = None
                if candidate[0] not in (6, 40) or hashlib.sha256(candidate).hexdigest() != expected.lower():
                    for repair in ("tailchk", "header_from_tail"):
                        if (repair == "tailchk" and candidate[0] not in (6, 40)
                                or repair == "header_from_tail" and tail_type not in (6, 40)):
                            continue
                        rebuilt = _repair_tail_metadata(candidate, self.size, self.order, repair)
                        if hashlib.sha256(rebuilt).hexdigest() == expected.lower():
                            method = repair
                            break
                    if method is None:
                        continue
                self.image[number] = (stream, origin+start, method)
                self.end = max(self.end, (number+1)*self.size)
            tail = window[-(self.size-1):]


def _assemble(parts, size, expected, attempts, order="little"):
    # Split at fragment edges as well as physical sectors.
    edges = set(range(0, size, 512))
    for _, start, data in parts:
        edges.update((start, start+len(data)))
    edges = sorted(edges | {size})
    if len(edges) > 256:
        attempts.append(dict(reason="fragment_limit"))
        return
    choices = []
    gaps = []
    count = 1
    for left, right in zip(edges, edges[1:]):
        options = {}
        for index, start, data in parts:
            if start <= left and right <= start+len(data):
                options.setdefault(data[left-start:right-start], index)
        if not options:
            gaps.append([left, right])
            options[bytes(right-left)] = None
        count *= len(options)
        if count > 4096:
            # A torn prefix and suffix may disagree in every sector.
            # Try contiguous splices before giving up on the Cartesian search.
            budget = 4096
            for i, a, first in parts:
                if a:
                    continue
                for j, b, last in parts:
                    if i == j or b+len(last) != size:
                        continue
                    for split in edges[1:-1]:
                        if b <= split <= len(first):
                            candidate = first[:split] + last[split-b:]
                            if hashlib.sha256(candidate).hexdigest() == expected:
                                attempts.append(dict(method="sectors", boundaries=[0, split, size],
                                                     sources=[i, j]))
                                return candidate, "sectors"
                            budget -= 1
                            if not budget:
                                attempts.append(dict(reason="combination_limit"))
                                return
            attempts.append(dict(reason="combination_limit"))
            return
        choices.append(options)
    for pieces in product(*choices):
        data = b"".join(pieces)
        method = "zero_gaps" if gaps else "sectors"
        matches = hashlib.sha256(data).hexdigest() == expected
        if not matches and gaps and gaps[0][0] >= size-4:
            data = _repair_tail_metadata(data, size, order, "tailchk")
            method = "fragment_tail"
            matches = hashlib.sha256(data).hexdigest() == expected
        if matches:
            detail = dict(method=method, boundaries=edges,
                          sources=[o[p] for o, p in zip(choices, pieces)])
            if gaps:
                detail["uncovered_ranges"] = gaps
            attempts.append(detail)
            return data, method
    if gaps:
        # Report every hole in the logical block. A single first-gap marker
        # hid later missing ranges and made fragment repair triage incomplete.
        attempts.append(dict(reason="uncovered_ranges", ranges=gaps))


def _repair_tail_metadata(raw, size, order, method):
    if method == "tailchk":
        endian = "<" if order == "little" else ">"
        tail = OracleBlock(raw, size, endian).tailchk_value().to_bytes(4, order)
        return raw[:-4] + tail
    stored = int.from_bytes(raw[-4:], order)
    fixed = bytearray(raw)
    fixed[14] = stored & 255
    fixed[0] = (stored >> 8) & 255
    pos = 8 if order == "little" else 10
    fixed[pos:pos+2] = (stored >> 16).to_bytes(2, order)
    return bytes(fixed)


def _oracle_candidates(raw, size, number, order, readers):
    """Use KCBH redundancy to propose bytes, never to authenticate them."""
    from core.constants import KCBHF_CKV
    if not size-4 <= len(raw) <= size:
        return
    endian = "<" if order == "little" else ">"
    # Only inspect KCBH on a complete buffer. Rebuild every tail byte
    # from the header and require the trusted full-block digest downstream.
    block = OracleBlock(raw.ljust(size, b"\0"), size, endian)
    tail = block.tailchk_value().to_bytes(4, order)
    if len(raw) < size:
        yield "short_tail", raw[:size-4]+tail, size-4
        return
    if raw[-4:] != tail:
        yield "tailchk", raw[:-4]+tail, size-4
        # Tail duplicates the sequence, type and low SCN half-word.
        yield "header_from_tail", _repair_tail_metadata(raw, size, order, "header_from_tail"), None
    if 0 <= number < 1 << 22 and block.rdba & 0x3fffff != number:
        address = block.expected_rdba(block.rdba >> 22, number)
        yield "rdba", raw[:4]+address.to_bytes(4, order)+raw[8:], 4
    if not block.flg & KCBHF_CKV:
        return
    computed = block.compute_checksum()
    delta = computed ^ block.chkval
    if not delta:
        return
    yield "checksum", raw[:16]+computed.to_bytes(2, order)+raw[18:], 16
    # For one damaged aligned word, the XOR difference is independent of
    # its location. Search from the row area down, bounded across the file.
    fixed = bytearray(raw)
    for pos in range(size-2, -1, -2):
        if pos == 16:
            continue
        if readers.word_budget < size:
            readers.word_limited = True
            return
        readers.word_budget -= size
        word = int.from_bytes(raw[pos:pos+2], order) ^ delta
        fixed[pos:pos+2] = word.to_bytes(2, order)
        yield "xor_word", bytes(fixed), pos
        fixed[pos:pos+2] = raw[pos:pos+2]


def _capture_layout_candidates(raw):
    """Reverse supported block-local capture layouts in memory."""
    size = len(raw)
    sectors = [raw[i:i+512] for i in range(0, size, 512)]
    for width in (2, 4):
        swapped = bytearray(size)
        interleaved = bytearray(size)
        lane_size = size//width
        for lane in range(width):
            swapped[lane::width] = raw[width-1-lane::width]
            interleaved[lane::width] = raw[lane*lane_size:(lane+1)*lane_size]
        yield "capture_word_order", swapped, {"width": width}
        yield "capture_byte_lanes", interleaved, {"lanes": width}
    for first_lane in (0, 1):
        half = len(sectors)//2
        ordered = sectors.copy()
        ordered[first_lane::2] = sectors[:half]
        ordered[1-first_lane::2] = sectors[half:]
        yield "capture_sector_lanes", b"".join(ordered), {"first_lane": first_lane}
    for cut in range(512, size, 512):
        yield "capture_sector_rotation", raw[cut:]+raw[:cut], {"left_bytes": cut}
    zero = bytes(512)
    for i, sector in enumerate(sectors):
        if sector != zero:
            start = i*512
            yield "capture_zero_sector", raw[:start]+zero+raw[start+512:], {"sector": i}


def _fragment_overlay(parts):
    """Merge non-conflicting captured ranges for an overlay on a full copy."""
    ranges = []
    for _, start, data in sorted(parts, key=lambda part: part[1]):
        if ranges and start <= ranges[-1][0]+len(ranges[-1][1]):
            old_start, previous = ranges[-1]
            position = start-old_start
            shared = min(len(previous)-position, len(data))
            if previous[position:position+shared] != data[:shared]:
                return None
            ranges[-1] = old_start, previous + data[shared:]
        else:
            ranges.append((start, data))
    return ranges


def _replica_conflict_ranges(copies, *, max_ranges=64):
    """Summarize byte-level disagreement; votes are evidence, never proof."""
    if type(max_ranges) is not int or not 1 <= max_ranges <= 1024:
        raise ValueError("invalid replica conflict range limit")
    normalized, seen, size = [], set(), None
    for source, raw in copies:
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise ValueError("replica evidence must be bytes-like")
        raw = bytes(raw)
        if size is None:
            size = len(raw)
        if len(raw) != size:
            raise ValueError("replica block lengths disagree")
        if source in seen:
            raise ValueError("duplicate replica identity")
        seen.add(source)
        normalized.append((source, raw))
    if len(normalized) < 2 or not size:
        return []
    ranges, active = [], None
    for offset in range(size):
        groups = {}
        for source, raw in normalized:
            groups.setdefault(raw[offset], []).append(source)
        pattern = (tuple(sorted(
            ((value, tuple(sorted(sources, key=str))) for value, sources in groups.items()),
            key=lambda item: item[0])) if len(groups) > 1 else None)
        if active is not None and pattern == active[2]:
            active[1] = offset + 1
            continue
        if active is not None:
            ranges.append(dict(start=active[0], end=active[1], votes=[
                dict(byte=format(value, "02x"), sources=list(sources)) for value, sources in active[2]]))
            if len(ranges) >= max_ranges:
                return ranges
        active = [offset, offset+1, pattern] if pattern is not None else None
    if active is not None and len(ranges) < max_ranges:
        ranges.append(dict(start=active[0], end=active[1], votes=[
            dict(byte=format(value, "02x"), sources=list(sources)) for value, sources in active[2]]))
    return ranges


def _torn_copies(copies, size, expected, readers, attempts):
    distinct = {}
    for index, data in copies:
        distinct.setdefault(data, index)

    def cuts(first, second):
        return (cut for cut in range(1, size) if first[cut-1] != second[cut-1])

    pairs = deque((first, second, i, j, cuts(first, second))
                  for (first, i), (second, j) in combinations(distinct.items(), 2))
    while pairs:
        pair = pairs.popleft()
        first, second, i, j, positions = pair
        cut = next(positions, None)
        if cut is None:
            continue
        if readers.splice_budget < 2*size:
            attempts.append(dict(reason="splice_search_limit"))
            return None
        readers.splice_budget -= 2*size
        for left, right, first_id, last_id in ((first, second, i, j), (second, first, j, i)):
            candidate = left[:cut]+right[cut:]
            if hashlib.sha256(candidate).hexdigest() == expected:
                attempts.append(dict(method="torn_mirrors", split=cut,
                                     sources=[first_id, last_id]))
                return candidate
        pairs.append(pair)
    return None


def _select_block(readers, number, size, hashes, attempts):
    expected = hashes.get(str(number)) if hashes is not None else None
    if hashes is not None and (
            not isinstance(expected, str) or len(expected) != 64
            or any(ch not in "0123456789abcdefABCDEF" for ch in expected)):
        raise ValueError("missing or invalid trusted block digest")
    expected = expected and expected.lower()
    base = number * size
    parts = []
    for index, reader in enumerate(readers.files):
        if reader is None:
            attempts.append(dict(copy=index, reason="source_unavailable"))
            continue
        try:
            reader.seek(base)
            data = reader.read(size)
        except OSError:
            attempts.append(dict(copy=index, reason="read_error"))
            continue
        if len(data) != size:
            attempts.append(dict(copy=index, reason="short block"))
        elif expected and hashlib.sha256(data).hexdigest() != expected:
            attempts.append(dict(copy=index, reason="digest_mismatch"))
        else:
            return data, index
        if data:
            parts.append((index, 0, data))
    if expected in readers.pack:
        stream, offset = readers.pack[expected]
        try:
            stream.seek(offset)
            data = stream.read(size)
            if len(data) == size and hashlib.sha256(data).hexdigest() == expected:
                attempts.append(dict(method="pack", pack_offset=offset))
                return data, "pack"
            attempts.append(dict(reason="pack_mismatch"))
        except OSError:
            attempts.append(dict(reason="pack_read_error"))
    if expected and number in readers.image:
        stream, offset, repair = readers.image[number]
        try:
            stream.seek(offset)
            data = stream.read(size)
            if repair and len(data) == size:
                data = _repair_tail_metadata(data, size, readers.order, repair)
            if len(data) == size and hashlib.sha256(data).hexdigest() == expected:
                detail = dict(method="image", image_offset=offset)
                if repair:
                    detail["image_repair"] = repair
                attempts.append(detail)
                return data, "image"
            attempts.append(dict(reason="image_mismatch"))
        except OSError:
            attempts.append(dict(reason="image_read_error"))
    full_copies = [(index, data) for index, _, data in parts if len(data) == size]
    full = [data for _, data in full_copies]
    if expected and len(full) >= 3:
        voted = bytearray()
        for column in zip(*full):
            value, votes = Counter(column).most_common(1)[0]
            if votes <= len(full)//2:
                break
            voted.append(value)
        if len(voted) == size and hashlib.sha256(voted).hexdigest() == expected:
            attempts.append(dict(method="majority", sources=[
                i for i, _, data in parts if len(data) == size]))
            return bytes(voted), "majority"
    for i, (start, end, stream) in enumerate(readers.fragments):
        left, right = max(start, base), min(end, base+size)
        if left >= right:
            continue
        label = f"fragment:{i}"
        try:
            stream.seek(left-start)
            data = stream.read(right-left)
        except OSError:
            attempts.append(dict(copy=label, reason="read_error"))
            continue
        if len(data) == size and hashlib.sha256(data).hexdigest() == expected:
            return data, label
        if data:
            parts.append((label, left-base, data))
    # A contiguous patch can span more sectors than the combination budget.
    if expected and full and readers.fragments:
        patches = [p for p in parts if isinstance(p[0], str) and len(p[2]) < size]
        for label, start, patch in patches:
            for original, copy in full_copies:
                candidate = copy[:start] + patch + copy[start+len(patch):]
                if hashlib.sha256(candidate).hexdigest() != expected:
                    continue
                attempts.append(dict(method="overlay", base_copy=original, fragment=label,
                                     start=start, end=start+len(patch)))
                return candidate, "overlay"
        if len(patches) > 1:
            merged = _fragment_overlay(patches)
            if merged:
                for original, copy in full_copies:
                    candidate = bytearray(copy)
                    for start, payload in merged:
                        candidate[start:start+len(payload)] = payload
                    if hashlib.sha256(candidate).hexdigest() == expected:
                        attempts.append(dict(method="fragment_overlay", base_copy=original,
                                             fragments=[p[0] for p in patches],
                                             ranges=[[s, s+len(p)] for s, p in merged]))
                        return bytes(candidate), "fragment_overlay"
    if expected and len(parts) >= 2:
        result = _assemble(parts, size, expected, attempts, readers.order)
        if result:
            return result
        if attempts[-1]["reason"] not in ("combination_limit", "fragment_limit", "uncovered_ranges"):
            attempts.append(dict(reason="digest_mismatch"))
    # Two torn mirrors can meet within a physical sector. Equivalent
    # splices inside equal-byte runs only need one digest trial.
    if expected and len(full) >= 2:
        candidate = _torn_copies(full_copies, size, expected, readers, attempts)
        if candidate is not None:
            return candidate, "torn_mirrors"
    if expected:
        if readers.layout_budget >= size:
            for index, start, raw in parts:
                if start or len(raw) != size:
                    continue
                for method, candidate, detail in _capture_layout_candidates(raw):
                    if readers.layout_budget < size:
                        break
                    readers.layout_budget -= size
                    if hashlib.sha256(candidate).hexdigest() == expected:
                        attempts.append(dict(method=method, copy=index, **detail))
                        return candidate, method
        if readers.layout_budget < size:
            attempts.append(dict(reason="capture_layout_search_limit"))
        readers.word_limited = False
        for index, start, raw in parts:
            if start:
                continue
            for method, candidate, offset in _oracle_candidates(
                    raw, size, number, readers.order, readers):
                if hashlib.sha256(candidate).hexdigest() == expected:
                    attempts.append(dict(method=method, copy=index, offset=offset))
                    return candidate, method
        if readers.word_limited:
            attempts.append(dict(reason="word_search_limit"))
        if readers.image_limited:
            attempts.append(dict(reason="image_search_limit"))
    if len(full_copies) >= 2:
        conflicts = _replica_conflict_ranges(full_copies, max_ranges=65)
        if conflicts:
            truncated = len(conflicts) > 64
            attempts.append(dict(reason="replica_conflict", ranges=conflicts[:64],
                                 truncated=truncated))
    raise ValueError(attempts[-1]["reason"])


class _VerifiedBlocks:
    """Read the same logical block from immutable, same-snapshot DBF copies."""
    def __init__(self, readers, hashes, size, endian, file_id, events):
        self.readers = readers
        self.hashes = hashes
        self.block_size = size
        self.endian = endian
        self.file_id = file_id
        self.events = events

    def num_blocks(self):
        # Include truncated tails so a short read cannot disappear from scan evidence.
        return (self.readers.end + self.block_size - 1) // self.block_size

    def read_raw(self, number):
        attempts = []
        key = self.file_id, number
        try:
            data, selected = _select_block(self.readers, number, self.block_size,
                                            self.hashes, attempts)
        except ValueError as exc:
            self.events[key] = dict(file_id=self.file_id, block=number,
                                    error=str(exc), attempts=attempts)
            raise OSError(str(exc)) from exc
        if selected:
            self.events[key] = dict(file_id=self.file_id, block=number,
                                    selected_copy=selected, attempts=attempts)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("blocks", nargs="*", help="block numbers or start:stop")
    parser.add_argument("--retry", help="previous JSONL evidence")
    parser.add_argument("--block-hashes", help="trusted JSON block number to SHA-256 for all primary DBF reads, including chain targets and LOB scan blocks")
    parser.add_argument("--mirror", action="append", default=[],
                        help="same snapshot DBF, try byte vote and up to 4096 sector combinations after whole copies fail")
    parser.add_argument("--fragment", action="append", default=[], metavar="OFFSET=PATH",
                        help="same snapshot byte range at decimal primary DBF byte offset")
    parser.add_argument("--block-pack", help="unordered aligned primary blocks matched by trusted digest")
    parser.add_argument("--block-image", help="carve unaligned primary DBF blocks using --block-hashes")
    parser.add_argument("--emit-block-base64", action="store_true",
                        help="include verified primary block bytes in each successful JSON record")
    parser.add_argument("--chain-hashes", action="append", default=[], metavar="RFILE=JSON",
                        help="trusted SHA-256 manifest for a mapped DBF")
    parser.add_argument("--chain-mirror", action="append", default=[], metavar="RFILE=DBF",
                        help="same-snapshot mapped DBF copy, requires --chain-hashes")
    parser.add_argument("--chain-fragment", action="append", default=[], metavar="RFILE:OFFSET=PATH",
                        help="same-snapshot byte range for a mapped DBF, requires --chain-hashes")
    parser.add_argument("--chain-block-pack", action="append", default=[], metavar="RFILE=PATH",
                        help="unordered aligned blocks for a mapped DBF, requires --chain-hashes")
    parser.add_argument("--chain-block-image", action="append", default=[], metavar="RFILE=PATH",
                        help="carve an unaligned mapped DBF image, requires --chain-hashes")
    parser.add_argument("--object-id", type=int)
    parser.add_argument("--slot", type=int, action="append")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--size", type=int, choices=[2048,4096,8192,16384,32768], default=8192)
    parser.add_argument("--columns", type=int, required=True)
    parser.add_argument("--order", choices=["little", "big"], default="little")
    parser.add_argument("--scan-from", type=int)
    parser.add_argument("--partial-block", action="store_true", help="mine available bytes of a short final heap block")
    parser.add_argument("--short-rows", action="store_true", help="retain shorter directory records as incomplete prefixes")
    parser.add_argument("--aliases", action="store_true", help="retain one candidate for duplicate slot pointers")
    parser.add_argument("--deleted", action="store_true")
    parser.add_argument("--charset", choices=["utf-8","gbk","gb18030","big5","latin1"],
                        help="strict CHAR/VARCHAR2 codec with --types")
    parser.add_argument("--ncharset", choices=["utf-16-be","utf-8"],
                        help="strict NCHAR/NVARCHAR2 codec with --types")
    parser.add_argument("--types", help="comma-separated Oracle type codes")
    parser.add_argument("--lob", action="store_true", help="scan BASICFILE and inline SecureFile evidence")
    parser.add_argument("--chains", action="store_true", help="follow heap row pieces")
    parser.add_argument("--chain-file", action="append", default=[], metavar="RFILE=DBF",
                        help="trusted same-snapshot smallfile mapping, repeatable")
    parser.add_argument("--secure-map", help="trusted SecureFile map JSON keyed by locator SHA-256. "
                        "Set mine_missing=true with length and sha256 to search matching "
                        "physical pieces without nodes, or to fill digest-bound index gaps "
                        "(up to six pieces, 4096 combinations per locator). Add mine_repair=true "
                        "for stored payload repeats, overlaps, bit voting, disjoint tears, "
                        "raw DEFLATE, slices, lost gzip footer or zlib header, "
                        "sector and word swaps, two-lane stripes, zero holes and single-bit repair "
                        "(32 payloads, 8192 trials, 64 MiB per locator). For mapped extents, "
                        "also verify repaired block headers or an explicit physical_block "
                        "against block_sha256. Set physical_file to a supplied --chain-file "
                        "number if the block was captured in a different datafile")
    parser.add_argument("--strict", action="store_true",
                        help="exit 2 for incomplete evidence, retaining candidate output")
    args = parser.parse_args()
    if (args.charset or args.ncharset) and not args.types:
        parser.error("character sets require --types")
    if args.partial_block and (args.block_hashes or args.chains or args.lob):
        parser.error("partial blocks require standalone heap mining without trusted full-block hashes")
    if not args.blocks and not args.retry:
        parser.error("specify blocks or --retry")
    if (args.mirror or args.fragment or args.block_pack or args.block_image
            or args.emit_block_base64) and not args.block_hashes:
        parser.error("mirror, fragment, pack, image and binary export require --block-hashes")
    if args.object_id is not None and (args.object_id <= 0 or args.scan_from is not None):
        parser.error("object filter requires positive ID and directory-only mining")
    hashes = None
    if args.block_hashes:
        with open(args.block_hashes, encoding="utf-8") as stream:
            hashes = json.load(stream)
        if not isinstance(hashes, dict):
            parser.error("invalid block manifest")
    try:
        numbers = list(_blocks(args.blocks, args.retry))
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
        parser.error(str(exc))
    totals = dict(blocks=len(numbers), rows=0, fallback=0, errors=0, incomplete=0)
    maps = {}
    if args.secure_map:
        if not args.lob:
            parser.error("--secure-map requires --lob")
        with open(args.secure_map, encoding="utf-8") as stream:
            maps = json.load(stream)
        if not isinstance(maps, dict):
            parser.error("expected locator SHA-256 map")
    if (args.chain_file or args.chain_hashes or args.chain_mirror or args.chain_fragment
            or args.chain_block_pack or args.chain_block_image) and not (args.chains or args.lob):
        parser.error("--chain-file requires --chains or --lob")
    types = list(map(int, args.types.split(","))) if args.types else None
    if args.lob:
        totals.update(lob_status={}, lob_gaps=0)
    failed = False
    with ExitStack() as stack:
        def open_mirror(path):
            try:
                return stack.enter_context(open(path, "rb", buffering=0))
            except OSError:
                return None

        try:
            f = stack.enter_context(open(args.file, "rb", buffering=0))
        except FileNotFoundError as exc:
            if hashes is None or not (args.mirror or args.fragment or args.block_pack or args.block_image):
                parser.error(str(exc))
            f = None
        readers = [f] + [open_mirror(p) for p in args.mirror]
        readers = _Sources(readers, args.size, args.order)
        original_end = readers.end
        for spec in args.fragment:
            offset, _, path = spec.partition("=")
            if not offset.isdecimal() or len(offset) > 18 or not path:
                parser.error("expected OFFSET=PATH")
            readers.add_fragment(int(offset), stack.enter_context(open(path, "rb")))
        if args.block_pack:
            readers.index_pack(stack.enter_context(open(args.block_pack, "rb")), hashes)
        if args.block_image:
            readers.index_image(stack.enter_context(open(args.block_image, "rb")), hashes)
        if args.lob and readers.end > original_end + 1000000*args.size:
            parser.error("fragment or pack extends sequential LOB scan by over 1000000 blocks")
        events = {}
        files = {}
        resolver = None
        if args.lob or args.chains:
            from core.blockio import BlockIO
            source = BlockIO(args.file, args.size, "<" if args.order == "little" else ">")
            source.fh = f
            if hashes is not None:
                source = _VerifiedBlocks(readers, hashes, args.size, source.endian, None, events)
            for spec in args.chain_file:
                ident, _, path = spec.partition("=")
                if not ident.isdecimal() or len(ident) > 4 or not 1 <= int(ident) <= 1023 or not path:
                    parser.error("expected relative file number 1..1023 and DBF path")
                number = int(ident)
                if number in files:
                    parser.error("duplicate relative file number")
                reader = BlockIO(path, args.size, source.endian)
                reader.fh = open_mirror(path)
                files[number] = reader
            manifests = {}
            copies = defaultdict(list)
            packs = defaultdict(list)
            images = defaultdict(list)
            fragments = defaultdict(list)
            for option, specs in (("hash", args.chain_hashes), ("copy", args.chain_mirror),
                                  ("pack", args.chain_block_pack), ("fragment", args.chain_fragment),
                                  ("image", args.chain_block_image)):
                for spec in specs:
                    ident, _, path = spec.partition("=")
                    if option == "fragment":
                        ident, _, offset = ident.partition(":")
                        if not offset.isdecimal() or len(offset) > 18:
                            parser.error("expected RFILE:OFFSET=PATH")
                    if not ident.isdecimal() or len(ident) > 4 or int(ident) not in files or not path:
                        parser.error("expected mapped RFILE=path")
                    ident = int(ident)
                    if option == "copy":
                        copies[ident].append(path)
                    elif option == "pack":
                        packs[ident].append(path)
                    elif option == "image":
                        images[ident].append(path)
                    elif option == "fragment":
                        fragments[ident].append((int(offset), path))
                    else:
                        if ident in manifests:
                            parser.error("duplicate mapped file manifest")
                        with open(path, encoding="utf-8") as stream:
                            manifests[ident] = json.load(stream)
                        if not isinstance(manifests[ident], dict):
                            parser.error("invalid mapped file manifest")
            if (copies.keys() | packs.keys() | fragments.keys() | images.keys()) - manifests.keys():
                parser.error("mapped copies, fragments, packs and images require matching --chain-hashes")
            for ident, reader in files.items():
                if reader.fh is None and not (ident in manifests and
                        (copies[ident] or packs[ident] or fragments[ident] or images[ident])):
                    parser.error("mapped DBF %d unavailable and has no verified alternative" % ident)
            for ident, digest_map in manifests.items():
                sources = [files[ident].fh] + [open_mirror(path) for path in copies[ident]]
                mapped = _Sources(sources, args.size, args.order)
                original_end = mapped.end
                for offset, path in fragments[ident]:
                    mapped.add_fragment(offset, stack.enter_context(open(path, "rb")))
                for path in packs[ident]:
                    mapped.index_pack(stack.enter_context(open(path, "rb")), digest_map)
                for path in images[ident]:
                    mapped.index_image(stack.enter_context(open(path, "rb")), digest_map)
                if args.lob and mapped.end > original_end + 1000000*args.size:
                    parser.error("mapped fragments or packs extend LOB scan by over 1000000 blocks")
                files[ident] = _VerifiedBlocks(mapped, digest_map, args.size, source.endian, ident, events)
        if args.lob:
            from recovery.outrow_lob import LobResolver
            resolver = LobResolver(source, forensic=True, files=files, secure_maps=maps)
        for number in numbers:
            attempts = []
            try:
                if args.partial_block:
                    f.seek(number * args.size)
                    data, selected = f.read(args.size), 0
                else:
                    data, selected = _select_block(readers, number, args.size, hashes, attempts)
                if args.object_id is not None and (data[0] != 6 or
                        int.from_bytes(data[24:28], args.order) != args.object_id):
                    raise ValueError("object mismatch")
                report = mine(data, columns=args.columns, order=args.order,
                              physical_size=args.size, short_rows=args.short_rows, aliases=args.aliases,
                              scan_from=args.scan_from, deleted=args.deleted, types=types,
                              charset=args.charset, ncharset=args.ncharset,
                              lob_resolver=resolver, block_no=number,
                              chain_io=source if args.chains else None, chain_files=files)
                if args.object_id is not None and report.get("object_hint") != args.object_id:
                    raise ValueError("unverified object")
                rows = report["rows"]
                if args.slot:
                    rows = report["rows"] = [r for r in rows if r["slot"] in args.slot or set(r.get("slot_candidates", ())).intersection(args.slot)]
                    report["missing_slots"] = sorted(set(args.slot)-{r["slot"] for r in rows})
                report.update(selected_copy=selected, digest_checked=hashes is not None)
                if args.emit_block_base64:
                    report["block_base64"] = base64.b64encode(data).decode("ascii")
                totals["fallback"] += int(selected != 0)
                totals["rows"] += len(rows)
                if resolver is not None:
                    report["lob_scan_issues"] = resolver.unreadable
                    report["mapped_lob_issues"] = {k: v.unreadable for k, v in resolver.peers.items()}
                    for row in rows:
                        for lob in row.get("lobs", {}).values():
                            status = lob["status"]
                            counts = totals["lob_status"]
                            counts[status] = counts.get(status, 0) + 1
                            if lob.get("storage") == "SecureFile":
                                for metric, count in (
                                    ("secure_members", sum(len(p.get("members", [])) for p in lob.get("pieces", []))),
                                    ("secure_member_limited", int(bool(lob.get("member_scan_limited")))),
                                    ("secure_replica_candidates", len(lob.get("replica_candidates", [])))):
                                    totals[metric] = totals.get(metric, 0) + count
                            if "stream_candidates" in lob or "ambiguous_heads" in lob or lob.get("pair_scan_limited"):
                                for metric, value in (
                                    ("secure_stream_candidates", len(lob.get("stream_candidates", []))),
                                    ("secure_ambiguous_heads", len(lob.get("ambiguous_heads", []))),
                                    ("secure_limited", int(bool(lob.get("pair_scan_limited"))))):
                                    totals[metric] = totals.get(metric, 0) + value
                            if "chunks" in lob:
                                totals["mapped_partial_bytes"] = (totals.get("mapped_partial_bytes", 0)
                                                                  + lob["recovered_bytes"])
                            totals["lob_gaps"] += sum("gap" in p for p in lob.get("pieces", []))
                report["review_reasons"] = _review_reasons(report)
                report["incomplete"] = bool(report["review_reasons"] or not rows or report.get("missing_slots")
                    or report["rejected_slots"] or any(
                        r["unknown_columns"] or r.get("chain_status","assembled") != "assembled" for r in rows))
                totals["incomplete"] += int(report["incomplete"])
            except (OSError, ValueError, OverflowError) as exc:
                failed = True
                totals["errors"] += 1
                report = dict(error=str(exc))
            if events:
                report["dependent_reads"] = list(events.values())
                for event in events.values():
                    metric = "dependent_errors" if "error" in event else "dependent_fallbacks"
                    totals[metric] = totals.get(metric, 0) + 1
                events.clear()
            print(json.dumps(dict(block=number, attempts=attempts, **report)))
        if args.summary:
            print(json.dumps(dict(summary=totals)))
    if failed:
        return 1
    return 2 if args.strict and totals["incomplete"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
