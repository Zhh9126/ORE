"""Experimental little-endian UHeap physical record extraction.

Run python -m pgrec.ustore RELATION --directory-offset N --page 0.
Supply the byte offset of the first RowPtr from the producer's page dump.
Optional --td-offset selects 16-byte little-endian (xid, undo pointer) slots.
--undo-image accepts a separately extracted complete prior UHeap tuple.
Supply pointer/XID/block/slot and SHA-256 from the independent UNDO dump.
--undo-chain takes a JSON array of gs_undo_dump_record rows and relation
identifiers. Provide decimal values or 0x-prefixed hex. The target record needs
tuple_hex and tuple_sha256 for its independently extracted full before-image.
--undo-segment reads a packed binary segment using the TD head and blkprev.
Pass --undo-target with the previous tuple digest and continuation header size.
Supports digest-confirmed prefix/suffix delta candidates. No visibility inference.
"""
import argparse
import hashlib
import json
import struct

BLOCK = 8192
HEADER = struct.Struct("<IBBHHB")


_FORMATS = {"int2": "h", "int4": "i", "int8": "q", "oid": "I", "bool": "B"}


def _layout(spec):
    """Parse an explicit non-null physical layout relative to hoff."""
    fields = []
    end = 0
    names = set()
    for item in spec.split(","):
        name, kind, position = item.split(":")
        if not name.isidentifier() or name in names or kind not in _FORMATS:
            raise ValueError("invalid field name, duplicate name or unsupported type")
        offset = int(position)
        codec = struct.Struct("<" + _FORMATS[kind])
        if offset < end or offset + codec.size > BLOCK:
            raise ValueError("fields must be ordered, disjoint and within a block")
        fields.append((name, kind, offset, codec))
        names.add(name)
        end = offset + codec.size
    return fields


def _decode(raw, hoff, fields):
    name, kind, offset, codec = fields[-1]
    if len(raw) != hoff + offset + codec.size:
        raise ValueError("payload length differs from supplied layout")
    values = {}
    for name, kind, offset, codec in fields:
        value, = codec.unpack_from(raw, hoff + offset)
        if kind == "bool":
            if value > 1:
                raise ValueError("invalid boolean in " + name)
            value = bool(value)
        values[name] = value
    return values


def _columns(spec):
    columns = []
    names = set()
    for item in spec.split(","):
        name, kind = item.split(":")
        if not name.isidentifier() or name in names:
            raise ValueError("invalid or duplicate column name")
        if kind not in _FORMATS and kind not in ("text", "varchar", "bytea"):
            raise ValueError("unsupported packed type")
        columns.append((name, kind))
        names.add(name)
    return columns


