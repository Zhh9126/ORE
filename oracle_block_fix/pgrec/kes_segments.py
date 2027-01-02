"""Offline KES V9 segment recovery for the explicit 24-byte CRC32C profile.

Use trusted pre-damage page digests for repairs. Set pages to "auto" on all
segments for CRC and chain checks only, without WAL repair. Each segment has one
primary and an optional same-snapshot mirror. No mutation of source files.
"""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import struct
import tempfile

from core.torn_page import recover_page, SIZE
from .pages import PAGE_HEADER_SZ, Page, PageError, LP_NORMAL, HeapTuple, HEAP_XMIN_INVALID
from .wal import WalReader, WalError, validate_segment_filename
from .wal_transactions import collect_committed_ops
from .redo import (incomplete_redo_xids, _valid_tuple_ranges, _insert_payloads, _multi_insert_slots,
                   _multi_insert_payloads)
from .wal import RM_HEAP_ID_KES, RM_HEAP2_ID_KES


def _logged_insert(record,ref):
    data = ref.get("data")
    if ref["id"] != 0 or not data or ref.get("fpi") or not ref.get("has_data"):
        return
    if record.rmid == RM_HEAP_ID_KES and record.op & 0x70 == 0:
        if len(record.main_data) == 3:
            slot, = struct.unpack_from("<H",record.main_data)
            return [slot],[data]
    elif record.rmid == RM_HEAP2_ID_KES and record.op & 0x70 == 0x50:
        slots = _multi_insert_slots(record.main_data,record.op & 0x80)
        if slots:
            payloads = _multi_insert_payloads(data,len(slots))
            if payloads:
                return slots,payloads


class _Versions:
    """Retain physical bytes separately from the JSON operation stream."""

    def __init__(self, requests):
        if not isinstance(requests,list) or not 1 <= len(requests) <= 1024:
            raise ValueError("invalid heap page count")
        self.wanted = {(tuple(r["rnode"]),r["block"]) for r in requests}
        self.rows = {}
        self.size = 0

    def __call__(self,rec,op,cached,merged,old=None):
        node = tuple(op["rnode"])
        target = (op.get("new_block",op["old_block"]),op.get("new_slot",op["old_slot"]))
        def save(block,slot,payload,kind,creator):
            if (node,block) not in self.wanted:
                return
            self.size += len(payload)
            if self.size > 64 << 20:
                raise WalError("heap history byte limit exceeded")
            key = (rec.lsn,rec.xid,node,block)
            self.rows.setdefault(key,[]).append((([slot],[payload]),kind,creator,target))
        # A predecessor can be recovered directly from the old-page FPI even
        # when it predates the WAL row cache. Preserve that physical version;
        # cached tuples remain the fallback when no old-page image is present.
        if old is not None:
            creator = old[4] if len(old) >= 5 else old[3]
            save(op["old_block"],op["old_slot"],old[1],op["op"]+"_OLD",creator)
        elif cached and len(cached) >= 5:
            save(op["old_block"],op["old_slot"],cached[1],op["op"]+"_OLD",cached[4])
        if merged:
            save(*target,merged,"UPDATE_NEW",None)


