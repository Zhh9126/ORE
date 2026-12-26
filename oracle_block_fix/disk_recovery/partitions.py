"""Read-only GPT/MBR/EBR parsing with explicit CRC and geometry validation."""
import os
import struct
import uuid
import zlib


class PartitionError(ValueError):
    pass


def _read(f, offset, length, size):
    if offset < 0 or length < 0 or offset + length > size:
        raise PartitionError('partition metadata outside image')
    f.seek(offset)
    data = f.read(length)
    if len(data) != length:
        raise PartitionError('truncated partition metadata')
    return data


def filesystem(f, offset, length, size, backup=True):
    head = _read(f, offset, min(1082, length), size)
    if head[3:11] == b'NTFS    ' and head[510:512] == b'\x55\xaa':
        return 'ntfs'
    if head[:4] == b'XFSB':
        return 'xfs'
    if len(head) >= 1082 and head[1080:1082] == b'\x53\xef':
        return 'ext4'
    # A damaged primary NTFS VBR may still have a backup at partition end.
    for sector in ((512, 4096) if backup else ()):
        if length >= sector:
            tail = _read(f, offset + length - sector, 512, size)
            if tail[3:11] == b'NTFS    ' and tail[510:512] == b'\x55\xaa':
                from windows_recovery.ntfs_volume import parse_boot
                try:
                    geometry = parse_boot(tail, length)
                except ValueError:
                    continue
                if geometry['sector_size'] == sector and geometry['volume_bytes'] in (length, length - sector):
                    return 'ntfs-backup'
    return 'unknown'


def _gpt(f, size, sector, lba):
    block = _read(f, lba * sector, sector, size)
    if block[:8] != b'EFI PART':
        raise PartitionError('GPT signature missing')
    revision, header_size, expected, reserved = struct.unpack_from('<IIII', block, 8)
    if revision != 0x10000 or not 92 <= header_size <= sector or reserved:
        raise PartitionError('unsupported GPT header layout')
    header = bytearray(block[:header_size])
    header[16:20] = bytes(4)
    if zlib.crc32(header) & 0xFFFFFFFF != expected:
        raise PartitionError('GPT header CRC mismatch')
    current, alternate, first, last = struct.unpack_from('<QQQQ', block, 24)
    array_lba, count, width, crc = struct.unpack_from('<QIII', block, 72)
    last_lba = size // sector - 1
    if (current != lba or alternate not in (1, last_lba) or current == alternate or
            not 1 < first <= last < last_lba or not 0 < count <= 16384 or
            width < 128 or width > 4096 or width % 8):
        raise PartitionError('invalid GPT geometry')
    array_size = count * width
    array_end = array_lba + (array_size + sector - 1) // sector
    if (lba == 1 and not 1 < array_lba < array_end <= first) or (
            lba == last_lba and not last < array_lba < array_end <= last_lba):
        raise PartitionError('GPT array overlaps usable blocks or header')
    entries = _read(f, array_lba * sector, array_size, size)
    if zlib.crc32(entries) & 0xFFFFFFFF != crc:
        raise PartitionError('GPT entry-array CRC mismatch')
    result = []
    for index in range(count):
        entry = entries[index * width:(index + 1) * width]
        if entry[:16] == bytes(16):
            continue
        start, end = struct.unpack_from('<QQ', entry, 32)
        if not first <= start <= end <= last:
            raise PartitionError('GPT partition exceeds usable range')
        name = entry[56:128].decode('utf-16-le', errors='strict').rstrip('\x00')
        result.append({'id': str(index + 1), 'start_lba': start, 'end_lba': end,
                       'offset': start * sector, 'length': (end - start + 1) * sector,
                       'type': str(uuid.UUID(bytes_le=entry[:16])), 'name': name})
    return result, {'disk_guid': str(uuid.UUID(bytes_le=block[56:72])),
                    'first_usable': first, 'last_usable': last, 'array_crc': crc}


def _entries(block):
    if block[510:512] != b'\x55\xaa':
        raise PartitionError('MBR/EBR signature missing')
    result = []
    for index in range(4):
        off = 446 + index * 16
        kind = block[off + 4]
        start, count = struct.unpack_from('<II', block, off + 8)
        if kind or count:
            if not kind or not count:
                raise PartitionError('inconsistent MBR partition entry')
            result.append((index, kind, start, count))
    return result


