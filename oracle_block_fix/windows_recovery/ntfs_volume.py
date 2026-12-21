"""Read-only NTFS volume geometry, mapped MFT traversal and file recovery."""
import argparse
import json
import os
import struct
from linux_recovery.partition_view import PartitionView
from .ntfs_mft import NtfsError, parse_record, recover_mft


def parse_boot(boot, available):
    if len(boot) < 512 or boot[3:11] != b'NTFS    ' or boot[510:512] != b'\x55\xaa':
        raise NtfsError('invalid or unsupported NTFS boot sector')
    sector = struct.unpack_from('<H', boot, 11)[0]
    sectors_per_cluster = boot[13]
    if (sector not in (512, 1024, 2048, 4096) or sectors_per_cluster == 0 or
            sectors_per_cluster > 128 or sectors_per_cluster & (sectors_per_cluster - 1)):
        raise NtfsError('unsupported NTFS sector or cluster geometry')
    cluster = sector * sectors_per_cluster
    sectors, mft, mirror = struct.unpack_from('<QQQ', boot, 40)
    size = sectors * sector
    code = struct.unpack_from('<b', boot, 64)[0]
    if code < 0:
        if code < -16:
            raise NtfsError('unsupported NTFS record-size exponent')
        record_size = 1 << -code
    else:
        record_size = code * cluster
    if (record_size < 512 or record_size > 65536 or record_size % 512 or
            size > available or size < 512 or mft == 0 or
            (mft * cluster + record_size > size) or
            (mirror and mirror * cluster + record_size > size)):
        raise NtfsError('NTFS volume or MFT geometry exceeds selected image')
    return {'sector_size': sector, 'cluster_size': cluster, 'volume_bytes': size,
            'record_size': record_size, 'mft_cluster': mft, 'mirror_cluster': mirror,
            'serial': '%016X' % struct.unpack_from('<Q', boot, 72)[0]}