def _restore_versions(damaged,block,digest,changes,budget):
    # The directory and tuple identity must survive. Preserve xmin, xmax,
    # cid and CTID; only bytes actually present in WAL may replace heap bytes.
    if len(damaged) != SIZE:
        raise WalError("missing heap page for WAL versions")
    try:
        parsed = Page(damaged)
    except PageError as exc:
        raise WalError("invalid heap directory for WAL versions") from exc
    if not parsed.shift or parsed.slot_issues or not _valid_tuple_ranges(parsed):
        raise WalError("ambiguous KES slot layout")
    if hashlib.sha256(damaged).hexdigest() == digest:
        return damaged,dict(method="copy",copy=0),None,None,None
    buf = bytearray(damaged)
    used,trace = set(),[]
    for rec,root,(slots,payloads),kind,creator,target in reversed(changes):
        if budget[0] <= 0:
            raise WalError("heap delta reconstruction budget exhausted")
        budget[0] -= 1
        if kind == "INSERT" and len(slots) > 1:
            # A later UPDATE or DELETE can supersede only part of a batch.
            # Never replay an INSERT over a non-live or reused slot.
            live = []
            for slot,payload in zip(slots,payloads):
                if slot in used or not 1 <= slot <= len(parsed.items):
                    continue
                pos,size,flag = parsed.items[slot-1]
                if flag != LP_NORMAL:
                    continue
                tup = HeapTuple(buf[pos:pos+size])
                if (tup.xmin == rec.xid and not tup.xmax
                        and (tup.ctid_block,tup.ctid_off) == (block,slot)):
                    live.append((slot,payload))
            if not live:
                continue
            slots,payloads = map(list,zip(*live))
        elif used.intersection(slots):
            continue
        candidate = bytearray(buf)
        for slot,payload in zip(slots,payloads):
            if not 1 <= slot <= len(parsed.items):
                break
            pos,size,flag = parsed.items[slot-1]
            if (flag != LP_NORMAL or pos < parsed.upper or pos+size > parsed.special
                    or size < 23 or size != len(payload)+18 or not 23 <= payload[4] <= size):
                break
            if creator is None:
                candidate[pos+18:pos+size] = payload
            else:
                # The modifying transaction changes hint/lock bits. Keep both
                # current infomasks, and never resurrect the predecessor.
                tup = HeapTuple(buf[pos:pos+size])
                if (creator < 3 or not tup.deleted or tup.xmin != creator or tup.xmax != rec.xid
                        or tup.infomask & HEAP_XMIN_INVALID
                        or (tup.ctid_block,tup.ctid_off) != target):
                    break
                candidate[pos+22:pos+size] = payload[4:]
        else:
            identity = rec.xid if creator is None else creator
            if creator is None and _insert_payloads(
                    dict(fpi=bytes(candidate),blkno=block),slots,identity,True) != payloads:
                continue
            if candidate == buf:
                continue
            buf = candidate
            used.update(slots)
            trace.append(dict(lsn=rec.lsn,source_xid=rec.xid,xid=root,
                              slots=list(slots),kind=kind,creator=identity))
            if hashlib.sha256(buf).hexdigest() == digest:
                method = "wal_insert" if all(t["kind"] == "INSERT" for t in trace) else "wal_versions"
                detail = dict(method=method,records=trace)
                return bytes(buf),detail,rec.lsn,rec.xid,root
    raise WalError("no matching heap reconstruction from WAL versions")


def _restore_directory(damaged,block,digest,changes,budget):
    """Locate surviving tuple identities before retrying WAL body recovery."""
    if len(damaged) != SIZE:
        raise WalError("missing heap page")
    try:
        page = Page(damaged)
    except PageError as exc:
        raise WalError("missing heap geometry") from exc
    if not page.shift or not page.items:
        raise WalError("no KES directory")
    start = (PAGE_HEADER_SZ+page.shift+3)&~3
    found = {}
    for rec,root,(slots,payloads),kind,creator,target in reversed(changes):
        for slot,payload in zip(slots,payloads):
            if not 1 <= slot <= len(page.items) or len(payload)<5:
                continue
            if budget[0] <= 0:
                raise WalError("directory search budget exhausted")
            budget[0] -= 1
            size = 18+len(payload)
            if not 23 <= payload[4] <= size:
                continue
            ref,offset = (block,slot) if creator is None else target
            ctid = struct.pack("<HHH",ref>>16,ref&65535,offset)
            pos = page.upper+12
            while True:
                hit = damaged.find(ctid,pos,page.special)
                if hit < 0:
                    break
                pos = hit+1
                at = hit-12
                if at%4 or at+size>page.special:
                    continue
                tup = HeapTuple(damaged[at:at+size])
                if creator is None:
                    if tup.xmin != rec.xid or tup.xmax:
                        continue
                elif tup.xmin != creator or tup.xmax != rec.xid or not tup.deleted:
                    continue
                # Do not guess between plausible copies of the same version.
                prior = found.get(slot)
                if prior and prior[:2] != (at,size):
                    raise WalError("ambiguous WAL tuple location")
                found[slot] = (at,size,rec.lsn,rec.xid,root)
    def layouts():
        for name in ("length_first","offset_first_1","offset_first_0"):
            yield name, None
        # A torn directory may lose a different flag on each line pointer.
        # Retry small mixed layouts, including apparently intact status bits.
        if 1 <= len(found) <= 8:
            for mask in range(1 << len(found)):
                yield "offset_first_mixed", {slot:(mask>>i)&1 for i,slot in enumerate(found)}

    for encoding,flags in layouts():
        if budget[0] <= 0:
            raise WalError("directory reconstruction budget exhausted")
        budget[0] -= 1
        candidate = bytearray(damaged)
        edits = []
        for slot,(at,size,lsn,xid,root) in found.items():
            pos = start+4*(slot-1)
            pair = ((size,at|0x8000) if encoding=="length_first" else
                    (at|0x8000,size*2+(flags[slot] if flags is not None else int(encoding[-1]))))
            packed = struct.pack("<HH",*pair)
            if candidate[pos:pos+4] == packed:
                continue
            # Preserve a surviving valid offset-first entry's status bit.
            if flags is None and encoding != "length_first" and struct.unpack_from("<HH",damaged,pos) == (
                    at|0x8000,pair[1]^1):
                continue
            edits.append(dict(slot=slot,offset=at,size=size,lsn=lsn,source_xid=xid,
                              xid=root,previous=damaged[pos:pos+4].hex()))
            candidate[pos:pos+4] = packed
        if not edits:
            continue
        try:
            raw,detail,lsn,tx,root = _restore_versions(bytes(candidate),block,digest,changes,budget)
        except WalError:
            continue
        if detail.get("copy")==0:
            first = edits[0]
            lsn,tx,root = first["lsn"],first["source_xid"],first["xid"]
            detail = dict(method="wal_directory")
        detail.update(directory=edits,encoding=encoding)
        return raw,detail,lsn,tx,root
    raise WalError("no matching WAL directory reconstruction")


