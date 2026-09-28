"""mysqlrec: MySQL recovery helpers (binlog flashback, PITR, InnoDB salvage).

Complements the Oracle datafile recovery in ``recovery/`` with the MySQL side
of the same problem:

===================  =====================================================
DELETE               row images in the binlog -> inverse SQL (flashback)
TRUNCATE             DDL only -> PITR (backup + binlog replay) or page salvage
DROP                 DDL only -> PITR (backup + binlog replay) or page salvage
===================  =====================================================

Modules:
  * ``binlog``    - binlog v4 reader with ROW image decoding
  * ``flashback`` - inverse SQL generation (DELETE recovery)
  * ``pitr``      - TRUNCATE / DROP recovery planning
  * ``innodb``    - page-level salvage when no backup and no binlog window
"""
from __future__ import annotations

from mysqlrec.binlog import BinlogError, BinlogEvent, BinlogReader
from mysqlrec.flashback import undo_sql
from mysqlrec.innodb import Column, InnoDBError, InnodbScanner, parse_columns
from mysqlrec.pitr import (DdlHit, binlog_chain, build_plan, classify,
                           render_plan, render_script, scan_ddl)

__all__ = [
    "BinlogReader", "BinlogEvent", "BinlogError",
    "undo_sql",
    "InnodbScanner", "Column", "parse_columns", "InnoDBError",
    "DdlHit", "scan_ddl", "build_plan", "render_plan", "render_script",
    "binlog_chain", "classify",
]
