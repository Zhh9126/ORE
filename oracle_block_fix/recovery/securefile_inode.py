"""Direct SecureFile v1 BLOB reads from a short INODE or Oracle LOBMAP rows.

The 12-byte layout follows the out-of-line dump in Oracle's NoCOUG 2014
LOB Internals slides 39-40. No allocator bucket is used for logical order.
"""
import hashlib
import re
import struct
import zlib
from typing import NamedTuple

from core.oracle import OracleBlock


class Extent(NamedTuple):
    offset: int
    length: int
    rdba: int
    blocks: int


def short_inode(inode):
    """One contiguous run with a two-byte stored length."""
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


def is_counted(raw):
    return (len(raw) >= 17 and raw[:2] == b"\x21\0" and raw[4:6] == b"\1\0"
            and raw[6] > 1 and len(raw) == 7 + 5*raw[6])


def counted_runs(raw, readers):
    """Candidate counted locator. Derive per-run sizes from terminal KDLICH
    watermarks. Caller must verify every block and the complete logical LOB.
    """
    if not is_counted(raw):
        raise ValueError("invalid counted locator")
    runs, offset = [], 0
    total = int.from_bytes(raw[2:4], "big")
    for addr, count in struct.iter_unpack(">IB", raw[7:]):
        fid, first = divmod(addr, 1 << 22)
        if not fid or first < 2 or not count or first+count > 1 << 22:
            raise ValueError("invalid counted extent")
        io = readers(fid)
        if (io is None or io.block_size not in (4096,8192,16384,32768)
                or first+count > io.num_blocks() or io.endian not in ("<",">")):
            raise ValueError("missing counted extent")
        last = io.read_raw(first+count-1)
        if not last or len(last) != io.block_size:
            raise ValueError("short counted extent")
        used, = struct.unpack_from(io.endian+"H",last,124)
        capacity = io.block_size-132
        length = (count-1)*capacity + used
        if not 0 < used <= capacity or offset+length > total:
            raise ValueError("invalid counted extent watermark")
        runs.append(Extent(offset,length,addr,count))
        offset += length
    if offset != total:
        raise ValueError("incomplete counted locator")
    return runs


