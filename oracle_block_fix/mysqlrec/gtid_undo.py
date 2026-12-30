"""Inspect one committed FULL ROW transaction. No database writes.

Run python -m mysqlrec.gtid_undo BINLOG UUID:GNO from oracle_block_fix.
Expected and replacement images use source column order. Verify schema,
signedness and unique keys independently before applying any changes.
"""
import argparse
import json
import re
import uuid

from mysqlrec import binlog as b


def _image(values):
    if values is None:
        return None
    return [{"hex": v.hex()} if isinstance(v, bytes) else
            {"json": str(v)} if isinstance(v, b.JsonText) else v for v in values]


def extract(path, gtid):
    sid, _, number = gtid.partition(":")
    try:
        target = uuid.UUID(sid).hex + ":" + number
    except ValueError as exc:
        raise b.BinlogError("invalid SID") from exc
    if not re.fullmatch("[1-9][0-9]{0,18}", number) or int(number) >= 2**63:
        raise b.BinlogError("invalid GNO")

    start = result = None
    begun = False
    undo = []
    with b.BinlogReader(path) as reader:
        if reader.checksum_alg not in (0, 1):
            raise b.BinlogError("unknown checksum algorithm")
        for ev in reader.events():
            code = ev.type_code
            if ev.integrity_error or getattr(ev, "decode_error", None):
                raise b.BinlogError("damaged event at %d" % ev.start_pos)
            if start is None:
                if ev.gtid == target:
                    if result is not None:
                        raise b.BinlogError("duplicate GTID")
                    start = ev.start_pos
                continue
            if not begun:
                if (code != b.QUERY_EVENT or not ev.statement.isascii()
                        or ev.statement.strip().upper() != "BEGIN"):
                    raise b.BinlogError("expected explicit BEGIN")
                begun = True
                continue
            if code in (b.TABLE_MAP_EVENT, b.ROWS_QUERY_EVENT):
                continue
            if code in b.ROW_EVENT_KIND:
                for index, ((before, after), masks) in enumerate(
                        zip(ev.rows, ev.row_presence)):
                    if not all(masks[0]) or not all(masks[1]):
                        raise b.BinlogError("incomplete row image")
                    undo.append(dict(table=ev.table, columns=ev.columns,
                                     types=ev.column_types, position=ev.start_pos,
                                     row=index, expected=_image(after),
                                     replacement=_image(before),
                                     action={"delete": "insert", "insert": "delete",
                                             "update": "update"}[ev.kind]))
                continue
            if code != b.XID_EVENT and not (
                    code == b.QUERY_EVENT and
                    b.transaction_completion(ev.statement) == ("COMMIT", False)):
                raise b.BinlogError("unexpected transaction event at %d" % ev.start_pos)
            if not undo:
                raise b.BinlogError("no row images")
            undo.reverse()
            result = dict(gtid=target, start=start, end=ev.end_pos, xid=ev.xid,
                          crc32_enabled=bool(reader.checksum_len), undo=undo)
            start = None
    if result is None:
        raise b.BinlogError("missing or uncommitted GTID")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binlog")
    parser.add_argument("gtid")
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.binlog, args.gtid), allow_nan=False))
    except (b.BinlogError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
