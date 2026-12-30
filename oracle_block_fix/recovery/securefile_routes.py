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
    result = dict(routes=[], cycles=[], changed=[], limited=False)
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
        endian = getattr(reader.io, "endian", ">")
        if endian not in ("<", ">"):
            continue
        for off in range(20, len(raw)-7, 4):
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

    for root in sorted(links, key=lambda addr: (addr in children, addr)):
        if budget <= 0 or len(result["routes"]) >= 128:
            result["limited"] = True
            break
        edges, leaves = [], []
        try:
            walk(root, (), edges, leaves)
        except ValueError:
            continue
        if root not in children and leaves:
            result["routes"].append(dict(root=root, object_id=owners[root],
                                         edges=edges, leaves=leaves))
    return result


def candidates(graph, pieces):
    """Try stored and independently inflated member sequences, bounded globally."""
    data = {p["rdba"]: p for p in pieces if "stored_hex" in p}
    budget = 16 << 20
    inflate_budget = 16 << 20
    for route in graph["routes"]:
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
            yield value, dict(kind="bucket_word_candidate", mode=mode, length=length,
                              rdbas=route["leaves"], root=route["root"], edges=route["edges"],
                              tail_ok=all(p["tail_ok"] for p in parts))

            # A member may start in one DBF and end in another. Follow
            # only this route, including repeated leaves, never pad gaps.
            if mode != "stored" or not value:
                continue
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
                yield decoded, dict(kind="bucket_word_candidate", mode="route_stream",
                                    members=members, length=len(decoded), rdbas=route["leaves"],
                                    root=route["root"], edges=route["edges"],
                                    tail_ok=all(p["tail_ok"] for p in parts))
            elif len(members) == 64:
                graph["limited"] = True