def bucket_runs(graph):
    """Expand only complete root paths with descriptor-backed terminal edges."""
    raw_sizes = graph.get("bucket_sizes", {})
    if not isinstance(raw_sizes, dict) or len(raw_sizes) > 4096:
        raise ValueError("invalid SecureFile bucket-size map")
    sizes = {}
    for key, size in raw_sizes.items():
        if type(key) is int:
            node = key
        elif isinstance(key, str) and key.isascii() and key.isdecimal() and (
                key == "0" or not key.startswith("0")):
            node = int(key)
        else:
            raise ValueError("invalid SecureFile bucket identity")
        if not 0 < node < 1 << 32 or node in sizes:
            raise ValueError("duplicate or out-of-range SecureFile bucket identity")
        if type(size) is not int or size not in (4096,8192,16384,32768):
            raise ValueError("invalid SecureFile bucket size")
        sizes[node] = size

    def limit(node, width):
        return sizes.get(node,8192) - 4 - width

    descriptors = {}
    candidates = graph.get("inode_candidates", ())
    if not isinstance(candidates, (list, tuple)) or len(candidates) > 4096:
        raise ValueError("invalid or excessive SecureFile INODE candidates")
    for descriptor in candidates:
        if not isinstance(descriptor, dict):
            raise ValueError("invalid SecureFile INODE descriptor")
        bucket, offset = descriptor.get("bucket"), descriptor.get("offset")
        rdba, blocks, length = (descriptor.get("rdba"), descriptor.get("blocks"),
                                descriptor.get("length"))
        origin = descriptor.get("vector_start")
        width = 12 if origin is None else 5
        if (type(bucket) is not int or not 0 < bucket < 1 << 32
                or type(offset) is not int or not 20 <= offset <= limit(bucket,width)
                or type(rdba) is not int or not 0 < rdba < 1 << 32
                or type(blocks) is not int or not 1 <= blocks <= 255
                or type(length) is not int or not 0 < length <= 16 << 20):
            raise ValueError("invalid SecureFile INODE descriptor bounds")
        if origin is not None and (type(origin) is not int or offset < origin+12
                or (offset-origin-12)%5 or offset-origin > 1277):
            raise ValueError("invalid SecureFile vector offset")
        key = (bucket, offset)
        if key in descriptors and descriptors[key] != descriptor:
            raise ValueError("duplicate or conflicting SecureFile INODE descriptor")
        descriptors[key] = descriptor
    routes = graph.get("routes", ())
    if not isinstance(routes, (list, tuple)) or len(routes) > 4096:
        raise ValueError("invalid or excessive SecureFile bucket routes")
    for route in routes:
        if not isinstance(route, dict):
            raise ValueError("invalid SecureFile bucket route")
        if route.get("subtree"):
            continue
        edges, leaves = route.get("edges"), route.get("leaves")
        if not isinstance(edges, (list, tuple)) or not 1 <= len(edges) <= 65536:
            raise ValueError("invalid SecureFile bucket route bounds")
        if leaves is not None and (not isinstance(leaves,(list,tuple)) or
                not 1 <= len(leaves) <= 4096 or any(type(v) is not int for v in leaves)):
            raise ValueError("invalid SecureFile bucket leaves")
        normalized = []
        for edge in edges:
            if (not isinstance(edge, (list, tuple)) or len(edge) != 3
                    or any(type(value) is not int for value in edge)
                    or not 0 < edge[0] < 1 << 32
                    or not 20 <= edge[1] <= limit(edge[0],4)
                    or not 0 < edge[2] < 1 << 32):
                raise ValueError("invalid SecureFile bucket edge")
            normalized.append(tuple(edge))
        if len(set(normalized)) != len(normalized):
            raise ValueError("duplicate SecureFile bucket edge")
        root, object_id = route.get("root"), route.get("object_id")
        if (type(root) is not int or not 0 < root < 1 << 32
                or type(object_id) is not int or not 0 < object_id < 1 << 32):
            raise ValueError("invalid SecureFile bucket root identity")
        parents = {node for node,_,_ in normalized}
        if root not in parents:
            raise ValueError("SecureFile bucket route does not start at its root")
        # Rebuild the leaf vector in physical slot order. A terminal block
        # may be reused at distinct descriptor positions, an internal node
        # must have a single parent. Do not trust input edge enumeration.
        adjacency = {}
        incoming = set()
        for edge in normalized:
            node, pos, target = edge
            adjacency.setdefault(node, []).append(edge)
            if target in parents:
                if target in incoming or target == root or (node,pos) in descriptors:
                    raise ValueError("cyclic or shared SecureFile internal node")
                incoming.add(target)
        ordered, terminal, visited = [], [], set()
        stack = [(root, 0, root)]
        while stack:
            edge = stack.pop()
            node, pos, target = edge
            if pos:
                ordered.append(edge)
            if target not in parents:
                terminal.append(edge)
                continue
            if target in visited:
                raise ValueError("cyclic SecureFile bucket route")
            visited.add(target)
            children = sorted(adjacency[target], key=lambda child: child[1:])
            end = 20
            last = None
            for _, offset, child in children:
                if offset == last and (target,offset) in descriptors and child not in parents:
                    continue  # contiguous multi-block run checked below
                if offset < end:
                    raise ValueError("overlapping SecureFile bucket slots")
                last = offset
                desc = descriptors.get((target,offset))
                end = offset + (4 if not desc else 5 if "vector_start" in desc else 12)
            stack.extend(reversed(children))
        if visited != parents:
            raise ValueError("disconnected SecureFile bucket route edges")
        rebuilt = [t for _,_,t in terminal]
        if not 1 <= len(rebuilt) <= 4096 or (leaves is not None and list(leaves) != rebuilt):
            raise ValueError("inconsistent SecureFile leaf order")
        route = dict(route, edges=ordered, leaves=rebuilt)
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


