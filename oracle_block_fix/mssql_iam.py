"""SQL Server DBCC reports and fixed-layout, uncompressed raw IAM candidates."""
import hashlib
import struct
import re

PAGE = 8192
EXTENT_PAGES = 8
IAM_INTERVAL_PAGES = 4 * 1024 * 1024 * 1024 // PAGE


def _address(value, label):
    match = re.fullmatch(r"\s*\((\d{1,5}):(\d{1,10})\)\s*", value)
    if not match:
        raise ValueError("invalid " + label + " address")
    file_id, page_id = map(int, match.groups())
    if (file_id, page_id) == (0, 0):
        return 0, 0
    if not 1 <= file_id <= 32767 or not 0 <= page_id < 0xffffffff:
        raise ValueError("out-of-range " + label + " address")
    return file_id, page_id


def parse_iam_page(text, *, allocation_unit_id, object_id, index_id):
    """Parse one DBCC PAGE(...,3) IAM report into page ownership evidence."""
    if not isinstance(text, str) or not 1 <= len(text) <= 2 << 20:
        raise ValueError("invalid IAM report size")
    for name, value in (("allocation unit", allocation_unit_id),
                        ("object", object_id), ("index", index_id)):
        if type(value) is not int or not 0 <= value < 1 << (63 if name == "allocation unit" else 32):
            raise ValueError("invalid " + name + " identity")

    def one(pattern, label, flags=re.I):
        matches = re.findall(pattern, text, flags)
        if len(matches) != 1:
            raise ValueError("missing or ambiguous IAM " + label)
        return matches[0]

    page = _address(one(r"m_pageId\s*=\s*(\(\s*\d+\s*:\s*\d+\s*\))",
                        "page identity"), "IAM page")
    page_type = int(one(r"m_type\s*=\s*(\d+)", "page type"))
    if page_type != 10:
        raise ValueError("page is not IAM type 10")
    page_object = int(one(r"m_objId\s*=\s*(\d+)", "page object id"))
    page_index = int(one(r"m_indexId\s*=\s*(\d+)", "page index id"))
    if (page_object, page_index) != (object_id, index_id):
        raise ValueError("IAM page object or index identity mismatch")
    seq = int(one(r"sequenceNumber\s*=\s*(\d+)", "sequence"))
    status_values = re.findall(r"status\s*=\s*(0x[0-9a-f]+|\d+)", text, re.I)
    if len(status_values) != 1:
        raise ValueError("missing or ambiguous IAM status")
    status = int(status_values[0], 0)
    start_text = one(r"start_pg\s*=\s*(\(\s*\d+\s*:\s*\d+\s*\))",
                     "range start")
    start_file, start_page = _address(start_text, "IAM range start")
    if start_file == 0 or start_page % EXTENT_PAGES:
        raise ValueError("IAM range start is null or not extent aligned")
    if seq > 65535:
        raise ValueError("IAM sequence exceeds bound")

    prev_match = re.findall(r"m_prevPage\s*=\s*(\(\s*\d+\s*:\s*\d+\s*\))", text, re.I)
    next_match = re.findall(r"m_nextPage\s*=\s*(\(\s*\d+\s*:\s*\d+\s*\))", text, re.I)
    if len(prev_match) != 1 or len(next_match) != 1:
        raise ValueError("missing or ambiguous IAM chain links")
    prev = _address(prev_match[0], "IAM previous")
    nxt = _address(next_match[0], "IAM next")

    singles_section = re.search(
        r"IAM:\s*Single Page Allocations.*?(?=IAM:\s*Extent Alloc Status|$)",
        text, re.I | re.S)
    if not singles_section:
        raise ValueError("missing IAM single-page allocation section")
    singles = {}
    for slot, addr in re.findall(
            r"Slot\s+(\d+)\s*=\s*(\(\s*\d+\s*:\s*\d+\s*\))",
            singles_section.group(0), re.I):
        slot = int(slot)
        address = _address(addr, "single-page allocation")
        if slot in singles or slot >= 8:
            raise ValueError("duplicate or out-of-range IAM single-page slot")
        if address != (0, 0):
            if address in singles.values():
                raise ValueError("duplicate IAM single-page allocation")
            singles[slot] = address

    ranges = []
    pattern = (r"\(\s*(\d+)\s*:\s*(\d+)\s*\)\s*-\s*"
               r"\(\s*(\d+)\s*:\s*(\d+)\s*\)\s*=\s*(ALLOCATED|NOT ALLOCATED)")
    for f1, p1, f2, p2, state in re.findall(pattern, text, re.I):
        f1, p1, f2, p2 = int(f1), int(p1), int(f2), int(p2)
        if not (1 <= f1 <= 32767 and f1 == f2 and 0 <= p1 < p2 < 0xffffffff):
            raise ValueError("invalid IAM extent range")
        if p1 % EXTENT_PAGES or p2 % EXTENT_PAGES or (p2-p1) % EXTENT_PAGES:
            raise ValueError("IAM extent range is not extent aligned")
        if (p2 > IAM_INTERVAL_PAGES or
                (f1 == start_file and
                 (p1 < start_page or p2 > start_page + IAM_INTERVAL_PAGES))):
            raise ValueError("IAM extent range exceeds its mapped interval")
        ranges.append((f1, p1, p2, state.upper() == "ALLOCATED"))
    if not ranges or len(ranges) > 65536:
        raise ValueError("missing or excessive IAM extent ranges")
    ranges.sort()
    for left, right in zip(ranges, ranges[1:]):
        if left[0] == right[0] and left[2] > right[1]:
            raise ValueError("overlapping IAM extent ranges")

    allocated_extents = [
        (file_id, page_id)
        for file_id, first, end, used in ranges if used
        for page_id in range(first, end, EXTENT_PAGES)
    ]
    allocated_pages = list(singles.values())
    if len(set(allocated_extents)) != len(allocated_extents):
        raise ValueError("duplicate IAM extent allocation")
    if len(set(allocated_pages)) != len(allocated_pages):
        raise ValueError("duplicate IAM single-page allocation")
    occupied_pages = {(file_id, page_id + offset)
                      for file_id, page_id in allocated_extents
                      for offset in range(EXTENT_PAGES)}
    if occupied_pages.intersection(allocated_pages):
        raise ValueError("IAM single-page and extent allocation overlap")
    return dict(page=page, page_type=page_type, sequence=seq, status=status,
                start=(start_file, start_page), previous=prev, next=nxt,
                allocation_unit_id=allocation_unit_id, object_id=object_id,
                index_id=index_id, single_pages=[dict(slot=k, file=v[0], page=v[1])
                    for k, v in sorted(singles.items())],
                extents=[dict(file=f, start=s, end=e, allocated=a)
                         for f, s, e, a in ranges],
                allocated_extents=[dict(file=f, start=p, pages=EXTENT_PAGES)
                                   for f, p in allocated_extents],
                allocated_pages=[dict(file=f, page=p, source="iam_single")
                                 for f, p in sorted(allocated_pages)])

