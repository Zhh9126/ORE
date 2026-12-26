"""Conservative exFAT 1.00 read-only geometry and cluster-chain inspection.

Microsoft exFAT specification sections 3, 4, 5, 7.1.
No source writes, directory ownership inference or database compatibility claims.
"""
from dataclasses import dataclass
from struct import unpack_from


class ExfatError(ValueError):
    """Invalid or unsupported metadata; message is a stable error code."""


@dataclass(frozen=True)
class Geometry:
    sector: int
    sectors_per_cluster: int
    volume: int
    fat_offset: int
    fat_length: int
    heap: int
    count: int
    root: int
    fats: int
    active: int | None


def boot_checksum(data: bytes) -> int:
    value = 0
    for i, byte in enumerate(data):
        if i not in (106, 107, 112):
            value = (((value >> 1) | ((value & 1) << 31)) + byte) & 0xffffffff
    return value


def parse_boot(region: bytes, sector: int, image_size: int, *, backup=False) -> Geometry:
    if sector not in (512, 1024, 2048, 4096):
        raise ExfatError("sector_size")
    if len(region) != 12 * sector:
        raise ExfatError("boot_truncated")
    if (region[:3] != b"\xeb\x76\x90" or region[3:11] != b"EXFAT   "
            or any(region[11:64]) or region[510:512] != b"\x55\xaa"):
        raise ExfatError("boot_signature")
    if any(region[(i+1)*sector-4:(i+1)*sector] != b"\x00\x00\x55\xaa"
           for i in range(1, 9)):
        raise ExfatError("extended_signature")
    checksum = boot_checksum(region[:11*sector])
    if region[11*sector:] != checksum.to_bytes(4, "little") * (sector//4):
        raise ExfatError("boot_checksum")
    volume = unpack_from("<Q", region, 72)[0]
    fat, length, heap, count, root = unpack_from("<IIIII", region, 80)
    revision, flags = unpack_from("<HH", region, 104)
    shift, cluster_shift, fats = region[108:111]
    if revision != 0x100 or shift != sector.bit_length()-1 or cluster_shift > 25-shift:
        raise ExfatError("unsupported_geometry")
    spc = 1 << cluster_shift
    if not (fats in (1, 2) and 24 <= fat and 1 <= count <= 0xfffffff5
            and length*sector >= (count+2)*4 and fat+length*fats <= heap
            and volume >= (1<<20)//sector and heap+count*spc <= volume
            and count == min((volume-heap)//spc, 0xfffffff5)
            and 2 <= root <= count+1 and volume*sector <= image_size):
        raise ExfatError("volume_bounds")
    if not backup and fats == 1 and flags & 1:
        raise ExfatError("active_fat")
    return Geometry(sector, spc, volume, fat, length, heap, count, root,
                    fats, None if backup and fats == 2 else (flags & 1 if fats == 2 else 0))


def cluster_offset(g: Geometry, cluster: int) -> int:
    if not 2 <= cluster <= g.count+1:
        raise ExfatError("cluster_bounds")
    return (g.heap+(cluster-2)*g.sectors_per_cluster)*g.sector


def allocated(g: Geometry, bitmap: bytes, cluster: int) -> bool:
    cluster_offset(g, cluster)
    if len(bitmap) < (g.count+7)//8:
        raise ExfatError("bitmap_truncated")
    index = cluster-2
    return bool(bitmap[index//8] & (1 << (index%8)))


def inspect_chain(g: Geometry, fat: bytes, bitmap: bytes, first: int,
                  expected_clusters: int, *, max_clusters: int = 100000) -> tuple:
    """Inspect caller-supplied active FAT/bitmap pair; does not prove ownership."""
    if g.active is None:
        raise ExfatError("active_fat_unknown")
    if not 1 <= expected_clusters <= min(g.count, max_clusters):
        raise ExfatError("chain_budget")
    if len(fat) < (g.count+2)*4:
        raise ExfatError("fat_truncated")
    chain = []
    seen = set()
    current = first
    for i in range(expected_clusters):
        cluster_offset(g, current)
        if current in seen:
            raise ExfatError("chain_cycle")
        if not allocated(g, bitmap, current):
            raise ExfatError("cluster_unallocated")
        seen.add(current)
        chain.append(current)
        nxt = unpack_from("<I", fat, current*4)[0]
        if nxt == 0xfffffff7:
            raise ExfatError("bad_cluster")
        if nxt == 0xffffffff:
            if i != expected_clusters-1:
                raise ExfatError("chain_short")
            return tuple(chain)
        if not 2 <= nxt <= g.count+1:
            raise ExfatError("invalid_link")
        if nxt in seen:
            raise ExfatError("chain_cycle")
        current = nxt
    raise ExfatError("chain_long")
