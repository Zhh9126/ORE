"""Shared selection, export, integrity and risk reporting for CLI/Web."""
import fnmatch
import json
import os
import time
import uuid
from pathlib import Path
from .partitions import discover
from .integrity import write_verified, verify_export

DB_SUFFIXES = ('.mdf', '.ndf', '.ldf', '.dbf', '.ibd', '.frm', '.myd', '.myi',
               '.sqlite', '.sqlite3', '.db', '.ctl', '.wal', '.binlog', '.bak')
RISKS = ['Recovered bytes may have been reused or overwritten before imaging.',
         'SHA-256 verifies export against bytes read now, not historical correctness.',
         'Database consistency, log replay and application readiness require separate validation.',
         'Unknown file names cannot be reliably classified by database suffix.',
         'Compressed/encrypted streams, attribute-list resolution and directory reconstruction remain limited.',
         'This workflow reads regular images; it does not assemble RAID/LVM or repair source metadata.']


class RecoveryCancelled(BaseException):
    """Escape engine per-file Exception handlers and preserve cancellation."""


def truth(value):
    return str(value).lower() in ('1', 'yes', 'true')


def selector(params):
    ids = {x.strip() for x in str(params.get('IDS', '')).split(',') if x.strip()}
    pattern = str(params.get('NAME', '')).casefold()
    database = truth(params.get('DB_ONLY', '0'))
    def selected(entry):
        name = str(entry.get('name') or '').casefold()
        return ((not ids or str(entry['id']) in ids) and
                (not pattern or fnmatch.fnmatchcase(name, pattern)) and
                (not database or name.endswith(DB_SUFFIXES)))
    return selected


def partition(params):
    sector = int(params['SECTOR']) if params.get('SECTOR') else None
    table = discover(params['file'], sector)
    choices = table['partitions']
    chosen = str(params.get('PARTITION', ''))
    if chosen:
        choices = [p for p in choices if p['id'] == chosen]
    else:
        choices = [p for p in choices if p['filesystem'] != 'unknown']
    if len(choices) != 1:
        raise ValueError('select one PARTITION id from the partition list')
    return table, choices[0]


class GuardedReader:
    def __init__(self, stream, check):
        self.stream, self.check = stream, check
    def read(self, *args):
        self.check()
        return self.stream.read(*args)
    def seek(self, *args):
        self.check()
        return self.stream.seek(*args)
    def tell(self):
        self.check()
        return self.stream.tell()
    def close(self):
        self.stream.close()


def linux_candidates(engine, fs, check):
    if fs == 'ext4':
        try:
            names = engine._deleted_name_map(engine._parse_journal())
        except Exception:
            names = {}
        for inode in engine.find_unlinked_inodes():
            check()
            known = names.get(inode.number)
            yield {'id': 'ext4:%d' % inode.number, 'inode': inode.number,
                   'name': known[0] if known else '', 'size': inode.size,
                   'source': 'intact-unlinked-inode', '_inode': inode}
    else:
        disk = engine._scan_inodes_disk(progress=lambda *_: check())
        freed = {i.ino for i in disk if i.is_freed}
        for inode in disk:
            check()
            if inode.is_regular and inode.nlink > 0 and inode.size:
                yield {'id': 'xfs:disk:%d' % (inode.ino or inode.offset),
                       'inode': inode.ino or inode.offset, 'name': '', 'size': inode.size,
                       'source': 'active-inode', '_inode': inode}
        for inode in engine.scan_log():
            check()
            if inode.ino in freed and inode.size and inode.ino:
                yield {'id': 'xfs:log:%d' % inode.ino, 'inode': inode.ino,
                       'name': '', 'size': inode.size, 'source': 'log-candidate', '_inode': inode}


def verify_report(path):
    report = json.loads(Path(path).read_text(encoding='utf-8'))
    result = []
    for entry in report.get('results', []):
        if not entry.get('recovered'):
            continue
        row = {'id': entry['id'], 'output': entry['output'], 'verified': False}
        try:
            row.update(verify_export(entry['output'], entry['expected_sha256'], entry['size']))
            row['verified'] = True
        except (OSError, ValueError, KeyError) as exc:
            row['error'] = str(exc)
        result.append(row)
    return {'status': 'verified' if result and all(r['verified'] for r in result) else 'unverified',
            'results': result, 'risk': RISKS[1]}