def owner_for_page(mapping, file_id, page_id):
    """Return the IAM allocation-unit owner for one file/page, or None."""
    if (type(file_id) is not int or not 1 <= file_id <= 32767
            or type(page_id) is not int or not 0 <= page_id < 0xffffffff):
        raise ValueError("invalid candidate page address")
    if "intervals" in mapping:
        if (file_id,page_id) in mapping["singles"] or _extent_owned(mapping,file_id,page_id):
            return mapping["allocation_unit_id"]
        return None
    matches = []
    for extent in mapping.get("extents", ()):
        if extent["file"] == file_id and extent["start"] <= page_id < extent["start"] + 8:
            matches.append(extent["allocation_unit_id"])
    for single in mapping.get("single_pages", ()):
        if single["file"] == file_id and single["page"] == page_id:
            matches.append(single["allocation_unit_id"])
    if len(set(matches)) > 1:
        raise ValueError("conflicting IAM page ownership")
    return matches[0] if matches else None


def map_iam_chain(reports, *, allocation_unit_id, object_id, index_id):
    """Validate an ordered IAM chain and return its non-conflicting page map."""
    if not isinstance(reports, list) or not 1 <= len(reports) <= 128:
        raise ValueError("expected 1..128 IAM chain reports")
    pages = [parse_iam_page(item, allocation_unit_id=allocation_unit_id,
                            object_id=object_id, index_id=index_id)
             for item in reports]
    pages.sort(key=lambda item: item["sequence"])
    if len({item["page"] for item in pages}) != len(pages):
        raise ValueError("duplicate IAM page in chain")
    if [item["sequence"] for item in pages] != list(range(len(pages))):
        raise ValueError("incomplete or duplicate IAM chain sequence")
    for index, item in enumerate(pages):
        expected_prev = pages[index-1]["page"] if index else (0, 0)
        expected_next = pages[index+1]["page"] if index+1 < len(pages) else (0, 0)
        if item["previous"] != expected_prev or item["next"] != expected_next:
            raise ValueError("non-reciprocal or incomplete IAM chain")
    extent_owners, single_owners, occupied = {}, {}, {}
    for item in pages:
        owner = item["allocation_unit_id"]
        for entry in item["allocated_extents"]:
            key = (entry["file"], entry["start"])
            if key in extent_owners or key in single_owners:
                raise ValueError("duplicate extent ownership in IAM chain")
            span = {(entry["file"], entry["start"] + offset)
                    for offset in range(EXTENT_PAGES)}
            if any(page in occupied for page in span):
                raise ValueError("overlapping IAM extent ownership in chain")
            extent_owners[key] = owner
            for page in span:
                occupied[page] = owner
        for entry in item["allocated_pages"]:
            key = (entry["file"], entry["page"])
            if key in single_owners or key in occupied:
                raise ValueError("duplicate or overlapping page ownership in IAM chain")
            single_owners[key] = owner
            occupied[key] = owner
    return dict(allocation_unit_id=allocation_unit_id, object_id=object_id,
                index_id=index_id, iam_pages=[p["page"] for p in pages],
                extents=[dict(file=f, start=p, pages=8, allocation_unit_id=au)
                         for (f, p), au in sorted(extent_owners.items())],
                single_pages=[dict(file=f, page=p, allocation_unit_id=au)
                              for (f, p), au in sorted(single_owners.items())])


