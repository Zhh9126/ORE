"""NTFS 3.x file recovery from an exported, raw $MFT stream.

Input must retain on-disk USA words and use fixed-size FILE records. The
optional source image enables uncompressed nonresident DATA extraction. This
module does not locate $MFT in a volume or resolve attribute lists.
"""
import argparse
from contextlib import ExitStack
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


def parse_record(raw, *, allow_nonresident=False, extension_records=None,
                 extension_record_loader=None, volume_image=None, cluster_size=None,
                 volume_offset=0, volume_length=None):
    record = restore_fixups(raw)
    first, flags = struct.unpack_from('<HH', record, 20)
    used, allocated = struct.unpack_from('<II', record, 24)
    usa_offset, usa_count = struct.unpack_from('<HH', record, 4)
    if (allocated != len(record) or not 48 <= first <= used <= allocated or
            first % 8 or usa_offset + usa_count * 2 > first):
        raise NtfsError('invalid FILE record bounds')
    if struct.unpack_from('<Q', record, 32)[0]:
        raise NtfsError('extension record requires base/attribute-list resolution')
    result = {'deleted': not bool(flags & 1), 'directory': bool(flags & 2), 'name': '',
              'metadata': {'file_reference': struct.unpack_from('<I', record, 44)[0],
                           'sequence_number': struct.unpack_from('<H', record, 16)[0],
                           'standard_information': {}, 'file_names': []}}
    data = None
    stream = None
    attribute_list_value = None
    attribute_list_raw = None
    names = []
    named_streams = []
    index_root_value = None
    index_allocation_raws = []
    index_bitmap_raws = []
    index_bitmap_value = None
    index_attribute_records = []
    supplied_extension_records = dict(extension_records or {})
    offset = first
    while offset + 4 <= used:
        kind = struct.unpack_from('<I', record, offset)[0]
        if kind == 0xFFFFFFFF:
            if attribute_list_raw is not None:
                if attribute_list_raw[8] == 1 and not allow_nonresident:
                    raise NtfsError('nonresident ATTRIBUTE_LIST recovery requires source volume access')
                from .ntfs_attribute_list import (
                    AttributeListError, parse_attribute_list,
                    resolve_nonresident_data_stream,
                )
                try:
                    if attribute_list_raw is not None and attribute_list_raw[8] == 1:
                        if volume_image is None or cluster_size is None:
                            raise NtfsError("nonresident ATTRIBUTE_LIST requires source volume geometry")
                        from .ntfs_nonresident import read_nonresident_value
                        attribute_list_value = read_nonresident_value(
                            volume_image, attribute_list_raw, cluster_size=cluster_size,
                            offset=volume_offset, length=volume_length)
                    refs = parse_attribute_list(attribute_list_value)
                    supplied = supplied_extension_records
                    if extension_record_loader is not None:
                        base_number = struct.unpack_from('<I', record, 44)[0]
                        for number in sorted({ref['record_number'] for ref in refs}):
                            if number != base_number and number not in supplied:
                                supplied[number] = extension_record_loader(number)
                    supplied_extension_records = supplied
                    if data is None and any(ref['type'] == 0x80 and ref['name'] == '' for ref in refs):
                        resolved = resolve_nonresident_data_stream(
                            record, extension_records=supplied,
                            attribute_list_value=attribute_list_value)
                        stream = resolved['stream']
                        data = None
                except (AttributeListError, ValueError, OSError) as exc:
                    raise NtfsError('ATTRIBUTE_LIST DATA stream assembly failed: ' + str(exc)) from exc
            if not result['directory'] and data is None and stream is None:
                raise NtfsError('unnamed DATA attribute unavailable')
            result['data'] = data
            if stream is not None:
                result['stream'] = stream
            if names:
                result['name'] = min(names, key=lambda pair: pair[0])[1]
            result['metadata']['hard_links'] = list(result['metadata']['file_names'])
            result['named_streams'] = named_streams
            if attribute_list_value is not None:
                from .ntfs_attribute_list import (
                    AttributeListError, parse_attribute_list, resolve_attribute_list,
                )
                try:
                    list_refs = parse_attribute_list(attribute_list_value)
                    selected_refs = [ref for ref in list_refs
                                     if ref['type'] in (0xA0, 0xB0)
                                     and ref['name'].lower() in ('', '$i30')]
                    if selected_refs:
                        base_number = struct.unpack_from('<I', record, 44)[0]
                        base_sequence = struct.unpack_from('<H', record, 16)[0]
                        resolution = resolve_attribute_list(
                            attribute_list_value, base_record_number=base_number,
                            base_sequence=base_sequence,
                            extension_records=supplied_extension_records)
                        index_allocation_raws = []
                        index_bitmap_raws = []
                        for ref in selected_refs:
                            if ref['record_number'] == base_number:
                                match = next((item for item in index_attribute_records
                                              if item['type'] == ref['type']
                                              and item['name'] == ref['name']
                                              and item['lowest_vcn'] == ref['lowest_vcn']
                                              and item['attribute_id'] == ref['attribute_id']), None)
                                raw_attr = match['raw'] if match else None
                            else:
                                resolved_item = next((item for item in resolution['resolved']
                                                      if item['type'] == ref['type']
                                                      and item['name'] == ref['name']
                                                      and item['lowest_vcn'] == ref['lowest_vcn']
                                                      and item['attribute_id'] == ref['attribute_id']), None)
                                raw_attr = (resolved_item.get('extension_attribute', {}).get('raw')
                                            if resolved_item else None)
                            if raw_attr is None:
                                if (ref['type'] == 0xB0 and ref['record_number'] == base_number
                                        and index_bitmap_value is not None):
                                    continue
                                raise AttributeListError(
                                    'INDEX_ALLOCATION or $I30 BITMAP ATTRIBUTE_LIST extent is unresolved')
                            if ref['type'] == 0xA0:
                                index_allocation_raws.append(raw_attr)
                            elif raw_attr[8] == 0:
                                value_length, value_offset = struct.unpack_from('<IH', raw_attr, 16)
                                if value_offset < 24 or value_offset + value_length > len(raw_attr):
                                    raise AttributeListError('resident $I30 BITMAP value bounds are invalid')
                                if index_bitmap_value is not None:
                                    raise AttributeListError('multiple resident $I30 BITMAP values are ambiguous')
                                index_bitmap_value = bytes(raw_attr[value_offset:value_offset + value_length])
                            else:
                                index_bitmap_raws.append(raw_attr)
                except (AttributeListError, ValueError) as exc:
                    result['metadata']['directory_index'] = {
                        'verified': False, 'bitmap_verified': False,
                        'entries': [], 'entry_count': 0,
                        'reason': 'directory index ATTRIBUTE_LIST resolution failed: ' + str(exc)}
                    index_allocation_raws = []
                    index_bitmap_raws = []
            if index_root_value is not None:
                allocation_value = b''

                if index_allocation_raws:
                    if volume_image is None or cluster_size is None:
                        result['metadata']['directory_index'] = {
                            'verified': False, 'bitmap_verified': False,
                            'entries': [], 'entry_count': 0,
                            'reason': 'INDEX_ALLOCATION requires source volume image and cluster size'}
                        allocation_value = None
                    else:
                        from .ntfs_nonresident import read_nonresident_segments
                        try:
                            allocation_value = read_nonresident_segments(
                                volume_image, index_allocation_raws, cluster_size=cluster_size,
                                offset=volume_offset, length=volume_length,
                                max_bytes=512 * 1024 * 1024)
                        except (ValueError, OSError) as exc:
                            result['metadata']['directory_index'] = {
                                'verified': False, 'bitmap_verified': False,
                                'entries': [], 'entry_count': 0,
                                'reason': 'INDEX_ALLOCATION multi-extent read failed: ' + str(exc)}
                            allocation_value = None
                if allocation_value is not None or index_allocation_raw is None:
                    from .ntfs_index import NtfsIndexError, reconstruct_directory_index
                    try:
                        index_record_size = struct.unpack_from('<I', index_root_value, 8)[0]
                        index_result = reconstruct_directory_index(
                            index_root_value, allocation_value or b'',
                            index_record_size=index_record_size, cluster_size=cluster_size or 1)
                        bitmap_value = index_bitmap_value
                        if index_bitmap_raws:
                            if volume_image is None or cluster_size is None:
                                bitmap_value = None
                            else:
                                from .ntfs_nonresident import read_nonresident_segments
                                bitmap_value = read_nonresident_segments(
                                    volume_image, index_bitmap_raws, cluster_size=cluster_size,
                                    offset=volume_offset, length=volume_length,
                                    max_bytes=64 * 1024 * 1024)
                        if bitmap_value is not None:
                            from .ntfs_index import apply_index_bitmap
                            index_result = apply_index_bitmap(
                                index_result, bitmap_value,
                                index_record_size=index_record_size,
                                cluster_size=cluster_size or 1)
                        elif not index_result.get('index_block_vcns'):
                            index_result['bitmap_verified'] = True
                            index_result['bitmap'] = {'verified': True, 'required': False,
                                                      'allocated_vcns': [], 'referenced_vcns': []}
                        else:
                            index_result['bitmap_verified'] = False
                            index_result['verified'] = False
                            index_result['reason'] = '$I30 BITMAP stream is unavailable'
                        result['metadata']['directory_index'] = index_result
                    except (NtfsIndexError, ValueError, struct.error) as exc:
                        result['metadata']['directory_index'] = {
                            'verified': False, 'entries': [], 'entry_count': 0,
                            'reason': 'directory index reconstruction failed: ' + str(exc)}
            return result
        if offset + 16 > used:
            raise NtfsError('truncated attribute header')
        length = struct.unpack_from('<I', record, offset + 4)[0]
        form, name_length = struct.unpack_from('<BB', record, offset + 8)
        name_offset, attr_flags = struct.unpack_from('<HH', record, offset + 10)
        if form not in (0, 1) or length < (24 if form == 0 else 64) or length % 8 or offset + length > used:
            raise NtfsError('invalid attribute bounds or form')
        if name_length and (name_offset < (64 if form else 24) or name_offset % 2 or name_offset + name_length * 2 > length):
            raise NtfsError('invalid attribute name bounds')
        if kind == 0x80 and name_length == 0 and form and allow_nonresident:
            if stream is not None or data is not None:
                raise NtfsError('ambiguous unnamed DATA attributes')
            from .ntfs_nonresident import parse_attribute
            try:
                stream = parse_attribute(record[offset:offset + length])
            except ValueError as exc:
                raise NtfsError(str(exc)) from exc
        elif kind == 0x80 and name_length == 0 and (form or attr_flags):
            raise NtfsError('nonresident, compressed, sparse or encrypted DATA not supported')
        attr_name = ''
        if name_length:
            try:
                attr_name = record[offset + name_offset:
                                   offset + name_offset + name_length * 2].decode('utf-16-le')
            except UnicodeDecodeError as exc:
                raise NtfsError('invalid UTF-16 attribute name') from exc
        if kind == 0x80 and attr_name:
            stream_item = {'name': attr_name, 'nonresident': bool(form),
                           'flags': attr_flags, 'data': None, 'stream': None}
            if form:
                from .ntfs_nonresident import parse_attribute
                try:
                    stream_item['stream'] = parse_attribute(
                        record[offset:offset + length], allow_named=True)
                except ValueError as exc:
                    stream_item['error'] = str(exc)
            else:
                value_length, value_offset = struct.unpack_from('<IH', record, offset + 16)
                if value_offset < 24 or value_offset + value_length > length:
                    raise NtfsError('invalid named DATA resident value bounds')
                stream_item['data'] = bytes(record[offset + value_offset:
                                                    offset + value_offset + value_length])
            named_streams.append(stream_item)
        if kind == 0x20:
            if attribute_list_raw is not None:
                raise NtfsError('multiple ATTRIBUTE_LIST attributes are ambiguous')
            attribute_list_raw = bytes(record[offset:offset + length])
        if form == 0:
            value_length, value_offset = struct.unpack_from('<IH', record, offset + 16)
            minimum_value_offset = max(24, name_offset + name_length * 2 if name_length else 24)
            if value_offset < minimum_value_offset or value_offset + value_length > length:
                raise NtfsError('invalid resident attribute value bounds')
            value = record[offset + value_offset:offset + value_offset + value_length]
            if kind == 0x20:
                attribute_list_value = value
            if kind == 0x10:
                if len(value) < 36:
                    raise NtfsError('truncated STANDARD_INFORMATION attribute')
                result['metadata']['standard_information'] = {
                    'created_filetime': struct.unpack_from('<Q', value, 0)[0],
                    'modified_filetime': struct.unpack_from('<Q', value, 8)[0],
                    'mft_changed_filetime': struct.unpack_from('<Q', value, 16)[0],
                    'accessed_filetime': struct.unpack_from('<Q', value, 24)[0],
                    'file_attributes': struct.unpack_from('<I', value, 32)[0],
                }
            if kind == 0x30:
                if len(value) < 66 or 66 + value[64] * 2 > len(value):
                    raise NtfsError('invalid FILE_NAME attribute')
                try:
                    name = value[66:66 + value[64] * 2].decode('utf-16-le')
                except UnicodeDecodeError as exc:
                    raise NtfsError('invalid UTF-16 filename') from exc
                names.append((0 if value[65] in (1, 3) else 1, name))
                result['metadata']['file_names'].append({
                    'name': name, 'namespace': value[65],
                    'parent_reference': struct.unpack_from('<Q', value, 0)[0],
                    'created_filetime': struct.unpack_from('<Q', value, 8)[0],
                    'modified_filetime': struct.unpack_from('<Q', value, 16)[0],
                    'mft_changed_filetime': struct.unpack_from('<Q', value, 24)[0],
                    'accessed_filetime': struct.unpack_from('<Q', value, 32)[0],
                    'allocated_size': struct.unpack_from('<Q', value, 40)[0],
                    'real_size': struct.unpack_from('<Q', value, 48)[0],
                    'file_attributes': struct.unpack_from('<I', value, 56)[0],
                })
            if kind == 0x90 and attr_name.lower() in ("", "$i30") and form == 0:
                if index_root_value is not None:
                    raise NtfsError('ambiguous INDEX_ROOT attributes')
                index_root_value = value
            if kind == 0xB0 and attr_name.lower() in ("", "$i30") and form == 0:
                if index_bitmap_value is not None:
                    raise NtfsError('ambiguous resident INDEX bitmap attributes')
                index_bitmap_value = bytes(value)
            if kind == 0x80 and name_length == 0:
                if data is not None or stream is not None:
                    raise NtfsError('ambiguous unnamed DATA attributes')
                data = value
        if form == 1 and kind in (0xA0, 0xB0) and attr_name.lower() in ("", "$i30"):
            raw_attr = bytes(record[offset:offset + length])
            index_attribute_records.append({
                'type': kind, 'name': attr_name,
                'lowest_vcn': struct.unpack_from('<Q', record, offset + 16)[0],
                'attribute_id': struct.unpack_from('<H', record, offset + 14)[0],
                'raw': raw_attr})
            if kind == 0xA0:
                index_allocation_raws.append(raw_attr)
            else:
                index_bitmap_raws.append(raw_attr)
        offset += length
    raise NtfsError('missing attribute terminator')


