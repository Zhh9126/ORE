"""Export before-images missing by stable primary key. Never write to a source."""
import base64
import datetime
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID


ENGINES = ('oracle', 'mysql', 'postgresql', 'kingbase', 'opengauss', 'mssql', 'dm8')


def register(parser):
    parser.add_argument('engine', choices=ENGINES)
    parser.add_argument('output', help='new candidate JSONL path')
    parser.add_argument('--restore-reviewed', metavar='ROWS.jsonl',
                        help='rebuild a new post-event JSONL snapshot with only approved full before-images')
    parser.add_argument('--pk', required=True, help='stable integer/text key columns, comma separated')
    parser.add_argument('--before-count', type=int, required=True)
    parser.add_argument('--after-count', type=int, required=True)
    old = parser.add_mutually_exclusive_group(required=True)
    old.add_argument('--before', help='pre-delete JSONL')
    old.add_argument('--before-dsn', help='ODBC DSN of the isolated pre-delete copy')
    old.add_argument('--scn', type=int, help='Oracle Flashback SCN')
    old.add_argument('--as-of', help='SQL Server temporal UTC YYYY-MM-DDTHH:MM:SS[.fffffff]')
    new = parser.add_mutually_exclusive_group(required=True)
    new.add_argument('--after', help='post-delete JSONL')
    new.add_argument('--dsn', help='ODBC DSN of the post-delete snapshot')
    parser.add_argument('--table', help='exact schema.table for ODBC inputs')


def query(engine, table, scn=None, as_of=None):
    if engine not in ENGINES or not re.fullmatch(
            r'[A-Za-z_][A-Za-z_0-9]*\.[A-Za-z_][A-Za-z_0-9]*', table or ''):
        raise ValueError('ODBC requires an exact schema.table with simple identifiers')
    left, right = {'mysql': ('`', '`'), 'mssql': ('[', ']')}.get(engine, ('"', '"'))
    name = '.'.join(left + part + right for part in table.split('.'))
    sql = 'SELECT * FROM ' + name
    if scn is not None:
        if engine != 'oracle' or type(scn) is not int or scn <= 0 or as_of is not None:
            raise ValueError('a positive SCN requires Oracle')
        return sql + ' AS OF SCN ' + str(scn)
    if as_of is not None:
        if engine != 'mssql' or not re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,7})?', as_of):
            raise ValueError('AS OF requires SQL Server temporal UTC time')
        datetime.datetime.strptime(as_of[:19], '%Y-%m-%dT%H:%M:%S')
        return sql + " FOR SYSTEM_TIME AS OF '" + as_of + "'"
    return sql