def _unit(raw):
    return (struct.unpack_from("<H", raw, 6)[0] << 48 |
            struct.unpack_from("<I", raw, 24)[0] << 16)


def parse_raw_iam(raw, address):
    """Decode only the fixed two-record IAM profile. Keep bitmap compressed."""
    if len(raw) != PAGE or raw[:2] != b"\x01\x0a":
        raise ValueError("invalid raw IAM page")
    def ptr(offset):
        page, fid = struct.unpack_from("<IH", raw, offset)
        if fid > 32767 or (not fid and page) or page == 0xffffffff:
            raise ValueError("invalid IAM pointer")
        return fid, page

    # Slot numbers identify records, physical offsets need not be canonical.
    bitmap, header = struct.unpack_from("<HH",raw,PAGE-4)
    end = struct.unpack_from("<H",raw,30)[0]
    if (ptr(32) != address or struct.unpack_from("<H", raw, 22)[0] != 2
            or min(header,bitmap) < 96 or end > PAGE-4
            or max(header+94,bitmap+7992) != end
            or not (header+94 <= bitmap or bitmap+7992 <= header)):
        raise ValueError("unsupported IAM slots or physical address")
    fid, start = ptr(header+40)
    if not fid or start % 511232:
        raise ValueError("invalid IAM interval")
    singles = [ptr(header+46+6*i) for i in range(8) if ptr(header+46+6*i) != (0,0)]
    if len(set(singles)) != len(singles):
        raise ValueError("duplicate IAM single page")
    return dict(page=address, previous=ptr(8), next=ptr(16), unit=_unit(raw),
                singles=singles, interval=(fid,start), slots=(header,bitmap),
                bitmap=raw[bitmap+4:bitmap+7992])