def _expand(parts, limit):
    """Decode flagged zlib/gzip members, including those split across extents."""
    output = bytearray()
    codec = None
    members = 0
    for compressed, raw in parts:
        if not compressed:
            if codec is not None or len(output) + len(raw) > limit:
                raise ValueError("interrupted or oversized SecureFile stream")
            output.extend(raw)
            continue
        while raw:
            if codec is None:
                if members >= 4096:
                    raise ValueError("too many SecureFile members")
                codec = zlib.decompressobj(47)
            try:
                output.extend(codec.decompress(raw, limit - len(output) + 1))
            except zlib.error as exc:
                raise ValueError("invalid compressed SecureFile member") from exc
            if len(output) > limit or codec.unconsumed_tail:
                raise ValueError("SecureFile expansion limit")
            if not codec.eof:
                break
            members += 1
            raw = codec.unused_data
            codec = None
    if codec is not None:
        raise ValueError("truncated SecureFile member")
    return output, members


def scan_shared(scanner,lid,readers,expected,length,donors,*,owner_hashes=()):
    """Only accept complete INODE paths covering both the local and donor LOBs."""
    from recovery.securefile_routes import discover
    if owner_hashes and (donors or len(set(owner_hashes)) != len(owner_hashes)
                         or any(not re.fullmatch("[0-9a-f]{64}",h) for h in owner_hashes)):
        raise ValueError("expected distinct owner digests without donor locators")
    if not 0 < length <= 16 << 20 or not 1 <= len(donors)+len(owner_hashes) <= 32:
        raise ValueError("invalid shared scan limits")
    wanted = {lid.hex(),*(owner.hex() for owner,_,_ in donors)}
    if len(wanted) != len(donors)+1:
        raise ValueError("duplicate shared owner")
    catalog = scanner.discover_securefile_catalog()["candidates"]
    if owner_hashes:
        objects = {e["object_id"] for e in catalog if lid.hex() in e["lob_ids"]}
        if len(objects)!=1:
            raise ValueError("missing or ambiguous recipient object")
        catalog = [e for e in catalog if e["object_id"] in objects]
    sources = {scanner.expected_rfile:scanner,**scanner.peers}
    parts,owners = [],{}
    remaining = 32 << 20
    for extent in catalog:
        reader = sources[extent["mapped_file"]]
        for entry in extent["matching_data_blocks"]:
            if not owner_hashes and entry["lob_id"] not in wanted:
                continue
            raw = reader.io.read_raw(entry["block"])
            if hashlib.sha256(raw).hexdigest() != entry["block_sha256"]:
                raise ValueError("changed shared catalog block")
            used, = struct.unpack_from(reader.io.endian+"H",raw,124)
            remaining -= used
            if remaining < 0 or len(parts)>=8192:
                raise ValueError("shared scan budget exceeded")
            owners[entry["rdba"]] = entry["lob_id"]
            parts.append(dict(entry,stored_hex=raw[128:128+used].hex()))
    graph = discover(catalog,sources,parts)
    if graph["limited"] or graph["changed"]:
        raise ValueError("incomplete or unstable shared graph")
    paths = list(bucket_runs(graph))
    verified,roots = [],{}
    trials = 0
    if owner_hashes:
        # Infer owners only from separate single-owner trees that reference
        # potential recipient leaves. Record every match to reject collisions.
        lookup = {h:[] for h in owner_hashes}
        shared = {a for tree,_ in paths if any(owners[b]==lid.hex() for b in tree["leaves"])
                  for a in tree["leaves"] if owners[a]!=lid.hex()}
        for tree,vector in paths:
            ids = {owners[a] for a in tree["leaves"]}
            if len(ids)!=1 or not shared.intersection(tree["leaves"]):
                continue
            trials += 1
            if trials>32:
                raise ValueError("owner lookup budget exceeded")
            owner = bytes.fromhex(next(iter(ids)))
            # Flagged members require a trusted digest before decoding.
            for digest in lookup:
                if trials*len(lookup)>128:
                    raise ValueError("owner verification budget exceeded")
                try:
                    read_runs(owner,vector,readers,digest)
                except ValueError:
                    continue
                lookup[digest].append((owner,tree,vector))
        for digest,matches in lookup.items():
            if len(matches)!=1:
                raise ValueError("missing or ambiguous owner digest")
            owner,tree,vector = matches[0]
            if owner.hex() in wanted:
                raise ValueError("conflicting owner trees")
            wanted.add(owner.hex())
            roots[owner.hex()] = tree
            verified.append((owner,vector,digest))
    for owner,extents,digest in donors:
        if extents is None:
            # An opaque donor requires its own complete independent root.
            # A subtree of the recipient would be circular evidence.
            matches = []
            for branch,vector in paths:
                if {owners[a] for a in branch["leaves"]} != {owner.hex()}:
                    continue
                trials += 1
                if trials > 32:
                    raise ValueError("owner index search budget exceeded")
                try:
                    read_runs(owner,vector,readers,digest)
                except ValueError:
                    continue
                matches.append((branch,vector))
            if len(matches) != 1:
                raise ValueError("missing or ambiguous owner index")
            branch,extents = matches[0]
            roots[owner.hex()] = branch
        verified.append((owner,extents,digest))
    attempts = 0
    verified_result = None
    for route,runs in paths:
        parents = {edge[0] for edge in route["edges"]}
        if any(branch["object_id"] != route["object_id"] or
               any(edge[0] in parents for edge in branch["edges"]) for branch in roots.values()):
            continue
        if {owners[a] for a in route["leaves"]} != wanted:
            continue
        attempts += 1
        if attempts > 8:
            raise ValueError("shared path budget exceeded")
        try:
            result = read_shared(lid,runs,readers,expected,verified)
        except ValueError:
            continue
        if result["length"] == length and {p["owner_lob_id"] for p in result["trace"]} == wanted:
            result.update(ordering_source="shared_bucket_candidate",
                          inode_root=route["root"],inode_edges=route["edges"],
                          owner_roots={k:v["root"] for k,v in roots.items()})
            if verified_result is not None:
                raise ValueError("ambiguous shared bucket roots")
            verified_result = result
    if verified_result is not None:
        return verified_result
    raise ValueError("no verified shared bucket path")


