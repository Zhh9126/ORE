import unittest

from mysqlrec.binlog_transactions import build_committed_undo, group_transactions
from mysqlrec.binlog import GTID_LOG_EVENT, XID_EVENT, QUERY_EVENT


class Event:
    def __init__(self, code, *, kind="", rows=(), statement="", xid=None,
                 pos=0, timestamp=0, columns=("id",), table="`db`.`t`", schema="db",
                 decode_error=None, integrity_error=None, gtid=None, type_name=""):
        self.type_code = code
        self.kind = kind
        self.rows = list(rows)
        self.statement = statement
        self.xid = xid
        self.start_pos = pos
        self.timestamp = timestamp
        self.end_pos = pos + 10
        self.columns = list(columns)
        self.table = table
        self.schema = schema
        self.when = "2026-12-26 00:00:00"
        self.server_id = 1
        self.decode_error = decode_error
        self.integrity_error = integrity_error
        self.gtid = gtid
        self.type_name = type_name

    def is_row_event(self):
        return self.kind in ("insert", "update", "delete")


class MySQLTransactionRecoveryTests(unittest.TestCase):
    def test_only_xid_committed_transaction_is_admitted(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="sid:1"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(XID_EVENT, xid=100, pos=40),
            Event(GTID_LOG_EVENT, pos=60, gtid="sid:2"),
            Event(0x20, kind="delete", rows=[([8], None)], pos=80),
        ]
        result = group_transactions(events)
        self.assertEqual(len(result["committed"]), 1)
        self.assertEqual(result["committed"][0].xid, 100)
        self.assertEqual(len(result["rejected"]), 1)
        self.assertIn("end of input", result["rejected"][0].reason)

    def test_explicit_rollback_is_never_recovered(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(QUERY_EVENT, statement="ROLLBACK", pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertEqual(result["rejected"][0].reason,
                         "transaction explicitly rolled back")

    def test_decode_error_quarantines_entire_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(0x20, kind="delete", rows=[([8], None)], pos=30,
                  decode_error="bad row image"),
            Event(XID_EVENT, xid=1, pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertIn("integrity failure", result["rejected"][0].reason)

    def test_decode_error_blocks_rows_until_next_explicit_boundary(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx-bad"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(0x20, kind="delete", rows=[([8], None)], pos=30,
                  decode_error="truncated row image"),
            Event(XID_EVENT, xid=1, pos=40),
            Event(0x20, kind="delete", rows=[([9], None)], pos=50),
            Event(XID_EVENT, xid=2, pos=60),
            Event(GTID_LOG_EVENT, pos=70, gtid="tx-good"),
            Event(0x20, kind="delete", rows=[([10], None)], pos=80),
            Event(XID_EVENT, xid=3, pos=90),
        ]
        result = group_transactions(events)
        self.assertEqual([tx.xid for tx in result["committed"]], [3])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertTrue(result["stream_warnings"])

    def test_crc_failure_quarantines_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx-crc"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20,
                  integrity_error="CRC mismatch at position 20"),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = group_transactions(events)
        self.assertEqual(result["committed"], [])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertIn("CRC mismatch", result["rejected"][0].reason)

    def test_recovery_window_filters_by_commit_time_not_row_time(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, timestamp=80, gtid="old"),
            Event(0x20, kind="delete", rows=[([1], None)], pos=20, timestamp=90),
            Event(XID_EVENT, xid=1, pos=40, timestamp=95),
            Event(GTID_LOG_EVENT, pos=60, timestamp=110, gtid="new"),
            Event(0x20, kind="delete", rows=[([2], None)], pos=80, timestamp=120),
            Event(XID_EVENT, xid=2, pos=100, timestamp=130),
        ]
        result = build_committed_undo(events, table="t", schema="db",
                                      since_timestamp=100)
        self.assertEqual(result["summary"]["executable_transactions"], 1)
        self.assertEqual(result["executable_transactions"][0]["xid"], 2)
        self.assertEqual(result["executable_transactions"][0]["commit_timestamp"], 130)

    def test_undo_is_strict_and_wrapped_per_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4, gtid="tx1"),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 1)
        sql = "\n".join(result["sql"])
        self.assertIn("START TRANSACTION;", sql)
        self.assertIn("INSERT INTO", sql)
        self.assertNotIn("INSERT IGNORE", sql)
        self.assertTrue(result["isolated_target_required"])

    def test_minimal_row_image_is_quarantined_even_when_values_array_is_wide(self):
        event = Event(0x20, kind="delete", rows=[([7, None], None)], pos=20,
                      columns=("id", "name"))
        event.column_types = [3, 15]
        event.row_presence = [([True, False], [])]
        events = [Event(GTID_LOG_EVENT, pos=4), event,
                  Event(XID_EVENT, xid=11, pos=40)]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 0)
        self.assertIn("partial before image",
                      result["rejected_transactions"][0]["reason"])

    def test_missing_column_identity_quarantines_transaction(self):
        events = [
            Event(GTID_LOG_EVENT, pos=4),
            Event(0x20, kind="delete", rows=[([7], None)], pos=20,
                  columns=()),
            Event(XID_EVENT, xid=9, pos=40),
        ]
        result = build_committed_undo(events, table="t", schema="db")
        self.assertEqual(result["summary"]["executable_transactions"], 0)
        self.assertEqual(result["summary"]["rejected_transactions"], 1)

    def test_myflash_transaction_boundaries_cli(self):
        import contextlib
        import io
        import re
        import struct
        import tempfile
        import zlib
        from pathlib import Path
        from cli.commands import CliRunner
        from mysqlrec.binlog import FORMAT_DESCRIPTION_EVENT, TABLE_MAP_EVENT, DELETE_ROWS_EVENT

        def query(sql):
            return QUERY_EVENT, bytes(8)+b"\x02"+bytes(4)+b"db\x00"+sql.encode("ascii")

        def delete(value):
            return DELETE_ROWS_EVENT, (table_id+b"\x02\x00\x01\x01\x00"
                                      + struct.pack("<i", value))

        def commit():
            return XID_EVENT, struct.pack("<Q", 7)

        table_id = b"\x01"+bytes(7)
        table_map = TABLE_MAP_EVENT, table_id+b"\x02db\x00\x01t\x00\x01\x03\x00\x00"
        fde = bytearray(102)
        fde[:2] = b"\x04\x00"
        fde[56] = 19
        fde[-5] = 1
        base = [(FORMAT_DESCRIPTION_EVENT, fde[:-4])]
        cases = (
            ("orphan", [table_map, delete(11), commit()],
             [99], "lacks an explicit transaction start"),
            ("nested", [query("BEGIN"), table_map, delete(11), query("BEGIN"),
                        table_map, delete(22), commit()], [99, 22], "before previous transaction"),
            ("savepoint", [query("BEGIN"), table_map, delete(11), query("SAVEPOINT s"),
                           delete(22), query("ROLLBACK WORK TO SAVEPOINT `s`"),
                           query("RELEASE SAVEPOINT s"), delete(33), commit()],
             [99, 33, 11], ""),
            ("mixed", [query("BEGIN"), table_map, delete(11),
                       query("UPDATE t SET id=4"), delete(22), commit()],
             [99], "statement or savepoint cannot be inverted"),
            ("xa", [(GTID_LOG_EVENT, b"\x00"+bytes(16)+struct.pack("<Q", 1)),
                    query("XA START 'x'"), table_map, delete(11),
                    query("XA END 'x'"), commit()],
             [99], "XA transaction boundary is unsupported"),
        )
        for mode, events, expected, quarantine in cases:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                data = bytearray(b"\xfebin")
                for code, body in [*base, *events, query("BEGIN"), table_map, delete(99), commit()]:
                    size = 19+len(body)+4
                    header = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0)
                    framed = header+body
                    data.extend(framed+struct.pack("<I", zlib.crc32(framed)))
                path = Path(tmp)/"bin.000001"
                path.write_bytes(data)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    rc = CliRunner(["myflash", str(path), "TABLE=t", "SCHEMA=db", "COLS=id"]).run()
                self.assertEqual(rc, 0, output.getvalue())
                sql = output.getvalue()
                self.assertEqual([int(v) for v in re.findall(r"VALUES \((\d+)\);", sql)],
                                 expected, sql)
                if quarantine:
                    self.assertIn(quarantine, sql)
                else:
                    self.assertNotIn("QUARANTINED", sql)
                self.assertEqual(path.read_bytes(), data)

    def test_flashback_binlog_boundaries_and_quoted_savepoints_cli(self):
        import contextlib
        import io
        import re
        import struct
        import tempfile
        import zlib
        from pathlib import Path
        from cli.commands import CliRunner
        from mysqlrec.binlog import (DELETE_ROWS_EVENT, FORMAT_DESCRIPTION_EVENT,
                                     TABLE_MAP_EVENT, ANONYMOUS_GTID_LOG_EVENT)

        table_id = b"\x01"+bytes(7)
        table_map = TABLE_MAP_EVENT, table_id+b"\x02db\x00\x01t\x00\x01\x03\x00\x00"
        fde = bytearray(98)
        fde[:2], fde[56], fde[-1] = b"\x04\x00", 19, 1
        xid = XID_EVENT, struct.pack("<Q", 7)

        def query(statement, separator=b"\0"):
            return QUERY_EVENT, bytes(8)+b"\x02"+bytes(4)+b"db"+separator+statement.encode()

        def delete(value, last=False):
            table = table_id[:6]+bytes([int(last), 0])
            return DELETE_ROWS_EVENT, table+b"\x02\x00\x01\x01\x00"+struct.pack("<i", value)

        begin = query("BEGIN")
        verified = [begin, table_map, delete(99), xid]
        cases = (
            ("truncated_header", [], b"\x01\x02", [99], "truncated event header"),
            ("truncated_body", [begin, table_map, delete(11)], "xid", [99], "truncated event at"),
            ("table_map_xid", [begin, delete(12), xid], b"", [99], "without preceding table_map"),
            ("table_map_statement", [begin, table_map, delete(12, True), delete(13), xid],
             b"", [99], "without preceding table_map"),
            ("query_terminator", [begin, table_map, delete(14), query("COMMIT", b"x")],
             b"", [99], "invalid query schema terminator"),
            ("short_gtid", [(ANONYMOUS_GTID_LOG_EVENT, b"\x00"), table_map, delete(15), xid],
             b"", [99], "truncated GTID transaction marker"),
            ("savepoint", [begin, table_map, delete(11), query("SAVEPOINT `恢  复``点`"),
                           delete(22), query("ROLLBACK TO SAVEPOINT `恢  复``点`"),
                           query("RELEASE SAVEPOINT `恢  复``点`"), delete(33), xid],
             b"", [33, 11, 99], ""),
        )
        for case, extra, tail, expected, message in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp)/"bin.000001"
                data = bytearray(b"\xfebin")

                def frame(code, body):
                    size = 19+len(body)+4
                    framed = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0)+body
                    return framed+struct.pack("<I", zlib.crc32(framed))

                for code, body in [(FORMAT_DESCRIPTION_EVENT, fde), *verified, *extra]:
                    data.extend(frame(code, body))
                data.extend(frame(*xid)[:-2] if tail == "xid" else tail)
                source.write_bytes(data)

                def run(command, *args):
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                        code = CliRunner([command, str(source), *args]).run()
                    self.assertEqual(source.read_bytes(), data)
                    return code, output.getvalue()

                code, sql = run("myflash", "COLS=id")
                self.assertEqual(code, int(bool(tail)), sql)
                self.assertEqual([int(value) for value in re.findall(r"VALUES \((\d+)\);", sql)],
                                 expected, sql)
                if message:
                    self.assertIn(message, sql)
                if tail:
                    code, evidence = run("mybinlog", "TYPE=DELETE_ROWS")
                    self.assertEqual(code, 1, evidence)
                    self.assertIn(message, evidence)
                    out = Path(tmp)/"undo.sql"
                    code, report = run("myflash", "COLS=id", f"OUT={out}")
                    self.assertEqual(code, 1, report)
                    self.assertIn(message, report)
                    self.assertIn("VALUES (99);", out.read_text())

    def test_flashback_commits_and_row_identity_cli(self):
        import contextlib
        import io
        import re
        import struct
        import tempfile
        import zlib
        from pathlib import Path
        from cli.commands import CliRunner
        from mysqlrec.binlog import (DELETE_ROWS_EVENT, FORMAT_DESCRIPTION_EVENT,
                                     TABLE_MAP_EVENT, WRITE_ROWS_EVENT, UPDATE_ROWS_EVENT)

        table_id = b"\x01" + bytes(7)
        fde = bytearray(98)
        fde[:2], fde[56], fde[-1] = b"\x04\x00", 19, 1
        xid = XID_EVENT, struct.pack("<Q", 7)
        def query(statement):
            return QUERY_EVENT, bytes(8) + b"\x02" + bytes(4) + b"db\0" + statement.encode("ascii")

        def table_map(count=1):
            return TABLE_MAP_EVENT, (table_id+b"\x02db\x00\x01t\x00"+bytes([count])
                                     + b"\x03"*count + bytes(2))

        def rows(*values, code=DELETE_ROWS_EVENT, columns=1):
            full = bytes([(1 << columns)-1])
            presence = full*2 if code == UPDATE_ROWS_EVENT else full
            data = b"".join(b"\0" + struct.pack("<"+"i"*columns, *v) for v in values)
            return code, table_id + b"\x02\x00" + bytes([columns]) + presence + data

        begin, mapping = query("BEGIN"), table_map()
        gtid = GTID_LOG_EVENT, b"\0"+bytes(range(16))+struct.pack("<Q", 77)
        cases = (
            ("duplicate_gtid", [gtid, begin, mapping, rows((11,)), xid,
                                gtid, begin, mapping, rows((22,)), xid],
             "COLS=id", [99], "duplicate committed GTID"),
            ("chain", [begin, mapping, rows((11,)), query("COMMIT WORK AND CHAIN"),
                       mapping, rows((22,)), query("ROLLBACK AND CHAIN"),
                       mapping, rows((33,)), query("COMMIT AND NO CHAIN NO RELEASE")],
             "COLS=id", [99, 33, 11], "transaction explicitly rolled back"),
            ("bounded_inverse", [begin, mapping, rows((11,), code=WRITE_ROWS_EVENT),
                                 rows((12,), (13,), code=UPDATE_ROWS_EVENT), xid],
             "COLS=id", [99], None),
            ("duplicate_columns", [begin, table_map(2), rows((11, 22), columns=2), xid],
             "COLS=id,ID", [], "duplicate column identity"),
            ("malformed_xid", [begin, mapping, rows((11,)), (XID_EVENT, xid[1]+b"x")],
             "COLS=id", [99], "invalid XID event size"),
        )
        for case, events, cols, expected, reason in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/"bin.000001"
                data = bytearray(b"\xfebin")
                tail = [begin, mapping, rows((99,)), xid] if case != "duplicate_columns" else []
                for code, body in [(FORMAT_DESCRIPTION_EVENT, fde), *events, *tail]:
                    size = 19+len(body)+4
                    frame = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0)+body
                    data.extend(frame+struct.pack("<I", zlib.crc32(frame)))
                path.write_bytes(data)
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    rc = CliRunner(["myflash", str(path), cols]).run()
                sql = output.getvalue()
                self.assertEqual(rc, 0, sql)
                self.assertEqual([int(v) for v in re.findall(r"VALUES \((\d+)\);", sql)], expected, sql)
                if reason:
                    self.assertIn(reason, sql)
                    self.assertIn("-- QUARANTINED", sql)
                if case == "duplicate_columns":
                    self.assertNotIn("INSERT INTO", sql)
                if case == "bounded_inverse":
                    commands = [line for line in sql.splitlines() if line.startswith(("DELETE ", "UPDATE "))]
                    self.assertEqual(len(commands), 2, sql)
                    self.assertTrue(all(line.endswith(" LIMIT 1;") for line in commands), sql)
                self.assertEqual(path.read_bytes(), data)

    def test_recover_any_uses_committed_undo_gate_with_window(self):
        import tempfile
        from unittest import mock
        from recovery.orchestrator import DBConn, _exec_logical
        event = Event(0x20, kind="delete", rows=[([3], None)], pos=20, timestamp=900)
        reader = mock.MagicMock()
        reader.open.return_value = reader
        reader.events.return_value = iter([event])
        report = {
            "sql": ["START TRANSACTION;", "INSERT INTO `db`.`t` VALUES (3);", "COMMIT;"],
            "executable_transactions": [{"xid": 7}],
            "rejected_transactions": [], "stream_warnings": [],
            "summary": {"executable_transactions": 1, "rejected_transactions": 0},
        }
        target = DBConn(kind="mysql", user="root", host="db", schema="db", table="t")
        with tempfile.TemporaryDirectory() as out, \
             mock.patch("recovery.orchestrator._mysql_client", return_value="mysql"), \
             mock.patch("recovery.orchestrator._mysql_autobinlogs", return_value=["bin.000001"]), \
             mock.patch("recovery.orchestrator.time.time", return_value=1000), \
             mock.patch("mysqlrec.binlog.BinlogReader", return_value=reader), \
             mock.patch("mysqlrec.binlog_transactions.build_committed_undo", return_value=report) as build:
            result = _exec_logical(target, "delete", out, "", {"minutes": 5, "table": "t"})
        self.assertEqual(result["rows"], 1)
        self.assertTrue(result["isolated_target_required"])
        self.assertEqual(build.call_args.kwargs["since_timestamp"], 700)
        self.assertEqual(build.call_args.kwargs["table"], "t")

    def test_binlog_row_recovery_cli(self):
        import contextlib
        import io
        import os
        from pathlib import Path
        import struct
        import tempfile
        import zlib

        from cli.commands import CliRunner
        from mysqlrec.binlog import (DELETE_ROWS_EVENT, FORMAT_DESCRIPTION_EVENT,
                                     TABLE_MAP_EVENT, UPDATE_ROWS_EVENT)

        table_id = b"\x01" + bytes(7)
        begin = QUERY_EVENT, bytes(8) + b"\x02" + bytes(4) + b"db\x00BEGIN"
        commit = XID_EVENT, struct.pack("<Q", 7)
        fde = bytearray(98)
        fde[:2], fde[56], fde[-1] = b"\x04\x00", 19, 1

        def table_map(types, meta=b"", optional=b"", schema=b"db", table=b"t"):
            return TABLE_MAP_EVENT, (table_id + bytes([len(schema)]) + schema + b"\x00"
                + bytes([len(table)]) + table + b"\x00" + bytes([len(types)]) + types
                + bytes([len(meta)]) + meta + bytes((len(types)+7)//8) + optional)

        def rows(types, data, present=b"\x01", code=DELETE_ROWS_EVENT):
            return code, table_id + b"\x02\x00" + bytes([types]) + present + data

        def integer(value):
            return b"\x00" + struct.pack("<i", value)

        def write_binlog(path, events):
            data = bytearray(b"\xfebin")
            for code, body in [(FORMAT_DESCRIPTION_EVENT, fde), *events]:
                size = 19 + len(body) + 4
                framed = struct.pack("<IBIIIH", 100, code, 1, size, len(data)+size, 0) + body
                data.extend(framed + struct.pack("<I", zlib.crc32(framed)))
            path.write_bytes(data)
            return data

        def cli(command, path, *args):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = CliRunner([command, str(path), *args]).run()
            return rc, output.getvalue()

        cases = (
            ("unsigned", "myflash",
             [table_map(b"\x0d\x0f\x08", b"\xff\x00", b"\x01\x01\x40"),
              rows(3, b"\x00\x7c\x01x" + bytes([255])*8, b"\x07")],
             ("COLS=yr,label,id",), "VALUES (2024, 'x', 18446744073709551615);", ""),
            ("bit_width", "myflash",
             [table_map(b"\x10\x03", b"\x01\x01"),
              rows(2, b"\x00\x01\x05" + struct.pack("<i", 51), b"\x03")],
             ("COLS=flags,id",), "VALUES (261, 51);", ""),
            ("minimal_nulls", "mybinlog",
             [table_map(b"\x03"*9), rows(9, b"\x01" + struct.pack("<i", 62), b"\x01\x01")],
             ("TYPE=DELETE_ROWS",), "before=[None, None, None, None, None, None, None, None, 62]", ""),
            ("incomplete_row", "myflash",
             [table_map(b"\x03"), rows(1, integer(5) + b"\x00\x06")],
             ("COLS=id",), "truncated row column 1", "INSERT INTO"),
            ("exact_table", "myflash",
             [table_map(b"\x03", schema=b"db_old"), rows(1, integer(11)),
              table_map(b"\x03", table=b"t_history"), rows(1, integer(22)),
              table_map(b"\x03"), rows(1, integer(33))],
             ("TABLE=t", "SCHEMA=db", "COLS=id"), "VALUES (33);", "VALUES (11);"),
            ("inverse_row_order", "myflash",
             [table_map(b"\x03"), rows(1, integer(1) + integer(2) + integer(2) + integer(3),
                                        b"\x01\x01", UPDATE_ROWS_EVENT)],
             ("COLS=id",), "SET `id` = 2 WHERE `id` <=> 3 LIMIT 1;\nUPDATE `db`.`t` SET `id` = 1", ""),
        )
        for name, command, events, args, expected, forbidden in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"bin.000001"
                original = write_binlog(path, [begin, *events, commit])
                rc, output = cli(command, path, *args)
                self.assertEqual(rc, 0, output)
                self.assertIn(expected, output)
                if forbidden:
                    self.assertNotIn(forbidden, output)
                if name == "exact_table":
                    self.assertNotIn("VALUES (22);", output)
                self.assertEqual(path.read_bytes(), original)

        for command in ("myflash", "mybinlog"):
            for alias in ("original", "hardlink", "symlink"):
                with self.subTest(command=command, alias=alias), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp)/"bin.000001"
                    original = write_binlog(path, [begin, table_map(b"\x03"), rows(1, integer(1)), commit])
                    target = Path(tmp)/"output"
                    if alias == "hardlink":
                        os.link(path, target)
                    elif alias == "symlink":
                        target.symlink_to(path)
                    else:
                        target = path
                    rc, output = cli(command, path, "OUT=%s" % target)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertNotEqual(rc, 0)
                    self.assertIn("OUT points to the input binlog", output)
                    separate = Path(tmp)/"separate"
                    separate.write_bytes(b"OLD OUTPUT" * 500)
                    rc, output = cli(command, path, "OUT=%s" % separate)
                    self.assertEqual(rc, 0, output)
                    self.assertNotIn(b"OLD OUTPUT", separate.read_bytes())
                    self.assertEqual(path.read_bytes(), original)

class MySQLScanExportTests(unittest.TestCase):
    def test_myscan_exports_exact_csv_and_physical_raw_boundaries(self):
        import contextlib
        import csv
        import io
        import json
        from pathlib import Path
        import struct
        import tempfile
        from cli.commands import CliRunner
        from mysqlrec.innodb import write_checksum

        image = bytearray(4096)
        struct.pack_into(">II", image, 8, 0xffffffff, 0xffffffff)
        struct.pack_into(">H", image, 24, 0x45bf)
        struct.pack_into(">HH", image, 40, 320, 0x8004)
        struct.pack_into(">H", image, 54, 2)
        for origin, status, target in ((99, 2, 260), (112, 3, 112),
                                        (260, 0, 160), (160, 0, 112)):
            image[origin-3] = status
            struct.pack_into(">h", image, origin-2, target-origin)
        for origin, ident, text, opt in ((260, 1, b'A,"B"\nC', None),
                                         (160, 2, b"", 0)):
            image[origin-7:origin-5] = bytes([len(text), int(opt is None)])
            payload = struct.pack(">I", 0x80000000+ident)+bytes(13)+text+b"\xff\x00"
            if opt is not None:
                payload += struct.pack(">I", 0x80000000+opt)
            image[origin:origin+len(payload)] = payload
        image[320:330] = b"AFTER_HEAP"
        write_checksum(image)

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"copy.ibd"
            cmd = ["myscan", str(src), "PAGESIZE=4096", "PAGES=0"]
            cols = ["COLS=id:int4!,text:varchar(40)!,raw:binary(2)!,opt:int4"]

            def run(*args):
                src.write_bytes(image)
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = CliRunner([*cmd, *args]).run()
                return code, out.getvalue(), err.getvalue()

            for mode in ("quoting", "binary", "null", "stdout", "raw", "reserved", "source"):
                with self.subTest(mode=mode):
                    if mode == "source":
                        alias = Path(tmp)/"alias"
                        src.write_bytes(image)
                        alias.hardlink_to(src)
                        for options in (cols, ["RAW=1"]):
                            code, _, _ = run(*options, "OUT="+str(alias))
                            self.assertNotEqual(code, 0)
                            self.assertEqual(src.read_bytes(), image)
                        continue
                    if mode == "reserved":
                        code, _, error = run("COLS=_page:int4!")
                        self.assertNotEqual(code, 0)
                        self.assertIn("reserved", error)
                        continue
                    code, data, notices = run(*(["RAW=1"] if mode == "raw" else cols))
                    self.assertEqual(code, 0, (data, notices))
                    self.assertEqual(src.read_bytes(), image)
                    rows = list(csv.DictReader(io.StringIO(data)))
                    if mode == "quoting":
                        self.assertEqual(rows[0]["text"], 'A,"B"\nC')
                    elif mode == "binary":
                        self.assertEqual(rows[1]["raw"], "0xff00")
                    elif mode == "null":
                        self.assertEqual([json.loads(r["_null_columns"]) for r in rows[:2]], [[4], []])
                    elif mode == "stdout":
                        self.assertEqual(len(rows), 2)
                        self.assertIn("rows salvaged: 2", notices)
                    elif mode == "raw":
                        self.assertEqual([(r["_origin"], r["_length"]) for r in rows],
                                         [("260", "60"), ("160", "95")])


if __name__ == "__main__":
    unittest.main()