def _value(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {'$binary_base64': base64.b64encode(v).decode('ascii')}
    if isinstance(v, Decimal):
        if not v.is_finite():
            raise ValueError('non-finite decimal')
        return {'$decimal': str(v)}
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    if v is None or type(v) in (str, int, bool, float):
        return v
    raise ValueError('unsupported ODBC value type')


def _connect(name):
    import pyodbc
    return pyodbc.connect('DSN=' + name, readonly=True, autocommit=False, timeout=15)


def _records(source, connect):
    path, dsn, sql = source
    if path is not None:
        with open(path, encoding='utf-8-sig') as f:
            for line in f:
                yield line.rstrip('\r\n')
        return
    try:
        with closing(connect(dsn)) as db, closing(db.cursor()) as cur:
            cur.execute(sql)
            names = [col[0] for col in cur.description]
            if not names or len(set(names)) != len(names):
                raise ValueError('ambiguous column names')
            for values in cur:
                if len(values) != len(names):
                    raise ValueError('incomplete row')
                yield json.dumps(dict(zip(names, map(_value, values))), ensure_ascii=False,
                                 allow_nan=False, separators=(',', ':'))
    except ImportError:
        raise ValueError("install pyodbc and an ODBC driver for online input") from None
    except Exception:
        # Drivers can embed connection details in diagnostics.
        raise ValueError('ODBC read failed; check driver, permissions, snapshot and types') from None


def _key_values(row, keys):
    values = [row.get(k) for k in keys]
    # Oracle NUMBER primary keys frequently arrive as integral Decimal.
    for j, v in enumerate(values):
        if isinstance(v, dict) and set(v) == {'$decimal'}:
            try:
                num = Decimal(v['$decimal']) if isinstance(v['$decimal'], str) else None
            except InvalidOperation:
                num = None
            if (num is not None and num.is_finite() and num.adjusted() < 128
                    and num == num.to_integral_value()):
                values[j] = int(num)
    return values


def _review(db, path, keys, columns, kinds):
    from mysqlrec.verify import _canonical, _canonical_object, _load_row

    db.execute('CREATE TABLE approved (k TEXT PRIMARY KEY)')
    number = 0
    with open(path, encoding='utf-8-sig') as f:
        for number, line in enumerate(f, 1):
            row = _load_row(line, 'review', number)
            values = _key_values(row, keys)
            if set(row) != columns or tuple(map(type, values)) != kinds:
                raise ValueError('review schema or key mismatch at row %d' % number)
            key = _canonical(values)
            record = db.execute('SELECT a.digest FROM prior a LEFT JOIN present b '
                                'USING(k) WHERE a.k=? AND b.k IS NULL', (key,)).fetchone()
            if record is None:
                raise ValueError('review key missing from prior or still present at row %d' % number)
            row.update(zip(keys, values))
            if hashlib.sha256(_canonical_object(row).encode()).digest() != record[0]:
                raise ValueError('review before-image mismatch at row %d' % number)
            try:
                db.execute('INSERT INTO approved VALUES (?)', (key,))
            except sqlite3.IntegrityError:
                raise ValueError('duplicate review key at row %d' % number) from None
    if not number:
        raise ValueError('empty review file')
    return number


def recover(args, connect=_connect):
    from mysqlrec.verify import _canonical, _canonical_object, _load_row
    keys = tuple(k.strip() for k in args.pk.split(','))
    if not all(keys) or len(set(keys)) != len(keys):
        raise ValueError('empty or repeated key column')
    if args.before_count <= 0 or args.after_count < 0:
        raise ValueError('expected counts must be positive before and non-negative after')
    if args.before is not None and args.after is not None and args.table is not None:
        raise ValueError('--table is only for ODBC')
    if args.scn is not None or args.as_of is not None:
        if not args.dsn:
            raise ValueError('historical query requires --dsn')
    sources = []
    for path, dsn, scn, stamp in (
            (args.before, args.before_dsn if args.before_dsn is not None else args.dsn, args.scn, args.as_of),
            (args.after, args.dsn, None, None)):
        sql = None
        if path is None:
            if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}', dsn or ''):
                raise ValueError('use a named DSN without connection options')
            sql = query(args.engine, args.table, scn, stamp)
        sources.append((path, dsn, sql))

    target = Path(args.output).absolute()
    if os.path.lexists(target):
        raise ValueError('output already exists')
    columns = kinds = None
    counts = {}
    rebuild = args.restore_reviewed is not None
    with tempfile.TemporaryDirectory(dir=str(target.parent)) as tmp:
        staged = Path(tmp) / 'rows'
        with closing(sqlite3.connect(str(Path(tmp) / 'index'))) as db:
            db.execute('CREATE TABLE prior (k TEXT PRIMARY KEY, digest BLOB, body TEXT)')
            db.execute('CREATE TABLE present (k TEXT PRIMARY KEY, digest BLOB, body TEXT)')
            for i, label in enumerate(('before', 'after')):
                count = 0
                with closing(_records(sources[i], connect)) as records:
                    for count, line in enumerate(records, 1):
                        row = _load_row(line, label, count)
                        if columns is None:
                            columns = set(row)
                        if set(row) != columns:
                            raise ValueError('inconsistent columns at %s row %d' % (label, count))
                        values = _key_values(row, keys)
                        types = tuple(map(type, values))
                        if kinds is None:
                            kinds = types
                        if types != kinds or any(t not in (str, int) for t in types):
                            raise ValueError('missing, NULL, unsupported or inconsistent key at %s row %d' % (label, count))
                        # Use the normalized key in both the lookup and row comparison.
                        row.update(zip(keys, values))
                        pair = (_canonical(values), hashlib.sha256(_canonical_object(row).encode()).digest())
                        try:
                            if i:
                                db.execute('INSERT INTO present VALUES (?,?,?)', pair + (line if rebuild else None,))
                            else:
                                db.execute('INSERT INTO prior VALUES (?,?,?)', pair + (line,))
                        except sqlite3.IntegrityError:
                            raise ValueError('duplicate key at %s row %d' % (label, count)) from None
                if count != (args.before_count, args.after_count)[i]:
                    raise ValueError('%s count mismatch: read %d' % (label, count))
                counts[label] = count
            matches, changed = db.execute(
                'SELECT count(*),count(CASE WHEN a.digest<>b.digest THEN 1 END) '
                'FROM prior a JOIN present b USING(k)').fetchone()
            h = hashlib.sha256()
            candidates = counts['before'] - matches
            if rebuild:
                restored = _review(db, args.restore_reviewed, keys, columns, kinds)
                queries = ['SELECT body FROM present ORDER BY rowid',
                           'SELECT a.body FROM prior a JOIN approved USING(k) ORDER BY a.rowid']
                expected = counts['after'] + restored
            else:
                restored = 0
                queries = ['SELECT a.body FROM prior a LEFT JOIN present b '
                           'USING(k) WHERE b.k IS NULL ORDER BY a.rowid']
                expected = candidates
            written = 0
            with staged.open('wb') as out:
                for sql in queries:
                    for body, in db.execute(sql):
                        raw = (body + '\n').encode('utf-8')
                        out.write(raw)
                        h.update(raw)
                        written += 1
                out.flush()
                os.fsync(out.fileno())
        verify = hashlib.sha256()
        with staged.open('rb') as exported:
            for block in iter(lambda: exported.read(1024 * 1024), b''):
                verify.update(block)
        if verify.digest() != h.digest() or written != expected:
            raise ValueError('candidate readback failed')
        # On Windows rename refuses an existing destination. POSIX rename overwrites.
        if os.name == "nt":
            os.rename(staged, target)
        else:
            os.link(staged, target)
    if rebuild:
        counts.update(restored=restored, excluded=candidates - restored,
                      snapshot_rows=written, mode='reviewed_snapshot')
    return dict(counts, engine=args.engine, candidates=candidates, changed=changed,
                added=counts['after'] - matches, unchanged=matches - changed,
                sha256=h.hexdigest(), output=str(target), applied=False)


def run(args):
    import sys
    try:
        print(json.dumps(recover(args), ensure_ascii=True))
        return 0
    except (ValueError, OSError, sqlite3.Error, RecursionError) as exc:
        print('recover-deleted: %s' % exc, file=sys.stderr)
        return 1
