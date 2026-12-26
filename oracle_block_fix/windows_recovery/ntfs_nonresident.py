"""Read bounded uncompressed NTFS nonresident DATA and metadata streams."""
import os
import hashlib
import struct
from pathlib import Path
from linux_recovery.partition_view import PartitionView


def parse_attribute(raw, *, expected_type=0x80, allow_named=False):
    if len(raw) < 64 or struct.unpack_from('<I', raw)[0] != expected_type or raw[8] != 1:
        raise ValueError('expected nonresident attribute type 0x%X' % expected_type)
    name_length = raw[9]
    name_offset = struct.unpack_from('<H', raw, 10)[0]
    mapping_offset = struct.unpack_from('<H', raw, 32)[0]
    if name_length and (not allow_named or name_offset < 64 or name_offset % 2 or
                        name_offset + name_length * 2 > mapping_offset):
        raise ValueError('named nonresident attribute is not permitted or has invalid name bounds')
    if not name_length and name_offset:
        raise ValueError('nonresident attribute has name offset without a name')
    try:
        name = (raw[name_offset:name_offset + name_length * 2].decode('utf-16-le')
                if name_length else '')
    except UnicodeDecodeError as exc:
        raise ValueError('invalid nonresident attribute UTF-16 name') from exc
    if struct.unpack_from('<I', raw, 4)[0] != len(raw):
        raise ValueError('nonresident attribute length mismatch')
    flags = struct.unpack_from('<H', raw, 12)[0]
    if flags & ~0x8000 or struct.unpack_from('<H', raw, 34)[0]:
        raise ValueError('compressed or encrypted DATA is not supported')
    lowest, highest = struct.unpack_from('<QQ', raw, 16)
    offset = struct.unpack_from('<H', raw, 32)[0]
    minimum = 72 if flags & 0x8000 else 64
    if highest < lowest or highest >= 1 << 63 or not minimum <= offset < len(raw):
        raise ValueError('invalid VCN range or mapping-pairs bounds')
    allocated, size, initialized = struct.unpack_from('<QQQ', raw, 40)
    if initialized > size or size >= 1 << 63:
        raise ValueError('invalid DATA size or initialized length')
    runs, vcn, lcn = [], lowest, 0
    while offset < len(raw):
        header = raw[offset]
        offset += 1
        if header == 0:
            if vcn != highest + 1:
                raise ValueError('mapping-pairs VCN coverage mismatch')
            return {'runs': runs, 'size': size, 'initialized': initialized,
                    'allocated': allocated, 'lowest_vcn': lowest,
                    'highest_vcn': highest, 'name': name, 'type': expected_type}
        length_bytes, delta_bytes = header & 15, header >> 4
        if not 1 <= length_bytes <= 8 or delta_bytes > 8 or offset + length_bytes + delta_bytes > len(raw):
            raise ValueError('truncated or invalid mapping-pairs entry')
        count = int.from_bytes(raw[offset:offset + length_bytes], 'little')
        offset += length_bytes
        if not count or vcn + count > highest + 1:
            raise ValueError('invalid mapping-pairs run length')
        physical = None
        if delta_bytes:
            lcn += int.from_bytes(raw[offset:offset + delta_bytes], 'little', signed=True)
            if lcn < 0 or lcn >= 1 << 63:
                raise ValueError('mapping-pairs physical address outside range')
            physical = lcn
        runs.append((vcn, physical, count))
        offset += delta_bytes
        vcn += count
    raise ValueError('mapping-pairs terminator missing')




def _read_nonresident_spec(image, spec, *, cluster_size, offset=0, length=None,
                           max_bytes=64 * 1024 * 1024):
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 0:
        raise ValueError('max_bytes must be a non-negative integer')
    if not isinstance(cluster_size, int) or isinstance(cluster_size, bool) or cluster_size <= 0:
        raise ValueError('cluster_size must be a positive integer')
    if spec['size'] > max_bytes:
        raise ValueError('nonresident attribute exceeds configured read limit')
    if length is None:
        length = os.stat(image).st_size - offset
    with PartitionView(image, offset, length) as view:
        coverage = 0
        for vcn, lcn, count in spec['runs']:
            if vcn != coverage or count <= 0:
                raise ValueError('nonresident attribute has a VCN gap')
            if lcn is not None and (lcn < 0 or (lcn + count) * cluster_size > length):
                raise ValueError('nonresident attribute run exceeds selected volume')
            coverage += count
        if spec['size'] > coverage * cluster_size:
            raise ValueError('nonresident attribute size exceeds run coverage')
        out = bytearray(spec['size'])
        for vcn, lcn, count in spec['runs']:
            start = vcn * cluster_size
            end = min(start + count * cluster_size, spec['initialized'])
            if lcn is None or start >= end:
                continue
            view.seek(lcn * cluster_size)
            chunk = view.read(end - start)
            if len(chunk) != end - start:
                raise OSError('truncated nonresident attribute run')
            out[start:end] = chunk
        return bytes(out)


def read_nonresident_value(image, raw, *, cluster_size, offset=0, length=None,
                           max_bytes=64 * 1024 * 1024):
    """Read one bounded nonresident attribute stream."""
    spec = parse_attribute(raw, expected_type=struct.unpack_from('<I', raw)[0],
                           allow_named=True)
    return _read_nonresident_spec(image, spec, cluster_size=cluster_size,
                                  offset=offset, length=length, max_bytes=max_bytes)


