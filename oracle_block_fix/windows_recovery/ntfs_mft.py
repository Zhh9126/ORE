"""NTFS 3.x resident-file recovery from an exported, raw $MFT stream.

Input must retain on-disk USA words and use fixed-size FILE records. This
module does not locate $MFT in a volume or resolve nonresident data runs.
"""
import argparse
import json
import struct
from pathlib import Path


class NtfsError(ValueError):
    pass


def restore_fixups(raw):
    """Validate every 512-byte USA stride before restoring any saved words."""
    size = len(raw)
    if size < 512 or size > 65536 or size % 512 or raw[:4] != b'FILE':
        raise NtfsError('invalid FILE record size or signature')
    offset, count = struct.unpack_from('<HH', raw, 4)
    if count != size // 512 + 1 or offset < 42 or offset % 2 or offset + count * 2 > 510:
        raise NtfsError('invalid update sequence array')
    sequence = raw[offset:offset + 2]
    for index in range(1, count):
        if raw[index * 512 - 2:index * 512] != sequence:
            raise NtfsError('update sequence mismatch: torn or invalid record')
    data = bytearray(raw)
    for index in range(1, count):
        data[index * 512 - 2:index * 512] = raw[offset + index * 2:offset + index * 2 + 2]
    return bytes(data)


def parse_record(raw):
    record = restore_fixups(raw)
    first, flags = struct.unpack_from('<HH', record, 20)
    used, allocated = struct.unpack_from('<II', record, 24)
    usa_offset, usa_count = struct.unpack_from('<HH', record, 4)
    if (allocated != len(record) or not 48 <= first <= used <= allocated or
            first % 8 or usa_offset + usa_count * 2 > first):
        raise NtfsError('invalid FILE record bounds')
    if struct.unpack_from('<Q', record, 32)[0]:
        raise NtfsError('extension record requires base/attribute-list resolution')
    result = {'deleted': not bool(flags & 1), 'directory': bool(flags & 2), 'name': ''}
    data = None
    names = []
    offset = first
    while offset + 4 <= used:
        kind = struct.unpack_from('<I', record, offset)[0]
        if kind == 0xFFFFFFFF:
            if not result['directory'] and data is None:
                raise NtfsError('unnamed DATA attribute unavailable')
            result['data'] = data
            if names:
                result['name'] = min(names, key=lambda pair: pair[0])[1]
            return result
        if offset + 16 > used:
            raise NtfsError('truncated attribute header')
        length = struct.unpack_from('<I', record, offset + 4)[0]
        form, name_length = struct.unpack_from('<BB', record, offset + 8)
        name_offset, attr_flags = struct.unpack_from('<HH', record, offset + 10)
        if form not in (0, 1) or length < (24 if form == 0 else 64) or length % 8 or offset + length > used:
            raise NtfsError('invalid attribute bounds or form')
        if name_length and (name_offset < 16 or name_offset + name_length * 2 > length):
            raise NtfsError('invalid attribute name bounds')
        if kind == 0x20:
            raise NtfsError('ATTRIBUTE_LIST recovery not implemented')
        if kind == 0x80 and name_length == 0 and (form or attr_flags):
            raise NtfsError('nonresident, compressed, sparse or encrypted DATA not supported')
        if form == 0:
            value_length, value_offset = struct.unpack_from('<IH', record, offset + 16)
            if value_offset < 24 or value_offset + value_length > length:
                raise NtfsError('invalid resident attribute value bounds')
            value = record[offset + value_offset:offset + value_offset + value_length]
            if kind == 0x30:
                if len(value) < 66 or 66 + value[64] * 2 > len(value):
                    raise NtfsError('invalid FILE_NAME attribute')
                try:
                    name = value[66:66 + value[64] * 2].decode('utf-16-le')
                except UnicodeDecodeError as exc:
                    raise NtfsError('invalid UTF-16 filename') from exc
                names.append((0 if value[65] in (1, 3) else 1, name))
            if kind == 0x80 and name_length == 0:
                if data is not None:
                    raise NtfsError('ambiguous unnamed DATA attributes')
                data = value
        offset += length
    raise NtfsError('missing attribute terminator')


def recover_mft(source, outdir, *, record_size=1024, deleted_only=True):
    """Export resident unnamed streams with generated, collision-safe names."""
    if (not isinstance(record_size, int) or record_size < 512 or
            record_size > 65536 or record_size % 512):
        raise NtfsError('record_size must be a multiple of 512 between 512 and 65536')
    output = Path(outdir)
    output.mkdir(parents=True, exist_ok=True)
    results = []
    with open(source, 'rb') as stream:
        index = 0
        while True:
            raw = stream.read(record_size)
            if not raw:
                break
            entry = {'record': index, 'recovered': False, 'output': '', 'error': ''}
            index += 1
            if len(raw) == record_size and not any(raw):
                continue
            try:
                if len(raw) != record_size:
                    raise NtfsError('truncated MFT record at end of stream')
                item = parse_record(raw)
                payload = item.pop('data')
                entry.update(item)
                if item['directory'] or (deleted_only and not item['deleted']):
                    continue
                target = output / ('ntfs_record_%d.bin' % entry['record'])
                # Never use untrusted FILE_NAME values as destination paths.
                with target.open('xb') as dest:
                    try:
                        if dest.write(payload) != len(payload):
                            raise OSError('short NTFS recovery output write')
                    except Exception:
                        dest.close()
                        target.unlink()
                        raise
                entry.update(recovered=True, output=str(target), size=len(payload))
            except (NtfsError, OSError) as exc:
                entry['error'] = str(exc)
            results.append(entry)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mft', help='exported raw MFT stream, not a whole volume')
    parser.add_argument('outdir')
    parser.add_argument('--record-size', type=int, default=1024)
    parser.add_argument('--include-active', action='store_true')
    args = parser.parse_args()
    results = recover_mft(args.mft, args.outdir, record_size=args.record_size,
                          deleted_only=not args.include_active)
    print(json.dumps(results, ensure_ascii=True, indent=2))
    return 1 if any(item['error'] for item in results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
