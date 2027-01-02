"""Bounded NGLOB address hypotheses, not a documented Oracle index format.

A word equal to a known RDBA is insufficient proof of a pointer. Only use
these paths as candidate orders for independently digest-verified mining.
"""
import hashlib
import struct
import zlib
from collections import Counter
from core.constants import ObfIOError


def discover(extents, readers, pieces):
    """Return candidate routes with offsets for every observed address."""
    data = {p["rdba"]: p for p in pieces if "stored_hex" in p}
    owners, buckets, claims = {}, {}, Counter()
    result = dict(routes=[], ranges=[], cycles=[], changed=[], limited=False)
    for extent in extents:
        obj = extent["object_id"]
        for entry in extent["matching_data_blocks"]:
            addr = entry["rdba"]
            if addr in data and data[addr]["block_sha256"] == entry["block_sha256"]:
                owners[addr] = obj
                claims[addr] += 1
        for bucket in extent["hash_buckets"]:
            addr = bucket["rdba"]
            if not bucket["checksum_checked"]:
                continue
            owners[addr] = obj
            claims[addr] += 1
            buckets[addr] = (bucket, readers[extent["mapped_file"]])
            if len(buckets) > 512:
                result["limited"] = True
                return result
    links, children = {}, set()
    sizes = result["bucket_sizes"] = {}
    descriptors = result["inode_candidates"] = []
    packed_widths = {}
    budget = 4096
    for addr, (bucket, reader) in buckets.items():
        if claims[addr] != 1:
            continue
        try:
            raw = reader.io.read_raw(bucket["block"])
        except (OSError, IndexError, ObfIOError):
            raw = b""
        if hashlib.sha256(raw).hexdigest() != bucket["block_sha256"]:
            result["changed"].append(addr)
            continue
        sizes[addr] = len(raw)
        endian = getattr(reader.io, "endian", ">")
        if endian not in ("<", ">"):
            continue
        # Experimental counted vector: 7-byte prefix followed by N (DBA,
        # block count) pairs. N=1 is the existing short INODE. Keep every
        # vector atomic, including when one referenced file is unavailable.
        pos = 20
        packed = set()
        while True:
            start = raw.find(b"\x21\0", pos, len(raw)-4)
            if start < 0 or start + 7 > len(raw)-4:
                break
            pos = start + 1
            if raw[start+4:start+6] != b"\x01\0":
                continue
            total = int.from_bytes(raw[start+2:start+4],"big")
            entries = raw[start+6]
            # Only an explicit vector count can bound a lost total. Derive
            # the candidate length from all independently mapped blocks.
            lost_total = total == 0
            if lost_total and entries < 2:
                continue
            # A zeroed count is recoverable only at an exact length boundary.
            # Bound the probe by the 8-bit count and the physical bucket tail.
            inferred = entries == 0
            if inferred:
                entries = min(255,(len(raw)-4-start-7)//5)
            end = start + 7 + 5*entries
            if end > len(raw)-4:
                packed.update(range(start-3,len(raw)-4))
                break
            # Experimental file-endian counted entries. Do not choose an
            # order if both first addresses belong to this physical object.
            order = ">"
            if entries >= 2 and endian == "<":
                candidates = []
                for fmt in (">","<"):
                    target, = struct.unpack_from(fmt+"I",raw,start+7)
                    if target in data and claims[target] == 1 and owners[target] == owners[addr]:
                        candidates.append(fmt)
                if len(candidates) > 1:
                    packed.update(range(start-3,end))
                    pos = end
                    continue
                if candidates == ["<"]:
                    order = "<"
                    total = int.from_bytes(raw[start+2:start+4],"little")
            vector = []
            stored = 0
            for i in range(entries):
                field = start+7+5*i
                first, count = struct.unpack_from(order+"IB",raw,field)
                if not count or (first & 0x3fffff)+count > 1 << 22:
                    break
                budget -= count
                if budget < 0:
                    result["limited"] = True
                    return result
                run = range(first, first+count)
                if any(n not in data or claims[n] != 1 or owners[n] != owners[addr] for n in run):
                    break
                length = sum(len(data[n]["stored_hex"])//2 for n in run)
                if not length or stored+length > (total or 65535):
                    break
                stored += length
                vector.append(dict(bucket=addr,offset=field if i else start,
                                   rdba=first,blocks=count,length=length))
                if inferred and stored == total:
                    break
            if inferred:
                entries = len(vector)
                end = start+7+5*entries
            packed.update(range(start-3,end))
            pos = end
            if inferred and entries < 2:
                continue
            if lost_total:
                total = stored
            if len(vector) != entries or stored != total:
                continue
            if entries > 1:
                result.setdefault("counted_vectors",[]).append(
                    dict(bucket=addr,offset=start,size=end-start,entries=entries,length=total,
                         count_inferred=inferred,length_inferred=lost_total,
                         byte_order="little" if order=="<" else "big"))
            for i, descriptor in enumerate(vector):
                offset = descriptor["offset"]
                if i:
                    descriptor["vector_start"] = start
                descriptors.append(descriptor)
                packed_widths[addr,offset] = 5 if i else 12
                first = descriptor["rdba"]
                links.setdefault(addr,[]).extend((offset, first+j) for j in range(descriptor["blocks"]))
        for off in range(20, len(raw)-7, 4):
            if off in packed:
                continue
            target, = struct.unpack_from(endian+"I", raw, off)
            if (not target or claims[target] != 1 or owners[target] != owners[addr]):
                continue
            budget -= 1
            if budget < 0:
                result["limited"] = True
                return result
            links.setdefault(addr, []).append((off, target))
            if target in buckets:
                children.add(target)

    for refs in links.values():
        refs.sort(key=lambda pair: pair[0])

    # Keep repeated references, but reject cycles along the active path.
    budget = 8192
    def walk(addr, active, edges, leaves):
        nonlocal budget
        if addr in active:
            if addr not in result["cycles"]:
                result["cycles"].append(addr)
            raise ValueError
        if len(active) >= 16 or len(edges) >= 512:
            result["limited"] = True
            raise ValueError
        if not links.get(addr):
            raise ValueError
        for off, target in links[addr]:
            budget -= 1
            if budget < 0 or len(edges) >= 512:
                result["limited"] = True
                raise ValueError
            edges.append((addr, off, target))
            if target in buckets:
                walk(target, active + (addr,), edges, leaves)
            else:
                leaves.append(target)

    # Visit parents first so a complete tree suppresses redundant subtrees.
    # Cycles and damaged siblings must not hide a separate intact branch.
    incoming = Counter(target for edges in links.values() for _, target in edges
                       if target in links)
    pending = sorted(set(links) - children)
    order = []
    while pending:
        node = pending.pop()
        order.append(node)
        for _, target in links[node]:
            if target in links:
                incoming[target] -= 1
                if not incoming[target]:
                    pending.append(target)

    def salvage(root):
        """Follow contiguous suffixes/prefixes through damaged nested buckets.

        Emit a boundary for each missing branch, cycle or offset gap. Carry
        the path to each leaf so a range starting mid-child retains provenance.
        """
        def paths(node, active, path):
            nonlocal budget
            if node in active or not links.get(node):
                yield None
                return
            if len(active) >= 16:
                result["limited"] = True
                yield None
                return
            previous = None
            for off, target in links[node]:
                budget -= 1
                if budget < 0:
                    result["limited"] = True
                    yield None
                    return
                if previous is not None and off not in (
                        previous, previous + packed_widths.get((node, previous), 4)):
                    yield None
                previous = off
                branch = path + ((node, off, target),)
                if target in buckets:
                    yield from paths(target, active + (node,), branch)
                else:
                    yield branch

        if len(result["ranges"]) >= 128:
            result["limited"] = True
            return
        from itertools import chain
        edges, leaves = [], []
        last = ()
        for path in chain(paths(root, (), ()), (None,)):
            if path is None:
                if len(leaves) >= 2 and sum(e[0] == root for e in edges) >= 2:
                    result["ranges"].append(dict(root=root, object_id=owners[root],
                        edges=edges, leaves=leaves, subtree=True, partial_parent=True))
                    if len(result["ranges"]) >= 128:
                        result["limited"] = True
                        return
                edges, leaves, last = [], [], ()
                continue
            common = 0
            for a, b in zip(last[:-1], path[:-1]):
                if a != b:
                    break
                common += 1
            edges.extend(path[common:])
            if len(edges) > 512:
                result["limited"] = True
                return
            leaves.append(path[-1][2])
            last = path

    covered = set()
    for root in order + sorted(set(links) - set(order)):
        if root in covered:
            continue
        if budget <= 0 or len(result["routes"]) >= 128:
            result["limited"] = True
            break
        edges, leaves = [], []
        try:
            walk(root, (), edges, leaves)
        except ValueError:
            salvage(root)
            continue
        if leaves:
            covered.update(parent for parent, _, _ in edges)
            result["routes"].append(dict(root=root, object_id=owners[root],
                                         edges=edges, leaves=leaves,
                                         subtree=root in children))
    return result


def _windows(graph):
    # A damaged parent may retain unrelated outer pointers. Never cross
    # a missing branch. Preserve the parent trace and leaf bounds.
    remaining = 256
    for route in graph.get("ranges",[]):
        leaves = route["leaves"]
        if len(leaves)>32:
            graph["limited"] = True
            continue
        for width in range(len(leaves)-1,1,-1):
            for start in range(len(leaves)-width+1):
                if not remaining:
                    graph["limited"] = True
                    return
                remaining -= 1
                yield dict(route,leaves=leaves[start:start+width],
                           edges=route["edges"],window=(start,start+width))


def candidates(graph, pieces):
    """Try stored and independently inflated member sequences, bounded globally."""
    data = {p["rdba"]: p for p in pieces if "stored_hex" in p}
    budget = 16 << 20
    inflate_budget = 16 << 20
    mixed_budget = [16 << 20]
    from itertools import chain
    for route in chain(graph["routes"],graph.get("ranges", []),_windows(graph)):
        parts = [data[a] for a in route["leaves"]]
        if len(parts) < 2:
            continue
        for mode in ("stored", "decoded"):
            fields = [("inflated_hex" if mode == "decoded" and "inflated_hex" in p
                       else "stored_hex") for p in parts]
            if mode == "decoded" and "inflated_hex" not in fields:
                continue
            length = sum(len(p[k])//2 for p, k in zip(parts, fields))
            if length > budget:
                graph["limited"] = True
                continue
            budget -= length
            value = b"".join(bytes.fromhex(p[k]) for p, k in zip(parts, fields))
            yield value, dict(kind="bucket_word_candidate", partial_parent=route.get("partial_parent", False),
                                    subtree=route.get("subtree", False), window=route.get("window"), mode=mode, length=length,
                              rdbas=route["leaves"], root=route["root"], edges=route["edges"],
                              tail_ok=all(p["tail_ok"] for p in parts))

            # A member may start in one DBF and end in another. Follow
            # only this route, including repeated leaves, never pad gaps.
            if mode != "stored" or not value:
                continue
            if mixed_budget[0] > 0:
                mixed = _mixed_streams(parts, mixed_budget)
                if mixed:
                    decoded, spans = mixed
                    yield decoded, dict(kind="bucket_word_candidate", partial_parent=route.get("partial_parent", False),
                                    subtree=route.get("subtree", False), mode="mixed_streams",
                                        spans=spans, length=len(decoded), rdbas=route["leaves"],
                                        root=route["root"], edges=route["edges"],
                                        tail_ok=all(p["tail_ok"] for p in parts))
                if mixed_budget[0] <= 0:
                    graph["limited"] = True
            remaining = value
            chunks, members = [], []
            while remaining and len(members) < 64:
                decoder = zlib.decompressobj(47)
                try:
                    chunk = decoder.decompress(remaining, inflate_budget + 1)
                except zlib.error:
                    break
                inflate_budget -= len(chunk)
                if inflate_budget <= 0:
                    graph["limited"] = True
                    inflate_budget = 0
                    break
                if not decoder.eof or decoder.unconsumed_tail:
                    break
                members.append((len(remaining)-len(decoder.unused_data), len(chunk)))
                chunks.append(chunk)
                remaining = decoder.unused_data
            if not remaining and any(chunks):
                decoded = b"".join(chunks)
                yield decoded, dict(kind="bucket_word_candidate", partial_parent=route.get("partial_parent", False),
                                    subtree=route.get("subtree", False), mode="route_stream",
                                    members=members, length=len(decoded), rdbas=route["leaves"],
                                    root=route["root"], edges=route["edges"],
                                    tail_ok=all(p["tail_ok"] for p in parts))
            elif len(members) == 64:
                graph["limited"] = True


def _mixed_streams(parts, allowance):
    """Combine raw leaves with compressed members spanning whole leaves.

    Only try a deterministic framing with at least one raw leaf and one
    split stream. A chain of compressed members must end at a leaf boundary.
    """
    chunks, spans = [], []
    decoder = None
    split = plain = False
    for index, part in enumerate(parts):
        raw = bytes.fromhex(part["stored_hex"])
        if decoder is None:
            start = index
            prefix = raw[:2]
            if len(prefix) == 1 and index + 1 < len(parts):
                prefix += bytes.fromhex(parts[index+1]["stored_hex"][:2])
            gzip = prefix.startswith(b"\x1f\x8b")
            zlib_header = (len(prefix) == 2 and prefix[0] & 15 == 8 and prefix[0] <= 120
                           and int.from_bytes(prefix, "big") % 31 == 0)
            if gzip or zlib_header:
                decoder = zlib.decompressobj(31 if gzip else 15)
                codec = "gzip" if gzip else "zlib"
                size = 0
            else:
                plain = True
                allowance[0] -= len(raw)
                if allowance[0] < 0:
                    return
                chunks.append(raw)
                spans.append((index, index, "stored", len(raw)))
                continue
        # Another member can begin inside this leaf. Never interpret
        # unconsumed bytes after an end marker as plain text.
        while raw:
            try:
                chunk = decoder.decompress(raw, allowance[0]+1)
            except zlib.error:
                return
            allowance[0] -= len(chunk)
            if allowance[0] < 0 or decoder.unconsumed_tail:
                return
            chunks.append(chunk)
            size += len(chunk)
            if not decoder.eof:
                break
            spans.append((start, index, codec, size))
            split |= index > start
            raw = decoder.unused_data
            decoder = None
            if raw:
                if len(spans) >= 512:
                    return
                decoder = zlib.decompressobj(47)
                start, size, codec = index, 0, "auto"
    if decoder is None and split and plain:
        return b"".join(chunks), spans