def read_nonresident_segments(image, raw_segments, *, cluster_size, offset=0,
                              length=None, max_bytes=64 * 1024 * 1024):
    """Read a nonresident stream assembled from ATTRIBUTE_LIST extents.

    Every segment must describe the same attribute type/name and the merged
    VCN map must be contiguous from zero. Data is streamed from the selected
    volume with sparse and uninitialized regions represented as zeroes.
    """
    merged = merge_nonresident_attributes(raw_segments)
    value = _read_nonresident_spec(image, merged, cluster_size=cluster_size,
                                   offset=offset, length=length, max_bytes=max_bytes)
    return value

def merge_nonresident_attributes(attributes):
    """Merge unnamed nonresident DATA extents, failing closed on gaps or drift."""
    if not isinstance(attributes, (list, tuple)) or not attributes:
        raise ValueError('at least one nonresident DATA attribute is required')
    parsed = [parse_attribute(item, allow_named=True) for item in attributes]
    if len({(item['type'], item['name']) for item in parsed}) != 1:
        raise ValueError('nonresident extents belong to different attribute streams')
    parsed.sort(key=lambda item: item['lowest_vcn'])
    first = parsed[0]
    if first['lowest_vcn'] != 0:
        raise ValueError('nonresident DATA stream is missing its base VCN extent')
    expected_vcn = 0
    merged_runs = []
    for item in parsed:
        if item['lowest_vcn'] != expected_vcn:
            raise ValueError('nonresident DATA attribute extents overlap or have a VCN gap')
        for field in ('size', 'initialized', 'allocated'):
            value = item[field]
            if value not in (0, first[field]):
                raise ValueError('nonresident DATA extent size metadata mismatch')
        for vcn, lcn, count in item['runs']:
            if vcn != expected_vcn or count <= 0:
                raise ValueError('nonresident DATA mapping-pairs are not contiguous')
            merged_runs.append((vcn, lcn, count))
            expected_vcn += count
        if expected_vcn != item['highest_vcn'] + 1:
            raise ValueError('nonresident DATA extent does not cover its declared VCN range')
    return {'runs': merged_runs, 'size': first['size'],
            'initialized': first['initialized'], 'allocated': first['allocated'],
            'lowest_vcn': 0, 'highest_vcn': expected_vcn - 1,
            'name': first['name'], 'type': first['type'],
            'segments': len(parsed), 'complete_vcn_chain': True}


def export_stream(image, target, spec, *, cluster_size, offset=0, length=None, integrity=None, cancelled=None):
    """Stream initialized bytes, leaving sparse/uninitialized regions zeroed.

    Geometry must come from the source NTFS volume. No boot-sector discovery
    or attribute-list merging is performed by this function.
    """
    if (not isinstance(cluster_size, int) or cluster_size < 512 or
            cluster_size > 2 * 1024 * 1024 or cluster_size & (cluster_size - 1)):
        raise ValueError('known power-of-two NTFS cluster_size required')
    if length is None:
        length = os.stat(image).st_size - offset
    target = Path(target)
    with PartitionView(image, offset, length) as view:
        coverage = 0
        for vcn, lcn, count in spec['runs']:
            if vcn != coverage or count <= 0:
                raise ValueError('non-contiguous logical mapping-pairs')
            if lcn is not None and (lcn < 0 or (lcn + count) * cluster_size > length):
                raise ValueError('DATA run exceeds selected partition')
            coverage += count
        if spec['size'] > coverage * cluster_size or not 0 <= spec['initialized'] <= spec['size']:
            raise ValueError('DATA size exceeds mapping-pairs coverage')
        digest = hashlib.sha256()
        zeroes = bytes(1024 * 1024)
        def hash_zeroes(count):
            while count:
                n = min(count, len(zeroes))
                digest.update(zeroes[:n])
                count -= n
        created = False
        try:
            with target.open('xb') as dest:
                created = True
                for vcn, lcn, count in spec['runs']:
                    position = vcn * cluster_size
                    logical_end = min(position + count * cluster_size, spec['size'])
                    if position >= logical_end:
                        break
                    end = min(logical_end, spec['initialized'])
                    if lcn is None or position >= end:
                        hash_zeroes(logical_end - position)
                        continue
                    view.seek(lcn * cluster_size)
                    dest.seek(position)
                    while position < end:
                        if cancelled is not None and cancelled():
                            raise InterruptedError('NTFS export cancelled')
                        chunk = view.read(min(1024 * 1024, end - position))
                        if not chunk:
                            raise OSError('truncated NTFS DATA run')
                        if dest.write(chunk) != len(chunk):
                            raise OSError('short NTFS recovery output write')
                        digest.update(chunk)
                        position += len(chunk)
                    hash_zeroes(logical_end - position)
                dest.truncate(spec['size'])
                dest.flush()
                os.fsync(dest.fileno())
            from disk_recovery.integrity import verify_export
            verified = verify_export(target, digest.hexdigest(), spec['size'])
            if integrity is not None:
                integrity.update(verified)
        except Exception:
            if created:
                target.unlink(missing_ok=True)
            raise
    return spec['size']
