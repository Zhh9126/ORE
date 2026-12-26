# Committed transaction recovery gates

## MySQL
`mysqlrec.binlog_transactions.group_transactions` groups decoded row events by GTID/anonymous-GTID or explicit BEGIN, and closes only on XID/COMMIT. ROLLBACK, decoder failures, nested transaction markers, and incomplete tail transactions are quarantined. `build_committed_undo` emits inverse statements in reverse commit order, wraps each transaction independently, converts inverse INSERT IGNORE into strict INSERT, and quarantines transactions where safe column identity is unavailable.

The output is SQL for an isolated recovery target only. It is not automatically executed against the source database. Target-side row-level validation remains mandatory. XA prepared transactions and compressed transaction payloads are not admitted by this first implementation.

## PostgreSQL
`pgrec.wal_transactions.transaction_outcomes` extracts XACT commit/abort/prepared outcomes. `collect_committed_ops` sends only XIDs with a commit record in the parsed WAL window to the existing heap tuple redo collector. Prepared, aborted, unresolved and contradictory XIDs are excluded and counted. Subtransaction assignment expansion and cross-window outcome resolution remain explicit follow-up work.

A verified WAL segment chain and transaction outcomes are separate requirements: this module does not turn incomplete or unverified WAL into a recovery guarantee.

## CLI integration

MySQL `myflash <binlog> TABLE=<table> SCHEMA=<schema> OUT=<file>` now defaults to committed-transaction undo. `MODE=undo-unsafe` is retained only as an explicit compatibility escape hatch and must not be used for production recovery. `MODE=forward` remains a forward replay/export path and is not subject to the inverse transaction gate.

PostgreSQL `pgwal <segment> --pgdata <PGDATA> --db <database> --out <file> --format sql` now refuses executable SQL/COPY output unless the supplied WAL segment passes strict segment identity/continuity checks; PostgreSQL also runs record CRC verification. Kingbase segment structure is checked, but WAL record CRC verification is not yet validated for that vendor.

The PostgreSQL outcome gate includes XACT COMMIT, ABORT, COMMIT PREPARED, ABORT PREPARED and PREPARE distinctions. XACT_ASSIGNMENT payloads are decoded to inherit the top-level transaction outcome for assigned subtransactions. XIDs without a final outcome in the supplied WAL window are reported unresolved and excluded.

## Remaining correctness boundary

For PostgreSQL, a commit record in a selected segment proves the outcome only within the supplied WAL window; it does not prove that the window contains every WAL record from the backup/checkpoint recovery start. A full PITR run still needs a complete archive range/manifest and a matching base backup. The CLI currently validates the supplied segment(s), not a complete base-backup-to-target-time manifest. No claim of end-to-end PITR success is made by SQL generation alone.
MySQL safety note: the committed-undo path also checks the per-row before/after presence bitmaps. `binlog_row_image=MINIMAL` or any partial row image is quarantined as a whole transaction; it is never padded with SQL NULLs and never turned into a partial-row INSERT/UPDATE. Use full row images or provide a verified full column mapping before recovery.