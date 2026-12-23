"""Read-only FAT32 directory inventory; names are metadata, not output paths."""
from dataclasses import dataclass
import struct
from .fat32_geometry import FAT32Error, inspect_chain


@dataclass(frozen=True)
class Entry:
    offset: int
    short_raw: bytes
    long_name: str
    cluster: int
    size: int
    deleted: bool
    directory: bool
    issues: tuple


def checksum(raw):
    if len(raw) != 11:
        raise FAT32Error("short_name_length")
    value = 0
    for byte in raw:
        value = (((value & 1) << 7) | (value >> 1))
        value = (value + byte) & 255
    return value


def long_name(parts, raw):
    if not 1 <= len(parts) <= 20:
        raise FAT32Error("lfn_count")
    for i, part in enumerate(parts):
        ordinal = len(parts) - i
        if (len(part) != 32 or part[0] != (ordinal | (64 if i == 0 else 0))
                or part[11] != 15 or part[12] or part[26:28] != b"\0\0"
                or part[13] != checksum(raw)):
            raise FAT32Error("lfn_binding")
    data = b"".join(p[1:11]+p[14:26]+p[28:32] for p in reversed(parts))
    units = list(struct.unpack("<" + "H"*(len(data)//2), data))
    if 0 in units:
        end = units.index(0)
        if end <= (len(parts)-1)*13 or any(u != 65535 for u in units[end+1:]):
            raise FAT32Error("lfn_padding")
        units = units[:end]
    if not 1 <= len(units) <= 255 or 65535 in units:
        raise FAT32Error("lfn_length")
    try:
        name = struct.pack("<"+"H"*len(units), *units).decode("utf-16-le")
    except UnicodeError as exc:
        raise FAT32Error("lfn_encoding") from exc
    if name in (".", "..") or any(ord(c)<32 or c in '/\\:*?"<>|' for c in name):
        raise FAT32Error("lfn_unsafe")
    return name


def inventory(g, data):
    """Parse a complete logical directory, including fragmented LFN sets.

    Deleted entries are candidates only; never infer their lost first byte
    or attach a deleted LFN. Return entries and orphan LFN offsets.
    """
    if len(data) % 32 or len(data) > 65536*32:
        raise FAT32Error("directory_bounds")
    entries, orphans, pending = [], [], []
    for offset in range(0, len(data), 32):
        p = bytes(data[offset:offset+32])
        if p[0] == 0:
            break
        if p[11] == 15:
            if p[0] == 229 or len(pending) >= 20 or p[0] & 64:
                orphans.extend(o for o, _ in pending)
                pending.clear()
            if p[0] == 229:
                orphans.append(offset)
            else:
                pending.append((offset,p))
            continue
        deleted = p[0] == 229
        issues = []
        name = None
        if pending:
            try:
                if deleted or p[11] & 8:
                    raise FAT32Error("lfn_unbound")
                name = long_name([v for _,v in pending],p[:11])
            except FAT32Error as exc:
                issues.append(exc.code)
                orphans.extend(o for o,_ in pending)
            pending.clear()
        if p[11] & 8:
            continue
        high, low = struct.unpack_from("<H",p,20)[0], struct.unpack_from("<H",p,26)[0]
        cluster = (high << 16) | low
        size = struct.unpack_from("<I",p,28)[0]
        directory = bool(p[11] & 16)
        if p[:11] in (b".          ", b"..         "):
            continue
        if p[11] & 192:
            issues.append("reserved_attributes")
        if directory and size:
            issues.append("directory_size")
        if cluster == 0:
            if directory or size:
                issues.append("missing_cluster")
        elif not 2 <= cluster <= min(g.clusters+1,0x0fffffef):
            issues.append("cluster_range")
        elif not directory and not size:
            issues.append("unexpected_cluster")
        if deleted:
            issues.append("deleted_unverified")
        entries.append(Entry(offset,p[:11],name,cluster,size,deleted,directory,tuple(issues)))
    orphans.extend(o for o,_ in pending)
    return tuple(entries), tuple(orphans)


def read_directory(g, read_at, first):
    """Read bounded directory chain from an immutable volume snapshot."""
    unit = g.sector*g.spc
    chain = inspect_chain(g,read_at,first,max_clusters=min(65536*32//unit,1000000))
    chunks = []
    for cluster in chain:
        if cluster > 0x0fffffef:
            raise FAT32Error("cluster_range")
        chunk = read_at(g.cluster_offset(cluster),unit)
        if len(chunk) != unit:
            raise FAT32Error("directory_short_read")
        chunks.append(chunk)
    return inventory(g,b"".join(chunks))