def read_shared(lid, runs, readers, expected, donors):
    """Join exact physical blocks from independent direct INODEs. Never infer
    sharing from a matching fragment digest or accept a different owner alone.
    """
    if not expected or not 1 <= len(donors) <= 32:
        raise ValueError("target digest and 1..32 donor locators required")
    # A split leaf can describe the same complete physical blocks using
    # different run boundaries. Match addresses AND occupied byte counts.
    requested = set()
    remaining = 8192
    for run in runs:
        remaining -= run.blocks
        io = readers(run.rdba >> 22)
        if remaining < 0 or run.blocks < 1 or io is None:
            raise ValueError("invalid shared extent")
        capacity = io.block_size - 132
        if not (run.blocks-1)*capacity < run.length <= run.blocks*capacity:
            raise ValueError("invalid shared extent length")
        for i in range(run.blocks):
            requested.add((run.rdba+i, min(capacity,run.length-i*capacity)))
    claims = {}
    seen = {lid}
    budget = 64 << 20
    for owner,extents,digest in donors:
        if owner in seen or not digest:
            raise ValueError("duplicate owner or missing donor digest")
        seen.add(owner)
        report = read_runs(owner,extents,readers,digest)
        budget -= report["length"] + report["stored_length"]
        if budget < 0:
            raise ValueError("shared LOB verification budget exceeded")
        matched = False
        for part in report["trace"]:
            addr = part["rdba"]
            if (addr,part["length"]) not in requested:
                continue
            matched = True
            evidence = (owner,part["block_sha256"],digest)
            if addr in claims and claims[addr] != evidence:
                raise ValueError("conflicting shared LOB claims")
            claims[addr] = evidence
        if not matched:
            raise ValueError("donor has no identical physical extent")
    return read_runs(lid,runs,readers,expected,_claims=claims)


