# Committed transaction recovery gates

## MySQL
`mysqlrec.binlog_transactions.group_transactions` groups decoded row events by GTID/anonymous-GTID or explicit BEGIN, and closes only on XID/COMMIT. ROLLBACK, decoder failures, nested transaction markers, and incomplete tail transactions are quarantined. `build_committed_undo` emits inverse statements in reverse commit order, wraps each transaction independently, converts inverse INSERT IGNORE into strict INSERT, and quarantines transactions where safe column identity is unavailable.

The output is SQL for an isolated recovery target only. It is not automatically executed against the source database. Target-side row-level validation remains mandatory. XA prepared transactions and compressed transaction payloads are not admitted by this first implementation.

## PostgreSQL
`pgrec.wal_transactions.transaction_outcomes` extracts XACT commit/abort/prepared outcomes. `collect_committed_ops` sends only XIDs with a commit record in the parsed WAL window to the existing heap tuple redo collector. Prepared, aborted, unresolved and contradictory XIDs are excluded and counted. Subtransaction assignment expansion and cross-window outcome resolution remain explicit follow-up work.

A verified WAL segment chain and transaction outcomes are separate requirements: this module does not turn incomplete or unverified WAL into a recovery guarantee.
