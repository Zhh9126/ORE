"""Conservative FAT32 metadata inspection; never writes the source."""
from dataclasses import dataclass
import struct


class FAT32Error(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Geometry:
    sector: int
    spc: int
    reserved: int
    fats: int
    fat_sectors: int
    total: int
    clusters: int
    root: int
    active: int
    mirrored: bool
    backup: int

    @property
    def data_start(self):
        return self.reserved + self.fats * self.fat_sectors

    def cluster_offset(self, cluster):
        if not 2 <= cluster <= self.clusters + 1:
            raise FAT32Error("cluster_range")
        return (self.data_start + (cluster - 2) * self.spc) * self.sector


def parse_boot(boot, volume_bytes):
    if len(boot) < 512 or boot[510:512] != b"\x55\xaa":
        raise FAT32Error("boot_signature")
    u16 = lambda p: struct.unpack_from("<H", boot, p)[0]
    u32 = lambda p: struct.unpack_from("<I", boot, p)[0]
    sector, spc, reserved, fats = u16(11), boot[13], u16(14), boot[16]
    if sector not in (512, 1024, 2048, 4096) or spc not in (1, 2, 4, 8, 16, 32, 64, 128):
        raise FAT32Error("geometry")
    if len(boot) < sector or sector * spc > 32768 or not reserved or fats not in (1, 2):
        raise FAT32Error("unsupported_geometry")
    if u16(17) or u16(19) or u16(22) or u16(42):
        raise FAT32Error("not_supported_fat32")
    total, size, flags, root, backup = u32(32), u32(36), u16(40), u32(44), u16(50)
    start = reserved + fats * size
    if not size or total <= start or total * sector > volume_bytes:
        raise FAT32Error("volume_bounds")
    count = (total - start) // spc
    if not 65525 <= count <= 0x0fffffee:
        raise FAT32Error("cluster_count")
    if size * sector // 4 < count + 2:
        raise FAT32Error("fat_capacity")
    if flags & 0xff70:
        raise FAT32Error("reserved_flags")
    mirrored = not bool(flags & 0x80)
    active = 0 if mirrored else flags & 15
    if active >= fats or not 2 <= root <= count + 1 or backup >= reserved:
        raise FAT32Error("boot_reference")
    return Geometry(sector, spc, reserved, fats, size, total, count, root, active, mirrored, backup)


def verify_backup(primary, backup, volume_bytes):
    g = parse_boot(primary, volume_bytes)
    if not g.backup or parse_boot(backup, volume_bytes) != g:
        raise FAT32Error("backup_mismatch")
    return g


def inspect_chain(g, read_at, first, max_clusters=100000, file_size=None):
    """Return complete cluster chain or raise; offsets relative to volume.

    read_at(offset, length) must read an immutable source snapshot.
    No ownership, deleted-file or database consistency guarantee.
    """
    if not 1 <= max_clusters <= 1000000:
        raise FAT32Error("chain_limit")
    expected = None
    if file_size is not None:
        if not 0 <= file_size <= 0xffffffff:
            raise FAT32Error("file_size")
        expected = (file_size + g.sector * g.spc - 1) // (g.sector * g.spc)
        if expected == 0:
            if first != 0:
                raise FAT32Error("chain_length")
            return ()
        if expected > max_clusters:
            raise FAT32Error("chain_limit")
    seen, chain = set(), []
    current = first
    while True:
        g.cluster_offset(current)
        if current in seen:
            raise FAT32Error("chain_cycle")
        if len(chain) >= max_clusters:
            raise FAT32Error("chain_limit")
        seen.add(current)
        chain.append(current)
        values = []
        for index in range(g.fats) if g.mirrored else (g.active,):
            offset = (g.reserved + index * g.fat_sectors) * g.sector + current * 4
            raw = read_at(offset, 4)
            if len(raw) != 4:
                raise FAT32Error("fat_short_read")
            values.append(struct.unpack("<I", raw)[0] & 0x0fffffff)
        if any(v != values[0] for v in values):
            raise FAT32Error("fat_mirror_conflict")
        nxt = values[0]
        if nxt >= 0x0ffffff8:
            if expected is not None and len(chain) != expected:
                raise FAT32Error("chain_length")
            return tuple(chain)
        if nxt < 2 or nxt >= 0x0ffffff0:
            raise FAT32Error("invalid_link")
        if expected is not None and len(chain) >= expected:
            raise FAT32Error("chain_length")
        current = nxt