def read_runs(lid, runs, readers, expected=None, *, logical_length=None, _claims=None):
    """Read only referenced blocks. Every block must corroborate its location."""
    if len(lid) != 10 or not any(lid) or not 1 <= len(runs) <= 4096:
        raise ValueError("invalid SecureFile identity or run count")
    if logical_length is not None and (not expected or not 0 < logical_length <= 16 << 20):
        raise ValueError("invalid logical length or missing whole digest")
    plan, seen, total = [], {}, 0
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
            # Split index leaves may group the same physical bytes differently.
            used = min(capacity, length-i*capacity)
            signature = (used, io.block_size, io.endian)
            if rdba+i in seen and (not expected or seen[rdba+i] != signature):
                raise ValueError("overlapping physical extent")
            seen[rdba+i] = signature
            plan.append((io, rdba+i, used))
        total += length

    parts, trace, cache = [], [], {}
    stored = 0
    for io, addr, used in plan:
        if addr in cache:
            index = cache[addr]
            parts.append(parts[index])
            trace.append(dict(trace[index], offset=stored, reused_from=index))
            stored += used
            continue
        number = addr & 0x3fffff
        data = bytes(io.read_raw(number) or b"")
        if len(data) != io.block_size:
            raise ValueError("short SecureFile data block")
        block_hash = hashlib.sha256(data).hexdigest()
        owner = lid
        if _claims and addr in _claims:
            owner,original,donor_digest = _claims[addr]
            if not expected or block_hash != original:
                raise ValueError("shared block changed during recovery")
        block = OracleBlock(data, len(data), io.endian, layout="oracle")
        if (data[0] != 6 or data[20] != 5 or data[76:78] != b"\x20\0"
                or block.rdba != addr or struct.unpack_from(io.endian+"I", data, 72)[0] != addr
                or data[84:94] != owner or block.seq == 255 or not block.check_tailchk()
                or not block.check_checksum()):
            raise ValueError("SecureFile block identity or integrity failure at %08x" % addr)
        if (data[100] not in (0,16) or (data[100] and not expected)
                or any(data[101:124]) or any(data[126:128])
                or struct.unpack_from(io.endian+"H", data, 124)[0] != used):
            raise ValueError("unsupported KDLICH flags or high water mark at %08x" % addr)
        cache[addr] = len(parts)
        trace.append(dict(rdba=addr, offset=stored, length=used, storage_flag=data[100],
                          checksum_checked=bool(block.flg & 4),
                          block_sha256=block_hash, owner_lob_id=owner.hex()))
        if owner != lid:
            trace[-1]["donor_sha256"] = donor_digest
        parts.append((data[100] == 16, data[128:128+used]))
        stored += used
    value, members = _expand(parts, logical_length or (16 << 20))
    if logical_length is not None and len(value) != logical_length:
        raise ValueError("SecureFile logical length mismatch")
    digest = hashlib.sha256(value).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("SecureFile whole digest mismatch")
    return dict(status="mapped_verified" if expected is not None else "inode_candidate",
                length=len(value), sha256=digest, hex=value.hex(), ordered=True, trace=trace,
                stored_length=stored, compressed_members=members, unique_blocks=len(cache),
                repeated_blocks=len(parts)-len(cache), trace_offsets="stored")


def infer_rfile(reader):
    """Infer a smallfile number from independent SecureFile block addresses."""
    number = None
    count = 0
    for index in range(1,min(reader.num_blocks(),65536)):
        raw = reader.read_raw(index)
        if raw[0] != 6 or raw[20] != 5 or raw[76:78] != bytes((32,0)):
            continue
        block = OracleBlock(raw, len(raw), reader.endian, layout="oracle")
        if (block.rdba & 0x3fffff != index or block.seq == 255
                or struct.unpack_from(reader.endian+"I",raw,72)[0] != block.rdba
                or not block.flg & 4 or not block.check_tailchk() or not block.check_checksum()):
            continue
        fid = block.rdba >> 22
        if not fid or number not in (None,fid):
            raise ValueError("conflicting SecureFile file numbers")
        number = fid
        count += 1
    if count < 2:
        raise ValueError("insufficient verified SecureFile blocks for automatic file number")
    return number