def _restore_heap_page(damaged,block,digest,candidates,changes,budget):
    if not candidates and not changes:
        raise WalError("missing matching committed heap image")
    for lsn,tx,root,image in reversed(candidates):
        if hashlib.sha256(image).hexdigest() == digest:
            page,detail = recover_page(damaged,image,digest,budget=budget)
            return page,detail,lsn,tx,root
    if changes:
        try:
            return _restore_versions(damaged,block,digest,changes,budget)
        except WalError:
            try:
                return _restore_directory(damaged,block,digest,changes,budget)
            except WalError:
                if not candidates:
                    raise
    for lsn,tx,root,image in reversed(candidates):
        try:
            page,detail = recover_page(damaged,image,digest,budget=budget)
            return page,detail,lsn,tx,root
        except ValueError:
            if not budget[0]:
                raise
    raise WalError("no matching heap reconstruction")


def _heap_recovery(requests,tables,records,ops,budget,versions):
    """Only use main-fork images associated with selected committed row changes."""
    if not isinstance(requests,list) or not 1 <= len(requests) <= 1024:
        raise ValueError("invalid heap page count")
    targets = {}
    for item in requests:
        node,block = tuple(item["rnode"]),item["block"]
        if (node not in tables or any(type(x) is not int for x in node)
                or type(block) is not int or not 0 <= block < 0xffffffff
                or (node,block) in targets):
            raise ValueError("invalid or duplicate heap address")
        targets[node,block] = []
    changes_by_page = {key:[] for key in targets}
    selected = {(op["lsn"],op["source_xid"],tuple(op["rnode"])):op["xid"] for op in ops}
    for record in records:
        for ref in record.blocks:
            node = tuple(ref["rnode"])
            if node not in tables and node[0] in (0,1663):
                node = (1663 if node[0]==0 else 0,*node[1:])
            key = (node,ref["blkno"])
            root = selected.get((record.lsn,record.xid,node))
            image = ref.get("fpi")
            if (key in targets and root and ref["fork"] == 0 and image and len(image) == SIZE):
                targets[key].append((record.lsn,record.xid,root,image))
            elif key in targets and root and ref["fork"] == 0 and "fpi" not in ref:
                logged = _logged_insert(record,ref)
                if logged:
                    changes_by_page[key].append((record,root,logged,"INSERT",None,None))
                if ref["id"] in (0,1):
                    for version in versions.rows.pop((record.lsn,record.xid,node,key[1]),()):
                        changes_by_page[key].append((record,root,*version))

    pages = []
    for item in requests:
        node,block = tuple(item["rnode"]),item["block"]
        digest = item["sha256"]
        with open(item["source"],"rb") as src:
            src.seek(block*SIZE)
            damaged = src.read(SIZE)
        candidates = targets[node,block]
        changes = changes_by_page[node,block]
        page,detail,lsn,tx,root = _restore_heap_page(
            damaged,block,digest,candidates,changes,budget)
        try:
            parsed = Page(page)
        except PageError as exc:
            raise WalError("invalid recovered heap header") from exc
        if (not parsed.shift or parsed.slot_issues or not parsed.items or
                any(flag and not (parsed.upper <= off and 23 <= size <= parsed.special-off)
                    for off,size,flag in parsed.items)):
            raise WalError("invalid or ambiguous KES heap slots")
        unchanged = detail.get("copy") == 0
        pages.append(dict(rnode=node,block=block,source_sha256=hashlib.sha256(damaged).hexdigest(),
                          sha256=digest,repaired=not unchanged,repair=detail,
                          wal_lsn=None if unchanged else lsn,source_xid=None if unchanged else tx,
                          xid=None if unchanged else root,recovered_hex=page.hex()))
    return pages