def recover_mft(source, outdir, *, record_size=1024, deleted_only=True,
                volume_image=None, cluster_size=None, volume_offset=0, volume_length=None,
                records=None, progress=None, cancelled=None, predicate=None, on_result=None,
                extension_records=None, extension_record_loader=None, report_path=None):
    """Export supported unnamed streams with generated, collision-safe names."""
    if (not isinstance(record_size, int) or record_size < 512 or
            record_size > 65536 or record_size % 512):
        raise NtfsError('record_size must be a multiple of 512 between 512 and 65536')
    output = Path(outdir)
    output.mkdir(parents=True, exist_ok=True)
    results = []
    with ExitStack() as resources:
        if records is None:
            stream = resources.enter_context(open(source, 'rb'))
            records = iter(lambda: stream.read(record_size), b'')
        index = 0
        for raw in records:
            if cancelled is not None and cancelled():
                raise InterruptedError('NTFS recovery cancelled; completed exports retained')
            if progress is not None:
                progress(index)
            entry = {'record': index, 'recovered': False, 'output': '', 'error': ''}
            index += 1
            if len(raw) == record_size and not any(raw):
                continue
            try:
                if len(raw) != record_size:
                    raise NtfsError('truncated MFT record at end of stream')
                normalized = restore_fixups(raw)
                if struct.unpack_from('<Q', normalized, 32)[0]:
                    # Extension records are consumed only through their base
                    # record's ATTRIBUTE_LIST reference, never exported alone.
                    continue
                item = parse_record(raw, allow_nonresident=volume_image is not None,
                                    extension_records=extension_records,
                                    extension_record_loader=extension_record_loader,
                                    volume_image=volume_image, cluster_size=cluster_size,
                                    volume_offset=volume_offset, volume_length=volume_length)
                payload = item.pop('data')
                mapping = item.pop('stream', None)
                named_streams = item.pop('named_streams', [])
                entry.update(item)
                if item['directory'] or (deleted_only and not item['deleted']):
                    continue
                if predicate is not None and not predicate(entry['record'], item):
                    continue
                target = output / ('ntfs_record_%d.bin' % entry['record'])
                # Never use untrusted FILE_NAME values as destination paths.
                integrity = {}
                if mapping is not None:
                    from .ntfs_nonresident import export_stream
                    size = export_stream(volume_image, target, mapping,
                                         cluster_size=cluster_size, offset=volume_offset,
                                         length=volume_length, integrity=integrity, cancelled=cancelled)
                else:
                    from disk_recovery.integrity import write_verified
                    integrity = write_verified(target, payload)
                    size = len(payload)
                stream_metadata = ({'segments': mapping.get('segments', 1),
                                    'sparse_runs': sum(1 for run in mapping.get('runs', []) if run[1] is None),
                                    'allocated_runs': sum(1 for run in mapping.get('runs', []) if run[1] is not None),
                                    'initialized_bytes': mapping.get('initialized', size)}
                                   if mapping is not None else {})
                entry.update(recovered=True, output=str(target), size=size,
                             stream_metadata=stream_metadata, **integrity)
                named_results = []
                for stream_index, named in enumerate(named_streams):
                    stream_target = output / ('ntfs_record_%d_stream_%d.bin' %
                                              (entry['record'], stream_index))
                    try:
                        if named.get('error'):
                            raise NtfsError(named['error'])
                        if named.get('stream') is not None:
                            if volume_image is None or cluster_size is None:
                                raise NtfsError('nonresident named DATA requires source volume geometry')
                            from .ntfs_nonresident import export_stream
                            stream_size = export_stream(
                                volume_image, stream_target, named['stream'],
                                cluster_size=cluster_size, offset=volume_offset,
                                length=volume_length, cancelled=cancelled)
                        elif named.get('data') is not None:
                            from disk_recovery.integrity import write_verified
                            write_verified(stream_target, named['data'])
                            stream_size = len(named['data'])
                        else:
                            raise NtfsError('named DATA stream has no recoverable content')
                        named_results.append({'name': named['name'], 'recovered': True,
                                               'output': str(stream_target), 'size': stream_size})
                    except (ValueError, OSError) as stream_exc:
                        named_results.append({'name': named['name'], 'recovered': False,
                                               'output': '', 'error': str(stream_exc)})
                entry['named_stream_results'] = named_results
            except (ValueError, OSError) as exc:
                entry['error'] = str(exc)
            results.append(entry)
            if on_result is not None:
                on_result(entry)
    if report_path:
        from disk_recovery.recovery_report import build_recovery_report, write_recovery_report
        report_entries = list(results)
        for item in results:
            for named in item.get('named_stream_results', []):
                report_entries.append(dict(named, record=item.get('record'),
                                           named_stream=True))
        report = build_recovery_report("ntfs", volume_image or source or "MFT stream",
                                       report_entries, records_seen=index)
        write_recovery_report(report_path, report)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mft', help='exported raw MFT stream, not a whole volume')
    parser.add_argument('outdir')
    parser.add_argument('--record-size', type=int, default=1024)
    parser.add_argument('--include-active', action='store_true')
    parser.add_argument('--volume-image', help='image containing the matching NTFS source partition')
    parser.add_argument('--cluster-size', type=int, help='known source cluster size in bytes')
    parser.add_argument('--volume-offset', type=int, default=0)
    parser.add_argument('--volume-length', type=int)
    parser.add_argument('--report', help='write unified recovery acceptance JSON')
    args = parser.parse_args()
    results = recover_mft(args.mft, args.outdir, record_size=args.record_size,
                          deleted_only=not args.include_active,
                          volume_image=args.volume_image, cluster_size=args.cluster_size,
                          volume_offset=args.volume_offset, volume_length=args.volume_length,
                          report_path=args.report)
    print(json.dumps(results, ensure_ascii=True, indent=2))
    return 1 if any(item['error'] for item in results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