def main():
    import argparse
    from contextlib import ExitStack
    from io import BytesIO
    import json
    from pathlib import Path

    from core.blockio import BlockIO
    from core.constants import ObfIOError
    from disk_recovery.stream_export import export_stream
    from recovery.outrow_lob import LobResolver, _securefile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("locator", type=bytes.fromhex)
    parser.add_argument("output", type=Path)
    parser.add_argument("--file", action="append", nargs=2, metavar=("RFILE_OR_AUTO", "DBF"), required=True)
    parser.add_argument("--size", type=int, choices=(4096, 8192, 16384, 32768), default=8192)
    parser.add_argument("--order", choices=("little", "big"), default="little")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--lobmap", type=Path)
    source.add_argument("--scan-inodes", nargs=2, type=int, metavar=("RFILE","LOGICAL_BYTES"),
                        help="require a complete descriptor-backed bucket route and exact logical length")
    parser.add_argument("--owner-sha256",action="append",default=[],
                        help="discover independent shared owners without locators during bucket scan")
    parser.add_argument("--shared-lob",action="append",nargs=2,metavar=("LOCATOR_HEX","BLOB_SHA256"),
                        help="corroborate identical extents with another complete direct BLOB")
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.owner_sha256 and (not args.scan_inodes or args.shared_lob):
        parser.error("--owner-sha256 requires --scan-inodes without --shared-lob")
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
        with ExitStack() as stack:
            files = {}
            for number, path in args.file:
                reader = BlockIO(path, args.size, "<" if args.order == "little" else ">", layout="oracle")
                reader.fh = stack.enter_context(open(path, "rb"))
                fid = infer_rfile(reader) if number == "auto" else int(number)
                if not 1 <= fid <= 1023 or fid in files:
                    raise ValueError("duplicate or invalid file number")
                files[fid] = reader
            def direct_vector(raw):
                return counted_runs(raw,files.get) if is_counted(raw) else packed_runs(raw)

            if not args.scan_inodes:
                if not args.lobmap:
                    runs = direct_vector(inode)
                elif is_counted(inode) and direct_vector(inode) != runs:
                    raise ValueError("LOBMAP contradicts counted INODE")
            donors = []
            if args.shared_lob:
                if args.lobmap or len(args.shared_lob)>32:
                    raise ValueError("expected at most 32 donors without LOBMAP")
                for locator,digest in args.shared_lob:
                    donor = _securefile(bytes.fromhex(locator))
                    if not donor or donor.get("error") != "out_of_line_inode":
                        raise ValueError("invalid donor locator")
                    descriptor = bytes.fromhex(donor["inode_hex"])
                    vector = None if not descriptor and args.scan_inodes else direct_vector(descriptor)
                    donors.append((bytes.fromhex(donor["lob_id"]),vector,digest))
            if args.scan_inodes:
                fid,length = args.scan_inodes
                if donors or args.owner_sha256:
                    try:
                        direct_vector(inode)
                    except ValueError:
                        pass
                    else:
                        raise ValueError("use the existing direct INODE without --scan-inodes")
                if fid not in files:
                    raise ValueError("scan datafile not supplied")
                spec = {hashlib.sha256(args.locator).hexdigest():
                        dict(sha256=args.sha256,length=length,mine_missing=True)}
                scanner = LobResolver(files[fid],forensic=True,secure_maps=spec,
                                      files={n:f for n,f in files.items() if n != fid})
                scanner.expected_rfile = fid
                report = (scan_shared(scanner,lid,files.get,args.sha256,length,donors,
                                      owner_hashes=args.owner_sha256)
                          if donors or args.owner_sha256 else scanner.fragments(args.locator))
                if (report.get("ordering_source") not in ("bucket_inode_candidate","shared_bucket_candidate","joined_inode_candidates")
                        or report.get("sha256") != args.sha256 or report.get("length") != length):
                    raise ValueError("missing verified bucket INODE route")
            elif args.shared_lob:
                report = read_shared(lid,runs,files.get,args.sha256,donors)
                report["ordering_source"] = "shared_inode_candidate"
            else:
                report = read_runs(lid, runs, files.get, expected=args.sha256)
                report["ordering_source"] = ("lobmap" if args.lobmap else
                                             "counted_inode_candidate" if is_counted(inode) else
                                             "short_inode" if len(runs)==1 else "packed_candidate")
        data = bytes.fromhex(report.pop("hex"))
        report.update(export_stream(args.output, BytesIO(data), len(data), args.sha256))
        report["lob_id"] = lid.hex()
        print(json.dumps(report))
    except (ValueError, OSError, ObfIOError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