def _infer_slots(raw,address):
    """Infer only erased coordinates, preserving all surviving offsets."""
    bitmap,header = struct.unpack_from("<HH",raw,PAGE-4)
    end, = struct.unpack_from("<H",raw,30)
    count, = struct.unpack_from("<H",raw,22)
    if count not in (0,2) or (bitmap and header and end and count):
        raise ValueError("expected erased IAM slots")
    if not end and not (bitmap or header):
        raise ValueError("missing IAM directory and free offset")
    if end and not 8182 <= end <= PAGE-4:
        raise ValueError("invalid IAM free offset")
    matches = []
    buf = bytearray(raw)
    struct.pack_into("<H",buf,22,2)
    for stop in ([end] if end else range(8182,PAGE-3)):
        struct.pack_into("<H",buf,30,stop)
        for gap in range(stop-8182+1):
            for h,b in ((96+gap,stop-7992),(stop-94,96+gap)):
                if (header and h!=header) or (bitmap and b!=bitmap):
                    continue
                struct.pack_into("<HH",buf,PAGE-4,b,h)
                try:
                    matches.append(parse_raw_iam(bytes(buf),address))
                except ValueError:
                    continue
    if len(matches)!=1:
        raise ValueError("missing or ambiguous IAM slot geometry")
    return matches[0]


def _repair_directory(raw, address, sha):
    """Two records leave just six free bytes between header and slot array.
    Enumerate both physical orders and all possible gaps without moving data.
    """
    buf = bytearray(raw)
    struct.pack_into("<H",buf,22,2)
    for first_size in (94,7992):
        second_size = 8086-first_size
        for first in range(96,103):
            for second in range(first+first_size,PAGE-4-second_size+1):
                header,bitmap = (first,second) if first_size == 94 else (second,first)
                struct.pack_into("<HH",buf,PAGE-4,bitmap,header)
                struct.pack_into("<H",buf,30,second+second_size)
                if hashlib.sha256(buf).hexdigest() == sha:
                    return parse_raw_iam(bytes(buf),address)
    raise ValueError("no digest-confirmed IAM directory reconstruction")


def _repair_links(found, expected):
    """Recover torn page pointers only if a pre-damage page hash proves every byte."""
    repairs = []
    incoming, outgoing = {}, {}
    for key, item in found.items():
        incoming.setdefault(item["next"], []).append(key)
        outgoing.setdefault(item["previous"], []).append(key)
    fallback_budget = 16384
    for address, (raw, sha) in expected.items():
        item = found[address]
        prevs = {(0,0), item["previous"], *incoming.get(address,())}
        nexts = {(0,0), item["next"], *outgoing.get(address,())}
        if len(prevs)*len(nexts) > 64:
            raise ValueError("excessive IAM link candidates")
        buf = bytearray(raw)
        matches = []
        # Try surviving backlinks first. If both ends were torn, only
        # other independently hash-bound damaged pages can be missing peers.
        for fallback in (False, True):
            if fallback:
                peers = set(expected) - {address}
                if not peers:
                    break
                prevs.update(peers)
                nexts.update(peers)
                fallback_budget -= len(prevs)*len(nexts)
                if fallback_budget < 0:
                    raise ValueError("IAM link reconstruction budget exhausted")
            for pf, pn in prevs:
                for nf, nn in nexts:
                    struct.pack_into("<IH",buf,8,pn,pf)
                    struct.pack_into("<IH",buf,16,nn,nf)
                    if hashlib.sha256(buf).hexdigest() == sha:
                        matches.append(parse_raw_iam(bytes(buf),address))
            if matches:
                break
        if len(matches) != 1:
            raise ValueError("no unique digest-confirmed IAM link repair")
        found[address] = matches[0]
        repairs.append(dict(page=address, previous=matches[0]["previous"],
                            next=matches[0]["next"],sha256=sha))
    return repairs