def _locate_toast(requests):
    """Locate intact historical pages by trusted page digest, one pass per file.
    Do not substitute a physical hit for a damaged page with a known block.
    """
    pending = {}
    result = [dict(item) for item in requests]
    for item in result:
        if "block" in item:
            continue
        wanted = pending.setdefault(Path(item["source"]),{})
        digest = item["sha256"]
        if not isinstance(digest,str) or len(digest) != 64 or digest in wanted:
            raise ValueError("invalid or ambiguous TOAST digest")
        wanted[digest] = item
    remaining = 131072
    for path,wanted in pending.items():
        with path.open("rb") as source:
            index = 0
            while raw := source.read(SIZE):
                if len(raw) != SIZE or remaining <= 0:
                    raise ValueError("truncated or excessive TOAST search")
                remaining -= 1
                item = wanted.get(hashlib.sha256(raw).hexdigest())
                if item is not None:
                    if "block" in item:
                        raise ValueError("ambiguous TOAST page location")
                    item["block"] = index
                index += 1
        if any("block" not in item for item in wanted.values()):
            raise ValueError("missing historical TOAST page")
    return result


def _prepare_toast(requests,tables,records,xid,budget,work):
    """Restore selected TOAST blocks before decoding any external main-row fields."""
    from .catalog import Column
    from .redo import TableSpec

    def canonical(node):
        if len(node)!=3 or any(type(n) is not int or not 0 <= n < 1<<32 for n in node):
            raise ValueError("invalid TOAST relation")
        return (1663 if node[0]==0 else node[0],node[1],node[2])

    if not isinstance(requests,list) or not 1 <= len(requests) <= 1024:
        raise ValueError("invalid TOAST page count")
    owners = {}
    main_nodes = {canonical(node) for node in tables}
    for node,spec in tables.items():
        if spec.toast_node and spec.toast_oid:
            key = canonical(spec.toast_node)
            if key in owners or key in main_nodes or key[1]!=node[1]:
                raise ValueError("ambiguous TOAST relation binding")
            owners[key] = node
    normalized,physical,seen = [],{},set()
    located = set()
    for original,item in zip(requests,_locate_toast(requests)):
        key = canonical(item["rnode"])
        if "block" not in original:
            located.add((key,item["block"]))
        block = item["block"]
        if (key not in owners or type(block) is not int or not 0 <= block < 0xffffffff
                or (key,block) in seen):
            raise ValueError("unbound or duplicate TOAST page")
        seen.add((key,block))
        if tables[owners[key]].toast_path:
            raise ValueError("cannot mix TOAST snapshot and selected pages")
        normalized.append(dict(item,rnode=key))
        physical[key] = TableSpec(key,"toast",[Column("value_id",26,4,1),
                Column("seq",23,4,2),Column("data",17,-1,3)])
    versions = _Versions(normalized)
    ops,outcome = collect_committed_ops(records,physical,kes=True,xid=xid,
                                         kes_version_sink=versions)
    if (outcome["malformed_xact_lsns"] or outcome["conflicting_xids"]
            or incomplete_redo_xids(ops)):
        raise WalError("unverified TOAST transaction history")
    # A historical chunk may predate the WAL interval. Accept it unchanged
    # only with independent page evidence, never via an unrelated record.
    pages,missing = [],[]
    for item in normalized:
        with open(item["source"],"rb") as src:
            src.seek(item["block"]*SIZE)
            data = src.read(SIZE)
        if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=item["sha256"]:
            missing.append(item)
            continue
        pages.append(dict(rnode=item["rnode"],block=item["block"],sha256=item["sha256"],
                          source_sha256=item["sha256"],repaired=False,repair=dict(method="copy",copy=0),
                          recovered_hex=data.hex(),wal_lsn=None,source_xid=None,xid=None))
    if missing:
        pages.extend(_heap_recovery(missing,physical,records,ops,budget,versions))
    for page in pages:
        if (page["rnode"],page["block"]) in located:
            if page["repaired"]:
                raise WalError("located TOAST page changed during recovery")
            page["located_by_digest"] = True
    bound = dict(tables)
    for i,key in enumerate(physical):
        owner = owners[key]
        spec = tables[owner]
        # Compact private stream for ToastStore, not a mountable relation.
        path = Path(work)/("verified-toast-%d"%i)
        with path.open("xb") as out:
            for page in pages:
                if page["rnode"] != key:
                    continue
                raw = bytes.fromhex(page["recovered_hex"])
                try:
                    parsed = Page(raw)
                except PageError as exc:
                    raise WalError("invalid TOAST page") from exc
                if (not parsed.shift or parsed.slot_issues or not _valid_tuple_ranges(parsed)
                        or hashlib.sha256(raw).hexdigest()!=page["sha256"]):
                    raise WalError("invalid TOAST page geometry or digest")
                page["toast_oid"] = spec.toast_oid
                out.write(raw)
        bound[owner] = TableSpec(owner,spec.qname,spec.columns,spec.dbname,toast_path=str(path),
                                 toast_oid=spec.toast_oid,toast_node=spec.toast_node)
    evidence = [dict(lsn=o["lsn"],source_xid=o["source_xid"],xid=o["xid"],
                     rnode=o["rnode"],op=o["op"]) for o in ops]
    return bound,pages,evidence