def execute(mode, params, *, progress=None, cancelled=None):
    if mode == 'partitions':
        return discover(params['file'], int(params['SECTOR']) if params.get('SECTOR') else None)
    if mode == 'verify':
        return verify_report(params['file'])
    if mode not in ('preview', 'recover'):
        raise ValueError('mode must be partitions, preview, recover or verify')
    source = params['file']
    selection = selector(params)
    results = []
    report = {'status': 'running', 'mode': mode, 'source': source, 'results': results,
              'risks': list(RISKS), 'started': time.time(), 'parameters': dict(params)}
    session = None
    if mode == 'recover':
        if not params.get('OUT'):
            raise ValueError('OUT is required for recovery')
        session = Path(params['OUT']) / ('disk_' + uuid.uuid4().hex)
        (session / 'files').mkdir(parents=True)
        report['outdir'] = str(session)
        report['report_path'] = str(session / 'recovery-report.json')
    def check():
        if cancelled is not None and cancelled():
            raise RecoveryCancelled()
    def tick(value, message):
        check()
        if progress is not None:
            progress(value, message)
    source_stat = None
    try:
        source_stat = os.stat(source)
        tick(0.0, 'identifying partitions')
        table, part = partition(params)
        report.update(partition=part, partition_table=table['scheme'])
        fs = part['filesystem']
        if fs == 'ntfs-backup':
            fs = 'ntfs'
        report['filesystem'] = fs
        max_records = int(params['MAX_RECORDS']) if params.get('MAX_RECORDS') else None
        if fs == 'ntfs':
            from windows_recovery.ntfs_volume import NtfsVolume
            with NtfsVolume(source, offset=part['offset'], length=part['length'],
                            allow_mirror=truth(params.get('MFT_MIRROR', '0')),
                            allow_backup_boot=truth(params.get('BACKUP_BOOT', '0'))) as volume:
                report['volume'] = volume.info()
                report['limited_scan'] = max_records is not None and max_records < volume.record_count
                predicate = lambda index, item: selection(dict(item, id='ntfs:%d' % index))
                if mode == 'preview':
                    for entry in volume.preview(deleted_only=not truth(params.get('ALL', '0')), max_records=max_records):
                        check()
                        entry['id'] = 'ntfs:%d' % entry['record']
                        if entry.get('error') or selection(entry):
                            results.append(entry)
                        tick(min(.95, entry['record'] / max(1, volume.record_count)), 'previewing MFT')
                else:
                    def accept(entry):
                        row = dict(entry, id='ntfs:%d' % entry['record'])
                        results.append(row)
                    try:
                        volume.recover(session / 'files', deleted_only=not truth(params.get('ALL', '0')),
                                       max_records=max_records, predicate=predicate, on_result=accept,
                                       progress=lambda index: tick(index / max(1, volume.record_count), 'recovering MFT record %d' % index),
                                       cancelled=cancelled)
                    except InterruptedError:
                        raise RecoveryCancelled()
        elif fs in ('ext4', 'xfs'):
            if fs == 'ext4':
                from linux_recovery.ext4_undelete import Ext4Undelete as Reader
            else:
                from linux_recovery.xfs_undelete import XfsUndelete as Reader
            with Reader(source, offset=part['offset'], length=part['length']) as engine:
                engine.f = GuardedReader(engine.f, check)
                candidates = [e for e in linux_candidates(engine, fs, check) if selection(e)]
                report['candidate_count'] = len(candidates)
                if fs == 'ext4':
                    report['risks'].append('Unified ext4 workflow currently selects intact unlinked inodes; use existing journal recovery separately for truncated inodes.')
                for index, candidate in enumerate(candidates):
                    tick(index / max(1, len(candidates)), 'processing inode %s' % candidate['inode'])
                    inode = candidate.pop('_inode')
                    if mode == 'preview':
                        results.append(candidate)
                        continue
                    entry = dict(candidate, recovered=False, output='', error='')
                    try:
                        if fs == 'ext4' and inode.i_flags & (0x10000000 | 0x800 | 0x4):
                            raise ValueError('ext4 inline/encrypted/compressed inode layout is unsupported')
                        data = engine.read_file_data(inode)
                        if len(data) != candidate['size']:
                            raise ValueError('truncated recovery payload differs from inode size')
                        if candidate['source'] == 'log-candidate' and data and not any(data):
                            raise ValueError('log candidate data is entirely zero; surviving content unverified')
                        check()
                        target = session / 'files' / (candidate['id'].replace(':', '_') + '.bin')
                        entry.update(write_verified(target, data))
                        entry.update(recovered=True, output=str(target), size=len(data))
                    except Exception as exc:
                        entry['error'] = str(exc)
                    results.append(entry)
        else:
            raise ValueError('unsupported filesystem signature')
        check()
        report['status'] = 'partial' if any(e.get('error') for e in results) else 'completed'
        if report.get('limited_scan'):
            report['risks'].append('Only the explicitly limited record prefix was scanned.')
        if not results:
            report['risks'].append('No selected candidates; no successful recovery is implied.')
        tick(1.0, report['status'])
    except RecoveryCancelled:
        report['status'] = 'cancelled'
        report['risks'].append('Completed exports retained; no persistent resume is implemented.')
    except Exception as exc:
        report.update(status='error', error='%s: %s' % (type(exc).__name__, exc))
    finally:
        try:
            now = os.stat(source)
            report['source_metadata_unchanged'] = source_stat is not None and (source_stat.st_size, source_stat.st_mtime_ns) == (now.st_size, now.st_mtime_ns)
        except OSError:
            report['source_metadata_unchanged'] = False
        if not report['source_metadata_unchanged']:
            report['status'] = 'error'
            report['risks'].append('Source size/mtime changed during recovery.')
        report['finished'] = time.time()
        report['recovered_count'] = sum(bool(r.get('recovered')) for r in results)
        report['failed_count'] = sum(bool(r.get('error')) for r in results)
        if session:
            temporary = session / 'report.tmp'
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump(report, stream, ensure_ascii=True, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, report['report_path'])
    return report