def _mbr(f, size, sector):
    entries = _entries(_read(f, 0, 512, size))
    extended = (0x05, 0x0F, 0x85)
    result, containers = [], []
    def add(number, kind, start, count, container=None):
        end = start + count
        if start <= 0 or end * sector > size or (container and not container[0] < start < end <= container[1]):
            raise PartitionError('MBR/EBR partition outside container or image')
        result.append({'id': str(number), 'offset': start * sector,
                       'length': count * sector, 'start_lba': start, 'end_lba': end - 1,
                       'type': '%02x' % kind, 'name': ''})
    for index, kind, start, count in entries:
        if kind == 0xEE:
            raise PartitionError('protective MBR requires a valid GPT')
        if kind in extended:
            if start <= 0 or (start + count) * sector > size:
                raise PartitionError('invalid extended container')
            containers.append((start, start + count))
        else:
            add(index + 1, kind, start, count)
    number = 5
    visited = set()
    for base, limit in containers:
        current = base
        while current:
            if current in visited or len(visited) >= 4096 or not base <= current < limit:
                raise PartitionError('cyclic or invalid EBR chain')
            visited.add(current)
            rows = _entries(_read(f, current * sector, 512, size))
            if any(index > 1 for index, *_ in rows):
                raise PartitionError('unsupported EBR extra entries')
            nxt = 0
            for index, kind, start, count in rows:
                if index == 0:
                    if kind in extended:
                        raise PartitionError('invalid EBR logical data entry')
                    add(number, kind, current + start, count, (base, limit))
                    number += 1
                else:
                    if kind not in extended or base + start + count > limit:
                        raise PartitionError('invalid EBR link')
                    nxt = base + start
            current = nxt
    if not result:
        raise PartitionError('no data partitions')
    return result


def discover(image, sector_size=None):
    size = os.stat(image).st_size
    if sector_size not in (None, 512, 4096):
        raise PartitionError('sector size must be 512 or 4096')
    choices, errors = [], []
    with open(image, 'rb') as f:
        whole = filesystem(f, 0, size, size, backup=False) if size >= 512 else 'unknown'
        if whole != 'unknown':
            return {'scheme': 'volume', 'sector_size': sector_size, 'warnings': [],
                    'partitions': [{'id': '0', 'offset': 0, 'length': size, 'filesystem': whole, 'name': ''}]}
        initial = _read(f, 0, 512, size)
        try:
            mbr_rows = _entries(initial)
        except PartitionError:
            mbr_rows = []
        if not mbr_rows and filesystem(f, 0, size, size) == 'ntfs-backup':
            return {'scheme': 'volume', 'sector_size': sector_size, 'warnings': ['primary VBR unavailable'],
                    'partitions': [{'id': '0', 'offset': 0, 'length': size, 'filesystem': 'ntfs-backup', 'name': ''}]}
        protective = any(kind == 0xEE for _, kind, _, _ in mbr_rows)
        for sector in ([sector_size] if sector_size else [512, 4096]):
            if size % sector:
                continue
            try:
                primary = _read(f, sector, 8, size) == b'EFI PART'
                if primary or protective:
                    parts, metadata = _gpt(f, size, sector, 1)
                    warnings = []
                    # Compare a valid alternate copy, rather than accepting stale conflicts.
                    alternate, other = _gpt(f, size, sector, size // sector - 1)
                    if metadata != other or parts != alternate:
                        raise PartitionError('GPT primary/backup disagreement')
                    scheme = 'gpt'
                else:
                    parts, warnings, scheme = _mbr(f, size, sector), [], 'mbr'
                ordered = sorted(parts, key=lambda p: p['offset'])
                if any(a['offset'] + a['length'] > b['offset'] for a, b in zip(ordered, ordered[1:])):
                    raise PartitionError('overlapping data partitions')
                for part in parts:
                    part['filesystem'] = filesystem(f, part['offset'], part['length'], size)
                choices.append({'scheme': scheme, 'sector_size': sector, 'warnings': warnings, 'partitions': parts})
            except (ValueError, OSError) as exc:
                errors.append('%d: %s' % (sector, exc))
    if len(choices) > 1:
        scores = [sum(p['filesystem'] != 'unknown' for p in c['partitions']) for c in choices]
        best = max(scores)
        choices = [c for c, score in zip(choices, scores) if score == best]
    if len(choices) != 1:
        raise PartitionError('ambiguous or invalid partition layout; set SECTOR=512/4096; ' + '; '.join(errors))
    return choices[0]