def _continuation(copies, prior, long_header, digest, budget):
    """Try the remainder of an aligned record crossing a segment boundary.
    Only the header is replaced. Page digest and subsequent CRC/prev checks
    remain mandatory, including for a record spanning more than two pages.
    """
    timeline,address = struct.unpack_from("<IQ",prior,4)
    candidates = set()
    if prior[2] & 1:
        rem, = struct.unpack_from("<I",prior,16)
        if rem > SIZE-24:
            candidates.add(rem-(SIZE-24))
    for pos in range(24,SIZE,8):
        length, = struct.unpack_from("<I",prior,pos)
        if SIZE-pos < length <= 1 << 30 and length >= 24:
            candidates.add(length-(SIZE-pos))
    for index,raw in enumerate(copies):
        if len(raw) != SIZE:
            continue
        for rem in sorted(candidates):
            for flags in (3,7):
                if budget[0] <= 0:
                    raise WalError("continuation repair budget exhausted")
                budget[0] -= 1
                header = struct.pack("<HHIQI4x",0xd101,flags,timeline,address+SIZE,rem)
                page = header+long_header+raw[40:]
                if hashlib.sha256(page).hexdigest() == digest:
                    return page,dict(method="continuation_header",remaining=rem,source_index=index)
    raise WalError("no digest-confirmed continuation header")


def _continuation_crc(prior,raw,digest,budget,*,five=False,six_offset=None):
    """Correct a burst in the continuation of a two-page record only."""
    from .wal_integrity import crc32c, _TABLE
    if not prior or len(raw)!=SIZE or not raw[2]&1 or not raw[2]&2:
        return None
    rem, = struct.unpack_from("<I",raw,16)
    if not 4 <= rem <= SIZE-40:
        return None
    # Prefer an isolated six-byte fill over windows inside longer runs.
    # Bound expensive trials even on pages dominated by zero padding.
    windows = {six_offset}
    if six_offset == "scan":
        # At most 128 windows, each with 65536 candidate leading pairs.
        # Do not silently scan only a suffix of a longer continuation.
        if rem > 133:
            raise WalError("six-byte scan exceeds 128 continuation windows")
        windows = range(40,40+rem-5)
    if six_offset == "auto":
        fills = [i for i in range(40,40+rem-5) if raw[i:i+6]==raw[i:i+1]*6]
        fills.sort(key=lambda i: ((i>40 and raw[i-1]==raw[i]) +
                                  (i+6<40+rem and raw[i+6]==raw[i])))
        windows = set(fills[:4])
    inverse = {v>>24:i for i,v in enumerate(_TABLE)}
    def rewind(delta):
        i = inverse[delta>>24]
        return ((delta ^ _TABLE[i])<<8) | i
    for at in range(40 if prior[2]&2 else 24,SIZE-23,8):
        total, = struct.unpack_from("<I",prior,at)
        if total != SIZE-at+rem:
            continue
        if budget[0]<=0:
            return None
        budget[0] -= 1
        expected, = struct.unpack_from("<I",prior,at+20)
        delta = expected ^ crc32c(prior[at+24:],raw[40:40+rem],prior[at:at+20])
        if not delta:
            continue
        # CRC32C covers the body followed by 20 header bytes. Undo the
        # header contribution and one four-byte window, then slide left.
        for _ in range(24):
            delta = rewind(delta)
        buf = bytearray(raw)
        for pos in range(40+rem-4,39,-1):
            word, = struct.unpack_from("<I",raw,pos)
            struct.pack_into("<I",buf,pos,word ^ delta)
            if hashlib.sha256(buf).hexdigest()==digest:
                return bytes(buf),dict(method="continuation_crc",window_start=pos,
                                       changed=[pos+i for i in range(4) if delta>>(8*i)&255])
            if pos-2 in windows:
                six_offset = pos-2
                # Two leading bytes are unknown. Propagate their CRC32C
                # contribution before solving the trailing four bytes.
                prefix = hashlib.sha256(raw[:six_offset])
                original, = struct.unpack_from("<H",raw,six_offset)
                for mask in range(65536):
                    first = _TABLE[mask&255]
                    correction = delta ^ (first>>8) ^ _TABLE[(first ^ (mask>>8))&255]
                    struct.pack_into("<HI",buf,six_offset,original^mask,word^correction)
                    check = prefix.copy()
                    check.update(memoryview(buf)[six_offset:])
                    if check.hexdigest()==digest:
                        return bytes(buf),dict(method="continuation_crc6",window_start=six_offset,
                            changed=[i for i in range(six_offset,pos+4) if buf[i]!=raw[i]])
                buf[six_offset:pos] = raw[six_offset:pos]
            if five and pos>40:
                # Enumerate one extra byte. Its CRC32C contribution before
                # the four-byte window is the table entry for its XOR mask.
                prefix = hashlib.sha256(raw[:pos-1])
                for mask in range(1,256):
                    correction = delta ^ _TABLE[mask]
                    buf[pos-1] = raw[pos-1] ^ mask
                    struct.pack_into("<I",buf,pos,word ^ correction)
                    check = prefix.copy()
                    check.update(memoryview(buf)[pos-1:])
                    if check.hexdigest()==digest:
                        return bytes(buf),dict(method="continuation_crc5",window_start=pos-1,
                            changed=[pos-1]+[pos+i for i in range(4) if correction>>(8*i)&255])
                buf[pos-1] = raw[pos-1]
            buf[pos:pos+4] = raw[pos:pos+4]
            delta = rewind(delta)
    return None