def _packed(raw, hoff, columns, external=None):
    """Explicit packed profile only. Bitmap immediately follows the fixed header."""
    from .types import DecodeError, decompress_varlena, varlena_read

    if HEADER.unpack_from(raw)[4] != len(columns):
        raise ValueError("expected plain column count in flags2")
    bitmap = raw[HEADER.size:hoff]
    if bitmap and len(bitmap) != (len(columns) + 7) // 8:
        raise ValueError("unexpected bitmap size or extended header")
    values = {}
    pos = hoff
    remaining = 16 << 20
    for i, (name, kind) in enumerate(columns):
        if bitmap and not bitmap[i // 8] & (1 << (i % 8)):
            values[name] = None
            continue
        if kind in _FORMATS:
            codec = struct.Struct("<" + _FORMATS[kind])
            if pos + codec.size > len(raw):
                raise ValueError("truncated fixed field " + name)
            value, = codec.unpack_from(raw, pos)
            if kind == "bool":
                if value > 1:
                    raise ValueError("invalid boolean in " + name)
                value = bool(value)
            pos += codec.size
        else:
            if pos >= len(raw):
                raise ValueError("missing datum " + name)
            first = raw[pos]
            try:
                if first == 1:
                    if external is None or pos+18 > len(raw) or raw[pos+1] != 18:
                        raise ValueError("external datum " + name)
                    body = external(name,*struct.unpack_from("<IIII",raw,pos+2))
                    consumed = 18
                elif first & 3 == 2:
                    # Never use the permissive raw fallback for compressed bytes.
                    consumed = int.from_bytes(raw[pos:pos+4],"little") >> 2
                    if consumed < 9 or pos+consumed > len(raw):
                        raise DecodeError("invalid inline compressed length")
                    body = decompress_varlena(raw[pos+4:pos+consumed],limit=remaining)
                    remaining -= len(body)
                else:
                    body, consumed = varlena_read(raw, pos)
            except DecodeError as exc:
                raise ValueError(f"{name}: {exc}") from exc
            value = body.hex() if kind == "bytea" else body.decode("utf-8")
            pos += consumed
        values[name] = value
    if pos != len(raw):
        raise ValueError("unconsumed bytes after packed columns")
    return values


def _td_links(page, offset, count, rows, base, block):
    """Physical pointers only. Reused TD slots may refer to another transaction."""
    linked = {}
    for row in rows:
        td = row["td_id"]
        if not td:
            row["td_link"] = "no_slot"
            continue
        linked.setdefault(td, []).append(row)
    descriptors = []
    for td, members in sorted(linked.items()):
        pos = offset + (td - 1) * 16
        xid, undo = struct.unpack_from("<QQ", page, pos)
        descriptors.append(dict(td_id=td, file_offset=block * BLOCK + pos,
                                xid=xid, undo_pointer_hex=f"{undo:016x}",
                                raw_hex=page[pos:pos+16].hex(),
                                slots=[r["slot"] for r in members]))
        for row in members:
            short = row["short_xid"]
            if xid < 3 or short < 3 or base + short >= 1 << 64:
                row["td_link"] = "unresolved_xid"
            elif base + short != xid:
                row["td_link"] = "xid_mismatch"
            elif undo in (0, (1 << 64) - 1):
                row["td_link"] = "missing_pointer"
            else:
                row["td_link"] = "candidate"
                row["undo_candidate_hex"] = f"{undo:016x}"
    return descriptors


def extract(page, directory_offset, block=0, slot=None, sha256=None, layout=None, packed=None,
            *, td_offset=None):
    """Return normal physical tuples and rejected slots for one relation block."""
    if len(page) != BLOCK or block < 0:
        raise ValueError("expected a complete 8 KiB block and nonnegative block number")
    if packed is not None and layout is not None:
        raise ValueError("choose one physical layout")
    columns = _columns(packed) if packed is not None else None
    fields = _layout(layout) if layout is not None else None
    digest = hashlib.sha256(page).hexdigest()
    if sha256 is not None and digest != sha256.lower():
        raise ValueError("page digest mismatch")
    lower, upper, special, version, _, count = struct.unpack_from("<6H", page, 12)
    if (version & 0xff00 != BLOCK or not 2 <= count <= 128 or
            not 52 + 16 * count <= directory_offset <= lower <= upper <= special <= BLOCK
            or directory_offset % 4 or lower % 4):
        raise ValueError("inconsistent UHeap geometry or TD count")
    if td_offset is not None and (type(td_offset) is not int or td_offset < 52
                                  or td_offset % 4 or td_offset + count * 16 > directory_offset):
        raise ValueError("invalid TD array bounds")
    size = (lower - directory_offset) // 4
    if slot is not None and not 1 <= slot <= size:
        raise ValueError("slot outside directory")
    base, multi = struct.unpack_from("<QQ", page, 32)
    errors = {}
    spans = []
    for index in range(1, size + 1):
        pos = directory_offset + 4 * (index - 1)
        word, = struct.unpack_from("<I", page, pos)
        offset, state, length = word & 32767, (word >> 15) & 3, word >> 17
        if state != 1:
            if word or slot == index:
                errors[index] = f"non-normal RowPtr state {state}"
        elif length < HEADER.size or offset < upper or offset + length > special:
            errors[index] = "invalid tuple extent"
        else:
            spans.append((offset, offset + length, index))

    # Check all pointers before filtering, including aliases of the requested row.
    farthest = owner = 0
    for start, end, index in sorted(spans):
        if start < farthest:
            errors[index] = errors[owner] = "overlapping tuple extents"
        if end > farthest:
            farthest, owner = end, index

    rows = []
    for start, end, index in spans:
        if index in errors or (slot is not None and index != slot):
            continue
        raw = page[start:end]
        xid, td, locker, flags, flags2, hoff = HEADER.unpack_from(raw)
        if td > count or not HEADER.size <= hoff <= len(raw):
            errors[index] = "invalid TD reference or header length"
            continue
        rows.append(dict(slot=index, file_offset=block * BLOCK + start,
                         length=len(raw), short_xid=xid, td_id=td,
                         locker_byte=locker, flags=flags, flags2=flags2,
                         hoff=hoff, payload_hex=raw[hoff:].hex(), tuple_hex=raw.hex(),
                         tuple_sha256=hashlib.sha256(raw).hexdigest()))
        if fields or columns:
            try:
                rows[-1]["physical_values"] = (
                    _packed(raw, hoff, columns) if columns else _decode(raw, hoff, fields))
            except ValueError as exc:
                rows[-1]["decode_error"] = str(exc)
    report = dict(packed=packed, layout=layout, block=block, page_sha256=digest, page_version=version,
                td_count=count, xid_base=base, multi_base=multi,
                directory_offset=directory_offset, slot_count=size,
                visibility="unknown", rows=rows,
                rejected=[dict(slot=i, reason=reason) for i, reason in sorted(errors.items())
                          if slot is None or i == slot])
    if td_offset is not None:
        report["td_offset"] = td_offset
        report["td_entries"] = _td_links(page, td_offset, count, rows, base, block)
    return report


def recover_before_image(report, raw, *, pointer, xid, block, slot, sha256):
    """Join one full tuple image to a TD candidate, retaining physical evidence.

    The caller supplies record metadata from a decoded UNDO dump. Never
    substitute a prior image for the current row or infer a commit outcome.
    """
    if block != report["block"] or not 0 < pointer < (1 << 64)-1:
        raise ValueError("wrong UNDO block or pointer")
    row = next((r for r in report["rows"] if r["slot"] == slot), None)
    if not row or row.get("undo_candidate_hex") != f"{pointer:016x}" or (
            report["xid_base"] + row["short_xid"] != xid):
        raise ValueError("UNDO record does not match TD, XID and slot")
    if not HEADER.size <= len(raw) <= BLOCK or hashlib.sha256(raw).hexdigest() != sha256.lower():
        raise ValueError("invalid UNDO tuple length or digest")
    short, td, locker, flags, flags2, hoff = HEADER.unpack_from(raw)
    if not HEADER.size <= hoff <= len(raw) or td > report["td_count"]:
        raise ValueError("invalid previous tuple header")
    prior = dict(block=block, slot=slot, undo_pointer_hex=f"{pointer:016x}",
                 undo_xid=xid, short_xid=short, td_id=td, locker_byte=locker,
                 flags=flags, flags2=flags2, hoff=hoff, tuple_hex=raw.hex(),
                 tuple_sha256=sha256.lower(), payload_hex=raw[hoff:].hex(),
                 visibility="unknown", source="external_full_tuple")
    if report["packed"]:
        prior["physical_values"] = _packed(raw, hoff, _columns(report["packed"]))
    elif report["layout"]:
        prior["physical_values"] = _decode(raw, hoff, _layout(report["layout"]))
    return prior


def recover_from_chain(report, records, *, slot, reloid, relfilenode):
    """Follow same-block undo links past intervening changes to other rows.

    The TD identifies the latest change, not necessarily the requested row.
    Never walk into a different transaction or skip a matching slot whose
    payload is missing. This finds a physical candidate, not a visible row.
    """
    if not isinstance(records, list) or not 1 <= len(records) <= 4096:
        raise ValueError("expected 1..4096 UNDO dump records")

    def number(item, key, bits=64):
        value = item.get(key) if isinstance(item, dict) else None
        if isinstance(value, str) and 0 < len(value) <= 22:
            value = int(value, 16 if value.lower().startswith("0x") else 10)
        if type(value) is not int or not 0 <= value < 1 << bits:
            raise ValueError("invalid UNDO " + key)
        return value

    if not (0 < reloid < 1 << 32 and 0 < relfilenode < 1 << 32):
        raise ValueError("invalid relation identity")
    index = {}
    for item in records:
        ptr = number(item, "undoptr")
        if not ptr or ptr == (1 << 64)-1 or ptr in index:
            raise ValueError("invalid or duplicate UNDO pointer")
        index[ptr] = item
    row = next((r for r in report["rows"] if r["slot"] == slot), None)
    if not row or row.get("td_link") != "candidate":
        raise ValueError("no matching TD candidate")
    head = ptr = int(row["undo_candidate_hex"],16)
    xid = report["xid_base"] + row["short_xid"]
    seen, path = set(), []
    while ptr:
        if ptr in seen or ptr not in index:
            raise ValueError("cyclic or incomplete UNDO chain")
        seen.add(ptr)
        path.append(f"{ptr:016x}")
        item = index[ptr]
        if (number(item, "xactid") != xid or number(item, "blockno",32) != report["block"]
                or number(item, "reloid",32) != reloid
                or number(item, "relfilenode",32) != relfilenode):
            raise ValueError("foreign UNDO transaction, relation or block")
        offset = number(item,"uoffset",16)
        if not 1 <= offset <= report["slot_count"]:
            raise ValueError("invalid UNDO slot")
        if offset == slot:
            encoded, digest = item.get("tuple_hex"), item.get("tuple_sha256")
            if (not isinstance(encoded,str) or len(encoded) > BLOCK*2
                    or not isinstance(digest,str)):
                raise ValueError("missing complete UNDO tuple evidence")
            prior = recover_before_image(report, bytes.fromhex(encoded), pointer=head, xid=xid,
                                         block=report["block"], slot=slot, sha256=digest)
            prior.update(td_head_hex=path[0], undo_pointer_hex=path[-1], undo_path=path,
                         reloid=reloid, relfilenode=relfilenode)
            return prior
        ptr = number(item, "blkprev")
    raise ValueError("UNDO chain contains no matching slot")


def discover_offsets(page,block,slot,sha256,layout=None,packed=None):
    """Find an adjacent TD array / RowPtr directory without naming a build."""
    if (not sha256 or len(page)!=BLOCK or hashlib.sha256(page).hexdigest()!=sha256.lower()
            or type(slot) is not int or slot<=0):
        raise ValueError("verified page and positive slot required for discovery")
    lower,upper,special,version,_,count = struct.unpack_from("<6H",page,12)
    if not (2<=count<=128 and lower<=upper<=special<=BLOCK and lower%4==0):
        raise ValueError("invalid UHeap boundaries")
    base, = struct.unpack_from("<Q",page,32)
    found = None
    trials = 0
    for directory in range(52+16*count,lower-4*slot+1,4):
        word, = struct.unpack_from("<I",page,directory+4*(slot-1))
        pos,size = word & 32767,word>>17
        if (word>>15)&3 != 1 or size<HEADER.size or not upper<=pos<=special-size:
            continue
        short,td = struct.unpack_from("<IB",page,pos)
        if short<3 or not 1<=td<=count:
            continue
        start = directory-16*count
        xid,ptr = struct.unpack_from("<QQ",page,start+16*(td-1))
        if xid!=short+base or ptr in (0,(1<<64)-1):
            continue
        trials += 1
        if trials>32:
            raise ValueError("UHeap layout candidate limit exceeded")
        try:
            report = extract(page,directory,block,slot,sha256,layout,packed,td_offset=start)
        except ValueError:
            continue
        if report["rejected"] or len(report["rows"])!=1:
            continue
        row = report["rows"][0]
        if row.get("td_link")!="candidate" or "decode_error" in row:
            continue
        if found is not None:
            raise ValueError("ambiguous UHeap directory and TD array")
        found = report
    if found is None:
        raise ValueError("no matching adjacent UHeap directory and TD array")
    found["offset_source"] = "adjacent_td_candidate"
    return found



def _visibility_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate visibility evidence key")
    return result


def classify_history_visibility(version, *, xid_base, transactions,
                                snapshot_csn, own_xid=None):
    """Classify one reconstructed UHeap version using independent CSN evidence.

    short_xid identifies the version creator and undo_xid the transaction that
    replaced it. Outcomes/CSNs must come from an independently captured,
    build-matched transaction-status source. Missing status is UNKNOWN.
    """
    if (not isinstance(version, dict) or type(xid_base) is not int
            or not 0 <= xid_base < 1 << 64
            or type(snapshot_csn) is not int or not 0 <= snapshot_csn < 1 << 64
            or (own_xid is not None and
                (type(own_xid) is not int or not 0 <= own_xid < 1 << 64))
            or not isinstance(transactions, dict) or len(transactions) > 65536):
        raise ValueError("invalid Ustore visibility evidence")
    short = version.get("short_xid")
    modifier = version.get("undo_xid")
    if (type(short) is not int or not 3 <= short < 1 << 32
            or type(modifier) is not int or not 0 <= modifier < 1 << 64):
        raise ValueError("version lacks creator or replacing transaction identity")
    # Normalize transaction identities before lookup. JSON objects can
    # contain both "123" and 123 when constructed by Python callers; choosing
    # one silently would make visibility depend on key representation.
    normalized = {}
    for key, item in transactions.items():
        if type(key) is int:
            xid = key
        elif isinstance(key, str) and key.isascii() and key.isdecimal() and (
                key == "0" or not key.startswith("0")):
            xid = int(key)
        else:
            raise ValueError("invalid transaction identity in visibility evidence")
        if not 0 <= xid < 1 << 64 or xid in normalized:
            raise ValueError("duplicate or out-of-range transaction identity")
        if not isinstance(item, dict):
            raise ValueError("invalid transaction status evidence")
        normalized[xid] = item

    creator = xid_base + short
    if creator >= 1 << 64:
        raise ValueError("creator XID overflow")

    def committed_before(xid):
        if xid == own_xid:
            return True
        item = normalized.get(xid)
        if not isinstance(item, dict):
            return None
        status = item.get("status")
        if status in ("aborted", "in_progress", "prepared"):
            return False
        if status != "committed":
            raise ValueError("unknown transaction status value")
        csn = item.get("csn")
        if type(csn) is not int or not 0 <= csn < 1 << 64:
            raise ValueError("committed transaction lacks a valid CSN")
        return csn <= snapshot_csn

    creator_visible = committed_before(creator)
    replaced_before_snapshot = committed_before(modifier)
    if creator_visible is None or replaced_before_snapshot is None:
        verdict = "unknown"
    else:
        verdict = "visible" if creator_visible and not replaced_before_snapshot else "invisible"
    return dict(visibility=verdict, creator_xid=creator, replacing_xid=modifier,
                snapshot_csn=snapshot_csn, creator_committed_before_snapshot=creator_visible,
                replacement_committed_before_snapshot=replaced_before_snapshot)


def _external_history(report, packed, bindings):
    """Explicit 18-byte pointer profile. Bind every external field to an
    independent value digest and the exact historical tuple, never just OID.
    """
    from .recover import ToastStore
    from .types import DecodeError
    from pathlib import Path
    prior = report.get("before_image")
    if not prior or not packed or len(bindings) > 64:
        raise ValueError("expected packed UNDO history and up to 64 TOAST bindings")
    entries,stores = {},{}
    versions = [prior,*prior.get("older_versions",[])]
    positions = {"@"+str(i):v["tuple_sha256"] for i,v in enumerate(versions)}
    for oid,path,sha,name,digest in bindings:
        if sha.startswith("@"):
            if sha not in positions:
                raise ValueError("invalid historical tuple position")
            sha = positions[sha]
        oid = None if oid == "auto" else int(oid)
        key = sha,name
        if key in entries or (oid is not None and not 0 < oid < 1 << 32):
            raise ValueError("duplicate or invalid UNDO TOAST binding")
        entries[key] = oid,path,digest
    budget = 32 << 20
    directories = {}
    search_budget = 128 << 20
    columns = _columns(packed)
    used = set()
    for version in [prior,*prior.get("older_versions",[])]:
        def fetch(name,raw_size,stored,value_id,relation):
            nonlocal budget,search_budget
            key = version["tuple_sha256"],name
            if not value_id or not relation or key not in entries or entries[key][0] not in (None,relation):
                raise ValueError("unbound UNDO TOAST pointer")
            _,path,digest = entries[key]
            oid = relation
            if raw_size < 5 or raw_size-4 > budget:
                raise ValueError("UNDO TOAST expansion limit")
            budget -= raw_size-4
            root = Path(path)
            if digest == "unique" and not root.is_dir():
                raise ValueError("unique TOAST search requires a directory")
            if root.is_dir():
                if root not in directories:
                    files = set()
                    for candidate in root.iterdir():
                        base,sep,suffix = candidate.name.partition(".")
                        if not base.isascii() or not base.isdecimal():
                            continue
                        if sep and (not suffix.isascii() or not suffix.isdecimal()
                                    or suffix.startswith("0") or len(suffix)>10):
                            continue
                        relation_path = root/base
                        if candidate.is_symlink() or not candidate.is_file() or relation_path.is_symlink():
                            continue
                        if relation_path.exists() and not relation_path.is_file():
                            continue
                        # ToastStore indexes numbered segments even if the
                        # first file is gone. Never mix different base names.
                        files.add(relation_path)
                        if len(files) > 64:
                            raise ValueError("too many candidate TOAST relations")
                    directories[root] = sorted(files)
                candidates = directories[root]
            else:
                candidates = [root]
            match = None
            for candidate in candidates:
                if (oid,candidate) not in stores:
                    stores[oid,candidate] = ToastStore(candidate,oid)
                store = stores[oid,candidate]
                if value_id not in store.chunks:
                    continue
                search_budget -= raw_size-4
                if search_budget < 0:
                    raise ValueError("UNDO TOAST search limit")
                try:
                    payload = store.fetch(raw_size,stored,value_id,relation)
                except DecodeError:
                    continue
                if digest != "unique" and hashlib.sha256(payload).hexdigest() != digest:
                    continue
                if match is not None:
                    raise ValueError("ambiguous UNDO TOAST snapshots")
                match = candidate,payload
            if match is None:
                raise ValueError("no matching UNDO TOAST value")
            source,body = match
            if digest == "unique":
                report["unverified_external_values"] = True
            used.add(key)
            version.setdefault("external_fields",{})[name] = dict(
                relation=oid,value_id=value_id,sha256=hashlib.sha256(body).hexdigest(),length=len(body),
                independently_verified=digest != "unique",
                source_file=source.name,segments=sorted({
                    Path(part[0]).name for part in stores[oid,source].chunks[value_id].values()}))
            return body
        version["physical_values"] = _packed(bytes.fromhex(version["tuple_hex"]),
                                              version["hoff"],columns,fetch)
    if used != entries.keys():
        raise ValueError("unused UNDO TOAST binding")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("relation")
    offsets = parser.add_mutually_exclusive_group(required=True)
    offsets.add_argument("--directory-offset",type=int)
    offsets.add_argument("--discover-offsets",action="store_true",
                         help="infer adjacent TD array and row directory with --slot and --sha256")
    parser.add_argument("--td-offset", type=int, help="Verified byte offset of first <uint64 xid, uint64 undo> descriptor")
    parser.add_argument("--page", type=int, default=0)
    parser.add_argument("--slot", type=int)
    parser.add_argument("--sha256", help="expected digest of this block")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--packed", help="Explicit unaligned profile, e.g. id:int4,label:text. "
                       "Header extension must be absent or exactly one presence bitmap "
                       "(LSB first, 1=present). Inline UTF-8 text/varchar and bytea (hex).")
    group.add_argument("--layout", help="Known fixed non-null fields only, e.g. "
                        "id:int4:0,active:bool:4. Byte offsets from payload start. "
                        "Types: int2,int4,int8,oid,bool. No null bitmap interpretation.")
    undo = parser.add_mutually_exclusive_group()
    undo.add_argument("--undo-chain", nargs=3, metavar=("JSON","RELOID","RELFILENODE"))
    undo.add_argument("--undo-image", nargs=6,
                        metavar=("FILE","PTR_HEX","XID","BLOCK","SLOT","SHA256"))
    undo.add_argument("--undo-segment", action="append", nargs=3,
                      metavar=("ZONE","FIRST_PAGE","FILE"))
    parser.add_argument("--undo-follow-td",action="store_true",
                        help="follow prior transaction descriptors with --sha256 and --undo-older")
    parser.add_argument("--undo-older",action="append",default=[],metavar="SHA256",
                        help="additional prior tuple digest, newest to oldest, same transaction by default")
    parser.add_argument("--undo-target", nargs=4,
                        metavar=("RELOID","RELFILENODE","SHA256","PAGE_HEADER_OR_AUTO"))
    parser.add_argument("--undo-toast",action="append",nargs=5,
                        metavar=("OID","RELATION","TUPLE_SHA256","COLUMN","VALUE_SHA256"),
                        help="OID auto reads the pointer; @0 selects the newest verified prior tuple, @1 the next older")
    parser.add_argument("--visibility-json",
                        help="independent transaction status/CSN evidence JSON for recovered UNDO history")
    args = parser.parse_args(argv)
    if args.discover_offsets and args.td_offset is not None:
        parser.error("discovery cannot override a supplied TD offset")
    if args.undo_follow_td and not (args.sha256 and args.undo_older and
                                    (args.discover_offsets or args.td_offset is not None)):
        parser.error("--undo-follow-td requires --sha256, --td-offset and --undo-older")
    if args.undo_older and not args.undo_segment:
        parser.error("--undo-older requires --undo-segment")
    if bool(args.undo_segment) != bool(args.undo_target):
        parser.error("--undo-segment and --undo-target must be used together")
    try:
        with open(args.relation, "rb") as source:
            source.seek(args.page * BLOCK)
            page = source.read(BLOCK)
        if args.discover_offsets:
            report = discover_offsets(page,args.page,args.slot,args.sha256,args.layout,args.packed)
        else:
            report = extract(page,args.directory_offset,args.page,args.slot,args.sha256,
                             args.layout,args.packed,td_offset=args.td_offset)
        if args.undo_toast:
            if not args.packed:
                raise ValueError("--undo-toast requires --packed")
            # Decode historical rows after the complete chain is verified.
            report["packed"] = None
        if args.undo_segment:
            from contextlib import ExitStack
            from .undo_segment import from_segments
            oid,node,digest,header = args.undo_target
            if header != "auto":
                header = [int(n) for n in header.split(",")] if "," in header else int(header)
            if len(args.undo_segment) > 128:
                raise ValueError("too many UNDO segments")
            with ExitStack() as stack:
                segments = [(int(zone),int(first),stack.enter_context(open(path,"rb")))
                            for zone,first,path in args.undo_segment]
                report["before_image"] = from_segments(
                    report, segments, slot=args.slot, reloid=int(oid), relfilenode=int(node),
                    sha256=digest, page_header=header, older=args.undo_older,
                    td_page=page if args.undo_follow_td else None)
        if args.undo_chain:
            path, oid, node = args.undo_chain
            with open(path,"rb") as stream:
                raw = stream.read((16 << 20)+1)
            if len(raw) > 16 << 20:
                raise ValueError("UNDO dump exceeds 16 MiB")
            report["before_image"] = recover_from_chain(
                report,json.loads(raw),slot=args.slot,reloid=int(oid),relfilenode=int(node))
        if args.undo_image:
            path, pointer, xid, block, slot, digest = args.undo_image
            with open(path, "rb") as image:
                report["before_image"] = recover_before_image(
                    report, image.read(BLOCK+1), pointer=int(pointer,16), xid=int(xid),
                    block=int(block), slot=int(slot), sha256=digest)
        if args.undo_toast:
            report["packed"] = args.packed
            _external_history(report,args.packed,args.undo_toast)
        if args.visibility_json:
            if "before_image" not in report:
                raise ValueError("--visibility-json requires a recovered UNDO before image")
            with open(args.visibility_json, encoding="utf-8") as stream:
                evidence = json.load(stream, object_pairs_hook=_visibility_object)
            if not isinstance(evidence, dict) or set(evidence) - {"snapshot_csn","own_xid","transactions"}:
                raise ValueError("invalid visibility evidence document")
            versions = [report["before_image"], *report["before_image"].get("older_versions", [])]
            for version in versions:
                version["visibility_evidence"] = classify_history_visibility(
                    version, xid_base=report["xid_base"],
                    transactions=evidence.get("transactions"),
                    snapshot_csn=evidence.get("snapshot_csn"), own_xid=evidence.get("own_xid"))
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(bool(report["rejected"]) or any("decode_error" in r for r in report["rows"]))


if __name__ == "__main__":
    raise SystemExit(main())