def _infer_links(found, protected):
    """Only fill a zero endpoint when exactly one surviving edge demands it."""
    changes = {}
    for addr,item in found.items():
        for side,reverse in (("next","previous"),("previous","next")):
            target = item[side]
            if target == (0,0):
                continue
            if target == addr or target not in found:
                raise ValueError("foreign or cyclic IAM peer")
            if found[target][reverse] == addr:
                continue
            key = target,reverse
            if target in protected or found[target][reverse] != (0,0) or key in changes:
                raise ValueError("conflicting IAM link evidence")
            changes[key] = addr
    for (addr,side),peer in changes.items():
        found[addr][side] = peer
    return [dict(page=addr,previous=found[addr]["previous"],next=found[addr]["next"],
                 evidence="reciprocal_pointer") for addr in sorted({a for a,_ in changes})]


def _corroborate_chain(found,protected,unit,proof):
    """Reconcile same-snapshot DBCC sequence with every raw allocation bit."""
    if not isinstance(proof,dict):
        raise ValueError("invalid IAM chain evidence")
    identity = dict(allocation_unit_id=unit,object_id=unit>>16 & 0xffffffff,index_id=unit>>48)
    if any(proof.get(k) != identity[k] for k in ("object_id","index_id")):
        raise ValueError("IAM evidence unit mismatch")
    reports = proof.get("reports")
    chain = map_iam_chain(reports,**identity)
    if set(chain["iam_pages"]) != set(found):
        raise ValueError("incomplete raw IAM capture")
    changes = []
    for report in reports:
        page = parse_iam_page(report,**identity)
        key = page["page"]
        item = found[key]
        fid,start = item["interval"]
        singles = {(v["file"],v["page"]) for v in page["allocated_pages"]}
        if page["start"] != (fid,start) or singles != set(item["singles"]):
            raise ValueError("IAM evidence interval or singles mismatch")
        bits = bytearray(len(item["bitmap"]))
        for extent in page["allocated_extents"]:
            bit = (extent["start"]-start)//8
            if extent["file"] != fid or not 0 <= bit < len(bits)*8:
                raise ValueError("foreign IAM extent")
            bits[bit//8] |= 1 << (bit%8)
        if bits != item["bitmap"]:
            raise ValueError("IAM bitmap disagrees with DBCC")
        for side in ("previous","next"):
            if item[side] == page[side]:
                continue
            if key in protected or item[side] != (0,0):
                raise ValueError("conflicting IAM chain evidence")
            item[side] = page[side]
            changes.append(key)
    return [dict(page=k,previous=found[k]["previous"],next=found[k]["next"],
                 evidence="dbcc_sequence_and_bitmap") for k in sorted(set(changes))]


def _join_at_root(found,protected,root):
    """A unique first-IAM address orders exactly two reciprocal fragments."""
    if (not isinstance(root,(list,tuple)) or len(root)!=2 or
            any(type(n) is not int for n in root) or tuple(root) not in found):
        raise ValueError("invalid catalog IAM root")
    root = tuple(root)
    null = (0,0)
    starts = {k for k,item in found.items() if item["previous"] == null}
    if root not in starts or len(starts) not in (1,2):
        raise ValueError("ambiguous IAM fragment order")
    if len(starts)==1:
        return []
    other, = starts-{root}
    tail,visited = root,set()
    while found[tail]["next"] != null:
        nxt = found[tail]["next"]
        if tail in visited or nxt not in found or found[nxt]["previous"] != tail:
            raise ValueError("invalid first IAM fragment")
        visited.add(tail)
        tail = nxt
    if tail in protected or other in protected:
        raise ValueError("catalog join conflicts with trusted IAM page")
    found[tail]["next"] = other
    found[other]["previous"] = tail
    return [dict(page=k,previous=found[k]["previous"],next=found[k]["next"],
                 evidence="catalog_root") for k in (tail,other)]


def _join_three(found,protected,root,tail):
    """Order exactly three reciprocal fragments using first/last IAM evidence."""
    null = (0,0)
    if any(not isinstance(k,(list,tuple)) or len(k)!=2 or
           any(type(v) is not int for v in k) for k in (root,tail)):
        raise ValueError("invalid IAM endpoints")
    root,tail = tuple(root),tuple(tail)
    ends,seen = {},set()
    for start,item in found.items():
        if item["previous"] != null:
            continue
        node,prev = start,null
        while node != null:
            if node in seen or node not in found or found[node]["previous"] != prev:
                raise ValueError("inconsistent IAM fragment")
            seen.add(node)
            prev,node = node,found[node]["next"]
        ends[start] = prev
    if len(ends)!=3 or len(seen)!=len(found) or root not in ends or tail not in ends.values() or ends[root]==tail:
        raise ValueError("ambiguous IAM endpoints")
    last = next(k for k,v in ends.items() if v==tail)
    middle, = set(ends)-{root,last}
    changed = list(dict.fromkeys((ends[root],middle,ends[middle],last)))
    if protected.intersection(changed):
        raise ValueError("trusted IAM endpoint conflict")
    for a,b in ((ends[root],middle),(ends[middle],last)):
        found[a]["next"],found[b]["previous"] = b,a
    return [dict(page=k,previous=found[k]["previous"],next=found[k]["next"],
                 evidence="first_last_iam") for k in changed]


def discover_iam(files, unit, *, infer_links=False, chain_evidence=None, catalog_root=None, catalog_tail=None, infer_slots=False):
    """Scan for one requested allocation unit, following reciprocal physical links."""
    if type(unit) is not int or not 0 < unit < 1 << 63 or unit & 65535:
        raise ValueError("invalid raw IAM allocation unit")
    found, sizes, damaged = {}, {}, {}
    directories = []
    reversed_slots = []
    torn_slots = {}
    protected = set()
    if type(infer_links) is not bool:
        raise ValueError("invalid IAM inference option")
    for file in files:
        fid = file["file_id"]
        if type(fid) is not int or not 1 <= fid <= 32767 or fid in sizes:
            raise ValueError("invalid IAM file identity")
        hashes = file.get("iam_sha256", {})
        if (not isinstance(hashes,dict) or len(hashes)>4096 or any(
                not re.fullmatch(r"[1-9][0-9]{0,9}",k) or not isinstance(v,str)
                or not re.fullmatch("[a-f0-9]{64}",v) for k,v in hashes.items())):
            raise ValueError("invalid IAM page digest map")
        pending = {int(k):v for k,v in hashes.items()}
        protected.update((fid,n) for n in pending)
        with open(file["source"], "rb") as stream:
            number = 0
            while raw := stream.read(PAGE):
                if len(raw) != PAGE:
                    raise ValueError("truncated IAM scan source")
                if raw[:2] == b"\x01\x0a" and _unit(raw) == unit:
                    if len(found)+len(torn_slots) >= 4096:
                        raise ValueError("excessive IAM chain")
                    sha = pending.pop(number,None)
                    if sha and hashlib.sha256(raw).hexdigest() != sha:
                        # Physical coordinates are hypotheses until the
                        # pre-damage digest confirms the entire IAM page.
                        identity = bytearray(raw)
                        struct.pack_into("<IH",identity,32,number,fid)
                        raw = bytes(identity)
                        damaged[fid,number] = raw,sha
                        # Keep each legal pointer as a hypothesis. Never use
                        # damaged pages in the final chain before hash proof.
                        buf = bytearray(raw)
                        for offset in (8,16):
                            page, peer = struct.unpack_from("<IH",raw,offset)
                            if peer > 32767 or (not peer and page) or page == 0xffffffff:
                                buf[offset:offset+6] = bytes(6)
                        raw = bytes(buf)
                    address = fid,number
                    try:
                        found[address] = parse_raw_iam(raw, address)
                    except ValueError:
                        if infer_slots is True and not sha and (0 in struct.unpack_from("<HH",raw,PAGE-4)
                                or raw[22:24]==bytes(2) or raw[30:32]==bytes(2)):
                            item = _infer_slots(raw,address)
                            found[address] = item
                            directories.append(dict(page=address,slots=item["slots"],
                                directory_rebuilt=True,evidence="unique_slot_geometry"))
                            number += 1
                            continue
                        if address not in damaged:
                            if chain_evidence is None and not (infer_slots is True and not sha):
                                raise
                            # Only try the opposite slot order after the original
                            # failed. Preserve every physical record and require
                            # normal ownership and chain checks downstream.
                            swapped = raw[:-4]+raw[-2:]+raw[-4:-2]
                            found[address] = parse_raw_iam(swapped,address)
                            reversed_slots.append(address)
                            number += 1
                            continue
                        original,digest = damaged.pop(address)
                        torn_slots[address] = original,digest
                number += 1
            if pending:
                raise ValueError("missing expected IAM page or wrong unit")
            sizes[fid] = number
    # Directory and reciprocal pointers can be lost together. Wait until
    # all files have been scanned before enumerating possible peers.
    from itertools import product
    attempts = 512
    for address,(original,digest) in torn_slots.items():
        try:
            item = _repair_directory(original,address,digest)
        except ValueError:
            peers = ((set(found)|set(torn_slots))-{address}) | {(0,0)}
            buf = bytearray(original)
            for (pf,pn),(nf,nn) in product(peers,repeat=2):
                attempts -= 1
                if attempts < 0:
                    raise ValueError("IAM joint reconstruction budget exhausted")
                struct.pack_into("<IH",buf,8,pn,pf)
                struct.pack_into("<IH",buf,16,nn,nf)
                try:
                    item = _repair_directory(buf,address,digest)
                    break
                except ValueError:
                    continue
            else:
                raise ValueError("no digest-confirmed IAM directory reconstruction")
        found[address] = item
        directories.append(dict(page=address,previous=item["previous"],
            next=item["next"],sha256=digest,directory_rebuilt=True,slots=item["slots"]))
    repairs = directories + _repair_links(found,damaged)
    if chain_evidence is not None:
        repairs.extend(_corroborate_chain(found,protected,unit,chain_evidence))
    elif infer_links:
        repairs.extend(_infer_links(found,protected))
    if catalog_tail is not None:
        repairs.extend(_join_three(found,protected,catalog_root,catalog_tail))
    elif catalog_root is not None:
        # Only the first IAM page may carry mixed-extent allocations.
        automatic = catalog_root == "auto"
        if automatic:
            candidates = [key for key,item in found.items() if item["singles"]]
            if len(candidates) != 1:
                raise ValueError("no unique IAM root with single-page allocations")
            catalog_root = candidates[0]
        joined = _join_at_root(found,protected,catalog_root)
        if automatic:
            for repair in joined:
                repair["evidence"] = "single_page_allocations"
        repairs.extend(joined)
    layouts = sorted({item["slots"] for item in found.values()})
    roots = [key for key,item in found.items() if item["previous"] == (0,0)]
    if len(roots) != 1:
        raise ValueError("missing or ambiguous IAM root")
    current, previous = roots[0], (0,0)
    order, maps, singles = [], {}, set()
    while current != (0,0):
        item = found.pop(current, None)
        if not item or item["previous"] != previous:
            raise ValueError("broken or cyclic raw IAM chain")
        interval = fid, start = item["interval"]
        bitmap = item["bitmap"]
        available = min(511232, sizes.get(fid,0)-start)
        if (interval in maps or available <= 0 or
                int.from_bytes(bitmap,"little").bit_length() > available // 8):
            raise ValueError("overlapping or out-of-file IAM interval")
        maps[interval] = bitmap
        if order and item["singles"]:
            raise ValueError("non-root IAM single pages")
        singles.update(item["singles"])
        order.append(current)
        previous, current = current, item["next"]
    if found:
        raise ValueError("disconnected raw IAM chain")
    mapping = dict(allocation_unit_id=unit, iam_pages=order, reversed_slots=reversed_slots, repairs=repairs, layouts=layouts, intervals=maps, singles=singles)
    for fid, page in singles:
        if not 0 < page < sizes.get(fid,0) or _extent_owned(mapping,fid,page):
            raise ValueError("invalid or overlapping IAM single page")
    if any(owner_for_page(mapping,*addr) is not None for addr in order):
        raise ValueError("IAM page overlaps data allocation")
    return mapping


def _extent_owned(mapping, fid, page):
    relative = page % 511232
    bitmap = mapping["intervals"].get((fid,page-relative))
    bit = relative // 8
    return bitmap is not None and bitmap[bit//8] & (1 << (bit%8))