def _repair_body(raw,digest,header,remaining,burst=False):
    # A stuck bit lane can affect several consecutive bytes.
    # Keep the header intact and still require CRC/prev and transaction checks.
    if len(raw) != SIZE or remaining[0] <= 0:
        raise ValueError("invalid or excessive WAL body repair")
    remaining[0] -= 1
    buf = bytearray(raw)
    prefix = hashlib.sha256(raw[:header])
    for offset in range(header,SIZE):
        for bit in range(8):
            end = min(SIZE,offset+(8 if burst else 1))
            for pos in range(offset,end):
                buf[pos] ^= 1 << bit
                candidate = prefix.copy()
                candidate.update(memoryview(buf)[offset:])
                if candidate.hexdigest() == digest:
                    if pos == offset:
                        return bytes(buf),dict(method="body_bit",offset=offset,bit=bit)
                    return bytes(buf),dict(method="body_burst",offset=offset,bit=bit,length=pos-offset+1)
            buf[offset:end] = raw[offset:end]
        prefix.update(raw[offset:offset+1])
    raise ValueError("no digest-confirmed WAL body correction")


def _catalog_history(tables,directory):
    import copy
    bound = {}
    relations = set()
    for node,spec in tables.items():
        bound[node] = copy.copy(spec)
        if not spec.toast_node:
            continue
        toast = spec.toast_node
        if (spec.toast_path or len(toast)!=3 or toast[1]!=node[1] or not spec.toast_oid
                or type(toast[2]) is not int or not 0 < toast[2] < 1<<32):
            raise ValueError("invalid historical TOAST catalog binding")
        if toast[2] in relations or any(t[2] == toast[2] for t in tables):
            raise ValueError("ambiguous catalog TOAST relation")
        relations.add(toast[2])
        path = Path(directory)/str(toast[2])
        if not path.is_file() or path.is_symlink():
            raise ValueError("missing catalog TOAST relation")
        bound[node].history_path = str(path)
    return bound


def _snapshot_images(sources,tables):
    if sources is None:
        return {}
    if not isinstance(sources,list) or not 1 <= len(sources) <= 1024:
        raise ValueError("invalid FPI source count")
    images = {}
    donor_budget = [16384]
    for item in sources:
        node,block = tuple(item["rnode"]),item["block"]
        if (node not in tables or len(node)!=3 or type(block) is not int
                or not 0 <= block < 0xffffffff or (node,block) in images):
            raise ValueError("invalid or duplicate FPI source")
        def read_page(path):
            with open(path,"rb") as stream:
                stream.seek(block*SIZE)
                return stream.read(SIZE)
        primary = read_page(item["source"])
        secondary = read_page(item["mirror"]) if item.get("mirror") else b""
        raw,evidence = recover_page(primary,secondary,item["sha256"],budget=donor_budget)
        images[node,block] = raw,dict(evidence,sha256=item["sha256"])
    return images


def _restore_fpi(raw,prior,images,digest,budget):
    """Only project an uncompressed, hole-free, single-block KES full image.
    Preserve the record header, main data and every physical page header.
    """
    if not images or len(raw)!=SIZE:
        return None
    ref = struct.Struct("<BBHHHB4IBB")
    for page in (prior,raw):
        if not page:
            continue
        current = page is raw
        start = 40 if page[2]&2 else 24
        for at in range(start,SIZE-24-ref.size+1,8):
            if page[at+17] not in (12,13):
                continue
            fields = ref.unpack_from(page,at+24)
            if fields[:6] != (0,16,0,SIZE,0,4) or fields[-2] != 255:
                continue
            node,block = fields[6:9],fields[9]
            if (node,block) not in images:
                continue
            image,donor = images[node,block]
            total, = struct.unpack_from("<I",page,at)
            if total != 24+ref.size+SIZE+fields[-1]:
                continue
            image_start = at+24+ref.size
            split = SIZE-image_start
            if current:
                offset,chunk = image_start,image[:split]
            else:
                offset = 40 if raw[2]&2 else 24
                if (not raw[2]&1 or struct.unpack_from("<I",raw,16)[0]!=total-(SIZE-at)
                        or offset+SIZE-split > SIZE):
                    continue
                chunk = image[split:]
            if budget[0] <= 0:
                raise WalError("FPI reconstruction budget exhausted")
            budget[0] -= 1
            restored = raw[:offset]+chunk+raw[offset+len(chunk):]
            if hashlib.sha256(restored).hexdigest()==digest:
                return restored,dict(method="heap_fpi",rnode=node,block=block,donor=donor,
                    offset=offset,length=len(chunk),continuation=not current,
                    changed_bytes=sum(a!=b for a,b in zip(raw,restored)))
    return None