class NtfsVolume:
    def __init__(self, image, *, offset=0, length=None, allow_mirror=False, allow_backup_boot=False):
        if length is None:
            length = os.stat(image).st_size - offset
        self.image, self.offset = image, offset
        self.view = PartitionView(image, offset, length)
        try:
            self.boot_source = 'primary'
            try:
                self.geometry = parse_boot(self.view.read(512), length)
            except ValueError:
                if not allow_backup_boot:
                    raise
                candidates = []
                for sector in (512, 1024, 2048, 4096):
                    if length < sector:
                        continue
                    self.view.seek(length - sector)
                    try:
                        candidate = parse_boot(self.view.read(512), length)
                    except ValueError:
                        continue
                    if (candidate['sector_size'] == sector and
                            candidate['volume_bytes'] in (length, length - sector)):
                        candidates.append(candidate)
                if len(candidates) != 1:
                    raise NtfsError('NTFS backup boot sector missing or ambiguous')
                self.geometry = candidates[0]
                self.boot_source = 'backup-read-only' 
            self.limit = self.geometry['volume_bytes']
            self.bootstrap_source = 'MFT'
            self.bootstrap_warning = ''
            try:
                self.mapping = self._bootstrap(self.geometry['mft_cluster'])
            except (ValueError, OSError) as exc:
                if not allow_mirror or not self.geometry['mirror_cluster']:
                    raise
                self.mapping = self._bootstrap(self.geometry['mirror_cluster'])
                self.bootstrap_source = 'MFTMirr'
                self.bootstrap_warning = 'primary MFT bootstrap failed: ' + str(exc)
            initialized = self.mapping['initialized']
            if initialized % self.geometry['record_size']:
                raise NtfsError('MFT initialized length is not record aligned')
            self.record_count = initialized // self.geometry['record_size']
        except Exception:
            self.view.close()
            raise

    def close(self):
        self.view.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _read_at(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.limit:
            raise NtfsError('NTFS read exceeds declared volume')
        self.view.seek(offset)
        data = self.view.read(size)
        if len(data) != size:
            raise NtfsError('truncated NTFS volume read')
        return data

    def _bootstrap(self, cluster):
        geometry = self.geometry
        raw = self._read_at(cluster * geometry['cluster_size'], geometry['record_size'])
        item = parse_record(raw, allow_nonresident=True)
        spec = item.get('stream')
        if item['deleted'] or item['directory'] or not spec:
            raise NtfsError('MFT record zero must contain active nonresident DATA')
        coverage = 0
        for vcn, lcn, count in spec['runs']:
            if (vcn != coverage or lcn is None or
                    (lcn + count) * geometry['cluster_size'] > self.limit):
                raise NtfsError('unsupported sparse or invalid MFT mapping')
            coverage += count
        if (not spec['runs'] or spec['runs'][0][1] != geometry['mft_cluster'] or
                spec['initialized'] < geometry['record_size'] or
                spec['size'] > coverage * geometry['cluster_size']):
            raise NtfsError('incomplete or inconsistent MFT mapping')
        return spec

    def read_mft(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.mapping['initialized']:
            raise NtfsError('MFT logical read outside initialized records')
        cluster = self.geometry['cluster_size']
        end = offset + size
        chunks = []
        for vcn, lcn, count in self.mapping['runs']:
            start = vcn * cluster
            left, right = max(offset, start), min(end, start + count * cluster)
            if left < right:
                chunks.append(self._read_at(lcn * cluster + left - start, right - left))
        data = b''.join(chunks)
        if len(data) != size:
            raise NtfsError('MFT mapping gap')
        return data

    def records(self, max_records=None):
        if max_records is not None and (not isinstance(max_records, int) or max_records <= 0):
            raise NtfsError('max_records must be a positive integer')
        count = self.record_count if max_records is None else min(max_records, self.record_count)
        size = self.geometry['record_size']
        for index in range(count):
            yield self.read_mft(index * size, size)

    def info(self):
        return dict(self.geometry, boot_source=self.boot_source, record_count=self.record_count,
                    bootstrap_source=self.bootstrap_source, bootstrap_warning=self.bootstrap_warning)

    def preview(self, *, deleted_only=True, max_records=None):
        for index, raw in enumerate(self.records(max_records)):
            if not any(raw):
                continue
            try:
                entry = parse_record(raw, allow_nonresident=True)
                if entry['directory'] or (deleted_only and not entry['deleted']):
                    continue
                payload = entry.pop('data')
                mapping = entry.pop('stream', None)
                entry.update(record=index, size=mapping['size'] if mapping else len(payload),
                             nonresident=mapping is not None)
                yield entry
            except (ValueError, OSError) as exc:
                yield {'record': index, 'error': str(exc)}

    def _read_extension_record(self, record_number):
        """Load one referenced extension FILE record through the bounded MFT map."""
        if (not isinstance(record_number, int) or isinstance(record_number, bool)
                or record_number < 0 or record_number >= self.record_count):
            raise NtfsError('ATTRIBUTE_LIST extension record is outside initialized MFT')
        size = self.geometry['record_size']
        return self.read_mft(record_number * size, size)

    def directory_tree(self, max_records=None):
        """Reconstruct directory links from FILE_NAME parent references."""
        from .ntfs_directory import build_directory_tree
        records = []
        for raw in self.records(max_records):
            if not any(raw):
                continue
            try:
                item = parse_record(
                    raw, allow_nonresident=True, volume_image=self.image,
                    cluster_size=self.geometry['cluster_size'],
                    volume_offset=self.offset, volume_length=self.limit,
                    extension_record_loader=self._read_extension_record)
                records.append(item)
            except (ValueError, OSError):
                continue
        return build_directory_tree(records)

    def recover(self, outdir, *, deleted_only=True, max_records=None, progress=None, cancelled=None, predicate=None, on_result=None, report_path=None):
        return recover_mft(None, outdir, record_size=self.geometry['record_size'],
                           deleted_only=deleted_only, records=self.records(max_records),
                           volume_image=self.image, cluster_size=self.geometry['cluster_size'],
                           volume_offset=self.offset, volume_length=self.limit,
                           progress=progress, cancelled=cancelled, predicate=predicate, on_result=on_result,
                           extension_record_loader=self._read_extension_record,
                           report_path=report_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    parser.add_argument('outdir', nargs='?')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--length', type=int)
    parser.add_argument('--include-active', action='store_true')
    parser.add_argument('--allow-mft-mirror', action='store_true')
    parser.add_argument('--allow-backup-boot', action='store_true')
    parser.add_argument('--max-records', type=int)
    parser.add_argument('--report', help='write unified recovery acceptance JSON')
    parser.add_argument('--directory-tree', help='write reconstructed directory/hard-link graph JSON')
    parser.add_argument('--info-only', action='store_true')
    parser.add_argument('--list-only', action='store_true')
    args = parser.parse_args()
    if not args.outdir and not (args.info_only or args.list_only):
        parser.error('outdir is required for recovery')
    try:
        with NtfsVolume(args.image, offset=args.offset, length=args.length,
                        allow_mirror=args.allow_mft_mirror, allow_backup_boot=args.allow_backup_boot) as volume:
            result = {'volume': volume.info(),
                      'limited_scan': args.max_records is not None and args.max_records < volume.record_count}
            if args.info_only:
                entries = []
            elif args.list_only:
                entries = list(volume.preview(deleted_only=not args.include_active,
                                               max_records=args.max_records))
            else:
                entries = volume.recover(args.outdir, deleted_only=not args.include_active,
                                          max_records=args.max_records, report_path=args.report)
            result['records'] = entries
            if args.directory_tree:
                from .ntfs_directory import write_directory_graph
                result['directory_tree'] = write_directory_graph(
                    args.directory_tree, volume.directory_tree(args.max_records))
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 1 if any(entry.get('error') for entry in entries) else 0
    except (ValueError, OSError) as exc:
        print(json.dumps({'error': str(exc)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