def recover(segments, tables, *, xid=0, heap_pages=None, toast_pages=None,
            toast_directory=None, fpi_sources=None):
    images = _snapshot_images(fpi_sources,tables)
    prior = None
    if toast_directory is not None:
        if toast_pages is not None:
            raise ValueError("choose selected TOAST pages or catalog directory")
        tables = _catalog_history(tables,toast_directory)
    body_budget = [4]
    if not 1 <= len(segments) <= 128 or not tables or not 0 <= xid < 1 << 32:
        raise ValueError("missing relations or invalid segment count")
    budget, repairs, paths = [16384], [], []
    automatic = any(item["pages"] == "auto" for item in segments)
    if automatic and (any(i.get("third") or i.get("repair_continuation_crc") or i.get("repair_continuation_crc5") or "repair_crc6_offset" in i for i in segments) or fpi_sources or any(item["pages"] != "auto" or item.get("mirror")
                                        or item.get("repair_body_bit") or item.get("repair_body_burst") for item in segments)):
        raise ValueError("automatic WAL scan requires intact primary segments without repair")
    segments = sorted(segments, key=lambda item: item["name"].upper())
    previous = None
    with tempfile.TemporaryDirectory() as work:
        for item in segments:
            name = item["name"]
            six_offset = item.get("repair_crc6_offset")
            if six_offset not in (None,"auto","scan") and (type(six_offset) is not int or not 40<=six_offset<=SIZE-6):
                raise ValueError("invalid six-byte continuation offset")
            hashes = item["pages"]
            with ExitStack() as stack:
                src = stack.enter_context(open(item["source"],"rb"))
                if automatic:
                    count, remainder = divmod(src.seek(0,2),SIZE)
                    if remainder or not 128 <= count <= 131072:
                        raise ValueError("invalid WAL segment length")
                    src.seek(0)
                    hashes = [None]*count
                if not isinstance(hashes,list) or not 128 <= len(hashes) <= 131072:
                    raise ValueError("invalid WAL page count")
                size = len(hashes)*SIZE
                peer = (stack.enter_context(open(item["mirror"],"rb"))
                        if item.get("mirror") else None)
                third = stack.enter_context(open(item["third"],"rb")) if item.get("third") else None
                out = None
                for index, digest in enumerate(hashes):
                    copies = src.read(SIZE),peer.read(SIZE) if peer else b""
                    extra = third.read(SIZE) if third else None
                    try:
                        if automatic:
                            if len(copies[0]) != SIZE:
                                raise WalError("short WAL page")
                            page, evidence = copies[0], {"copy":0}
                        else:
                            try:
                                page, evidence = recover_page(*copies,digest,budget=budget)
                            except ValueError:
                                if not third or len(extra) != SIZE:
                                    raise
                                # Disjoint tears can defeat every two-copy splice.
                                if hashlib.sha256(extra).hexdigest() == digest:
                                    page,evidence = extra,dict(method="copy",copy=2)
                                elif all(len(c)==SIZE for c in copies):
                                    if any(a!=b and b!=c and a!=c for a,b,c in zip(*copies,extra)):
                                        raise
                                    page = bytes(a if a==b or a==c else b
                                                 for a,b,c in zip(*copies,extra))
                                    if hashlib.sha256(page).hexdigest() != digest:
                                        raise
                                    evidence = dict(method="three_copy_vote")
                                else:
                                    raise
                    except ValueError:
                        restored = _restore_fpi(copies[0],prior,images,digest,budget)
                        if not restored and not index and (item.get("repair_continuation_crc") is True
                                                             or item.get("repair_continuation_crc5") is True or six_offset is not None):
                            restored = _continuation_crc(prior,copies[0],digest,body_budget,
                                                        five=item.get("repair_continuation_crc5") is True,
                                                        six_offset=six_offset)
                        if restored is not None:
                            page,evidence = restored
                        elif (item.get("repair_body_bit") is True or item.get("repair_body_burst") is True
                              ) and index in (0,len(hashes)-1):
                            try:
                                page,evidence = _repair_body(copies[0],digest,24 if index else 40,body_budget,
                                                             burst=item.get("repair_body_burst") is True)
                            except ValueError as error:
                                if index or previous is None or previous[2] != size:
                                    raise
                                try:
                                    page,evidence = _continuation(copies,prior,long_header,digest,budget)
                                except WalError:
                                    raise error from None
                        elif not index and previous is not None and previous[2] == size:
                            page,evidence = _continuation(copies,prior,long_header,digest,budget)
                        else:
                            raise
                    prior = page
                    magic,flags,tli,addr = struct.unpack_from("<HHIQ",page)
                    if magic != 0xd101 or flags & 8:
                        raise WalError("expected KES V9 profile without overwrite continuation")
                    if not index:
                        validate_segment_filename(name,tli,size,addr)
                        long_header = page[24:40]
                        if previous is not None:
                            timeline, expected, length = previous
                            if timeline != tli or length != size or expected != addr:
                                raise WalError(f"discontinuous WAL segment {name}, expected "
                                               f"timeline {timeline} at {expected:X}")
                        previous = tli, addr + size, size
                        if Path(name).name != name:
                            raise ValueError("expected basename")
                        path = Path(work)/name
                        out = stack.enter_context(path.open("xb"))
                        paths.append(path)
                    if evidence.get("copy") != 0:
                        repairs.append(dict(segment=name,page=index,**evidence))
                    out.write(page)
                if src.read(1) or (peer and peer.read(1)) or (third and (len(extra)!=SIZE or third.read(1))):
                    raise ValueError("unaccounted WAL data")
        reader = WalReader(str(paths[0]))
        stats = reader._parse_pages(reader._pages(paths,True,True),verify_records=True,
                                    kes_crc_profile=True)
        if toast_pages is not None:
            tables,verified_toast,toast_ops = _prepare_toast(
                toast_pages,tables,reader.records,xid,budget,work)
        versions = _Versions(heap_pages) if heap_pages is not None else None
        ops,outcome = collect_committed_ops(reader.records,tables,kes=True,xid=xid,
                                            kes_version_sink=versions)
        if (outcome["malformed_xact_lsns"] or outcome["conflicting_xids"]
                or incomplete_redo_xids(ops)):
            raise WalError("incomplete or conflicting transaction history")
        if not ops:
            raise WalError("no matching committed changes")
        result = dict(operations=ops,repairs=repairs,stats=stats,transactions=outcome)
        if automatic:
            result["wal_integrity"] = "record_crc_and_chain"
        result["segment_order"] = [p.name for p in paths]
        result["cross_segment_xids"] = sorted({op["xid"] for op in ops
            if op["lsn"] // size != outcome["commit_lsns"][op["xid"]] // size})
        if toast_pages is not None:
            result.update(toast_pages=verified_toast,toast_operations=toast_ops)
        if heap_pages is not None:
            result["heap_pages"] = _heap_recovery(heap_pages,tables,reader.records,ops,budget,versions)
        for group in ("heap_pages","toast_pages"):
            if group not in result:
                continue
            counts = dict(unchanged=0, fpi=0, delta=0)
            for page in result[group]:
                if not page["repaired"]:
                    counts["unchanged"] += 1
                elif page["repair"]["method"].startswith("wal_"):
                    counts["delta"] += 1
                else:
                    counts["fpi"] += 1
            result[group+"_by_source"] = counts
        return result


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate KES input key")
    return obj


def main(argv=None):
    import argparse
    from .catalog import Column
    from .redo import TableSpec
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec",type=Path)
    parser.add_argument("--xid",type=int,default=0)
    args = parser.parse_args(argv)
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"),object_pairs_hook=_unique)
        tables = {}
        for t in spec["tables"]:
            node = tuple(t["rnode"])
            if len(node) != 3 or node in tables or not t["columns"]:
                raise ValueError("invalid relation or column layout")
            columns = []
            names = set()
            for i, col in enumerate(t["columns"],1):
                if (not isinstance(col,list) or len(col) != 3 or not isinstance(col[0],str)
                        or not col[0] or col[0] in names):
                    raise ValueError("duplicate or invalid KES column")
                names.add(col[0])
                columns.append(Column(*col,i))
            tables[node] = TableSpec(node,t["name"],columns,toast_path=t.get("toast_path"),
                                     toast_oid=t.get("toast_oid",0),toast_node=tuple(t.get("toast_node",())))
        result = recover(spec["segments"],tables,xid=args.xid,heap_pages=spec.get("heap_pages"),
                         toast_pages=spec.get("toast_pages"),toast_directory=spec.get("toast_directory"),
                         fpi_sources=spec.get("fpi_sources"))
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,OSError,KeyError,WalError,struct.error,IndexError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
